from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from importlib.util import find_spec
from pathlib import Path
import random
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from impact_index import ImpactIndex
from live_index import BLOCK, LiveIndex, zstd

NATIVE = find_spec("_live_native") is not None
REFERENCE = find_spec("numpy") is not None


@unittest.skipUnless(NATIVE, "run python -m build_native --live")
class LiveTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.idx = LiveIndex(self.root, "cjk")
        self.addCleanup(self.idx.close)

    def compare(self, docs, queries):
        active = [i for i, text in enumerate(docs) if text is not None]
        self.assertEqual((self.idx.n, self.idx.slots), (len(active), len(docs)))
        if not active:
            self.assertEqual(self.idx.rank("한 word"), [])
            return
        with closing(ImpactIndex(self.root, 32, "cjk", scoring="evidence")) as ref:
            ref.build([docs[i] for i in active])
            ref.open()
            for question in queries:
                expected = [(active[i], s) for i, s in ref.rank(question, len(active))]
                for k in (1, 7, 64, 1234):
                    self.assertEqual(self.idx.rank(question, k), expected[:k], question)

    def test_empty_slots_and_stable_ids_across_blocks(self):
        self.idx.build([])
        self.assertEqual(self.idx.append(""), 0)
        self.assertEqual(self.idx.append("anchor"), 1)
        self.idx.delete(0)
        self.assertEqual(self.idx.apply({}, additions=["anchor"] * (BLOCK+2)), range(2, BLOCK+4))
        self.idx.apply({1: None, BLOCK-1: "x", BLOCK: "y"}, additions=["z"])
        self.idx.open()
        self.assertEqual(self.idx.rank("x")[0][0], BLOCK-1)
        self.assertEqual(self.idx.rank("y")[0][0], BLOCK)
        self.assertEqual(self.idx.rank("z")[0][0], BLOCK+4)
        self.assertEqual([i for i, _ in self.idx.rank("anchor", 3)], [2, 3, 4])
        self.assertEqual(self.idx.rank("anchor", 0), [])
        with self.assertRaises(KeyError):
            self.idx.replace(0, "recycled")
        with self.assertRaises(KeyError):
            self.idx.delete(-1)
        with self.assertRaises(TypeError):
            self.idx.replace(2, None)
        self.assertEqual(self.idx.n, BLOCK+3)

    @unittest.skipUnless(REFERENCE, "NumPy oracle")
    def test_order_frequency_length_and_collection_changes(self):
        docs = ["red fox red fox", "red", "red", "red fox", "a b", "a 中 b",
                "only here", "漢字서울", "some other words", ""]
        queries = ["red", "fox red fox red", "red missing fox", "a b a b", "only here",
                   "漢字", "字서", "서울", "x y", "", "red fox " * 3]
        self.idx.build(docs)
        self.compare(docs, queries)
        for i, new in [(0, "fox red fox red"), (0, "fox fox red red"), (6, "only here " * 305),
                       (9, "red"), (4, "x y"), (7, None), (6, "a 中 b"), (8, "red red red")]:
            docs[i] = new
            self.idx.apply({i: new})
            self.compare(docs, queries)
        self.idx.open()
        self.compare(docs, queries)

    @unittest.skipUnless(REFERENCE, "NumPy oracle")
    def test_random_batches_match_full_rebuild(self):
        rng = random.Random(20261219)
        parts = ["동해", "東京", "京항구", "나한字", "test", "Á", "A", "tea", "B", "A",
                 "𠀂", "空abc", "해", "2026", "A!!!B", "e\u0301", "검색엔진"]

        def passage():
            return " ".join(rng.choices(parts, k=rng.randrange(0, 14)))

        docs = [passage() for _ in range(2*BLOCK+1)]
        self.idx.build(docs)
        for t in range(12):
            change = {i: passage() if rng.random() > .25 else None
                      for i in rng.sample([i for i,d in enumerate(docs) if d is not None], 6)}
            more = [passage() for _ in range(2)]
            self.idx.apply(change, additions=more)
            for i, text in change.items():
                docs[i] = text
            docs.extend(more)
            if t % 3 == 0:
                self.idx.open()
            self.compare(docs, parts + [passage() for _ in range(8)])

    def test_deleted_slots_survive_reopen_and_new_ids(self):
        self.idx.build(["old"] * (BLOCK+1))
        self.idx.apply(dict.fromkeys(range(BLOCK+1)))
        self.idx.open()
        self.assertEqual(self.idx.rank("old"), [])
        self.assertEqual(self.idx.n, 0)
        self.assertEqual(self.idx.append("new"), BLOCK+1)
        self.assertEqual(self.idx.rank("new")[0][0], BLOCK+1)
        self.assertEqual(self.idx.rank("old"), [])

    @unittest.skipUnless(REFERENCE, "NumPy oracle")
    def test_promote_existing_list_and_insert_in_middle(self):
        docs = ["red", "none", "red " * 255, "none", "red red"] + [""]*200
        queries = ["red", "red red", "red red red", "none red"]
        self.idx.build(docs)
        self.compare(docs, queries)
        for i, text in [(2, "red " * 256), (1, "red"), (2, "blue"), (3, "red " * 501), (0, None)]:
            docs[i] = text
            self.idx.apply({i: text})
            self.compare(docs, queries)
        self.idx.open()
        self.compare(docs, queries)

    def test_ids_beyond_16_bits(self):
        self.idx.build([""] * 65535 + ["m", "m"])
        self.assertEqual([i for i, _ in self.idx.rank("m")], [65535, 65536])
        self.idx.delete(65535)
        self.idx.open()
        self.assertEqual(self.idx.rank("m")[0][0], 65536)

    @unittest.skipUnless(REFERENCE, "NumPy oracle")
    def test_repeated_pair_is_a_set_across_edits(self):
        docs = ["a b a b a b", "b a", "a b", "b", "a", "lone", ""] + ["other"]*40
        self.idx.build(docs)
        queries = ["a b", "b a", "a a", "a b a b", "b b", "a 서울 b", "lone"]
        for text in ["a b", "a 서울 b", "b a b a", "a a b b", "b b b a", "lone", "a b"]:
            docs[0] = text
            self.idx.replace(0, text)
            self.compare(docs, queries)
        self.idx.open()
        self.compare(docs, queries)

    @unittest.skipIf(zstd is None, "compression.zstd unavailable")
    def test_zstd_checksum_reopen_and_codec_change(self):
        self.idx.build(["hello", "검색어"] * BLOCK, codec="zstd")
        self.idx.replace(1, "fresh value")
        self.idx.open()
        self.assertEqual(self.idx.codec, "zstd")
        self.assertEqual(self.idx.rank("fresh")[0][0], 1)
        self.idx.close()
        with closing(sqlite3.connect(self.idx.path)) as db:
            payload, = db.execute("SELECT payload FROM blocks WHERE id=0").fetchone()
            damaged = payload[:-1] + bytes([payload[-1] ^ 1])
            db.execute("UPDATE blocks SET payload=? WHERE id=0", (damaged,))
            db.commit()
        with self.assertRaises(ValueError):
            self.idx.open()
        self.idx.build(["rebuilt"])
        self.idx.open()
        self.assertEqual(self.idx.codec, "zlib")
        self.assertTrue(self.idx.rank("rebuilt"))

    def test_handles_are_thread_local(self):
        self.idx.build(["first"])
        with ThreadPoolExecutor(max_workers=1) as pool:
            for action in [self.idx.rank, self.idx.append]:
                with self.assertRaisesRegex(RuntimeError, "per thread"):
                    pool.submit(action, "second").result()
        self.assertFalse(self.idx.rank("second"))
        self.assertTrue(self.idx.rank("first"))

    def test_multiple_handles_detect_stale_writes(self):
        self.idx.build(["old value"])
        with closing(LiveIndex(self.root, "cjk")) as other:
            other.open()
            self.idx.replace(0, "new value")
            self.assertTrue(other.rank("old"))
            with self.assertRaisesRegex(RuntimeError, "changed"):
                other.append("conflict")
            other.open()
            self.assertEqual(other.rank("old"), [])
            self.assertTrue(other.rank("new"))
            self.assertEqual(other.slots, 1)
            other.replace(0, "NEW value!")  # Same analyzed runs, no revision bump.
            self.idx.append("second")
        self.idx.open()
        self.assertTrue(self.idx.rank("second"))

    def test_batch_error_and_failed_write_roll_back(self):
        self.idx.build(["original"]*(BLOCK+1))
        self.idx.delete(BLOCK)
        with self.assertRaises(KeyError):
            self.idx.apply({0: "partial", BLOCK: "bad"})
        self.assertFalse(self.idx.rank("partial"))
        native = self.idx._native.change

        def fail_after_mutation(*args):
            native(*args)
            raise RuntimeError("injected")

        with patch.object(self.idx._native, "change", fail_after_mutation):
            with self.assertRaisesRegex(RuntimeError, "injected"):
                self.idx.apply({0: "partial"}, additions=["notcommitted"])
        with self.assertRaises(RuntimeError):
            self.idx.rank("partial")
        self.idx.open()
        self.assertEqual(self.idx.n, BLOCK)
        self.assertEqual(self.idx.rank("partial notcommitted"), [])
        self.assertEqual(self.idx.rank("original")[0][0], 0)
        with self.assertRaises(TypeError):
            self.idx.build(["temporary"] * BLOCK + [None])
        self.idx.open()
        self.assertEqual(self.idx.rank("temporary"), [])
        self.assertTrue(self.idx.rank("original"))

    def test_corrupt_or_missing_block_fails_closed(self):
        for sql in ("DELETE FROM blocks WHERE id=1",
                    "UPDATE blocks SET payload=x'426164' WHERE id=0",
                    "UPDATE meta SET analyzer='other'", "UPDATE meta SET slots='wrong'",
                    "UPDATE meta SET codec='wrong'", "UPDATE blocks SET payload='wrong' WHERE id=0"):
            with TemporaryDirectory() as tmp, closing(LiveIndex(tmp, "cjk")) as idx:
                idx.build(["hello"] * (BLOCK+1))
                idx.close()
                with closing(sqlite3.connect(idx.path)) as db:
                    db.execute(sql)
                    db.commit()
                with self.assertRaises(ValueError):
                    idx.open()
                with self.assertRaises(RuntimeError):
                    idx.rank("hello")

    def test_only_changed_blocks_are_modified(self):
        docs = ["some text"]*(BLOCK*3)
        self.idx.build(docs)
        def snapshot():
            with closing(sqlite3.connect(self.idx.path)) as db:
                return dict(db.execute("SELECT id,payload FROM blocks"))
        before = snapshot()
        self.idx.replace(BLOCK+1, "new text")
        after = snapshot()
        self.assertEqual([i for i in before if before[i] != after[i]], [1])


if __name__ == "__main__":
    unittest.main()
