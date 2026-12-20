"""Build and check all static indexes, then time searches in isolated processes."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from random import Random
import subprocess
import sys

from live_bench import BEIR, QA, corpus
from .controls import ENGINES, compile_java

NAMES = (*QA, *BEIR)
SEED = 20261220
ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "results/2026-12-19/live/index"


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False) + "\n")


def checked_inputs(name, folder):
    docs, queries, cases, hashes = corpus(name, folder)
    original = json.loads((ARCHIVE / f"{name}.json").read_text())
    if (len(docs), len(queries), hashes) != (original["documents"], original["questions"],
                                               original["input_sha256"]):
        raise ValueError(f"unexpected inputs for {name}")
    return docs, queries, cases, hashes


def prepare(name, folder, target):
    docs, queries, _, hashes = checked_inputs(name, folder)
    target.mkdir()
    dump(target / "docs.json", docs)
    dump(target / "queries.json", queries)
    dump(target / "inputs.json", dict(documents=len(docs), questions=len(queries),
                                       depth=11 if name == "arguana" else 10, input_sha256=hashes))


def run_one(args, name, engine, stage, run=0):
    parent = args.output / name
    spec = json.loads((parent / "inputs.json").read_text())
    target = parent / engine
    if stage == "build":
        target.mkdir()
    label = stage if stage != "time" else f"time-{run}"
    base = target / label
    result = base.with_suffix(".json")
    if result.exists():
        raise FileExistsError(result)
    cfg = dict(engine=engine, stage=stage, path=str(target / "index"),
               inputs=str(parent / ("docs.json" if stage == "build" else "queries.json")),
               size=spec["documents"], depth=spec["depth"], bin=str(args.bin), jar=str(args.jar),
               hits=str(target / "hits.jsonl"), seed=SEED + run, timings=str(base.with_suffix(".ns")))
    with base.with_suffix(".log").open("w") as log:
        proc = subprocess.run([sys.executable, "-m", "native_rivals.worker"], cwd=ROOT,
                              input=json.dumps(cfg), stdout=subprocess.PIPE, stderr=log, text=True)
    if proc.returncode:
        raise RuntimeError(f"{engine}/{name}/{label} failed. See {base}.log")
    row = json.loads(proc.stdout)
    if stage == "audit":
        row["ranking_sha256"] = sha256((target / "hits.jsonl").read_bytes()).hexdigest()
        if engine == "snapshot" and "indexpier" in args.engines:
            live = parent / "indexpier/hits.jsonl"
            if sha256(live.read_bytes()).hexdigest() != row["ranking_sha256"]:
                raise ValueError("snapshot ranking mismatch")
    dump(result, row)
    print(name, engine, label, row.get("build_ns", row.get("different_ids", "")), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--bin", type=Path, required=True)
    parser.add_argument("--jar", type=Path, required=True)
    parser.add_argument("--engines", nargs="+", choices=ENGINES, default=ENGINES)
    parser.add_argument("--names", nargs="+", choices=NAMES, default=NAMES)
    parser.add_argument("--stages", nargs="+", choices=("prepare", "build", "audit", "time"),
                        default=["prepare", "build", "audit", "time"])
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    args.bin, args.jar, args.output = [x.resolve() for x in (args.bin, args.jar, args.output)]
    if args.rounds < 1:
        parser.error("at least one round is required")
    if "lucene" in args.engines:
        compile_java(args.jar, args.bin)
    if "prepare" in args.stages:
        args.output.mkdir(parents=True)
        for name in args.names:
            prepare(name, args.folder, args.output / name)
    for name in args.names:
        for engine in args.engines:
            for stage in ("build", "audit"):
                if stage in args.stages:
                    run_one(args, name, engine, stage)
    if "time" in args.stages:
        for run in range(args.rounds):
            names = list(args.names)
            Random(SEED + run).shuffle(names)
            for i, name in enumerate(names):
                order = list(args.engines)
                Random(SEED + NAMES.index(name)).shuffle(order)
                shift = (run + i) % len(order)
                for engine in order[shift:] + order[:shift]:
                    run_one(args, name, engine, "time", run)


if __name__ == "__main__":
    main()
