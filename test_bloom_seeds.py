from contextlib import closing, redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from bloom_seeds import MAPPINGS, experiment, summarize
from indexpier_bench import BLOOM_POLICIES, FOLDERS, FolderIndexes, folder_prefix


class SeedTests(unittest.TestCase):
    def test_seed_zero_is_distinct_and_repeatable_across_layouts(self):
        self.assertEqual(folder_prefix(None, 0), b"")
        self.assertNotEqual(folder_prefix(0, 0), folder_prefix(None, 0))
        self.assertNotEqual(folder_prefix(0, 0), folder_prefix(0, 1))
        self.assertNotEqual(folder_prefix(0, 0), folder_prefix(1, 0))
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = [root / f"{i}.txt" for i in range(9)]
            for i, doc in enumerate(docs):
                doc.write_bytes(f" 검색 key{i:03} ".encode())
            candidates = []
            for layout in BLOOM_POLICIES:
                with closing(FolderIndexes(root, [docs, docs], width=1, folder_seed=0)) as store:
                    for folder in (0, 1):
                        store.build_bloom(folder, layout)
                    self.assertNotEqual((root / "0.bloom").read_bytes(),
                                        (root / "1.bloom").read_bytes())
                    trace = []
                    for i in range(18):
                        ids = []
                        hits = store.search((1, 0), i, layout, ids)
                        self.assertEqual(hits, [(1, i), (0, i)] if i < 9 else [])
                        trace.append(ids)
                    candidates.append(trace)
            self.assertEqual(candidates[0], candidates[1])
            self.assertEqual(candidates[0], candidates[2])

    def test_worst_rate_uses_only_nonmatching_files(self):
        # ID 0 has 20 true matches. Its 19 false positives are worse than
        # 32 false positives for absent ID 2, even though the count is lower.
        stats = summarize([19, 0, 32, 0], 2)
        self.assertEqual(stats["worst_id"], 0)
        self.assertEqual(stats["worst_rate"], 19 / FOLDERS)
        self.assertEqual(stats["mean_rate"], 51 / (FOLDERS * 2 * 3))

    def test_paired_trials_preserve_sizes_and_keep_replays_separate(self):
        with redirect_stderr(StringIO()):
            report = experiment(63, 20261219, 1)
        self.assertEqual(report["checked_queries"], 120)
        self.assertEqual(report["checked_replays"], 2 * len(report["stress_ids"]))
        self.assertEqual([r["mapping"] for r in report["audits"]], list(MAPPINGS))
        self.assertEqual([r["mapping"] for r in report["shared_controls"]], list(MAPPINGS[1:]))
        primary = report["audits"][1]
        self.assertEqual(sum(primary["worst_fp_by_folder"]), primary["worst_fp"])
        for r in report["runs"]:
            self.assertEqual(r["index_bytes"], 64 * 64 * FOLDERS)
            self.assertEqual(len(r["query_ms"]), 60)
            self.assertAlmostEqual(r["search_ms"], sum(r["query_ms"]))
            self.assertEqual([s["query_id"] for s in r["stress"]], report["stress_ids"])


if __name__ == "__main__":
    unittest.main()
