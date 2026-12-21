"""Wave 2 checks. Offline unit tests require no downloaded indexes."""

import unittest
from collections import Counter

from wave2 import agents, common, golden, quality, report


class Contracts(unittest.TestCase):
    def test_thresholds(self):
        def sample(n, ms):
            return {
                "n": n,
                "rss_ratio": 2,
                "rss_peak_bytes": 20 << 20,
                "B2_p95_ns": ms * 1e6,
                "B3_p95_ns": ms * 1e6,
            }

        prev, cur = sample(1000, 1), sample(2000, 2.5)
        self.assertEqual(report.triggers(cur, prev, cur), [])
        self.assertIn("B2_superlinear", report.triggers(sample(2000, 2.51), prev, None))
        self.assertIn("B3_10ms", report.triggers(sample(2000, 10), None, None))
        self.assertIn("B3_1.5x_tantivy", report.triggers(cur, prev, prev))
        self.assertIn("3x_raw", report.triggers(dict(cur, rss_ratio=3), None, None))

    def test_first_edit_response_counts_even_if_next_response_is_clean(self):
        v = {
            "id": "S1-1",
            "budget": 1000,
            "retained": 2,
            "required": 2,
            "stale_citations": 0,
            "filter_violations": 0,
            "budget_overflows": 0,
            "mismatches": 0,
        }
        edit = dict(v, id="S6-1", edit_stale=1)
        gates = report.agent_gates(
            {
                common.NEW[:7]: [{"rows": [v, edit]}],
                common.BASE[:7]: [{"rows": [dict(v, retained=1), edit]}],
            }
        )
        self.assertEqual([g["passed"] for g in gates], [False, True, True, True, True])
        self.assertEqual(gates[-1]["value"], 1)

    def test_break_even(self):
        a = {"warm_ns": 1, "open_ns": 11, "launch_ns": 17}
        b = {"warm_ns": 3, "open_ns": 4, "launch_ns": 6}
        self.assertEqual(report.qs(a, b), (4, 7))
        self.assertEqual(report.qs(b, a), ("infinity", "infinity"))
        self.assertEqual(report.qs(a, a), ("infinity", "infinity"))
        self.assertEqual(report.qs(dict(a, open_ns=0, launch_ns=0), b), (1, 1))

    def test_paired(self):
        row = report.paired([(6, 3, 6), (3, 3, 3), (0, 3, 6)], 100)
        self.assertEqual([row[k] for k in ("wins", "ties", "losses")], [1, 1, 1])
        self.assertEqual(row["recall_delta"], 0)
        self.assertEqual(row, report.paired([(6, 3, 6), (3, 3, 3), (0, 3, 6)], 100))
        self.assertEqual(
            report.paired([(6, 3, 6), (3, 3, 3)], 100)["recall_delta"], 1 / 3
        )

    def test_percentile(self):
        self.assertEqual(
            common.percentiles(range(20, 0, -1)),
            {"p50_ns": 10, "p95_ns": 19, "p99_ns": 20},
        )

    def test_prefix_independent_of_scores(self):
        hits = [(i, 10 - i) for i in range(10)]
        a = quality.lengths(hits, 10, lambda _: 110)
        b = quality.lengths([(i, 1) for i in range(10)], 10, lambda _: 110)
        self.assertNotEqual(a["adaptive7"], b["adaptive7"])
        for policy, n in [
            ("500", 4),
            ("1000", 9),
            ("2000", 10),
            ("full3", 3),
            ("full5", 5),
        ]:
            self.assertEqual(a[policy], b[policy])
            self.assertEqual(a[policy][0], n)

    def test_reference_audit(self):
        stats = Counter()
        quality.audit([(1, 0.5), (3, 0.25)], [(2, 0.5), (3, 0.2)], stats)
        self.assertEqual(stats["tied_ids"], 1)
        self.assertEqual(stats["score_errors"], 1)

    def test_workspace_and_oracle(self):
        files, cases = golden.fixture()
        self.assertEqual(len(files), 1202)
        self.assertEqual(len(cases), 64)
        self.assertGreaterEqual(min(Counter(c["id"][:2] for c in cases).values()), 10)
        allowed = golden.visible(files)
        self.assertFalse(
            allowed.intersection(
                ["vendor/refs.md", "generated/notes.md", "drafts/secret.md"]
            )
        )
        self.assertEqual(sum(1 for _ in golden.chunks(files, allowed)), 9955)
        for c in cases:
            golden.update(files, c)
            for span in c["required_spans"]:
                path, number = span["path"], span["line_min"]
                self.assertIn(path, golden.visible(files))
                self.assertIn(
                    span["must_contain_substring"], files[path].splitlines()[number - 1]
                )
        spec = {
            "path": "docs/",
            "ext": ".md",
            "exclude_terms": ["legacy"],
            "exact_phrases": ["safe mode"],
        }
        self.assertEqual(golden.oracle(files, spec), {("docs/en/module9.md", 1)})

    def test_stale_and_out_of_scope(self):
        case = {"forbidden_substrings": ["old"], "required_spans": []}
        hit = {"path": "x", "line": 1, "end_line": 1, "text": "old"}
        score = agents.score(case, [hit], set(), {"x": "new"})
        self.assertEqual(
            [score[k] for k in ("filter_violations", "stale_citations", "mismatches")],
            [1, 1, 1],
        )

    def test_heading_does_not_inflate_strict_recall(self):
        files, cases = golden.fixture()
        case = next(c for c in cases if c["id"] == "S5-1")
        p = case["required_spans"][0]["path"]
        hit = {
            "path": p,
            "line": 33,
            "end_line": 33,
            "text": files[p].splitlines()[32],
            "headings": [{"line": 2, "text": "롤백 예외 조건"}],
        }
        score = agents.score(case, [hit], {(p, 33)}, files)
        self.assertEqual((score["retained"], score["with_heading"]), (1, 2))
