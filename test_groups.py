from contextlib import closing, redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import group_audit
from group_bench import GroupIndex, bench, encode_folder
from indexpier_bench import bloom_mask, folder_prefix, sliced_data


class GroupTests(unittest.TestCase):
    def test_group_packing_matches_individual_signatures(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = [[root / f"{folder}-{i}" for i in range(37)] for folder in range(2)]
            for docs in paths:
                for j, doc in enumerate(docs):
                    doc.write_bytes(f" shared key{j:03} extra{j%3} ".encode())
            for size in (1, 7, 8, 9, 25, 37):
                with self.subTest(size=size), closing(GroupIndex(root, paths, size, 0, 4, 3)) as idx:
                    idx.build()
                    self.assertEqual(idx.index_bytes, 2 * 5 * 32)
                    for folder, docs in enumerate(paths):
                        expected = []
                        for j, path in enumerate(docs):
                            prefix = group_audit.group_prefix(0, folder, j // size)
                            bits = 0
                            for token in path.read_bytes().split():
                                bits |= bloom_mask(prefix + token, 4, 3)
                            expected.append((prefix, bits))
                        for token in (b"key006", b"extra0", b"other", b"shared"):
                            found = list(idx.candidates(folder, token))
                            self.assertEqual(found, [j for j, (prefix, bits) in enumerate(expected)
                                                    if bloom_mask(prefix + token, 4, 3) & ~bits == 0])
            self.assertEqual(encode_folder(paths[1], 37, 0, 1, 4, 3),
                             sliced_data(paths[1], 4, 3, folder_prefix(0, 1)))

    def test_small_audit_matches_file_backed_queries_and_detects_errors(self):
        with redirect_stderr(StringIO()):
            audit = group_audit.report(61, 42, sizes=(61, 13), mappings=(0, 1))
            report = bench(audit, 1)
            self.assertEqual(len(audit["audits"]), 4)
            self.assertEqual(report["checked_queries"], 120)
            self.assertEqual(len({run["index_bytes"] for run in report["runs"]}), 1)
            audit["audits"][0]["trace_fp"][0] += 1
            with self.assertRaisesRegex(RuntimeError, "disagree"):
                bench(audit, 1)


if __name__ == "__main__":
    unittest.main()
