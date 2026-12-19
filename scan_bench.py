"""Same exact-token queries with no index, a RAM scan and three disk indexes."""

import argparse
from collections import Counter
from itertools import chain
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from korquad_bench import OFFICIAL, korean_engine, official, prepare
from search_bench import compare


class Scan:
    def __init__(self, paths, memory):
        self.paths = paths
        self.memory = memory
        self.index_bytes = 0
        self.docs = None

    def build(self):
        self.docs = [p.read_bytes() for p in chain.from_iterable(self.paths)] if self.memory else None
        self.stats = dict(resident_text_bytes=sum(map(len, self.docs or ())),
                          files_read_per_query=0 if self.memory else sum(map(len, self.paths)))

    def open(self):
        pass  # No disk index to reopen. The RAM scan retains its complete input.

    def lookup(self, token):
        needle = b" " + token + b" "
        if self.memory:
            return [i for i, doc in enumerate(self.docs) if needle in doc]
        return [i for i, path in enumerate(chain.from_iterable(self.paths))
                if needle in path.read_bytes()]

    def close(self):
        pass


def factory(name, root, paths):
    if name in ("file-scan", "ram-scan"):
        return Scan(paths, name == "ram-scan")
    return korean_engine(name, root, paths)


def bench(source, seed, trials):
    with TemporaryDirectory() as d:
        paths, questions, meta = prepare(official(source, "train"), Path(d), seed)
        seen, trace = Counter(), []
        for query in questions:
            if seen[query[1]] < 12:
                trace.append(query)
                seen[query[1]] += 1
        meta.update(corpus="KorQuAD-1.0-train", input_sha256=OFFICIAL["train"])
        configs = ("file-scan", "ram-scan", "gaps", "front64", "fts-ids")
        result = compare(paths, trace, configs, trials, seed, meta, factory)
        for row in result["runs"]:
            if row["config"] == "file-scan":
                for step in ("first", "repeat"):
                    row[step]["source_reads"] = len(trace)*result["files"]
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--seed", type=int, default=20261219)
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("at least one trial is required")
    print(json.dumps(bench(args.source, args.seed, args.trials), indent=2))
