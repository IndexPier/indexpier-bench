from contextlib import redirect_stderr
from io import StringIO
import unittest

from bloom_audit import audit
from bloom_sweep import GRID, query_mix, sweep
from indexpier_bench import ALL, FOLDERS, QUERIES, bloom_mask


class SweepTests(unittest.TestCase):
    def test_nested_probes_and_original_filter(self):
        for width in (32, 64, 128):
            masks = [bloom_mask(b"key330", width, k) for k in (3, 6, 9)]
            self.assertLessEqual(masks[2].bit_length(), 8 * width)
            for small, large in zip(masks, masks[1:]):
                self.assertEqual(small & large, small)
        self.assertEqual(bloom_mask(b"key330", 64, 6), bloom_mask(b"key330"))

    def test_balanced_global_queries(self):
        steps, absent = query_mix(42, 5000)
        self.assertEqual((steps, absent), query_mix(42, 5000))
        self.assertEqual(len(set(steps)), QUERIES)
        self.assertEqual(len(absent), QUERIES // 2)
        for scope, key in steps:
            self.assertEqual(scope, ALL)
            self.assertEqual(key in absent, key >= 5000)

    def test_small_sweep_and_independent_candidate_counts(self):
        with redirect_stderr(StringIO()):
            report = sweep(60, 20261219, 1)
        self.assertEqual(report["checked_queries"], (len(GRID) + 1) * QUERIES)
        for row in report["runs"]:
            self.assertEqual(row["hits"], FOLDERS * QUERIES // 2)
            if row["config"] == "fts5":
                continue
            width = int(row["config"].split("B")[0])
            self.assertEqual(row["peak_db_bytes"], width * report["files"])
            self.assertEqual(row["scans"], row["hits"] + row["false_positives"])
            self.assertEqual(row["bloom_checks"], QUERIES * report["files"])
            self.assertEqual(sum(row["fp_per_query"]), row["false_positives"])
        self.assertEqual(len(audit(report)["results"]), len(GRID))
        sample = next(r for r in report["runs"] if r["config"] != "fts5")
        sample["fp_per_query"][0] += 1
        with self.assertRaisesRegex(RuntimeError, "disagree"):
            audit(report)

    def test_layouts_agree_with_audit_for_non_aligned_folders(self):
        with redirect_stderr(StringIO()):
            report = sweep(63, 20261219, 1, (32, 9))
        checks = audit(report)
        self.assertEqual(checks["results"][0]["config"], "32B/9")
        rows = {row["config"]: row for row in report["runs"]}
        self.assertEqual(set(rows), {"fts5", "bloom", "mapped", "sliced"})
        self.assertEqual(rows["sliced"]["peak_db_bytes"], 64 * 32 * FOLDERS)
        for name in ("mapped", "sliced"):
            self.assertEqual(rows[name]["fp_per_query"], rows["bloom"]["fp_per_query"])

    def test_single_absent_id_replay(self):
        with redirect_stderr(StringIO()):
            report = sweep(60, 20261219, 1, (64, 6), query_id=77)
        self.assertEqual(report["absent_ids"], [77])
        self.assertEqual(report["checked_queries"], 4)
        self.assertTrue(all(r["hits"] == 0 for r in report["runs"]))
        audit(report)


if __name__ == "__main__":
    unittest.main()
