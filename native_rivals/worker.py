"""One process for one build or search. Keep labels, passages and token counts out of search."""

from array import array
from contextlib import closing
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
from random import Random
import resource
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns as now

from .controls import ENGINES, NATIVE, Lucene, Native, Tantivy


def rss():
    return int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())])) * 1024


def peak():
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return value if sys.platform == "darwin" else value * 1024


class Embedded:
    def __init__(self, snapshot):
        from indexpier import Index, Snapshot
        self.Index, self.Snapshot = Index, Snapshot
        self.snapshot = snapshot
        self.index = None

    def open(self, path, building):
        self.path = path
        if building:
            return 0
        if self.snapshot:
            self.index = self.Snapshot(path / "snapshot.sqlite")
        else:
            self.index = self.Index(path)
            self.index.open()
        return len(self.index)

    def build(self, docs):
        if self.snapshot:
            with TemporaryDirectory(dir=self.path.parent) as tmp, self.Index(tmp) as source:
                source.build(docs, codec="zstd")
                source.freeze(self.path / "snapshot.sqlite")
        else:
            self.index = self.Index(self.path)
            self.index.build(docs, codec="zstd")
            if len(self.index) != len(docs):
                raise ValueError("wrong IndexPier build count")

    def rank(self, question, k):
        return self.index.search(question, k)

    def close(self):
        if self.index is not None:
            self.index.close()


def adapter(name, binaries, jar):
    if name in NATIVE:
        return Native(name, binaries)
    if name == "lucene":
        return Lucene(binaries, jar)
    if name == "tantivy":
        return Tantivy()
    if name in ("indexpier", "snapshot"):
        if version("indexpier") != "0.1.0a4":
            raise ValueError("expected indexpier 0.1.0a4")
        return Embedded(name == "snapshot")
    raise ValueError(name)


def validate(hits, size, depth):
    if len(hits) > depth or len(set(i for i, score in hits)) != len(hits):
        raise ValueError("invalid top-k size or duplicate")
    previous = math.inf
    for i, score in hits:
        if not 0 <= i < size or not math.isfinite(score) or score > previous:
            raise ValueError(f"invalid ID, score or order at {i}")
        previous = score


def audit(idx, name, questions, k, size, dest):
    different_ids = score_changes = 0
    tied_reorders = tied_set_changes = 0
    with dest.open("x") as out:
        for j, query in enumerate(questions):
            hits = idx.rank(query, k)
            validate(hits, size, k)
            if name in NATIVE:
                ref = idx.rank(query, k, exhaustive=True)
                validate(ref, size, k)
                if len(hits) != len(ref):
                    raise ValueError(f"pruned count differs at query {j}")
                for (_, score), (_, expected) in zip(hits, ref, strict=True):
                    if not math.isclose(score, expected, rel_tol=2e-5, abs_tol=1e-8):
                        raise ValueError(f"pruned score differs at query {j}: {score} vs {expected}")
                if [i for i, _ in hits] != [i for i, _ in ref]:
                    different_ids += 1
                    if name != "pisa-fp32":
                        raise ValueError(f"unexpected pruning difference at query {j}")
                    # A small score delta alone cannot explain an ID change.
                    # Recompute every candidate and check the exact tie at each rank.
                    full = idx.rank(query, size, exhaustive=True)
                    validate(full, size, size)
                    scores = dict(full)
                    for (i, score), (_, target) in zip(hits, full[:k], strict=True):
                        if scores[i] != target or not math.isclose(
                                score, scores[i], rel_tol=2e-5, abs_tol=1e-8):
                            raise ValueError(f"non-tied FP32 difference at query {j}")
                    if set(dict(hits)) == set(dict(ref)):
                        tied_reorders += 1
                    else:
                        tied_set_changes += 1
                score_changes += [s for _, s in hits] != [s for _, s in ref]
            out.write(json.dumps(hits, separators=(",", ":"), allow_nan=False) + "\n")
    result = dict(checked=len(questions), exhaustive=len(questions) if name in NATIVE else 0,
                  different_ids=different_ids, different_floats=score_changes)
    if name == "pisa-fp32":
        result.update(tied_reorders=tied_reorders, tied_set_changes=tied_set_changes)
    return result


def worker(cfg):
    name, stage = cfg["engine"], cfg["stage"]
    if name not in ENGINES or stage not in ("build", "audit", "time"):
        raise ValueError("unknown engine or stage")
    path = Path(cfg["path"])
    inputs = json.loads(Path(cfg["inputs"]).read_bytes())
    size, k = cfg["size"], cfg["depth"]
    if stage == "build":
        if len(inputs) != size:
            raise ValueError("wrong document count")
        path.mkdir()
    rss_inputs = rss()
    start = now()
    idx = adapter(name, Path(cfg["bin"]), Path(cfg["jar"]))
    setup_ns = now() - start
    base = rss()
    with closing(idx):
        if stage == "build":
            start = now()
            idx.open(path, True)
            idx.build(inputs)
        else:
            start = now()
            count = idx.open(path, False)
            opened = now() - start
            if count != size:
                raise ValueError(f"reopen count {count} != {size}")
            if stage == "audit":
                return audit(idx, name, inputs, k, size, Path(cfg["hits"]))
            rss_open = rss()
            rank = idx.rank
            ids = list(range(len(inputs)))
            Random(cfg["seed"]).shuffle(ids)
            elapsed = array("Q", [0]) * len(ids)
            # At least one complete pass. Give the JVM a chance to compile on small sets too.
            warm_count = max(4096, len(ids))
            for j in range(warm_count):
                rank(inputs[j % len(inputs)], k)
            warm = rss()
            for j in ids:
                q = inputs[j]
                start = now()
                hits = rank(q, k)
                elapsed[j] = now() - start
                del hits
            after = rss()
            high = peak()
            with Path(cfg["timings"]).open("xb") as data:
                elapsed.tofile(data)
            return dict(setup_ns=setup_ns, open_ns=opened, rss_inputs=rss_inputs,
                        rss_ready=base, rss_open=rss_open, rss_warm=warm, rss_after=after,
                        rss_peak=high, warm_count=warm_count, searches=len(ids))
    total = now() - start
    return dict(setup_ns=setup_ns, build_ns=total, rss_inputs=rss_inputs,
                rss_ready=base, rss_peak=peak(),
                disk_bytes=sum(p.stat().st_size for p in path.rglob("*") if p.is_file()))


if __name__ == "__main__":
    print(json.dumps(worker(json.load(sys.stdin)), allow_nan=False))
