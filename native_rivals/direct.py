"""Time searches after text analysis. Verify every ordered ID list."""

import argparse
from array import array
import json
from pathlib import Path
from random import Random
import subprocess
import sys

from text_analysis import get_analyzer
from .controls import JAVA_FLAGS, MODES, PROBES, compile_java
from .run import NAMES, SEED


def command(args, engine, idx, spec):
    depth = str(spec["depth"])
    if engine == "lucene":
        return ["java", *JAVA_FLAGS, "-cp", f"{args.bin}:{args.jar}",
                "LuceneProbe", str(idx), depth]
    lib = args.bin / (engine.split("-")[0] + ".dylib")
    return [args.bin / "NativeProbe", lib, idx, str(MODES[engine]), depth, str(spec["documents"])]


def run(args):
    if "lucene" in args.engines:
        compile_java(args.jar, args.bin)
        subprocess.run(["javac", "-cp", str(args.jar), "-d", str(args.bin),
                        str(Path(__file__).with_name("LuceneProbe.java"))], check=True)
    if set(args.engines) & MODES.keys():
        subprocess.run(["clang++", "-std=c++17", "-O3", "-Wall", "-Wextra",
                        Path(__file__).with_name("NativeProbe.cpp"),
                        "-o", args.bin / "NativeProbe"], check=True)
    analyzer = get_analyzer("multilingual")
    for name in NAMES:
        base = args.folder / name
        spec = json.loads((base / "inputs.json").read_text())
        terms = None
        for engine in args.engines:
            if engine in ("indexpier", "tantivy"):
                for trial in range(args.rounds):
                    subprocess.run([sys.executable, "-m", "native_rivals.prepared",
                                    base, engine, str(trial)], check=True)
                continue
            if terms is None:
                queries = json.loads((base / "queries.json").read_bytes())
                terms = [" ".join(dict.fromkeys(analyzer.query(q))) for q in queries]
            dest = base / engine
            rows = []
            with (dest / "hits.jsonl").open() as hits:
                for query, line in zip(terms, hits, strict=True):
                    ids = ",".join(str(i) for i, _ in json.loads(line))
                    rows.append(query + "\t" + ids + "\n")
            for trial in range(args.rounds):
                order = list(range(len(rows)))
                Random(SEED + trial).shuffle(order)
                proc = subprocess.run(command(args, engine, dest / "index", spec),
                                      input="".join(rows[i] for i in order),
                                      stdout=subprocess.PIPE, text=True, check=True)
                times = array("Q", [0]) * len(rows)
                for j, ns in zip(order, proc.stdout.splitlines(), strict=True):
                    times[j] = int(ns)
                with (dest / f"direct-{trial}.ns").open("xb") as f:
                    times.tofile(f)
                print(name, engine, trial, len(rows), sum(times), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--bin", type=Path, required=True)
    p.add_argument("--jar", type=Path, required=True)
    p.add_argument("--engines", choices=PROBES, nargs="+", default=tuple(PROBES))
    p.add_argument("--rounds", type=int, default=3)
    run(p.parse_args())
