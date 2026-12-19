"""Time source verification for combinations fixed by the train-only length audit."""

import argparse
from itertools import chain
import json
from mmap import ACCESS_READ, mmap
from pathlib import Path
from tempfile import TemporaryDirectory

from indexpier_bench import set_bits
from korquad_bench import OFFICIAL, official, prepare
from length_audit import matches, pack, unpack
from search_bench import compare

CHOSEN = ("64-uniform6", "64-sqrt", "128-uniform6", "128-linear")


class BandedIndex:
    def __init__(self, name, root, paths):
        amount, self.policy = name.split("-")
        self.docs = list(chain.from_iterable(paths))
        self.path = root / "bands"
        self.budget = int(amount)*len(self.docs)
        self.data = None

    def build(self):
        lengths = [len(set(doc.read_bytes().split())) for doc in self.docs]
        self.index_bytes = self.path.write_bytes(pack(self.docs, lengths, self.budget, self.policy))
        self.stats = dict(policy=self.policy, budget=self.budget)

    def open(self):
        self.close()
        with self.path.open("rb") as source:
            self.data = mmap(source.fileno(), 0, access=ACCESS_READ)
        self.bands = unpack(self.data)

    def lookup_with_reads(self, token):
        candidates = []
        for band in self.bands:
            mask = matches(self.data, band, token)
            candidates.extend(band[0][i] for i in set_bits(mask))
        needle = b" " + token + b" "
        hits = [i for i in candidates if needle in self.docs[i].read_bytes()]
        return sorted(hits), len(candidates)

    def close(self):
        if self.data is not None:
            self.data.close()
            self.data = None


def bench(source, split, report, trials):
    if report["split"] != split or report["input_sha256"] != OFFICIAL[split]:
        raise ValueError("wrong audit file")
    with TemporaryDirectory() as d:
        seed = report["seed"]
        paths, queries, meta = prepare(official(source, split), Path(d), seed)
        meta.update(corpus=f"KorQuAD-1.0-{split}", input_sha256=OFFICIAL[split])
        results = compare(paths, queries, CHOSEN, trials, seed, meta, BandedIndex)
    audits = {f"{r['budget_per_doc']}-{r['policy']}": r for r in report["runs"]}
    for row in results["runs"]:
        expected = audits[row["config"]]
        if (row["index_bytes"] != expected["index_bytes"]
                or any(row[p]["fp_per_query"] != expected["fp_per_query"] for p in ("first", "repeat"))):
            raise RuntimeError("candidate counts or index size disagree with audit")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=tuple(OFFICIAL))
    parser.add_argument("source", type=Path)
    parser.add_argument("audit", type=Path)
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("at least one trial is required")
    print(json.dumps(bench(args.source, args.split, json.loads(args.audit.read_text()), args.trials),
                     separators=(",", ":")))
