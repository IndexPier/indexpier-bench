from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from frequency_index import FrequencyIndex, decode_header, layout, sample_terms
from indexpier_bench import bloom_mask, folder_prefix


class FrequencyTests(unittest.TestCase):
    def test_select_dictionary_by_document_not_token_count(self):
        with TemporaryDirectory() as tmp:
            docs = [Path(tmp) / str(i) for i in range(8)]
            for i, path in enumerate(docs):
                path.write_bytes(b" always even " if i % 2 == 0 else b" always odd ")
            docs[0].write_bytes(docs[0].read_bytes() + b"one "*2000)
            self.assertEqual(sample_terms([docs], threshold=.5), [b"always", b"even", b"odd"])
            self.assertEqual(sample_terms([docs], sample_size=4, limit=2), [b"always", b"odd"])
            self.assertEqual(sample_terms([[], []]), [])
            with self.assertRaises(ValueError):
                layout([docs], [b"always"], 5, 6, None)

    def test_reopen_and_compare_every_signature_across_block_boundary(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = [root / f"{i}.txt" for i in range(1027)]
            for i, path in enumerate(docs):
                path.write_bytes(f" 공통 key{i} ".encode() + (b" half " if i % 2 else b""))
            paths = [docs, []]
            for mapping in (None, 0):
                with closing(FrequencyIndex(root, paths, mapping=mapping)) as store:
                    store.build()
                    self.assertEqual(set(store.dedicated), {b"half", "공통".encode()})
                    self.assertLessEqual(store.index_bytes, len(docs)*64)
                    self.assertEqual(store.index_bytes, (root/"meta").stat().st_size +
                                     (root/"0.bits").stat().st_size)
                with closing(FrequencyIndex(root, paths)) as idx:
                    idx.open()
                    self.assertEqual(idx.mapping, mapping)
                    self.assertEqual(list(idx.candidates(0, b"half")), list(range(1, 1027, 2)))
                    self.assertEqual(list(idx.candidates(0, "공통".encode())), list(range(1027)))
                    self.assertEqual(list(idx.candidates(1, b"half")), [])
                    prefix = folder_prefix(mapping, 0)
                    masks = [bloom_mask(prefix + f"key{i}".encode(), idx.width, idx.probes)
                             for i in range(len(docs))]
                    for token in (b"key0", b"key1024", b"unknown"):
                        check = bloom_mask(prefix + token, idx.width, idx.probes)
                        self.assertEqual(list(idx.candidates(0, token)),
                                         [i for i, value in enumerate(masks) if check & ~value == 0])
            with self.assertRaises(ValueError):
                decode_header((root/"meta").read_bytes()[:-1])


if __name__ == "__main__":
    unittest.main()
