from contextlib import closing
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest

from exact_index import BITMAP, GAPS, MISSING, FtsIndex, PackedIndex, decode, encode, gaps, ungap
from search_bench import replay


class ExactTests(unittest.TestCase):
    def test_gap_boundaries_and_reject_truncation(self):
        ids = [0, 127, 255, 16638, 33022, 2**32-1]
        self.assertEqual(list(ungap(gaps(ids))), ids)
        for invalid in (b"\x80", b"\x01\x00"):
            with self.assertRaises(ValueError):
                list(ungap(invalid))
        with self.assertRaises(ValueError):
            gaps([2, 2])

    def test_choose_smallest_and_roundtrip(self):
        rng = random.Random(20261219)
        seen = set()
        for n in (0, 1, 7, 8, 9, 127, 129, 511, 512, 513, 5000):
            for k in sorted({0, n//50, n//2, max(0, n-4), n}):
                ids = sorted(rng.sample(range(n), k))
                mode, data = encode(ids, n)
                seen.add(mode)
                self.assertEqual(decode(mode, data, n), ids)
                rest = sorted(set(range(n)) - set(ids))
                self.assertEqual(len(data), min(len(gaps(ids)), len(gaps(rest)), (n+7)//8))
        self.assertEqual(seen, {GAPS, BITMAP, MISSING})

    def test_binary_search_and_fts_reopen_match_token_scan(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = [[root / str(i) for i in range(200)], []]
            for i, path in enumerate(paths[0]):
                words = f" 과학 과학 key{i} "
                path.write_text(words + (" 자료 " if i % 3 else "") + (" 과학자 " if i else ""))
            tokens = ["과학", "과학자", "과", "자료", "key0", "key1", "key199", "absent", "힣"]
            queries = [(s.encode(), "term", [i for i, path in enumerate(paths[0])
                                             if s in path.read_text().split()]) for s in tokens]
            for cls in (PackedIndex, FtsIndex):
                for flag in (True, False):
                    with TemporaryDirectory() as d, closing(cls(Path(d), paths, flag)) as idx:
                        idx.build()
                        self.assertEqual(idx.index_bytes, idx.path.stat().st_size)
                        for _ in range(2):
                            idx.open()
                            self.assertEqual(replay(idx, queries)["source_reads"], 0)
                            with self.assertRaisesRegex(RuntimeError, "incorrect IDs"):
                                replay(idx, [(b"key0", "corrupt truth", [1])])
                            idx.close()


if __name__ == "__main__":
    unittest.main()
