"""Sample process RSS of a freshly opened ranker on macOS or Linux, in KiB."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import platform
import sqlite3
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory

from impact_index import ImpactIndex
from passage_rank import Ranker, examples


def resident_kib():
    return int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())]))


def ranker(root, name):
    if name == "fts5":
        return Ranker(root, "pairs")
    return ImpactIndex(root, int(name[2:]))


def worker(root, name):
    questions = json.load(sys.stdin)
    with closing(ranker(root, name)) as engine:
        before = resident_kib()
        if name == "fts5":
            engine.db = sqlite3.connect(engine.path.as_uri()+"?mode=ro", uri=True)
        else:
            engine.open()
        opened = resident_kib()
        top5 = [[doc for doc, _ in engine.rank(q)] for q in questions]
        after = resident_kib()
        return dict(before_kib=before, opened_kib=opened, after_kib=after,
                    delta_kib=after-before, top5=top5)


def measure(folder, trials):
    docs, examples_dev = examples(folder, "dev", 20261219)
    questions = [q.question for q in examples_dev[:300]]
    records = []
    reference = None
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name in ("fts5", "fp64", "fp32"):
            with closing(ranker(root, name)) as engine:
                engine.build(docs)
            samples = []
            for _ in range(trials):
                raw = subprocess.check_output([sys.executable, "-m", "memory_bench",
                                               str(root), "--worker", name],
                                              input=json.dumps(questions).encode())
                stats = json.loads(raw)
                results = stats.pop("top5")
                if reference is None:
                    reference = results
                if results != reference:
                    raise RuntimeError("memory probe rankings differed")
                samples.append(stats)
            records.append(dict(config=name, index_bytes=engine.index_bytes, samples=samples,
                                median_delta_kib=median(x["delta_kib"] for x in samples)))
    return dict(os=platform.system(), arch=platform.machine(), python=platform.python_version(),
                trials=trials, files=len(docs), questions=len(questions), runs=records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--worker", choices=("fts5", "fp64", "fp32"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.trials < 1 or platform.system() not in ("Darwin", "Linux"):
        parser.error("requires macOS or Linux and at least one trial")
    report = worker(args.folder, args.worker) if args.worker else measure(args.folder, args.trials)
    print(json.dumps(report, indent=2))
