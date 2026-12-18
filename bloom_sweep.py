"""Measure per-file Bloom sizes and probe counts against full FTS5 indexing."""

import argparse
from itertools import product
import json
from pathlib import Path
import platform
import random
import sqlite3
from statistics import median
import sys
from tempfile import TemporaryDirectory

from indexpier_bench import ALL, BLOOM_POLICIES, FOLDERS, QUERIES, make_corpus, run

GRID = tuple(product((32, 64, 128), (3, 6, 9)))


def query_mix(seed, files_per_folder):
    rng = random.Random(seed)
    present = rng.sample(range(files_per_folder), QUERIES // 2)
    missing = rng.sample(range(files_per_folder, 2 * files_per_folder), QUERIES // 2)
    terms = present + missing
    rng.shuffle(terms)
    return [(ALL, n) for n in terms], frozenset(missing)


def sweep(files_per_folder, seed, trials, layout=None, query_id=None):
    with TemporaryDirectory() as tmp:
        paths, size, _ = make_corpus(Path(tmp), seed, files_per_folder)
        if query_id is None:
            steps, missing = query_mix(seed, files_per_folder)
        else:
            steps = [(ALL, query_id)]
            missing = {query_id} if query_id >= files_per_folder else set()
        order = random.Random(seed)
        runs = []
        reference = None
        for trial in range(1, trials + 1):
            jobs = [None, *(BLOOM_POLICIES if layout else GRID)]
            order.shuffle(jobs)
            for job in jobs:
                if job is None:
                    name = "fts5"
                    result = run(paths, steps, "full", absent=missing)
                else:
                    width, probes = layout or job
                    name = job if layout else f"{width}B/{probes}"
                    captures = [] if layout else None
                    result = run(paths, steps, name if layout else "bloom",
                                 width=width, probes=probes, absent=missing, captures=captures)
                    if layout:
                        if reference is None:
                            reference = captures
                        elif captures != reference:
                            raise RuntimeError(f"Bloom candidate IDs disagree for {name}")
                    negatives = result["bloom_checks"] - result["hits"]
                    result["false_positive_rate"] = result["false_positives"] / negatives
                runs.append(dict(trial=trial, config=name, **result))
                print(f"Trial {trial}/{trials}  {name:>6}  {result['total_ms']:.0f} ms",
                      file=sys.stderr, flush=True)
        return dict(seed=seed, trials=trials, layout=layout, python=platform.python_version(),
                    sqlite=sqlite3.sqlite_version, os=platform.system(), arch=platform.machine(),
                    folders=FOLDERS, files=files_per_folder * FOLDERS, corpus_bytes=size,
                    query_ids=[n for _, n in steps], absent_ids=sorted(missing),
                    checked_queries=len(runs) * len(steps), runs=runs)


def display(report):
    print(f"{report['files']:,} files  {report['checked_queries']:,} queries verified  "
          f"{report['trials']} trial(s)   median times in ms")
    print("config    setup   search    total      p95     max    MiB    FP rate")
    configs = BLOOM_POLICIES if report.get("layout") else [f"{w}B/{k}" for w, k in GRID]
    for name in ["fts5", *configs]:
        rows = [r for r in report["runs"] if r["config"] == name]
        setup, search, total, p95, worst, size = (
            median(row[k] for row in rows)
            for k in ("setup_ms", "search_ms", "total_ms", "p95_ms", "max_ms", "peak_db_bytes")
        )
        rate = "-" if name == "fts5" else f"{rows[0]['false_positive_rate']:.4%}"
        print(f"{name:<7} {setup:7.1f} {search:8.1f} {total:8.1f} {p95:8.2f} "
              f"{worst:7.2f} {size / 2**20:6.2f} {rate:>10}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files-per-folder", type=int, default=5000)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20261219)
    parser.add_argument("--layouts", type=int, nargs=2, metavar=("BYTES", "PROBES"),
                        help="Compare row, mapped row and bit-sliced Bloom with FTS5")
    parser.add_argument("--query-id", type=int, help="Replay one ID from the audit range")
    parser.add_argument("--json", action="store_true", help="Write trial records to stdout")
    args = parser.parse_args()
    if args.files_per_folder < QUERIES or args.trials < 1:
        parser.error(f"pass at least {QUERIES} files per folder and one trial")
    if args.layouts and tuple(args.layouts) not in GRID:
        parser.error("use 32, 64 or 128 bytes and 3, 6 or 9 probes")
    if args.query_id is not None and not 0 <= args.query_id < 2 * args.files_per_folder:
        parser.error("query ID must be within the audit range")
    report = sweep(args.files_per_folder, args.seed, args.trials, args.layouts, args.query_id)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        display(report)


if __name__ == "__main__":
    main()
