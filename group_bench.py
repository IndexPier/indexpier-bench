"""Benchmark subfolder Bloom mappings, including unaligned group boundaries."""

import argparse
from contextlib import closing
import json
from math import ceil
from mmap import ACCESS_READ, mmap
from pathlib import Path
import platform
import random
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, process_time

from group_audit import group_prefix, groups
from indexpier_bench import (
    ALL, BLOOM_BYTES, FOLDERS, bloom_mask, make_corpus, set_bits, sliced_data,
)


def encode_folder(docs, size, mapping, folder, width, probes):
    """One contiguous bit plane per position. Pad only at the end of the folder."""
    if size >= len(docs):
        return sliced_data(docs, width, probes, group_prefix(mapping, folder, 0))
    columns = [0] * (8 * width)
    for ordinal, start, length in groups(len(docs), size):
        prefix = group_prefix(mapping, folder, ordinal)
        data = sliced_data(docs[start:start+length], width, probes, prefix)
        stride = (length + 7) // 8
        for col in range(len(columns)):
            seg = data[col*stride:(col+1)*stride]
            columns[col] |= int.from_bytes(seg, "little") << start
    stride = (len(docs) + 7) // 8
    return b"".join(bits.to_bytes(stride, "little") for bits in columns)


class GroupIndex:
    def __init__(self, root, paths, size, mapping, width=BLOOM_BYTES, probes=6):
        if size < 1:
            raise ValueError("group size must be positive")
        self.root = root
        self.paths = paths
        self.size = size
        self.mapping = mapping
        self.width = width
        self.probes = probes
        self.maps = {}
        self.spans = {}
        self.index_bytes = 0

    def build(self):
        for folder, docs in enumerate(self.paths):
            data = encode_folder(docs, self.size, self.mapping, folder, self.width, self.probes)
            path = self.root / f"{folder}.bits"
            self.index_bytes += path.write_bytes(data)
            if data:
                with path.open("rb") as source:
                    self.maps[folder] = mmap(source.fileno(), 0, access=ACCESS_READ)
            self.spans[folder] = [
                (group_prefix(self.mapping, folder, ordinal), start, start//8,
                 (start + length + 7)//8, (1 << length) - 1)
                for ordinal, start, length in groups(len(docs), self.size)
            ]

    def candidates(self, folder, token):
        stride = (len(self.paths[folder]) + 7) // 8
        if not stride:
            return
        data = self.maps[folder]
        for prefix, start, lower, upper, valid in self.spans[folder]:
            mask = bloom_mask(prefix + token, self.width, self.probes)
            found = valid
            for col in set_bits(mask):
                base = col * stride
                column = int.from_bytes(data[base+lower:base+upper], "little")
                found &= column >> (start % 8)
                if not found:
                    break
            for local in set_bits(found):
                yield start + local

    def close(self):
        for mapping in self.maps.values():
            mapping.close()


def verify(index, number, n):
    token = f"key{number:03}".encode()
    needle = b" " + token + b" "
    count = 0
    hits = []
    start = perf_counter()
    for folder in ALL:
        docs = index.paths[folder]
        for j in index.candidates(folder, token):
            count += 1
            if needle in docs[j].read_bytes():
                hits.append((folder, j))
    if hits != ([(i, number) for i in ALL] if number < n else []):
        raise RuntimeError(f"Wrong final results for key {number}")
    return (perf_counter() - start)*1000, count - len(hits)


def measure(index, ids, stress_ids, n):
    cpu = process_time()
    start = perf_counter()
    index.build()
    setup = perf_counter() - start
    trace = [verify(index, number, n) for number in ids]
    total = perf_counter() - start
    cpu_ms = (process_time() - cpu)*1000
    times, counts = zip(*trace)
    replays = []
    for number in stress_ids:
        ms, fp = verify(index, number, n)
        replays.append(dict(query_id=number, ms=ms, fp=fp))
    return dict(index_bytes=index.index_bytes, build_ms=setup*1000,
                search_ms=sum(times), total_ms=total*1000, cpu_ms=cpu_ms,
                p95_ms=sorted(times)[ceil(.95*len(times))-1], max_ms=max(times),
                query_ms=times, false_positives=sum(counts), fp_per_query=counts,
                stress=replays)


def bench(report, trials):
    n = report["files"] // FOLDERS
    ids = report["query_ids"]
    stress_ids = report["stress_ids"]
    configs = {a["group_size"]: a for a in report["audits"] if a["mapping"] == 0}
    runs = []
    order = random.Random(report["seed"])
    with TemporaryDirectory() as tmp:
        paths, size, _ = make_corpus(Path(tmp), report["seed"], n)
        for trial in range(1, trials + 1):
            jobs = list(configs)
            order.shuffle(jobs)
            for group_size in jobs:
                with TemporaryDirectory() as d, closing(GroupIndex(
                        Path(d), paths, group_size, 0, report["width"], report["probes"])) as index:
                    row = measure(index, ids, stress_ids, n)
                expected = configs[group_size]
                if (list(row["fp_per_query"]) != expected["trace_fp"]
                        or [v["fp"] for v in row["stress"]] != expected["stress_fp"]):
                    raise RuntimeError(f"False-positive counts disagree for group size {group_size}")
                runs.append(dict(trial=trial, group_size=group_size, **row))
                print(f"Trial {trial}  size {group_size}  search {row['search_ms']:.1f} ms",
                      file=sys.stderr, flush=True)
    return dict(seed=report["seed"], files=report["files"], folders=FOLDERS, mapping=0,
                trials=trials, corpus_bytes=size, query_ids=ids, stress_ids=stress_ids,
                python=platform.python_version(), arch=platform.machine(), os=platform.system(),
                checked_queries=len(runs) * len(ids), checked_replays=len(runs)*len(stress_ids),
                runs=runs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit", type=Path, help="JSON output of python -m group_audit")
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("at least one trial is required")
    print(json.dumps(bench(json.loads(args.audit.read_text()), args.trials), indent=2))
