"""Check Bloom candidates over every present ID and an equal number of absent IDs.

This is an untimed cross-check. Each bit in an integer represents a document.
A column contains every document whose filter would have that position set.
"""

import argparse
import json
from pathlib import Path
import random

from bloom_sweep import GRID
from indexpier_bench import BLOOM_POLICIES, FOLDERS, bloom_mask, document_bytes


def token_documents(seed, files_per_folder):
    return token_block(random.Random(seed), files_per_folder, FOLDERS)


def token_block(rng, files_per_folder, folders):
    rows = {}
    byte_count = (folders * files_per_folder + 7) // 8
    for doc in range(folders * files_per_folder):
        content = document_bytes(rng, doc % files_per_folder)
        offset, bit = divmod(doc, 8)
        for token in set(content.split()):
            if token not in rows:
                rows[token] = bytearray(byte_count)
            rows[token][offset] |= 1 << bit
    return {word: int.from_bytes(ids, "little") for word, ids in rows.items()}


def positions(token, width, probes):
    bits = bloom_mask(token, width, probes)
    while bits:
        low = bits & -bits
        yield low.bit_length() - 1
        bits ^= low


def false_positives(rows, files_per_folder, width, probes, prefix=b""):
    columns = [0] * (width * 8)
    for token, docs in rows.items():
        for bit in positions(prefix + token, width, probes):
            columns[bit] |= docs
    counts = []
    for number in range(2 * files_per_folder):
        token = f"key{number:03}".encode()
        candidates = -1
        for bit in positions(prefix + token, width, probes):
            candidates &= columns[bit]
        truth = rows.get(token, 0)
        if candidates & truth != truth:
            raise RuntimeError(f"False negative for {token!r}")
        counts.append(candidates.bit_count() - truth.bit_count())
    return counts


def audit(report):
    n = report["files"] // FOLDERS
    rows = token_documents(report["seed"], n)
    negatives = report["files"] * (2 * n - 1)
    results = []
    layout = report.get("layout")
    for width, probes in ([layout] if layout else GRID):
        name = f"{width}B/{probes}"
        counts = false_positives(rows, n, width, probes)
        sample = [counts[i] for i in report["query_ids"]]
        for policy in (BLOOM_POLICIES if layout else (name,)):
            trials = [r for r in report["runs"] if r["config"] == policy]
            if len(trials) != report["trials"] or any(r["fp_per_query"] != sample for r in trials):
                raise RuntimeError(f"Candidate counts disagree with timed runs for {policy}")
        results.append(dict(config=name, false_positives=sum(counts),
                            false_positive_rate=sum(counts) / negatives,
                            worst_id=counts.index(max(counts)), worst_fp=max(counts),
                            above_half=sum(c > report["files"] // 2 for c in counts)))
    return dict(seed=report["seed"], files=report["files"], ids=2*n,
                negative_pairs_per_config=negatives, results=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="JSON output from bloom_sweep")
    args = parser.parse_args()
    print(json.dumps(audit(json.loads(args.report.read_text())), indent=2))
