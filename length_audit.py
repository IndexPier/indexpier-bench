"""Measure false candidates by distinct-term count at a fixed total byte budget."""

import argparse
from itertools import chain
import json
from math import ceil, exp, log, sqrt
from pathlib import Path
from struct import Struct
import sys
from tempfile import TemporaryDirectory

from indexpier_bench import FOLDERS, bloom_mask, set_bits, sliced_data
from korquad_bench import OFFICIAL, official, prepare

POLICIES = ("uniform6", "uniform", "sqrt", "linear")
HEADER = Struct("<4sIH")
SECTION = Struct("<IHB")


def dimensions(groups, lengths, remaining, policy):
    """Round requested byte widths down, then apportion spare bytes by remainder."""
    if policy not in POLICIES:
        raise ValueError(policy)
    means = [sum(lengths[j] for j in ids)/len(ids) for ids in groups]
    costs = [8*ceil(len(ids)/8) for ids in groups]
    positive = [max(1.0, n) for n in means]
    weights = (positive if policy == "linear" else [sqrt(n) for n in positive]
               if policy == "sqrt" else [1]*len(means))
    ratio = remaining / sum(c*w for c, w in zip(costs, weights))
    widths = [max(1, int(w*ratio)) for w in weights]
    spare = remaining - sum(c*w for c, w in zip(costs, widths))
    if spare < 0:
        raise ValueError("insufficient signature budget")
    order = sorted(range(len(groups)), key=lambda i: widths[i] - weights[i]*ratio)
    for i in order:
        if costs[i] <= spare:
            widths[i] += 1
            spare -= costs[i]
    probes = [6 if policy == "uniform6" else min(12, max(1, round(8*w*log(2)/n)))
              for w, n in zip(widths, positive)]
    return list(zip(widths, probes))


def sections(lengths, budget, policy, count=FOLDERS):
    n = len(lengths)
    if min(n, count) < 1:
        raise ValueError("at least one document and one section required")
    count = min(n, count)
    order = sorted(range(n), key=lengths.__getitem__)
    groups = [order[j*n//count:(j+1)*n//count] for j in range(count)]
    docid = Struct("<H" if n <= 65536 else "<I")
    remaining = budget - HEADER.size - count*SECTION.size - n*docid.size
    sizes = dimensions(groups, lengths, remaining, policy)
    return list(zip(groups, sizes)), docid


def pack(docs, lengths, budget, policy):
    """Store every ID permutation byte in the image. Audit uses the serialized form."""
    plans, docid = sections(lengths, budget, policy)
    data = bytearray(HEADER.pack(b"IPB1", len(docs), len(plans)))
    for ids, (width, k) in plans:
        data += SECTION.pack(len(ids), width, k)
        for doc in ids:
            data += docid.pack(doc)
        data += sliced_data([docs[i] for i in ids], width, k)
    if len(data) > budget:
        raise RuntimeError("budget exceeded")
    return data


def unpack(data):
    magic, n, count = HEADER.unpack_from(data)
    if magic != b"IPB1":
        raise ValueError("not a banded index")
    docid = Struct("<H" if n <= 65536 else "<I")
    pos = HEADER.size
    bands = []
    for _ in range(count):
        size, width, k = SECTION.unpack_from(data, pos)
        pos += SECTION.size
        ids = [docid.unpack_from(data, pos+i*docid.size)[0] for i in range(size)]
        pos += size*docid.size
        stride = ceil(size/8)
        bands.append((ids, width, k, stride, pos))
        pos += stride*width*8
    if len(data) != pos or sorted(i for band in bands for i in band[0]) != list(range(n)):
        raise ValueError("incorrect image size or document permutation")
    return bands


def matches(data, band, token):
    _, width, k, stride, pos = band
    found = -1
    for col in set_bits(bloom_mask(token, width, k)):
        start = pos+col*stride
        found &= int.from_bytes(data[start:start+stride], "little")
        if not found:
            return 0
    return found


def inspect(data, queries, lengths):
    totals = [0]*len(queries)
    summaries = []
    for ids, width, k, stride, pos in unpack(data):
        band = (ids, width, k, stride, pos)
        counts = [lengths[i] for i in ids]
        truth = {doc: j for j, doc in enumerate(ids)}
        false = negatives = 0
        for i, (token, _, expected) in enumerate(queries):
            mask = matches(data, band, token)
            actual = sum(1 << truth[doc] for doc in expected if doc in truth)
            if actual & ~mask:
                raise RuntimeError("false negative")
            fp = (mask & ~actual).bit_count()
            totals[i] += fp
            false += fp
            negatives += len(ids) - actual.bit_count()
        predicted = sum((1-exp(-k*t/(8*width)))**k for t in counts)/len(ids)
        summaries.append(dict(files=len(ids), min_terms=min(counts), max_terms=max(counts),
                              mean_terms=sum(counts)/len(ids), width=width, probes=k,
                              predicted_rate=predicted, fp=false, negatives=negatives,
                              observed_rate=false/negatives if negatives else None))
    rates = [f/(len(lengths)-len(q[2])) for f, q in zip(totals, queries)
             if len(q[2]) < len(lengths)]
    return dict(index_bytes=len(data), bands=summaries, fp_per_query=totals,
                false_positives=sum(totals), worst_fp=max(totals), worst_rate=max(rates, default=0),
                p95_fp=sorted(totals)[ceil(.95*len(totals))-1])


def audit(source, split, seed):
    with TemporaryDirectory() as d:
        paths, queries, meta = prepare(official(source, split), Path(d), seed)
        docs = list(chain.from_iterable(paths))
        lengths = [len(set(path.read_bytes().split())) for path in docs]
        runs = []
        for b in (64, 128):
            for policy in POLICIES:
                data = pack(docs, lengths, b*len(docs), policy)
                stats = inspect(data, queries, lengths)
                runs.append(dict(policy=policy, budget_per_doc=b, **stats))
                print(b, policy, stats["false_positives"], file=sys.stderr, flush=True)
        return dict(**meta, split=split, input_sha256=OFFICIAL[split], seed=seed, files=len(docs),
                    queries=len(queries), negatives=sum(len(docs)-len(q[2]) for q in queries),
                    labels=[label for _, label, _ in queries], hits=[len(q[2]) for q in queries],
                    runs=runs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=tuple(OFFICIAL))
    parser.add_argument("source", type=Path)
    parser.add_argument("--seed", type=int, default=20261219)
    args = parser.parse_args()
    print(json.dumps(audit(args.source, args.split, args.seed), indent=2))
