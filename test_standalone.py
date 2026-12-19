"""Offline checks for the published comparison. No JVM or native module required."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import standalone_report as report
from standalone_run import matrix, summarize, validate


ROOT = Path(__file__).resolve().parent
ARCHIVE = ROOT / "results/standalone"


class StandaloneTests(unittest.TestCase):
    def test_every_release_record_regenerates_its_summary(self):
        report.check_parity(ARCHIVE / "parity.jsonl")
        sources = {
            "cli.csv": report.cli(ARCHIVE / "cli"),
            "compiled.csv": report.memory(ARCHIVE / "compiled", ("1000000",)),
            "memory.csv": report.memory(ARCHIVE / "readers"),
            "concurrent.csv": report.concurrent(ARCHIVE / "concurrent"),
            "sustained.csv": report.sustained(ARCHIVE / "sustained"),
            "quality.csv": report.quality(ARCHIVE / "quality"),
            "m4/summary.csv": summarize(ARCHIVE / "m4"),
            "history.csv": report.history(ARCHIVE / "history"),
        }
        with TemporaryDirectory() as folder:
            for filename, rows in sources.items():
                file = Path(folder) / filename
                file.parent.mkdir(exist_ok=True)
                report.write(rows, file)
                self.assertEqual(file.read_bytes(), (ARCHIVE / filename).read_bytes())
            html = Path(folder) / "report.html"
            report.render(Path(folder), html, ARCHIVE)
            self.assertEqual(html.read_bytes(), (ROOT / "research/standalone.html").read_bytes())

    def test_dropped_memory_stage_invalidates_a_build_record(self):
        key = next(matrix())
        path = ARCHIVE / "m4" / ("{}-{}-{}.json".format(*key))
        for field in ("rss_before", "rss_built", "rss_warm", "peak_bytes"):
            row = json.loads(path.read_text())
            del row[field]
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "process data"):
                validate(row, key)

    def test_short_or_mislabeled_reader_runs_are_not_averaged(self):
        name = "indexpier-1000000.json"
        original = (ARCHIVE / "readers" / name).read_text()
        with TemporaryDirectory() as folder:
            for key, value in (("samples", json.loads(original)["samples"][:2]),
                               ("engine", "snapshot"), ("documents", 10), ("queries", 7)):
                row = json.loads(original)
                row[key] = value
                (Path(folder) / name).write_text(json.dumps(row))
                with self.subTest(field=key), self.assertRaises(ValueError):
                    next(report.memory(Path(folder), ("1000000",)))

    def test_editable_and_snapshot_readers_return_same_number_of_hits(self):
        for corpus in report.SOURCES:
            def sample(engine):
                file = ARCHIVE / "readers" / f"{engine}-{corpus}.json"
                return json.loads(file.read_text())["samples"][0]["hits"]

            self.assertEqual(sample("indexpier"), sample("snapshot"), corpus)

    def test_each_reader_must_finish_all_sustained_queries(self):
        name = "indexpier.json"
        original = (ARCHIVE / "sustained" / name).read_text()
        with TemporaryDirectory() as folder:
            for problem in ("missing", "peak", "hit"):
                run = json.loads(original)
                series = run["samples"][-1]["passes"]
                if problem == "missing":
                    series.pop()
                elif problem == "peak":
                    series[-1]["peak_bytes"] = series[-2]["peak_bytes"] - 1
                else:
                    series[1]["hits"] -= 1
                (Path(folder) / name).write_text(json.dumps(run))
                with self.subTest(problem=problem), self.assertRaises(ValueError):
                    next(report.sustained(Path(folder)))

    def test_cli_comparison_rejects_changed_file_results_or_missing_peaks(self):
        with TemporaryDirectory() as folder:
            dest = Path(folder)
            for src in (ARCHIVE / "cli").glob("*.json"):
                (dest / src.name).write_bytes(src.read_bytes())
            bad = dest / "current-4.json"
            original = bad.read_text()
            for problem in ("rank", "peak", "revision"):
                record = json.loads(original)
                if problem == "rank":
                    record["hit_sha256"] = "0"*64
                elif problem == "peak":
                    record["refresh"]["peak_bytes"] = 0
                else:
                    record["version"] = "different"
                bad.write_text(json.dumps(record))
                with self.subTest(problem=problem), self.assertRaises(ValueError):
                    list(report.cli(dest))
