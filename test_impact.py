from contextlib import closing
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest

from impact_index import ImpactIndex, topk
from passage_rank import Ranker

try:
    import numpy as np
except ImportError:
    np = None


@unittest.skipIf(np is None, "NumPy is needed for precomputed scoring")
class ImpactTests(unittest.TestCase):
    def test_deterministic_boundary_ties_and_no_hits(self):
        self.assertEqual(topk(np.array([0., 1., 2., 1., 1.]), 3), [(2, 2.), (1, 1.), (3, 1.)])
        self.assertEqual(topk(np.zeros(7), 5), [])
        self.assertEqual(topk(np.array([0., 1.]), 5), [(1, 1.)])
        self.assertEqual(topk(np.array([1., 1.]), 0), [])

    def test_double_precision_matches_fts5_for_varied_lengths_and_repeated_features(self):
        rng = random.Random(12)
        words = "테스트 검색엔진 검색 항구 서울 자료 한국어 개발 2026 Open".split()
        docs = [" ".join(rng.choices(words, k=rng.randrange(2, 20))) for _ in range(130)]
        docs += [docs[2], docs[2], "", "검색엔진"]
        queries = ["검색엔진 검색엔진 자료", "없는단어", "", "검색엔진 2026", "Open"]
        queries += [" ".join(rng.sample(words, 3)) for _ in range(30)]
        with TemporaryDirectory() as d, closing(Ranker(Path(d), "pairs")) as baseline:
            baseline.build(docs)
            for bits in (64, 32):
                with closing(ImpactIndex(Path(d), bits)) as engine:
                    engine.build(docs)
                    self.assertEqual(engine.index_bytes, engine.path.stat().st_size)
                    engine.open()
                    engine.open()
                    for q in queries:
                        expected = dict(baseline.rank(q, k=200))
                        actual = dict(engine.rank(q, k=200))
                        self.assertEqual(expected.keys(), actual.keys())
                        for doc, score in actual.items():
                            self.assertAlmostEqual(score, expected[doc], delta=1e-12 if bits == 64 else 1e-5)
                        if bits == 64:
                            # Compare scores at every rank. Tiny rounding differences may permute ties.
                            for first, second in zip(expected.values(), actual.values()):
                                self.assertAlmostEqual(first, second, delta=1e-12)


if __name__ == "__main__":
    unittest.main()
