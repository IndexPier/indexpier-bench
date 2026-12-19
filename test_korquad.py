from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import unicodedata

from korquad_bench import official, prepare, tokens


class PassageTests(unittest.TestCase):
    def test_canonical_tokens_and_require_known_input(self):
        text = unicodedata.normalize("NFD", "가나다") + " Open_Bot, C++ ３."
        self.assertEqual([t.decode() for t in tokens(text)], ["가나다", "open", "bot", "c", "３"])
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "other.json"
            path.write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "differs"):
                official(path, "train")

    def test_disjoint_question_buckets_and_scanned_answers(self):
        paragraphs = []
        for i in range(25):
            words = ["공통", "많음" if i < 10 else "", "희소" if i < 2 else "", "하나" if i == 1 else ""]
            paragraphs.append(dict(context=" ".join(words),
                                   qas=[dict(question="공통 많음 희소 하나 없음?")]))
        with TemporaryDirectory() as tmp:
            paths, queries, meta = prepare([dict(paragraphs=paragraphs)], Path(tmp), 42, 1)
            self.assertEqual(sum(map(len, paths)), 25)
            self.assertEqual(meta["postings"], 38)
            self.assertEqual(Counter(label for _, label, _ in queries),
                             Counter(["absent", "once", "few", "many", "top"]))
            self.assertEqual({label: ids for _, label, ids in queries}, dict(
                absent=[], once=[1], few=[0, 1], many=list(range(10)), top=list(range(25))))


if __name__ == "__main__":
    unittest.main()
