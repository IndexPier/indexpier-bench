"""Pure evaluator checks. Set RIVALS_BIN to exercise each compiled bridge as well."""

import json
import math
import os
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest

from native_rivals.check import RESULT, check, render
from native_rivals.controls import Native, NATIVE
from native_rivals.quality import prompt_metrics, rank_metrics
from native_rivals.report import combine, measure
from native_rivals.worker import audit, validate
from qa_data import Example


class EvaluationTests(unittest.TestCase):
    def test_portable_measurements_and_chart(self):
        result = json.loads(RESULT.read_bytes())
        render(check(result))
        result["profiles"]["all"]["indexpier"]["warm_rss"] += 1
        with self.assertRaisesRegex(ValueError, "warm RSS"):
            check(result)

    def test_fp32_ties_require_full_scores(self):
        class Scorer:
            def rank(self, question, k, exhaustive=False):
                if exhaustive:
                    return [(0, 1.), (1, 1. if question == "tie" else .9999999)][:k]
                return [(1, 1.)]
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            row = audit(Scorer(), "pisa-fp32", ["tie"], 1, 2, folder / "tie")
            self.assertEqual(row["tied_set_changes"], 1)
            with self.assertRaisesRegex(ValueError, "non-tied"):
                audit(Scorer(), "pisa-fp32", ["near"], 1, 2, folder / "near")

    def test_fractional_recall_and_discount(self):
        row = rank_metrics([(4, 3), (6, 2), (9, 1)], {9, 11})
        self.assertEqual(row["recall_sum"], .5)
        self.assertEqual(row["first"], 0)
        self.assertAlmostEqual(row["ndcg_sum"], .5 / (1 + 1/math.log2(3)))
        self.assertEqual(rank_metrics([], {2})["empty"], 1)
        missing = rank_metrics([(0, 10)], {"absent-argument"})
        self.assertEqual((missing["ndcg_sum"], missing["recall_sum"]), (0, 0))

    def test_invalid_hits(self):
        for hits in ([(0, 3), (0, 1)], [(-1, 1)], [(2, 1)], [(0, math.nan)],
                     [(0, math.inf)], [(0, 1), (1, 4)]):
            with self.assertRaises(ValueError):
                validate(hits, 2, 2)

    def test_budget_and_answer_offsets(self):
        class CharacterEncoder:
            encode_ordinary = staticmethod(list)
        doc = "correct"
        case = Example("query", 1, ((0, len(doc)),), 0)
        hits = [(0, 1.), (1, .7)]
        for filler, expected in [("short", 1), ("x" * 520, 0)]:
            row = prompt_metrics("query", [filler, doc], hits, case, "en", CharacterEncoder, {})
            self.assertEqual(row["retained"], 1)
            self.assertEqual(row["prefix512"], expected)
        row = prompt_metrics("query", ["short", doc], [(0, 1.), (1, .1)], case, "en",
                             CharacterEncoder, {})
        self.assertEqual((row["retained"], row["prefix512"]), (0, 1))

    def test_question_weighted_totals(self):
        metrics = combine([dict(documents=2, questions=1, recall_sum=0, ndcg_sum=0, retained=0),
                           dict(documents=3, questions=3, recall_sum=3, ndcg_sum=1)])
        self.assertEqual(metrics["recall10"], .75)
        self.assertEqual(metrics["ndcg10"], .25)
        self.assertNotIn("retained", metrics)
        self.assertEqual(measure([3, 1, 9, 2])["p50_ns"], 2)
        self.assertEqual(measure(range(1, 101))["p95_ns"], 95)
        with self.assertRaises(ValueError):
            measure([0])


@unittest.skipUnless(os.getenv("RIVALS_BIN"), "native libraries not requested")
class BridgeTests(unittest.TestCase):
    def test_dense_postings_reopen_and_pruning(self):
        # Unaligned 128-entry blocks of one-bit gaps exposed a NEON macro bug.
        rng = Random(912)
        docs = [" ".join([f"id{i}", "dense" if i % 7 else "other", "한글 東京" if i % 2 else "",
                          *[f"term{rng.randrange(27)}" for _ in range(i % 23)]])
                for i in range(513)] + [""]
        for name in NATIVE:
            with self.subTest(name=name), TemporaryDirectory() as tmp:
                idx = Native(name, Path(os.environ["RIVALS_BIN"]))
                idx.open(Path(tmp), True)
                try:
                    idx.build(docs)
                finally:
                    idx.close()
                self.assertEqual(idx.open(Path(tmp), False), len(docs))
                try:
                    tokens = [set(idx.analyzer.document(d)) for d in docs]
                    for q in ["", "missing", "한글", "東京", "id512", "dense", "other",
                              "dense other", "term9 term9", "term0 term15 term9 dense",
                              " ".join(f"term{i}" for i in range(27))]:
                        terms = set(idx.analyzer.query(q))
                        expected = {i for i, row in enumerate(tokens) if terms & row}
                        full = idx.rank(q, len(docs), exhaustive=True)
                        validate(full, len(docs), len(docs))
                        self.assertEqual({i for i, _ in full}, expected)
                        fast = idx.rank(q, 10)
                        validate(fast, len(docs), 10)
                        self.assertEqual(len(fast), min(len(full), 10))
                        for (i, score), (_, target) in zip(fast, full):
                            self.assertTrue(math.isclose(score, target, rel_tol=2e-5))
                            self.assertTrue(math.isclose(score, dict(full)[i], rel_tol=2e-5))
                finally:
                    idx.close()
