from contextlib import closing
from importlib.util import find_spec
from pathlib import Path
import random
from struct import pack
from tempfile import TemporaryDirectory
import unittest

from context_bench import packet
from evidence_weights import Adjacency, width
from impact_index import ImpactIndex
from text_analysis import get_analyzer

HAS_NUMPY = find_spec("numpy") is not None
HAS_NATIVE = find_spec("_impact_native") is not None


class EvidenceTests(unittest.TestCase):
    def test_adaptive7_respects_cutoff_and_boundaries(self):
        docs = ["a", "b", "c", "d", "e", "f", "g", "h"]
        hits = list(enumerate([10, 7, 6.9, 6, 5.9, 5, 5, 5]))
        def chosen(h):
            return [doc for doc, _, _ in packet("q", docs, h, "adaptive7")[1]]
        self.assertEqual(chosen(hits), [0, 1])
        self.assertEqual(chosen(hits[:6]), [0, 1, 2, 3])
        self.assertEqual(chosen([]), [])
        self.assertEqual(chosen(list(enumerate([1]*8))), list(range(7)))
        self.assertEqual(len(packet("q", docs, hits[:5], "gate60")[1]), 4)

    def test_unknown_modes_fail_before_build(self):
        for opts in (dict(backend="auto"), dict(scoring="other"), dict(scoring="evidence")):
            with self.assertRaises(ValueError):
                ImpactIndex(Path("."), **opts)
        self.assertEqual((width(65536), width(65537)), (2, 4))

    @unittest.skipUnless(HAS_NUMPY, "word order uses NumPy")
    def test_only_adjacent_words_in_one_document_receive_a_bonus(self):
        docs = ["a", "b", "a 中 b", "a b a b", "b a", "a b", ""]
        with TemporaryDirectory() as tmp, closing(
                ImpactIndex(Path(tmp), 32, "cjk", scoring="evidence")) as index:
            index.build(docs)
            index.open()
            original = dict(index.rank("a b", 7))
            no_pair = dict(index.rank("a missing b", 7))
            self.assertEqual([i for i in sorted(original) if original[i] > no_pair[i]], [3, 5])
            self.assertAlmostEqual(original[3]-no_pair[3], original[5]-no_pair[5])
            self.assertEqual(original, dict(index.rank("a b missing a b", 7)))
            self.assertEqual(index.rank("中"), index.rank("中日"))
            index.open()
            self.assertEqual(original, dict(index.rank("a b", 7)))

    @unittest.skipUnless(HAS_NUMPY, "word order uses NumPy")
    def test_order_validation_and_format_isolation(self):
        with TemporaryDirectory() as tmp, closing(
                ImpactIndex(Path(tmp), 32, "cjk", scoring="evidence")) as index:
            index.build(["one two", "three"])
            data = index.path.read_bytes()
            for corrupt in (data[:-1], data[:-2], data[:-4]+b"\xff\xff\x00\x00"):
                index.path.write_bytes(corrupt)
                with self.assertRaises(ValueError):
                    index.open()
                self.assertIsNone(index.data)
            with closing(ImpactIndex(Path(tmp), 32, "cjk")) as original:
                original.path.write_bytes(data)
                with self.assertRaisesRegex(ValueError, "analyzer"):
                    original.open()
            index.build(["", ""])
            index.open()
            self.assertEqual(index.rank("a b"), [])


@unittest.skipUnless(HAS_NATIVE, "run python -m build_native to test the native backend")
class NativeTests(unittest.TestCase):
    def test_reader_rejects_incomplete_or_invalid_frames(self):
        from io import BytesIO
        from types import SimpleNamespace
        from file_exact_bench import id_lookup
        with TemporaryDirectory() as tmp:
            labels = Path(tmp) / "names.bin"
            labels.write_bytes(b"a\0b")
            for data, error in ((b"", RuntimeError), (b"\x00", RuntimeError),
                                (pack("<I", 6), RuntimeError), (pack("<I", 2)+b"x", RuntimeError),
                                (pack("<I", 1)+b"x", ValueError), (pack("<IH", 2, 2), ValueError)):
                proc = SimpleNamespace(stdin=BytesIO(), stdout=BytesIO(data))
                with self.subTest(data=data), self.assertRaises(error):
                    id_lookup(proc, labels)(b"term")

    def test_path_resolver_checks_size_and_file_numbers(self):
        from _impact_native import resolve_paths
        from file_worker import frame
        for n in (65536, 65537):
            labels = tuple(range(n))
            payload = frame([0, 7, n-1], n)
            self.assertEqual(int.from_bytes(payload[:4], "little"), len(payload)-4)
            self.assertEqual(resolve_paths(payload[4:], labels), [0, 7, n-1])
            self.assertEqual(resolve_paths(b"", labels), [])
            with self.assertRaises(ValueError):
                resolve_paths(payload[5:], labels)
        with self.assertRaises(ValueError):
            resolve_paths(pack("<H", 1), (b"name",))

    def test_ordered_terms_for_mixed_runs_match_the_python_analyzer(self):
        from _impact_native import query_terms
        analyzer = get_analyzer("cjk")
        rng = random.Random(704)
        alphabet = "가東나京𠀂ー々ひカ A0-éß?！"
        for text in ["", "한국東京한국駅", "ReDo 가나다H12東京 京都", "e\u0301cho", "𠀂𠀂𠀂"] + [
                "".join(rng.choices(alphabet, k=25)) for _ in range(100)]:
            runs, terms = analyzer.runs(text), analyzer.query(text)
            self.assertEqual(list(query_terms(runs, False)), list(dict.fromkeys(terms)))
            self.assertEqual(list(query_terms(runs, True)), list(dict.fromkeys(Adjacency.expand(terms))))
        for bad in ([""], [None], [5]):
            with self.assertRaises(TypeError):
                query_terms(bad, True)

    def test_width_boundary_packed_loads_and_ties(self):
        from _impact_native import rank
        for n, fmt in ((65536, "H"), (65537, "I")):
            for bits, weight in ((32, "f"), (64, "d")):
                data = b"!" + pack("<3"+fmt+"3"+weight, 0, 15, n-1, 2., 2., 3.)
                self.assertEqual(rank(data, ((1, 3),), n, bits, 2), [(n-1, 3.), (0, 2.)])
                self.assertEqual(rank(data, (), n, bits, 64), [])

    def test_bad_postings_and_pairs_release_the_buffers(self):
        from _impact_native import rank
        bad_id = bytearray(pack("<Hf", 2, 1.))
        for bad in ((-1, 1), (4, 1), (0, 3), (0, 1), (0, -1)):
            with self.assertRaises(ValueError):
                rank(bad_id, (bad,), 2, 32, 1)
        with self.assertRaises(ValueError):
            rank(bad_id, (b"x",), 2, 32, 1)
        self.assertEqual(rank(bad_id, (pack("<ff", 1., 3.),), 2, 32, 1), [(1, 3.)])
        for bad in ((0, 32, 1), (1, 16, 1), (1, 32, 65), (1, 32, 0)):
            with self.assertRaises(ValueError):
                rank(bad_id, (), *bad)
        records = bytearray(b"x")
        with self.assertRaises(TypeError):
            rank(bad_id, (), 2, 32, 1, records)
        with self.assertRaises(ValueError):
            rank(bad_id, (), 2, 32, 1, records, ())
        records[:] = pack("<QQ", 2**61+1, 2**61+2)
        self.assertEqual(rank(bad_id, (), 2, 32, 1, records, ((2**61, .5),)), [(1, .5)])
        with self.assertRaises(TypeError):
            rank(bad_id, (), 2, 32, 1, records, ((None, .5),))
        records.clear()
        bad_id.clear()

    @unittest.skipUnless(HAS_NUMPY, "NumPy reference scorer required")
    def test_exact_rank_and_score_parity(self):
        rng = random.Random(40)
        words = "news lake city lake 2026 Écho 한국어 항구 서울 자료 大阪 研究所 渋谷駅".split()
        docs = [" ".join(rng.choices(words, k=rng.randrange(1, 18))) for _ in range(80)]
        docs.extend(["", docs[2], docs[2]])
        queries = ["", "missing", "lake lake city", "서울 大阪", "谷", "e\u0301cho"]
        queries.extend(" ".join(rng.choices(words, k=5)) for _ in range(20))
        for bits in (32, 64):
            for method, scoring in (("pairs", "sqlite"), ("cjk", "sqlite"), ("cjk", "evidence")):
                with self.subTest(bits=bits, method=method, scoring=scoring), TemporaryDirectory() as t:
                    opts = dict(root=Path(t), precision=bits, method=method, scoring=scoring)
                    with closing(ImpactIndex(**opts)) as ref, closing(
                            ImpactIndex(**opts, backend="native")) as fast:
                        ref.build(docs)
                        ref.open()
                        fast.open()
                        for q in queries:
                            for k in (0, 1, 5, 7, 64, 65):
                                self.assertEqual(ref.rank(q, k), fast.rank(q, k))


if __name__ == "__main__":
    unittest.main()
