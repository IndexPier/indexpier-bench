"""Create a portable aggregate without source text, query text or document IDs."""

import argparse
from array import array
from hashlib import sha256
from importlib.metadata import version
import json
from math import ceil
from pathlib import Path
import platform
from statistics import median
import subprocess

from live_bench import QA, BEIR
from .controls import ENGINES, JAR_SHA256, JAVA_FLAGS, NATIVE, PROBES
from .quality import compute
from .run import NAMES, SEED, ROOT

GROUPS = {"qa": tuple(QA), "beir": tuple(BEIR), "all": NAMES}


def read(path):
    return json.loads(path.read_bytes())


def measure(times):
    ordered = sorted(times)
    if not ordered or ordered[0] <= 0:
        raise ValueError("missing or zero duration")
    return {**{f"p{p}_ns": ordered[ceil(p * len(times) / 100) - 1] for p in (50, 95, 99)},
            "total_ns": sum(ordered)}


def combine(records):
    result = {key: sum(row[key] for row in records) for key in ("documents", "questions")}
    n = result["questions"]
    for key in ("recall_sum", "ndcg_sum", "hit10", "first", "empty", "self_removed",
                "unavailable", "input_tokens", "retained", "prefix512"):
        if all(key in row for row in records):
            result[key] = sum(row[key] for row in records)
    result["recall10"] = result.pop("recall_sum") / n
    result["ndcg10"] = result.pop("ndcg_sum") / n
    return result


def profile(engines, names, measurements, quality, runs):
    result = {}
    for engine in engines:
        trials = []
        data = [measurements[name] for name in names]
        builds = [r["rows"][engine]["build"] for r in data]
        for trial in range(runs):
            times = array("Q")
            for item in data:
                times.extend(item["rows"][engine]["times"][trial])
            trials.append(measure(times))
        summary = {key: median(t[key] for t in trials) for key in trials[0]}
        summary["total_range_ns"] = [min(t["total_ns"] for t in trials),
                                     max(t["total_ns"] for t in trials)]
        summary["total_by_round_ns"] = [t["total_ns"] for t in trials]
        if engine in PROBES:
            key = PROBES[engine]
            probes = [measure([ns for r in data for ns in r["rows"][engine]["direct"][j]])
                      for j in range(runs)]
            summary[key] = {k: median(t[k] for t in probes) for k in probes[0]}
            summary[key]["total_by_round_ns"] = [t["total_ns"] for t in probes]
        summary["build_ns"] = sum(t["build_ns"] for t in builds)
        summary["disk_bytes"] = sum(t["disk_bytes"] for t in builds)
        summary["build_peak"] = max(t["rss_peak"] for t in builds)
        warm = [r["rows"][engine]["trials"] for r in data]
        # One collection is open at a time. Sum times, take maxima for process memory.
        summary["warm_rss"] = max(median(t["rss_warm"] for t in group) for group in warm)
        summary["warm_delta"] = max(median(t["rss_warm"] - t["rss_ready"] for t in group)
                                    for group in warm)
        summary["peak_rss"] = max(t["rss_peak"] for group in warm for t in group)
        summary["open_ns"] = sum(median(t["open_ns"] for t in group) for group in warm)
        summary.update(combine([dict(documents=item["documents"], questions=item["questions"],
                                     **quality[name][engine]) for name, item in zip(names, data)]))
        result[engine] = summary
    return result


def load_measurements(folder, rounds):
    data = {}
    for name in NAMES:
        parent = folder / name
        spec = read(parent / "inputs.json")
        rows = {}
        for engine in ENGINES:
            path = parent / engine
            audit = read(path / "audit.json")
            count = spec["questions"]
            if audit["checked"] != count or audit["exhaustive"] != (count if engine in NATIVE else 0):
                raise ValueError("incomplete validation")
            if engine in ("pisa", "pisa-maxscore", "iresearch") and (
                    audit["different_ids"] or audit["different_floats"]):
                raise ValueError(f"unexpected mismatch {name}/{engine}")
            if engine == "pisa-fp32" and (
                    audit["tied_reorders"] + audit["tied_set_changes"] != audit["different_ids"]):
                raise ValueError(f"unexplained FP32 ordering change on {name}")
            trials, samples = [], []
            for j in range(rounds):
                trial = read(path / f"time-{j}.json")
                raw = (path / f"time-{j}.ns").read_bytes()
                t = array("Q", raw)
                if len(t) != count or trial["searches"] != count:
                    raise ValueError("incomplete timing")
                trials.append(dict(**trial, **measure(t), sample_sha256=sha256(raw).hexdigest()))
                samples.append(t)
            rows[engine] = dict(build=read(path / "build.json"), audit=audit, trials=trials,
                                times=samples)
            if engine in PROBES:
                direct = []
                for j, trial in enumerate(trials):
                    raw = (path / f"direct-{j}.ns").read_bytes()
                    t = array("Q", raw)
                    if len(t) != count:
                        raise ValueError(f"incomplete standalone timings for {engine}")
                    trial[PROBES[engine]] = dict(**measure(t), sample_sha256=sha256(raw).hexdigest())
                    direct.append(t)
                rows[engine]["direct"] = direct
        for a, b in [("indexpier", "snapshot"), ("pisa", "pisa-maxscore")]:
            if rows[a]["audit"]["ranking_sha256"] != rows[b]["audit"]["ranking_sha256"]:
                raise ValueError(f"unexpected ranking difference on {name}: {a}, {b}")
        data[name] = dict(**spec, rows=rows)
    return data


def environment():
    def cmd(*argv):
        return subprocess.check_output(argv, text=True).strip().splitlines()[0]
    return dict(cpu=cmd("sysctl", "-n", "machdep.cpu.brand_string"),
                ram=int(cmd("sysctl", "-n", "hw.memsize")),
                os=platform.platform(), python=platform.python_version(),
                packages={p: version(p) for p in ("indexpier", "snowballstemmer", "tantivy",
                                                   "JPype1", "tiktoken")},
                java=cmd("java", "--version"), java_flags=JAVA_FLAGS, jar_sha256=JAR_SHA256,
                lucene="10.6.1", clang=cmd("clang++", "--version"),
                pisa="0.8.2 with heap and ARM fixes",
                iresearch="6348eeede29fc21f9305ad4cd5fe2b18b4f3f951",
                sources_sha256=sha256((ROOT / "native_rivals/sources.json").read_bytes()).hexdigest())


def generate(inputs, folder, rounds):
    import tiktoken
    data = load_measurements(folder, rounds)
    enc = tiktoken.get_encoding("o200k_base")
    quality = {}
    for name in NAMES:
        print("Scoring", name, flush=True)
        quality[name] = compute(name, inputs, folder / name, enc)
    profiles = {key: profile(ENGINES, names, data, quality, rounds)
                for key, names in {**GROUPS, **{name: (name,) for name in NAMES}}.items()}
    for name, spec in data.items():
        for engine, row in spec["rows"].items():
            row.pop("times")
            row.pop("direct", None)
            row["quality"] = quality[name][engine]
    return dict(protocol="native-rivals-1", seed=SEED, rounds=rounds, encoding=enc.name,
                prompt_rule="adaptive7", environment=environment(), groups=GROUPS,
                profiles=profiles, collections=data)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inputs", type=Path)
    p.add_argument("folder", type=Path)
    p.add_argument("result", type=Path)
    p.add_argument("--rounds", type=int, default=3)
    args = p.parse_args()
    result = generate(args.inputs, args.folder, args.rounds)
    args.result.parent.mkdir(parents=True, exist_ok=True)
    with args.result.open("x") as out:
        json.dump(result, out, ensure_ascii=False, allow_nan=False, indent=2)
        out.write("\n")
