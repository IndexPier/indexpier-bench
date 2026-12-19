from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from indexpier_bench import bloom_mask
from length_audit import POLICIES, inspect, matches, pack, sections, unpack
from length_search import BandedIndex
from search_bench import replay


class BandTests(unittest.TestCase):
    def test_account_for_mapping_and_compare_scalar_signatures(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = [root / str(i) for i in range(183)]
            for i, path in enumerate(docs):
                path.write_bytes(b" " + b" ".join(f"x{j}".encode() for j in range(i*17 % 35)) + b" ")
            words = [set(doc.read_bytes().split()) for doc in docs]
            lengths = list(map(len, words))
            queries = [(word, "test", [i for i, tokens in enumerate(words) if word in tokens])
                       for word in (b"x0", b"x11", b"x34", b"nothere")]
            for policy in POLICIES:
                data = pack(docs, lengths, len(docs)*64, policy)
                audit = inspect(data, queries, lengths)
                self.assertLessEqual(len(data), len(docs)*64)
                for band in unpack(data):
                    ids, width, k, *_ = band
                    masks = []
                    for doc in ids:
                        signature = 0
                        for term in words[doc]:
                            signature |= bloom_mask(term, width, k)
                        masks.append(signature)
                    for token, _, _ in queries:
                        check = bloom_mask(token, width, k)
                        expected = sum(1 << j for j, doc in enumerate(masks) if doc & check == check)
                        self.assertEqual(matches(data, band, token), expected)
                with closing(BandedIndex("64-"+policy, root, [docs])) as index:
                    index.build()
                    index.open()
                    self.assertEqual(replay(index, queries)["fp_per_query"], audit["fp_per_query"])
                with self.assertRaises(ValueError):
                    unpack(data[:-1])
        with self.assertRaises(ValueError):
            sections([1, 2, 3], 2, "linear")


if __name__ == "__main__":
    unittest.main()
