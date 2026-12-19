from contextlib import closing
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest

from front_index import FrontIndex, append_integer, integer


class FrontTests(unittest.TestCase):
    def test_varints(self):
        buf = bytearray()
        values = [0, 127, 128, 16383, 16384, 2**34-1]
        for n in values:
            append_integer(buf, n)
        p = 0
        for n in values:
            m, p = integer(buf, p)
            self.assertEqual(n, m)
        self.assertEqual(p, len(buf))

    def test_restart_blocks_edge_queries_and_all_representations(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            rng = random.Random(101)
            terms = [("한국어" + str(i)).encode() for i in range(96)]
            terms += [b"x"*150, b"x"*151, "검색".encode(), "검사".encode()]
            files = [root / str(i) for i in range(153)]
            expected = {}
            for i, path in enumerate(files):
                values = rng.sample(terms, rng.randrange(1, 12))
                values.extend([b"all", b"a", b"z", f"once{i}".encode()])
                if i % 2:
                    values.append(b"half")
                if i > 0:
                    values.append(b"most")
                path.write_bytes(b" ".join(values))
                for token in set(values):
                    expected.setdefault(token, []).append(i)
            for block in (1, 4, 16, 64, 256, 1024):
                with self.subTest(block=block), closing(FrontIndex(root, [files], block)) as idx:
                    idx.build()
                    self.assertEqual(idx.path.stat().st_size, idx.index_bytes)
                    for k in ("singles", "gaps", "bitmap", "complement"):
                        self.assertGreater(idx.stats[k], 0)
                    idx.open()
                    for word, truth in expected.items():
                        self.assertEqual(idx.lookup(word), truth)
                        self.assertEqual(idx.lookup(word+b"!"), [])
                    for miss in (b"", b"0", b"zzzz", "힣".encode()):
                        self.assertEqual(idx.lookup(miss), [])
            with closing(FrontIndex(root, [[]], 4)) as idx:
                idx.build()
                idx.open()
                self.assertEqual(idx.lookup(b"none"), [])


if __name__ == "__main__":
    unittest.main()
