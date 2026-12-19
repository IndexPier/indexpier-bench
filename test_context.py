from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from context_bench import POLICIES, packet, retained, summarize
from passage_rank import Example, Ranker, features
from prune_rank import filter_terms, frequencies, search


class ContextTests(unittest.TestCase):
    def test_only_contained_annotated_spans_count(self):
        docs = ["시작이다. 원하는 정답이다. 끝이다.", "원하는 정답이다."]
        case = Example("무엇이 원하는 정답인가?", 0, ((6, 12),), 0)
        self.assertFalse(retained(case, [(1, 0, len(docs[1]))]))
        self.assertFalse(retained(case, [(0, 7, 12), (0, 5, 11)]))
        self.assertTrue(retained(case, [(0, 6, 12)]))
        for mode in POLICIES:
            text, ranges = packet(case.question, docs, [(0, 10), (1, 7)], mode)
            self.assertIn(case.question, text)
            for i, a, b in ranges:
                self.assertIn(f"[{i} {a}-{b}] " + docs[i][a:b], text)
            self.assertEqual(retained(case, ranges), mode != "lead")
        self.assertEqual(packet("질문", docs, [], "gate70")[1], [])
        self.assertEqual(len(packet("질문", docs, [(0, 10), (1, 7)], "gate70")[1]), 2)
        self.assertEqual(len(packet("질문", docs, [(0, 10), (1, 6.99)], "gate70")[1]), 1)

    def test_pairs_fallback_and_pruned_query(self):
        self.assertEqual(features("가 검색은 2026", "pairs"), ["w가", "b검색", "b색은", "w2026"])
        self.assertEqual(filter_terms(["b", "a", "c"], {"b":50, "a":25}, 100, 10), ["c", "a"])
        self.assertEqual(filter_terms(["a"], {"a":99}, 100, 10), ["a"])
        with TemporaryDirectory() as tmp, closing(Ranker(Path(tmp), "pairs")) as engine:
            docs = ["검색엔진 문서", "엔진 문서", "차량 문서"]
            engine.build(docs)
            frequent = frequencies(engine.db, len(docs), 1)
            self.assertEqual(frequent["b문서"], 3)
            for q in ("검색엔진 문서", "차량", "", "123"):
                self.assertEqual(engine.rank(q), search(engine.db, q, frequent, len(docs), 100)[0])
            self.assertEqual(engine.rank("문서")[0][0], 1)

    def test_cost_denominator_keeps_misses_and_latency_is_paired(self):
        row = dict(input_tokens=[10, 20, 30], retained=[0, 1, 1],
                   pack_ns=[100, 0, 1], count_ns=[4, 1, 2])
        summarize(row, [1, 100, 5], .15)
        self.assertEqual(row["p95_ns"], 101)
        self.assertEqual(row["p95_including_count_ns"], 105)
        self.assertEqual(row["tokens_per_retained"], 30)
        self.assertAlmostEqual(row["estimated_input_usd"], 9e-6)


if __name__ == "__main__":
    unittest.main()
