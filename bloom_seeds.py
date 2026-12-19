"""Compare shared and per-folder Bloom mappings on the same bit-sliced files."""

import argparse
from contextlib import closing
import json
from math import ceil
from pathlib import Path
import platform
import random
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from bloom_audit import false_positives, token_block, token_documents
from bloom_sweep import query_mix
from indexpier_bench import (
    ALL, BLOOM_BYTES, FOLDERS, QUERIES, FolderIndexes, folder_prefix, make_corpus,
)

PROBES = 6
PRIMARY = (None, 0)
MAPPINGS = (*PRIMARY, 1, 2, 3, 4)


def audit_seeds(seed, n):
    """Replay the corpus once, reusing each folder's postings across mappings."""
    rng = random.Random(seed)
    totals = {s: [0] * (2 * n) for s in MAPPINGS}
    primary_folders = []
    for folder in ALL:
        rows = token_block(rng, n, 1)
        for s in MAPPINGS:
            counts = false_positives(rows, n, BLOOM_BYTES, PROBES, folder_prefix(s, folder))
            totals[s] = [a + b for a, b in zip(totals[s], counts)]
            if s == 0:
                primary_folders.append(counts)
    return totals, primary_folders


def summarize(counts, n):
    # A present ID has exactly one true match per folder.
    rates = [c / (FOLDERS * (n - int(i < n))) for i, c in enumerate(counts)]
    worst = max(range(len(rates)), key=rates.__getitem__)
    return dict(false_positives=sum(counts),
                mean_rate=sum(counts) / (FOLDERS * n * (2 * n - 1)),
                p999_rate=sorted(rates)[ceil(0.999 * len(rates)) - 1],
                worst_rate=rates[worst], worst_id=worst, worst_fp=counts[worst],
                above_5_percent=sum(r > 0.05 for r in rates),
                above_half=sum(r > 0.5 for r in rates))


def shared_controls(seed, n):
    """Use each seed's folder-zero mapping everywhere to isolate seed choice."""
    rows = token_documents(seed, n)
    controls = []
    for s in MAPPINGS[1:]:
        counts = false_positives(rows, n, BLOOM_BYTES, PROBES, folder_prefix(s, 0))
        controls.append(dict(mapping=s, **summarize(counts, n)))
    return controls


def check_query(store, number, n, counts):
    before = store.false_positives
    start = perf_counter()
    matches = store.search(ALL, number, "sliced")
    expected = [(i, number) for i in ALL] if number < n else []
    if matches != expected:
        raise RuntimeError(f"Incorrect matches for key {number}")
    ms = (perf_counter() - start) * 1000
    fp = store.false_positives - before
    if fp != counts[number]:
        raise RuntimeError(f"Candidate count disagrees with audit for key {number}")
    return ms, fp


def measure(paths, mapping, ids, stress_ids, counts):
    n = len(paths[0])
    with TemporaryDirectory() as tmp, closing(FolderIndexes(
            Path(tmp), paths, width=BLOOM_BYTES, probes=PROBES, folder_seed=mapping)) as store:
        start = perf_counter()
        for folder in ALL:
            store.build_bloom(folder, "sliced")
        build_ms = (perf_counter() - start) * 1000
        times = []
        for number in ids:
            elapsed, _ = check_query(store, number, n, counts)
            times.append(elapsed)
        total_ms = (perf_counter() - start) * 1000
        scans = store.scanned
        stress = []
        for number in stress_ids:
            elapsed, fp = check_query(store, number, n, counts)
            stress.append(dict(query_id=number, ms=elapsed, false_positives=fp))
        return dict(mapping=mapping, index_bytes=store.peak_bytes, build_ms=build_ms,
                    search_ms=sum(times), total_ms=total_ms, scans=scans,
                    p95_ms=sorted(times)[ceil(.95 * len(times)) - 1],
                    max_ms=max(times), query_ms=times, stress=stress)


def experiment(n, seed, trials):
    counts, folders = audit_seeds(seed, n)
    audits = {s: summarize(v, n) for s, v in counts.items()}
    audits[0]["worst_fp_by_folder"] = [c[audits[0]["worst_id"]] for c in folders]
    # Select the two worst-rate queries only for the separate stress replay.
    stress_ids = list(dict.fromkeys(audits[s]["worst_id"] for s in PRIMARY))
    steps, _ = query_mix(seed, n)
    ids = [i for _, i in steps]
    print(f"Audit finished. Stress replay IDs {stress_ids}", file=sys.stderr, flush=True)
    runs = []
    with TemporaryDirectory() as tmp:
        paths, size, _ = make_corpus(Path(tmp), seed, n)
        for trial in range(trials):
            order = PRIMARY if trial % 2 == 0 else PRIMARY[::-1]
            for s in order:
                result = measure(paths, s, ids, stress_ids, counts[s])
                runs.append(dict(trial=trial + 1, **result))
                print(f"Trial {trial + 1}/{trials}  mapping={s}  "
                      f"search={result['search_ms']:.1f} ms", file=sys.stderr, flush=True)
    return dict(seed=seed, trials=trials, python=platform.python_version(),
                os=platform.system(), arch=platform.machine(), files=n * FOLDERS,
                folders=FOLDERS, corpus_bytes=size, width=BLOOM_BYTES, probes=PROBES,
                audit_ids=2 * n, negative_pairs=FOLDERS * n * (2 * n - 1),
                audits=[dict(mapping=s, **stats) for s, stats in audits.items()],
                query_ids=ids, stress_ids=stress_ids, checked_queries=len(runs) * len(ids),
                checked_replays=len(runs) * len(stress_ids), runs=runs,
                shared_controls=shared_controls(seed, n))


def display(report):
    print("mapping   mean FP      p99.9      worst   worst ID   IDs above 5%")
    for row in report["audits"]:
        name = "shared" if row["mapping"] is None else str(row["mapping"])
        print(f"{name:<7} {row['mean_rate']:9.5%} {row['p999_rate']:10.4%} "
              f"{row['worst_rate']:10.4%} {row['worst_id']:9} {row['above_5_percent']:14}")
    print("Worst FP with each seed shared across all folders:",
          ", ".join(f"{r['mapping']}={r['worst_rate']:.4%}" for r in report["shared_controls"]))
    print("mapping    build ms   search ms    P95 ms     scans    index bytes")
    for s in PRIMARY:
        name = "shared" if s is None else str(s)
        rows = [r for r in report["runs"] if r["mapping"] == s]
        build, search, p95 = (median(r[k] for r in rows)
                              for k in ("build_ms", "search_ms", "p95_ms"))
        print(f"{name:<8} {build:10.1f} {search:11.2f} {p95:9.3f} "
              f"{rows[0]['scans']:9} {rows[0]['index_bytes']:14}")
        for i, number in enumerate(report["stress_ids"]):
            latency = median(r["stress"][i]["ms"] for r in rows)
            print(f"  key{number:03}  FP={rows[0]['stress'][i]['false_positives']}  "
                  f"{latency:.3f} ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files-per-folder", type=int, default=5000)
    parser.add_argument("--seed", type=int, default=20261219, help="Corpus and query seed")
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--json", action="store_true")
    opts = parser.parse_args()
    if opts.files_per_folder < QUERIES or opts.trials < 1:
        parser.error(f"pass at least {QUERIES} files per folder and one trial")
    result = experiment(opts.files_per_folder, opts.seed, opts.trials)
    if opts.json:
        print(json.dumps(result, indent=2))
    else:
        display(result)
