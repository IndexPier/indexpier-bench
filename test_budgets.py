"""Offline guards plus optional native checks for the mapped experiment."""

import importlib.util
import json
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from native_rivals.budget_worker import fingerprint, query_at
from native_rivals.budgets import NAMES, PAIRED, pack_queries, plan, readiness
from native_rivals import budget_report as report


class Inputs(unittest.TestCase):
    def test_byte_offsets(self):
        queries = ["", "東京\n🦊", "한\0글", "naïve", "a" * 10000]
        with TemporaryDirectory() as td:
            path = Path(td) / "q"
            pack_queries(queries, path)
            raw = path.read_bytes()
            self.assertEqual([query_at(raw, i) for i in range(len(queries))], queries)

    def test_schedule(self):
        for modes, limits in report.STAGES.values():
            jobs = list(plan(modes, limits, NAMES, 3))
            self.assertEqual(jobs, list(plan(modes, limits, NAMES, 3)))
            self.assertEqual(set(jobs), {(r, b, n, m) for b in limits for m in (modes or PAIRED[b])
                                         for n in NAMES for r in range(3)})
            self.assertEqual(len(set(jobs)), len(jobs))
            for cap in limits:
                first = [next(m for i, c, n, m in jobs if c == cap and n == "en" and i == r)
                         for r in range(3)]
                self.assertEqual(len(set(first)), 3)

    def test_preparation_delay_has_a_bound(self):
        self.assertEqual(readiness(0), {})
        with patch("native_rivals.budgets.now",
                   side_effect=[0, 0, 35_000_000, 1_035_000_000, 1_045_000_000]), \
                patch("native_rivals.budgets.sleep") as pause:
            self.assertEqual(readiness(24), dict(probe_ns=10_000_000, probe_count=2,
                                                 preparation_ns=1_045_000_000))
            pause.assert_called_once_with(1)
        with patch("native_rivals.budgets.now", side_effect=[0, 0, 21_000_000_000]):
            self.assertEqual(readiness(24)["probe_count"], 1)

    def test_ranking_includes_adaptive7_gate(self):
        hits = [(0, 10.), (1, 7.), (2, 1.), (3, 1.), (4, 1.), (5, 1.), (6, 1.)]
        initial = fingerprint(hits, 7, 7)
        hits[1] = (1, 6.19)
        self.assertNotEqual(initial, fingerprint(hits, 7, 7))
        hits[1] = (1, 6.2)
        self.assertEqual(initial, fingerprint(hits, 7, 7))
        for bad in ([(0, 1), (0, 1)], [(1, 0), (2, 1)], [(7, 1)], [(0, float("nan"))]):
            with self.assertRaises(ValueError):
                fingerprint(bad, 7, 7)


class PublishedTrials(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(report.RESULT.read_bytes())
        cls.view = report.display(cls.data)

    def test_report_matches_trials(self):
        report.render(self.view)
        self.assertEqual(self.view["sizes"]["all"],
                         dict(documents=86512, questions=38536, qa=36182))
        for stage, series in self.view["series"].items():
            for cap, scopes in series.items():
                for mode, aggregate in scopes["all"].items():
                    if aggregate["failed"]:
                        self.assertLess(aggregate["complete"], len(NAMES))
                        self.assertNotIn("total_ns", aggregate)
                        continue
                    rows = [r for r in self.data[stage] if r["mode"] == mode and r["mib"] == int(cap)]
                    self.assertEqual(len(rows), len(NAMES) * report.ROUNDS)
                    self.assertEqual(aggregate["session_ns"],
                                     [sum(r["launch_ns"] + r["first_pass_ns"] - r["query1_ns"]
                                          for r in rows if r["round"] == i) for i in range(report.ROUNDS)])
                    self.assertEqual(aggregate["total_ns"],
                                     [sum(r["total_ns"] for r in rows if r["round"] == i)
                                      for i in range(report.ROUNDS)])

    def test_no_missing_or_replaced_trial(self):
        rows = self.data["paired"]
        for altered in (rows[:-1], [rows[1], *rows[1:]], rows + rows[-1:]):
            with self.assertRaises(ValueError):
                report.group_trials(altered, self.data["collections"], "paired")

    def test_file_advice_stays_in_range(self):
        row = next(x for x in self.data["advice"] if x["mode"] == "packed-pairs" and x["status"] == "ok")
        for start in (0, row["advised_start"] + 1, row["advised_end"]):
            with self.assertRaisesRegex(ValueError, "file advice"):
                report.verify_trial(dict(row, advised_start=start), self.data["collections"][row["name"]])

    def test_budget_and_ranking_guards(self):
        row = next(x for x in self.data["paired"] if x["mode"] == "mapped" and x["status"] == "ok")
        for patch in (dict(peak=row["cap_bytes"] + 1), dict(swap=1), dict(scores="0" * 64),
                      dict(timed="f" * 64), dict(queries=0), dict(cap_bytes=row["cap_bytes"] - 1)):
            with self.assertRaises(ValueError):
                report.verify_trial(dict(row, **patch), self.data["collections"][row["name"]])
        for status, key in (("oom", "kills"), ("timeout", "wall_ns")):
            row = next(r for r in self.data["standard"] if r["status"] == status)
            with self.assertRaises(ValueError):
                report.verify_trial(dict(row, **{key: 0}), self.data["collections"][row["name"]])


@unittest.skipUnless(importlib.util.find_spec("native_rivals._mapped") and
                     importlib.util.find_spec("indexpier"), "build the optional mapped control")
class MappedReader(unittest.TestCase):
    compress = False

    def setUp(self):
        from indexpier import Index
        from native_rivals.mapped import Mapped
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        folder = Path(td.name)
        self.snap = folder / "snapshot.sqlite"
        self.packed = folder / "mapped.ipm"
        self.live = Index(folder)
        self.idx = Mapped(compress=self.compress)
        self.addCleanup(self.live.close)
        self.addCleanup(self.idx.close)

    def convert(self):
        from native_rivals.mapped import make
        self.live.freeze(self.snap)
        make(self.snap, self.packed, compress=self.compress)
        self.idx.open(self.packed)
        self.assertEqual(len(self.idx), len(self.live))

    def compare(self, query, k=10):
        self.assertEqual(self.idx.search(query, k), self.live.search(query, k))

    def test_repeated_terms_large_gaps_wide_tf_and_scripts(self):
        from native_rivals.mapped import make
        docs = ["common token"] * 600
        docs[0] = "fox café " + "big " * 260
        docs[300] = "fox fox café 日本語 서울시"
        docs[570] = "fox 上海 red fox red fox"
        self.live.build(docs)
        self.convert()
        for q in ["fox", "big", "서울", "日本語", "上海", "日本語 서울", "fox cafe\u0301",
                  "red fox red fox", "red unknown fox", "common token", "", "a" * 20000]:
            for k in (1, 10, 64):
                self.compare(q, k)
        for k in (0, 65):
            with self.assertRaises(ValueError):
                self.idx.search("fox", k)
        with self.assertRaises(FileExistsError):
            make(self.snap, self.packed, compress=self.compress)
        self.compare("red fox")
        self.idx.close()
        with self.assertRaises(RuntimeError):
            self.idx.search("fox", 3)

    def test_split_neighbor_lists(self):
        self.live.build(f"common v{i} common other" for i in range(8300))
        self.convert()
        for i in (0, 255, 256, 8191, 8199, 8299):
            self.compare(f"common v{i} common other")

    def test_no_partial_output_with_deleted_id(self):
        from native_rivals.mapped import make
        self.live.build(["one", "two", "three"])
        self.live.delete(1)
        self.live.freeze(self.snap)
        with self.assertRaises(ValueError):
            make(self.snap, self.packed, compress=self.compress)
        self.assertFalse(self.packed.exists())

    def test_random_queries_and_short_buffer(self):
        from native_rivals import _mapped
        rng = Random(20261220)
        pool = ["word", "test", "ß", "東京", "워커", "v1", "東京建物", "水", "a", "x", "1"]
        pool.extend("z" + str(i) for i in range(80))
        self.live.build(" ".join(rng.choices(pool, k=rng.randrange(50))) for _ in range(700))
        self.convert()
        for _ in range(250):
            self.compare(" ".join(rng.choices(pool, k=rng.randrange(35))), rng.randint(1, 64))
        for raw in (b"", b"IPM3", b"IPM3" + b"\xff" * 128, self.packed.read_bytes()[:128]):
            with self.assertRaises(ValueError):
                _mapped.rank(raw, ["wword"], 10)


class CompressedReader(MappedReader):
    compress = True

    def test_pair_block_boundaries(self):
        from native_rivals.mapped import Mapped

        self.live.build(["alpha beta gamma"] * 129 + ["alpha delta"] * 63
                        + ["alpha end"] * 31 + ["side longer"] * 32)
        self.convert()
        with self.assertRaises(ValueError):
            Mapped().open(self.packed)
        for q in ("alpha beta", "alpha delta", "alpha end", "alpha alpha", "side longer", "alpha gamma"):
            self.compare(q, 64)
