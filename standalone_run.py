"""Run a balanced, sequential matrix. A completed row can be reused after interruption."""

import argparse
import csv
from itertools import chain
import json
from math import ceil
from pathlib import Path
from statistics import median
import subprocess
import sys

ENGINES = ("indexpier", "fts5", "lucene", "tantivy")
FAMILIES = ("id", "pair", "broad")
SEED = 20261219

SIZES = (10_000, 100_000, 1_000_000)
TRIALS = len(ENGINES)
COUNT = 256
EDITS = 12


def document(i):
    return (f"request doc{i} system audit trace zone{i%1000} component team{i%10000} "
            f"cache retry log ticket queue change{(i*167)%65537} issue{(i*331)%8192} file{i%64}")


def query(kind, i):
    if kind == "id":
        return f"doc{i}"
    if kind == "pair":
        return f"team{i%10000} issue{(i*331)%8192}"
    if kind == "broad":
        return f"zone{i%1000} file{i%64}"
    raise ValueError(kind)


def matrix():
    for trial in range(TRIALS):
        for j, n in enumerate(SIZES):
            first = (trial+j) % len(ENGINES)
            for engine in ENGINES[first:] + ENGINES[:first]:
                yield (engine, n, SEED+trial)


def validate(r, key):
    if key != (r["engine"], r["documents"], r["seed"]):
        raise ValueError("wrong run")
    fields = ("build_ns", "index_bytes", "rss_before", "rss_built", "rss_warm", "peak_bytes")
    if any(type(r.get(k)) is not int or r[k] <= 0 for k in fields):
        raise ValueError("missing process data")
    for kind in FAMILIES:
        samples = r["query_ns"][kind]
        if len(samples) != COUNT or min(samples) <= 0:
            raise ValueError("query samples")
    for op in ("insert", "replace", "delete"):
        edits = r["edit_lookup_ns"][op]
        if len(edits) != EDITS or any(len(x) != 2 or min(x) <= 0 for x in edits):
            raise ValueError("edit samples")


def collect(dest, jar):
    for engine, n, seed in matrix():
        path = dest / f"{engine}-{n}-{seed}.json"
        key = (engine, n, seed)
        if path.exists():
            validate(json.loads(path.read_text()), key)
            continue
        cmd = [sys.executable, "-m", "standalone_scale", engine, "--jar", str(jar),
               "--size", str(n), "--seed", str(seed), "--count", str(COUNT),
               "--edits", str(EDITS)]
        print("measuring", *key, flush=True)
        row = json.loads(subprocess.check_output(cmd))
        validate(row, key)
        with path.open("x") as file:
            json.dump(row, file, separators=(",", ":"))
            file.write("\n")


def summarize(dest):
    all_rows = {}
    for key in matrix():
        path = dest / ("{}-{}-{}.json".format(*key))
        row = json.loads(path.read_text())
        validate(row, key)
        all_rows.setdefault(key[:2], []).append(row)
    for (engine, n), rows in sorted(all_rows.items(), key=lambda x: x[0][::-1]):
        info = dict(documents=n, engine=engine, trials=len(rows))
        for col in ("build_ns", "index_bytes", "rss_before", "rss_built", "rss_warm", "peak_bytes"):
            info[col] = int(median(r[col] for r in rows))
        info["rss_delta_bytes"] = int(median(r["rss_warm"]-r["rss_before"] for r in rows))
        info["peak_minus_before"] = int(median(r["peak_bytes"]-r["rss_before"] for r in rows))
        for kind in FAMILIES:
            samples = sorted(chain.from_iterable(r["query_ns"][kind] for r in rows))
            info[kind+"_p50_ns"] = median(samples)
            for q in (95, 99):
                info[f"{kind}_p{q}_ns"] = samples[ceil(len(samples)*q/100)-1]
        info["serial_qps"] = round(1e9*COUNT*len(FAMILIES)*len(rows) /
                                   sum(sum(v) for r in rows for v in r["query_ns"].values()), 1)
        for op in ("insert", "replace", "delete"):
            info[op+"_lookup_ns"] = median(sum(pair) for r in rows for pair in r["edit_lookup_ns"][op])
        yield info


def report(dest, out):
    rows = list(summarize(dest))
    writer = csv.DictWriter(out, fieldnames=rows[0].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--jar", type=Path, help="Omit to summarize existing measurements")
    args = parser.parse_args()
    if args.jar:
        args.output.mkdir(parents=True, exist_ok=True)
        collect(args.output, args.jar)
        with (args.output / "summary.csv").open("w", newline="") as out:
            report(args.output, out)
    else:
        report(args.output, sys.stdout)
