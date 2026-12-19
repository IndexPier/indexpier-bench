"""Pair exact high-frequency columns with shared or per-folder Bloom columns."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import platform
import random
import sys
from tempfile import TemporaryDirectory

from bloom_audit import false_positives, token_block
from bloom_seeds import summarize
from bloom_sweep import query_mix
from frequency_index import FrequencyIndex, decode_header, layout, sample_terms
from group_bench import GroupIndex, measure
from indexpier_bench import ALL, BLOOM_BYTES, FOLDERS, folder_prefix, make_corpus


def audit(paths, seed, n, ids):
    terms = sample_terms(paths)
    if any(token.startswith(b"key") for token in terms):
        raise RuntimeError("audit expects only rare ID queries")
    budget = n * FOLDERS * BLOOM_BYTES
    meta = layout(paths, terms, budget, 6, None)
    width, _, _, frequent = decode_header(meta)
    configs = {(prefix, k): [0]*(2*n) for prefix in (None, 0) for k in (2, 4, 6, 9)}
    rng = random.Random(seed)
    for folder in ALL:
        rows = token_block(rng, n, 1)
        rare = {key: mask for key, mask in rows.items() if key not in frequent}
        for (prefix, k), counts in configs.items():
            current = false_positives(rare, n, width, k, folder_prefix(prefix, folder))
            for i, count in enumerate(current):
                counts[i] += count
    return dict(width=width, dedicated=len(terms), dictionary_bytes=len(meta),
                audits=[dict(mapping=s, probes=k, trace_fp=[counts[i] for i in ids],
                             **summarize(counts, n)) for (s, k), counts in configs.items()])


def bench(seed, n, trials):
    steps, _ = query_mix(seed, n)
    ids = [number for _, number in steps]
    order = random.Random(seed)
    stress = [i for i in [8647, 6210, 1066] if i < 2*n]
    jobs = [("bloom", None), ("bloom", 0), ("frequency", None), ("frequency", 0)]
    runs = []
    with TemporaryDirectory() as tmp:
        paths, size, _ = make_corpus(Path(tmp), seed, n)
        report = audit(paths, seed, n, ids)
        print(f"Audit complete, {report['dedicated']} exact columns", file=sys.stderr, flush=True)
        for trial in range(1, trials + 1):
            order.shuffle(jobs)
            for config, mapping in jobs:
                with TemporaryDirectory() as d:
                    index = (FrequencyIndex(Path(d), paths, mapping) if config == "frequency"
                             else GroupIndex(Path(d), paths, n, mapping))
                    with closing(index):
                        row = measure(index, ids, stress, n)
                    if row["index_bytes"] > n*FOLDERS*BLOOM_BYTES:
                        raise RuntimeError("index exceeded budget")
                    if config == "frequency":
                        expected = next(a for a in report["audits"]
                                        if a["mapping"] == mapping and a["probes"] == 6)
                        if list(row["fp_per_query"]) != expected["trace_fp"]:
                            raise RuntimeError("audit disagrees with trace")
                runs.append(dict(trial=trial, config=config, mapping=mapping, **row))
                print(f"{trial} {config} {mapping} {row['search_ms']:.2f} ms", file=sys.stderr, flush=True)
    return dict(seed=seed, files=FOLDERS*n, folders=FOLDERS, trials=trials, probes=6,
                sample_size=256, threshold=0.25, term_limit=48, budget=n*FOLDERS*BLOOM_BYTES,
                corpus_bytes=size, query_ids=ids, stress_ids=stress, audit_ids=2*n,
                negative_pairs=FOLDERS*n*(2*n-1), checked_queries=len(ids)*len(runs),
                checked_replays=len(stress)*len(runs), python=platform.python_version(),
                arch=platform.machine(), os=platform.system(), runs=runs, **report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=20261219)
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("at least one trial is required")
    print(json.dumps(bench(args.seed, 5000, args.trials), indent=2))
