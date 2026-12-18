from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import indexpier_bench as bench


class BenchmarkTests(unittest.TestCase):
    def test_trace_preserves_query_order_and_scope_mix(self):
        terms = list(range(bench.QUERIES))
        previous = set()
        for share in (0, 25, 50, 75, 100):
            steps = bench.trace(terms, share, 42)
            self.assertEqual([term for _, term in steps], terms)
            global_steps = {i for i, (scope, _) in enumerate(steps) if scope == bench.ALL}
            self.assertEqual(len(global_steps), share * len(terms) // 100)
            self.assertLessEqual(previous, global_steps)
            previous = global_steps
        local = bench.trace(terms, 0, 42)
        self.assertEqual({s[0] for s, _ in local[:30]}, set(range(4)))
        self.assertEqual({s[0] for s, _ in local[30:]}, set(range(4, 8)))

    def test_every_policy_checks_indexed_and_unindexed_results(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "one.txt"
            path.write_bytes(b" key000 ")
            paths = [[path] for _ in bench.ALL]
            for policy in bench.POLICIES:
                with self.subTest(policy=policy):
                    result = bench.run(paths, [((0,), 0), (bench.ALL, 0)], policy)
                    expected = dict(scan=0, full=20, lazy=20, fixed4=4, adapt4=0, bloom=20, sliced=20)
                    self.assertEqual(result["builds"], expected[policy])
                    self.assertGreaterEqual(result["total_ms"], result["first_ms"])
            with self.assertRaisesRegex(RuntimeError, "Incorrect results"):
                bench.run(paths, [((0,), 1)], "scan")

    def test_bloom_skips_negatives_and_verifies_false_positives(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = [root / f"{j}.txt" for j in range(3)]
            for j, path in enumerate(docs):
                path.write_bytes(f" 검색 key{j:03} ".encode())
            with closing(bench.FolderIndexes(root, [docs])) as store:
                store.build_bloom(0)
                self.assertEqual(store.peak_bytes, 3 * bench.BLOOM_BYTES)
                self.assertEqual(store.search((0,), 1, "bloom"), [(0, 1)])
                self.assertEqual(store.scanned, 1)
                self.assertEqual(store.bloom_checks, 3)
                self.assertEqual(store.search((0,), 999, "bloom"), [])
                # Saturate all filters so even nonmatching files become candidates.
                index = root / "0.bloom"
                index.write_bytes(b"\xff" * store.peak_bytes)
                before = store.false_positives
                self.assertEqual(store.search((0,), 1, "bloom"), [(0, 1)])
                self.assertEqual(store.false_positives - before, 2)
                index.write_bytes(b"")
                with self.assertRaisesRegex(RuntimeError, "Invalid Bloom index size"):
                    store.search((0,), 1, "bloom")

    def test_bloom_missing_identifiers(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths, _, _ = bench.make_corpus(root, 20261219)
            with closing(bench.FolderIndexes(root, paths)) as store:
                for folder in bench.ALL:
                    store.build_bloom(folder)
                for number in range(bench.FILES, 1000):
                    self.assertEqual(store.search(bench.ALL, number, "bloom"), [], number)
                self.assertEqual(store.bloom_checks, (1000 - bench.FILES) * bench.FILES * bench.FOLDERS)
                self.assertEqual(store.scanned, store.false_positives)
                self.assertLess(store.scanned, store.bloom_checks)

    def test_slices_cross_build_blocks_and_ignore_padding(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            hit, other = root / "hit", root / "other"
            hit.write_bytes(b" key007 ")
            other.write_bytes(b" key008 ")
            docs = [other] * 1033
            targets = (0, 7, 8, 1023, 1024, 1032)
            for j in targets:
                docs[j] = hit
            with closing(bench.FolderIndexes(root, [docs])) as store:
                store.build_bloom(0, "sliced")
                self.assertEqual(store.peak_bytes, 130 * 8 * bench.BLOOM_BYTES)
                self.assertEqual(store.search((0,), 7, "sliced"), [(0, i) for i in targets])
                self.assertEqual(store.search((0,), 8, "sliced"),
                                 [(0, i) for i in range(len(docs)) if i not in targets])
                mapping = store.maps[0]
            self.assertTrue(mapping.closed)

    def test_sliced_verifies_candidates_even_with_saturated_filters(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "doc"
            path.write_bytes(b" " + b" ".join(f"word{i}".encode() for i in range(100)) + b" ")
            with closing(bench.FolderIndexes(root, [[path], [path]], width=1)) as store:
                store.build_bloom(1, "sliced")
                candidates = []
                self.assertEqual(store.search((1,), 7, "sliced", candidates), [])
                self.assertEqual(candidates, [(1, 0)])
                self.assertEqual(store.false_positives, 1)

    def test_history_replaces_cold_folders_without_losing_matches(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "one.txt"
            path.write_bytes(b" key000 ")
            with closing(bench.FolderIndexes(root, [[path]] * 8)) as store:
                for start in (0, 4):
                    for _ in range(3):
                        for folder in range(start, start + 4):
                            store.adapt((folder,))
                    self.assertEqual(set(store.indexes), set(range(start, start + 4)))
                    self.assertEqual(len(list(root.glob("*.db"))), 4)
                self.assertEqual(store.search((0, 4), 0, "adapt4"), [(0, 0), (4, 0)])
                self.assertEqual(store.scanned, 1)


if __name__ == "__main__":
    unittest.main()
