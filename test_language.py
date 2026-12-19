from contextlib import closing
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from context_bench import PROMPTS, packet, retained, settings
from impact_index import ImpactIndex
from language_bench import compare
from passage_rank import Ranker, run as rank
from prune_rank import search
from qa_data import load_qa
from text_analysis import Analyzer, get_analyzer

PROBES = Path(__file__).parent / "examples" / "multilingual.json"
HAS_STEMMER = importlib.util.find_spec("snowballstemmer") is not None
HAS_NUMPY = importlib.util.find_spec("numpy") is not None
HAS_TIKTOKEN = importlib.util.find_spec("tiktoken") is not None


class LanguageTests(unittest.TestCase):
    def test_cjk_matches_without_spaces_but_respects_term_boundaries(self):
        docs = ["검색엔진", "서울역", "我喜欢苹果。", "東京駅に行きます。", "东苹，果园",
                "The capital of France is Paris.", "Open東京API", "京都", "苹果汁"]
        queries = {"검색": {0}, "역": {1}, "苹果": {2, 8}, "東京": {3, 6}, "API": {6},
                   "프랑스 수도": set(), "": set(), "?!": set(), "天京": set()}
        with TemporaryDirectory() as tmp, closing(Ranker(Path(tmp), "cjk")) as engine:
            engine.build(docs)
            for question, expected in queries.items():
                with self.subTest(question=question):
                    hits = engine.rank(question)
                    self.assertEqual({i for i, _ in hits}, expected)
                    self.assertEqual(search(engine.db, question, {}, len(docs), 100,
                                            engine.analyzer)[0], hits)
            self.assertEqual(engine.rank("東京", 0), [])

    def test_prompt_language_does_not_change_evidence_or_offsets(self):
        docs = ["第一句。苹果在九月成熟。末句！"]
        for lang in PROMPTS:
            text, ranges = packet("苹果", docs, [(0, 5)], "sentence",
                                  analyzer="cjk", prompt_language=lang)
            self.assertEqual(ranges, [(0, 4, 12)])
            self.assertTrue(text.startswith(PROMPTS[lang].format(question="苹果")))
            self.assertTrue(text.endswith("[0 4-12] 苹果在九月成熟。\n"))
        self.assertEqual(packet("東京", ["日本。東京駅。京都。"], [(0, 1)], "sentence",
                                analyzer="cjk", prompt_language="ja")[1], [(0, 3, 7)])

    def test_original_and_new_defaults(self):
        for split, method, language in (("reserved", "pairs", "ko"), ("squad-dev", "words", "en"),
                                        ("json", "cjk", "en")):
            analyzer, prompt = settings(split, None, None)
            self.assertEqual((analyzer.name, prompt), (method, language))
        with self.assertRaises(ValueError):
            settings("json", "unknown", "ko")
        with self.assertRaises(ValueError):
            settings("json", "words", "unknown")

    def test_custom_input_keeps_annotations_and_official_checks(self):
        docs, cases, hashes = load_qa(PROBES, "json", 7)
        self.assertEqual(len(docs), len(cases))
        self.assertEqual(len(hashes["json"]), 64)
        for case in cases:
            self.assertTrue(retained(case, [(case.target, 0, len(docs[case.target]))]))
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "dev-v1.1.json"
            data = json.loads(PROBES.read_text(encoding="utf-8"))
            data["data"][0]["paragraphs"][0]["qas"][0]["answers"][0]["answer_start"] += 1
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "SQuAD 1.1"):
                load_qa(path.parent, "squad-dev", 7)
            with self.assertRaisesRegex(ValueError, "answer span"):
                load_qa(path, "json", 7)
            path.write_text('{"data":[]}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "no questions"):
                load_qa(path, "json", 7)

    def test_custom_analysis_reaches_both_ranking_and_sentence_selection(self):
        analyzer = Analyzer("alias-v1", lambda text: ["alias"] if "red" in text else ["other"],
                            lambda text: ["alias"] if text == "rouge" else ["other"])
        docs = ["blue", "blue. red."]
        with TemporaryDirectory() as tmp, closing(Ranker(Path(tmp), analyzer)) as engine:
            engine.build(docs)
            hits = engine.rank("rouge")
            self.assertEqual([doc for doc, _ in hits], [1])
            _, ranges = packet("rouge", docs, hits, "sentence", analyzer=analyzer)
            self.assertEqual(ranges, [(1, 6, 10)])

    @unittest.skipUnless(HAS_NUMPY and HAS_TIKTOKEN, "Paired benchmarks require NumPy and tiktoken")
    def test_paired_measurements_keep_the_question_order_and_do_not_download(self):
        with patch("tiktoken.get_encoding") as encoding:
            encoding.return_value.encode_ordinary.side_effect = str.encode
            result = compare(PROBES, "json", 42, analyzer="cjk", prompt_language="ja", trials=2,
                             price=2.5)
        self.assertEqual(result["prompt_language"], "ja")
        self.assertEqual(result["paired"]["full5"], dict(gained=5, lost=0))
        self.assertEqual(result["candidate"]["gate60"]["hits"], 6)
        self.assertEqual(result["baseline"]["empty_results"], 7)
        self.assertEqual(result["candidate"]["empty_results"], 2)
        gate = result["candidate"]["gate60"]
        self.assertEqual(gate["estimated_input_usd"], gate["tokens"]*2.5/1e6)
        self.assertEqual(gate["tokens_per_retained"], gate["tokens"]/6)
        self.assertEqual(len(result["candidate"]["trials"]), 2)
        with self.assertRaises(ValueError):
            compare(PROBES, "json", 42, analyzer="pairs")

    def test_invalid_prices_fail_before_loading_data(self):
        for price in (-1, float("nan"), float("inf")):
            with self.subTest(price=price), self.assertRaisesRegex(ValueError, "price"):
                compare(PROBES, "json", 42, price=price)

    def test_optional_stemmer_has_no_silent_fallback(self):
        with patch.dict("sys.modules", {"snowballstemmer": None}):
            self.assertEqual(get_analyzer("cjk").query("INDEX"), ["windex"])
            with self.assertRaisesRegex(ImportError, "snowballstemmer"):
                get_analyzer("multilingual")

    @unittest.skipUnless(HAS_STEMMER, "English stemming requires snowballstemmer")
    def test_example_hits_and_stemming(self):
        result = rank(PROBES, "json", 1, ("words", "pairs", "cjk", "multilingual"))
        self.assertEqual([r["top1"] for r in result["runs"]], [0, 1, 6, 8])
        a = get_analyzer("multilingual")
        self.assertEqual(a.document("indexes"), a.query("INDEX"))
        self.assertEqual(a.document("API2"), ["wapi2"])
        self.assertEqual(packet("index", ["First. Two indexes."], [(0, 1)], "sentence",
                                analyzer=a, prompt_language="en")[1], [(0, 7, 19)])

    @unittest.skipUnless(HAS_NUMPY, "Precomputed scores require NumPy")
    def test_index_reopen_requires_the_build_analyzer(self):
        docs, cases, _ = load_qa(PROBES, "json", 0)
        for method in ["pairs", "cjk"] + (["multilingual"] if HAS_STEMMER else []):
            with self.subTest(method=method), TemporaryDirectory() as tmp:
                root = Path(tmp)
                with closing(Ranker(root, method)) as sql, closing(ImpactIndex(root, 64, method)) as fp:
                    sql.build(docs)
                    fp.build(docs)
                    fp.open()
                    for case in cases:
                        expected = sql.rank(case.question)
                        result = fp.rank(case.question)
                        self.assertEqual([d for d, _ in result], [d for d, _ in expected])
                        for (_, actual), (_, reference) in zip(result, expected):
                            self.assertAlmostEqual(actual, reference, places=12)
                    with closing(ImpactIndex(root, 64, "words")) as wrong:
                        with self.assertRaisesRegex(ValueError, "analyzer"):
                            wrong.open()
                        self.assertIsNone(wrong.data)


if __name__ == "__main__":
    unittest.main()
