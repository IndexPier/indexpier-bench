"""Count false positives for subfolder mappings without measuring latency."""

import argparse
import json
import random
import sys

from bloom_audit import false_positives, token_block
from bloom_seeds import PROBES, summarize
from bloom_sweep import query_mix
from indexpier_bench import ALL, BLOOM_BYTES, FOLDERS, folder_prefix

SIZES = (5000, 1000, 500, 100)
SEEDS = tuple(range(5))


def group_prefix(seed, folder, ordinal):
    # Keep the first group identical to the earlier per-folder mapping.
    return folder_prefix(seed, folder + ordinal * FOLDERS)


def groups(n, size):
    for j, start in enumerate(range(0, n, size)):
        yield j, start, min(size, n - start)


def audit(n, seed, sizes=SIZES, mappings=SEEDS):
    rng = random.Random(seed)
    totals = {(size, s): [0] * (2 * n) for size in sizes for s in mappings}
    for folder in ALL:
        rows = token_block(rng, n, 1)
        for size in sizes:
            for ordinal, start, length in groups(n, size):
                bits = (1 << length) - 1
                subset = {key: docs for key, ids in rows.items() if (docs := (ids >> start) & bits)}
                for s in mappings:
                    counts = false_positives(subset, n, BLOOM_BYTES, PROBES,
                                             group_prefix(s, folder, ordinal))
                    dest = totals[size, s]
                    totals[size, s] = [a + b for a, b in zip(dest, counts)]
        print(f"Audited {folder + 1}/{FOLDERS} folders", file=sys.stderr, flush=True)
    return totals


def report(n, seed, sizes=SIZES, mappings=SEEDS):
    totals = audit(n, seed, sizes, mappings)
    steps, _ = query_mix(seed, n)
    ids = [number for _, number in steps]
    stats = {config: summarize(counts, n) for config, counts in totals.items()}
    stress = sorted({stats[size, 0]["worst_id"] for size in sizes})
    records = []
    for (size, s), values in stats.items():
        counts = totals[size, s]
        extra = {}
        if s == 0:
            extra = dict(trace_fp=[counts[i] for i in ids], stress_fp=[counts[i] for i in stress])
        records.append(dict(group_size=size, mapping=s, **values, **extra))
    return dict(files=n * FOLDERS, folders=FOLDERS, seed=seed, width=BLOOM_BYTES,
                probes=PROBES, audit_ids=2 * n, negative_pairs=FOLDERS * n * (2*n - 1),
                query_ids=ids, stress_ids=stress, audits=records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=20261219)
    args = parser.parse_args()
    print(json.dumps(report(5000, args.seed), indent=2))
