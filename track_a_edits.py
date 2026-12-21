"""Interleave committed marker swaps across three independently built trees."""

import argparse
from contextlib import ExitStack, closing
from functools import partial
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory

COUNT = 128
# Each version runs first, second and third once per swap direction.
ORDERS = ("mdu", "udm", "dum", "mud", "umd", "dmu")


def worker(name, folder):
    # Import the version under test from this worker's working directory.
    sys.path.insert(0, str(Path.cwd()))
    from live_bench import check_marker, corpus, marks, timed_edit
    from live_index import LiveIndex

    docs, queries, _, hashes = corpus(name, folder)
    changes = marks(docs, COUNT)
    marked = docs.copy()
    for i, old, _ in changes:
        marked[i] += " " + old

    def digest():
        h = sha256()
        for q in queries:
            h.update(repr(index.rank(q, 11 if name == "fiqa" else 7)).encode())
            h.update(b"\n")
        return h.hexdigest()

    with TemporaryDirectory() as tmp, closing(LiveIndex(tmp)) as index:
        index.build(marked, codec="zstd")
        if index._db.execute("PRAGMA synchronous").fetchone() != (2,):
            raise RuntimeError("expected synchronous=FULL")
        print(json.dumps(dict(input_sha256=hashes, queries=len(queries))), flush=True)
        for sweep in range(len(ORDERS)):
            for i, old, new in changes:
                if sweep % 2:
                    old, new = new, old
                action = partial(index.replace, i, docs[i] + " " + new)
                input()
                sample = timed_edit(index, action, i, old, new)
                print(sample["ready_ns"], sample["lookup_ns"], flush=True)
            print(index.index_bytes, flush=True)
        input()
        ranked = digest()
        index.open()
        for i, old, new in changes:
            check_marker(index, old, [i])
            check_marker(index, new, [])
        if digest() != ranked:
            raise RuntimeError("ranking changed on reopen")
        print(ranked, flush=True)


def compare(name, folder, trees):
    def request(child):
        print(file=child.stdin, flush=True)
        result = child.stdout.readline().strip()
        if not result:
            raise RuntimeError("worker stopped")
        return result

    with ExitStack() as stack:
        children = {}
        metadata = []
        for label, tree in trees.items():
            cmd = [sys.executable, "-P", str(Path(__file__).resolve()), "--worker",
                   name, str(folder.resolve())]
            child = stack.enter_context(subprocess.Popen(
                cmd, cwd=tree, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
            children[label] = child
            metadata.append(json.loads(child.stdout.readline()))
        if not all(item == metadata[0] for item in metadata):
            raise RuntimeError("input mismatch")
        rows = []
        for sweep in range(len(ORDERS)):
            samples = {label: [] for label in trees}
            for j in range(COUNT):
                for label in ORDERS[(sweep + j) % len(ORDERS)]:
                    edit, lookup = map(int, request(children[label]).split())
                    samples[label].append([edit, lookup])
            for label, child in children.items():
                size = int(child.stdout.readline())
                rows.append(dict(sweep=sweep, version=label, index_bytes=size,
                                 samples_ns=samples[label]))
                print(name, sweep, label, median(map(sum, samples[label])) / 1000,
                      "us", file=sys.stderr)
        digests = {request(child) for child in children.values()}
        if len(digests) != 1 or any(child.wait() for child in children.values()):
            raise RuntimeError("ranking mismatch or worker failure")
        return dict(corpus=name, **metadata[0], ranked_sha256=digests.pop(), runs=rows)


def summarize(records):
    """Pool repeated runs of one corpus and report medians and nearest-rank p95."""
    expected = [(i, label) for i in range(len(ORDERS)) for label in "mdu"]
    rows = []
    for data in records:
        if any(data[k] != records[0][k] for k in ("corpus", "input_sha256", "queries", "ranked_sha256")):
            raise ValueError("input or ranking mismatch")
        if [(r["sweep"], r["version"]) for r in data["runs"]] != expected:
            raise ValueError("incomplete sweeps")
        rows.extend(data["runs"])
    if any(len(r["samples_ns"]) != COUNT for r in rows):
        raise ValueError("incomplete sweep")
    for label in "mdu":
        samples = [pair for r in rows if r["version"] == label for pair in r["samples_ns"]]
        if any(len(pair) != 2 or min(pair) <= 0 for pair in samples):
            raise ValueError("invalid samples")
        totals = sorted(map(sum, samples))
        print(records[0]["corpus"], label, "edit, lookup, total, p95 total (ns)",
              *map(median, zip(*samples)), median(totals), totals[ceil(.95*len(totals))-1],
              file=sys.stderr)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(sys.argv[2], Path(sys.argv[3]))
    elif sys.argv[1:] == ["--summary"]:
        results = {"ko": [], "en": [], "fiqa": []}
        for row in map(json.loads, sys.stdin):
            results[row["corpus"]].append(row)
        if not results["ko"] or len(set(map(len, results.values()))) != 1:
            raise ValueError("incomplete comparison")
        for records in results.values():
            summarize(records)
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("data", type=Path)
        parser.add_argument("main", type=Path, help="built d6ef152 tree")
        parser.add_argument("draft", type=Path, help="built 014ab6e tree")
        args = parser.parse_args()
        trees = dict(m=args.main, d=args.draft, u=Path.cwd())
        for name in ("ko", "en", "fiqa"):
            result = compare(name, args.data, trees)
            summarize([result])
            print(json.dumps(result), flush=True)
