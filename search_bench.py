"""Measure construction, reopening and two identical passes of exact ID retrieval."""

import argparse
from contextlib import closing
import json
from math import ceil
from pathlib import Path
import platform
import random
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns

from bloom_sweep import query_mix
from exact_index import FtsIndex, PackedIndex
from frequency_index import FrequencyIndex
from indexpier_bench import ALL, make_corpus

SYNTHETIC = ("frequency", "gaps", "adaptive", "fts-full", "fts-ids")


def engine(name, root, paths):
    if name in ("gaps", "adaptive"):
        return PackedIndex(root, paths, name == "adaptive")
    if name in ("fts-full", "fts-ids"):
        return FtsIndex(root, paths, name == "fts-ids")
    if name == "frequency":
        return FrequencyIndex(root, paths)
    raise ValueError(name)


def verified_lookup(index, token):
    """Return exact global IDs, charging every candidate read to the filter."""
    hits = []
    reads = start = 0
    needle = b" " + token + b" "
    exact = token in index.dedicated
    for i, docs in enumerate(index.paths):
        for doc in index.candidates(i, token):
            if not exact:
                reads += 1
                if needle not in docs[doc].read_bytes():
                    continue
            hits.append(start+doc)
        start += len(docs)
    return hits, reads


def replay(index, queries):
    times, reads, fp = [], [], []
    approximate = isinstance(index, FrequencyIndex)
    check_candidates = getattr(index, "lookup_with_reads", None)
    for i, (token, _, expected) in enumerate(queries):
        start = perf_counter_ns()
        if approximate:
            hits, read = verified_lookup(index, token)
        elif check_candidates is not None:
            hits, read = check_candidates(token)
        else:
            hits, read = index.lookup(token), 0
        times.append(perf_counter_ns() - start)
        if hits != expected:
            raise RuntimeError(f"incorrect IDs for query {i}, got {len(hits)} vs {len(expected)}")
        reads.append(read)
        fp.append(read-len(hits) if read else 0)
    ordered = sorted(times)
    return dict(query_ns=times, total_ns=sum(times), p50_ns=ordered[ceil(.50*len(times))-1],
                p95_ns=ordered[ceil(.95*len(times))-1], max_ns=ordered[-1],
                source_reads=sum(reads), false_positives=sum(fp), fp_per_query=fp)


def measure(index, queries):
    cpu = process_time_ns()
    start = perf_counter_ns()
    index.build()
    index.close()
    build_ns = perf_counter_ns() - start
    start = perf_counter_ns()
    index.open()
    open_ns = perf_counter_ns() - start
    first = replay(index, queries)
    repeat = replay(index, queries)
    cpu_ns = process_time_ns() - cpu
    if isinstance(index, FrequencyIndex):
        details = dict(width=index.width, probes=index.probes,
                       dedicated=len(index.dedicated), dictionary_bytes=index.meta_bytes)
    else:
        details = index.stats
    return dict(index_bytes=index.index_bytes, details=details, cpu_ns=cpu_ns,
                build_ns=build_ns, open_ns=open_ns, first=first, repeat=repeat)


def compare(paths, queries, configs, trials, seed, meta, factory=engine):
    order = random.Random(seed)
    runs = []
    for trial in range(1, trials+1):
        # Restart from a fixed ordering before each deterministic shuffle.
        jobs = list(configs)
        order.shuffle(jobs)
        for name in jobs:
            with TemporaryDirectory() as tmp, closing(factory(name, Path(tmp), paths)) as idx:
                row = measure(idx, queries)
            runs.append(dict(trial=trial, config=name, **row))
            print(f"{trial} {name}  {row['index_bytes']} bytes  "
                  f"P95 {row['first']['p95_ns']/1e6:.4f} / {row['repeat']['p95_ns']/1e6:.4f} ms",
                  file=sys.stderr, flush=True)
    return dict(**meta, seed=seed, trials=trials, files=sum(map(len, paths)), folders=len(paths),
                configs=configs, python=platform.python_version(), sqlite=sqlite3.sqlite_version,
                os=platform.system(), arch=platform.machine(), checked_queries=len(runs)*len(queries)*2,
                labels=[label for _, label, _ in queries],
                hits=[len(truth) for _, _, truth in queries], runs=runs)


def synthetic(seed, trials, n=5000):
    steps, _ = query_mix(seed, n)
    ids = [number for _, number in steps]
    queries = [(f"key{i:03}".encode(), "present" if i < n else "absent",
                [folder*n+i for folder in ALL] if i < n else []) for i in ids]
    with TemporaryDirectory() as tmp:
        paths, size, _ = make_corpus(Path(tmp), seed, n)
        return compare(paths, queries, SYNTHETIC, trials, seed,
                       dict(corpus="synthetic", corpus_bytes=size, query_ids=ids))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=20261219)
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("at least one trial is required")
    print(json.dumps(synthetic(args.seed, args.trials), indent=2))
