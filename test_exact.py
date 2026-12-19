from contextlib import closing
from functools import partial
from importlib.util import find_spec
from pathlib import Path
import random
from shutil import which
import subprocess
from tempfile import TemporaryDirectory
import unittest

from exact_index import (BITMAP, GAPS, MISSING, FtsIndex, PackedIndex, ParallelIndex, ResidentIndex,
                         collect, decode, encode, gaps, ungap)
from search_bench import replay


class ExactTests(unittest.TestCase):
    @unittest.skipUnless(which("rg"), "ripgrep required for exact file path comparisons")
    def test_same_paths_for_adjacent_repeated_missing_and_substring_terms(self):
        from file_exact_bench import CONTROLS, STANDARD, STARTUP, measure
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            names = [root/"a.txt", root/"b.txt"]
            names[0].write_text(" a an 한글 한글 ready an ")
            names[1].write_text(" an a 한글자 km²의 ")
            both = {b"./a.txt", b"./b.txt"}
            cases = [("a", both), ("an", both), ("한글", {b"./a.txt"}), ("none", set()), ("의", set())]
            pcre2 = subprocess.run(["rg", "--pcre2-version"], capture_output=True).returncode == 0
            for method in dict.fromkeys(STANDARD + CONTROLS + STARTUP):
                with self.subTest(method=method):
                    if method == "pipe-ids" and not find_spec("_impact_native"):
                        self.skipTest("compile the optional ID reader first")
                    if method in ("ram1", "ram4") and not find_spec("_file_native"):
                        self.skipTest("compile the parallel index first")
                    if method.endswith("-batch") and not pcre2:
                        self.skipTest("natural text batches require ripgrep with PCRE2")
                    measure(method, root, [names], cases)

    @unittest.skipUnless(find_spec("_file_native"), "run python -m build_native --files")
    def test_parallel_index_matches_all_terms_across_chunks_and_partitions(self):
        with TemporaryDirectory() as tmp:
            paths = [Path(tmp)/f"문서-{n}" for n in range(11)]
            for i, path in enumerate(paths):
                path.write_bytes(b"" if i == 5 else b"shared\t\nfile\v"*2500 + b"z"*66000 +
                                 f"\f{i} 한글 shared\r한글".encode())
            labels = tuple(p.name.encode() for p in paths)
            groups = [paths[:3], [], paths[3:]]
            truth = collect(groups, labels)
            for threads in (1, 4, 32):
                with closing(ParallelIndex(groups, threads)) as index:
                    index.load_paths(labels)
                    self.assertEqual(index.lookup(b"missing"), [])
                    index.lookup(b"shared").clear()
                    for term, expected in truth.items():
                        self.assertEqual(index.lookup(term), expected)
                with self.assertRaises(RuntimeError):
                    index.lookup(b"shared")
            with closing(ParallelIndex([[]])) as index:
                index.load_paths(())
                self.assertEqual(index.lookup(b"none"), [])

    @unittest.skipUnless(find_spec("_file_native"), "run python -m build_native --files")
    def test_parallel_index_rejects_bad_paths_and_settings(self):
        from _file_native import build, lookup
        create = partial(build, (b"unused",), (b"name",))
        for n in (0, 33):
            with self.assertRaises(ValueError):
                create(n)
        with self.assertRaises(ValueError):
            build((), (b"mismatch",), 1)
        with self.assertRaises(ValueError):
            build((b"a\0b",), (b"name",), 1)
        with self.assertRaises(TypeError):
            build((b"a",), (None,), 1)
        with self.assertRaises(ValueError):
            lookup(None, b"bad")
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / "exists"
            file.write_bytes(b"match")
            with closing(ParallelIndex([[file, Path(tmp)/"missing"]])) as index:
                with self.assertRaises(OSError):
                    index.load_paths((b"ok", b"bad"))

    def test_gap_boundaries_and_reject_truncation(self):
        ids = [0, 127, 255, 16638, 33022, 2**32-1]
        self.assertEqual(list(ungap(gaps(ids))), ids)
        for invalid in (b"\x80", b"\x01\x00"):
            with self.assertRaises(ValueError):
                list(ungap(invalid))
        with self.assertRaises(ValueError):
            gaps([2, 2])

    def test_choose_smallest_and_roundtrip(self):
        rng = random.Random(20261219)
        seen = set()
        for n in (0, 1, 7, 8, 9, 127, 129, 511, 512, 513, 5000):
            for k in sorted({0, n//50, n//2, max(0, n-4), n}):
                ids = sorted(rng.sample(range(n), k))
                mode, data = encode(ids, n)
                seen.add(mode)
                self.assertEqual(decode(mode, data, n), ids)
                rest = sorted(set(range(n)) - set(ids))
                self.assertEqual(len(data), min(len(gaps(ids)), len(gaps(rest)), (n+7)//8))
        self.assertEqual(seen, {GAPS, BITMAP, MISSING})

    def test_binary_search_and_fts_reopen_match_token_scan(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = [[root / str(i) for i in range(200)], []]
            for i, path in enumerate(paths[0]):
                words = f" 과학 과학 key{i} "
                path.write_text(words + (" 자료 " if i % 3 else "") + (" 과학자 " if i else ""))
            tokens = ["과학", "과학자", "과", "자료", "key0", "key1", "key199", "absent", "힣"]
            queries = [(s.encode(), "term", [i for i, path in enumerate(paths[0])
                                             if s in path.read_text().split()]) for s in tokens]
            for cls in (PackedIndex, ResidentIndex, FtsIndex):
                for flag in (True, False):
                    with TemporaryDirectory() as d, closing(cls(Path(d), paths, flag)) as idx:
                        idx.build()
                        self.assertEqual(idx.index_bytes, idx.path.stat().st_size)
                        for _ in range(2):
                            idx.open()
                            self.assertEqual(replay(idx, queries)["source_reads"], 0)
                            idx.lookup(b"key1").clear()
                            self.assertEqual(idx.lookup(b"key1"), [1])
                            with self.assertRaisesRegex(RuntimeError, "incorrect IDs"):
                                replay(idx, [(b"key0", "corrupt truth", [1])])
                            idx.close()
                        if cls is ResidentIndex:
                            with self.assertRaises(ValueError):
                                idx.open(labels=["one"])
                            self.assertIsNone(idx.data)
                            idx.open(labels=paths[0])
                            self.assertEqual(idx.lookup(b"key1"), paths[0][1:2])
                            idx.load_paths(paths[0])
                            idx.lookup(b"key1").clear()
                            self.assertEqual(idx.lookup(b"key1"), paths[0][1:2])
                            self.assertEqual(idx.index_bytes, 0)


if __name__ == "__main__":
    unittest.main()
