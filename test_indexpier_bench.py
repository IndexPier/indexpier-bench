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
                    expected = dict(scan=0, full=20, lazy=20, fixed4=4, adapt4=0)
                    self.assertEqual(result["builds"], expected[policy])
                    self.assertGreaterEqual(result["total_ms"], result["first_ms"])
            with self.assertRaisesRegex(RuntimeError, "Incorrect results"):
                bench.run(paths, [((0,), 1)], "scan")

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
