"""Exercise the shipping Snapshot API against the archived IndexPier rankings."""

import argparse
from hashlib import file_digest
from importlib.metadata import version
import json
from pathlib import Path
import platform
from random import Random
import resource
from shutil import copyfile
import subprocess
import sys
from time import perf_counter_ns as now

from native_rivals.budgets import limited, NAMES, pack_queries, ROOT, SEED

RESULTS = ROOT / "results/2026-12-20"
MILLION = "1000000"
FORMATS = ("live", "sqlite", "mapped", "compact")


def digest(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def prepare(source, destination):
    """Create the public editable fixtures. Keep all text outside Git."""
    from indexpier import Index
    from native_rivals.run import checked_inputs

    records = json.loads((RESULTS / "reopen.json").read_bytes())["collections"]
    destination.mkdir()
    for name in NAMES:
        docs, questions, _, _ = checked_inputs(name, source)
        folder = destination / name
        base = folder / "indexpier/index"
        base.mkdir(parents=True)
        with Index(base) as idx:
            idx.build(docs, codec="zstd")
        if digest(base / "live.sqlite") != records[name]["builds"]["after"]["files"]["live"]["sha256"]:
            raise ValueError(f"check SQLite and compression versions for {name}")
        (folder / "queries.json").write_text(json.dumps(questions) + "\n")
        del docs, questions


def child(folder, action):
    from indexpier import Index
    if action == "generate":
        from reopen_bench import documents
        with Index(folder) as idx:
            idx.build(documents(int(MILLION)), codec="zstd")
        return
    with Index(folder / "live/indexpier/index") as idx:
        idx.open()
        # Use the same filename for all Snapshot readers. The reader
        # must identify the file by its contents, including in the CLI.
        output = folder / action / "snapshot/index/snapshot.sqlite"
        output.parent.mkdir(parents=True)
        start = now()
        idx.freeze(output, format=action)
        elapsed = now() - start
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps(dict(bytes=output.stat().st_size, sha256=digest(output),
                          export_ns=elapsed, export_peak_bytes=rss if sys.platform == "darwin" else rss*1024)))


def run_child(folder, action):
    return subprocess.check_output([sys.executable, "-B", str(Path(__file__).resolve()),
                                    "--child", str(folder), action])


def inputs(args, name, before, budget):
    folder = args.work / name
    folder.mkdir()
    live = folder / "live/indexpier/index/live.sqlite"
    live.parent.mkdir(parents=True)
    if name == MILLION:
        from reopen_bench import queries
        run_child(live.parent, "generate")
        questions = queries(int(name))
    else:
        source = args.data / name
        copyfile(source / "indexpier/index/live.sqlite", live)
        questions = json.loads((source / "queries.json").read_bytes())
    expected = before[name]["builds"]["after"]["files"]["live"]
    if digest(live) != expected["sha256"] or len(questions) != before[name]["questions"]:
        raise ValueError(f"unexpected editable index or query count for {name}")
    query_file = folder / "questions.bin"
    checked = pack_queries(questions, query_file)
    if name in NAMES and checked != budget[name]["inputs"]:
        raise ValueError(f"wrong query digest for {name}")
    config = dict(questions=len(questions), documents=before[name]["documents"],
                  depth=11 if name == "arguana" else 10, first=questions[0],
                  queries_file=str(query_file), cache_mib=16, bin="", jar="", small_java=False)
    details = dict(queries=len(questions), documents=config["documents"], inputs=checked,
                   files={"live": expected})
    return config, details


def run(args):
    from indexpier import _native
    if version("indexpier") != "0.1.0a5":
        raise ValueError("install IndexPier 0.1.0a5 before measuring this release")
    before = json.loads((RESULTS / "reopen.json").read_bytes())["collections"]
    budget = json.loads((RESULTS / "budgets.json").read_bytes())["collections"]
    names = NAMES if args.cgroup else (*NAMES, MILLION)
    formats = FORMATS[2:] if args.cgroup else FORMATS
    limits = (32, 64) if args.cgroup else (0,)
    args.work = args.work.resolve()
    args.work.mkdir()
    cfg, collections = {}, {}
    for name in names:
        cfg[name], collections[name] = inputs(args, name, before, budget)
        for mode in formats:
            if mode != "live":
                collections[name]["files"][mode] = json.loads(run_child(args.work / name, mode))
    result = dict(protocol="mapped-release-1", rounds=args.rounds, seed=SEED,
                  os=platform.system(), arch=platform.machine(), kernel=platform.release(),
                  python=platform.python_version(), indexpier=version("indexpier"),
                  snowballstemmer=version("snowballstemmer"), extension=digest(Path(_native.__file__)),
                  collections=collections, trials=[])
    print("INFO " + json.dumps({k: v for k, v in result.items() if k != "trials"}), flush=True)
    for r in range(args.rounds):
        cells = [(n, m) for n in names for m in limits]
        Random(SEED + r).shuffle(cells)
        for name, cap in cells:
            order = list(formats)
            Random(SEED + names.index(name) + cap).shuffle(order)
            shift = r % len(order)
            for fmt in order[shift:] + order[:shift]:
                folder = args.work / name
                engine = "indexpier" if fmt == "live" else "snapshot"
                data = folder / fmt
                config = dict(cfg[name], engine=engine, data=str(data.resolve()), seed=SEED + r)
                if args.before:
                    subprocess.run([args.before], check=True)
                if cap:
                    row = limited(args.cgroup, cap, args.worker, config, 45)
                else:
                    config["launch"] = now()
                    proc = subprocess.run([args.worker, "-B", "-m", "native_rivals.budget_worker"],
                                          input=json.dumps(config).encode(), stdout=subprocess.PIPE,
                                          cwd=ROOT, check=True, timeout=90)
                    row = dict(status="ok", **json.loads(proc.stdout))
                item = dict(name=name, mib=cap, mode=fmt, round=r, **row)
                print("TRIAL " + json.dumps(item), flush=True)
                result["trials"].append(item)
    check(result)
    with args.output.open("x") as f:
        json.dump(result, f, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        f.write("\n")


def check(result):
    before = json.loads((RESULTS / "reopen.json").read_bytes())["collections"]
    budget = json.loads((RESULTS / "budgets.json").read_bytes())["collections"]
    linux = result["os"] == "Linux"
    names = NAMES if linux else (*NAMES, MILLION)
    limits = (32, 64) if linux else (0,)
    formats = FORMATS[2:] if linux else FORMATS
    if (result["protocol"] != "mapped-release-1" or result["indexpier"] != "0.1.0a5"
            or result["seed"] != SEED or result["rounds"] < 1):
        raise ValueError("wrong release protocol")
    expected = {(n, m, f, r) for n in names for m in limits for f in formats
                for r in range(result["rounds"])}
    repeated = {}
    for name in names:
        item = result["collections"][name]
        if (item["files"]["live"] != before[name]["builds"]["after"]["files"]["live"]
                or item["documents"] != before[name]["documents"]
                or item["queries"] != before[name]["questions"]
                or (name in NAMES and item["inputs"] != budget[name]["inputs"])):
            raise ValueError("unverified input")
        for fmt in formats:
            record = item["files"][fmt]
            if (len(record["sha256"]) != 64 or record["bytes"] <= 0
                    or fmt != "live" and min(record["export_ns"], record["export_peak_bytes"]) <= 0):
                raise ValueError("invalid export measurements")
    for row in result["trials"]:
        name = row["name"]
        key = name, row["mib"], row["mode"], row["round"]
        if key not in expected:
            raise ValueError(f"duplicate or unexpected run {key}")
        expected.remove(key)
        if linux and (row["swap"] or row["cap_bytes"] != row["mib"] << 20 or row["peak"] <= 0):
            raise ValueError(f"invalid memory setting {key}")
        if row["status"] != "ok":
            raise ValueError(f"incomplete run {key}: {row['status']}")
        scores = budget[name]["readers"]["indexpier"]["scores"] if linux else before[name]["ranking"]
        if (row["queries"] != before[name]["questions"] or row["scores"] != scores
                or min(row["rss_bytes"], row["open_ns"], row["query1_ns"], row["total_ns"]) <= 0):
            raise ValueError(f"changed scores or invalid measurements {key}")
        if row["timed"] != repeated.setdefault(name, row["timed"]):
            raise ValueError(f"changed repeated results {key}")
        if name in NAMES:
            ref = budget[name]["readers"]["indexpier"]
            if row["ranking"] != ref["ranking"] or row["timed"] != ref["timed"]:
                raise ValueError(f"changed ordered IDs or prompt selection {key}")
    if expected:
        raise ValueError(f"{len(expected)} missing runs")


def main():
    if sys.argv[1:2] == ["--prepare"]:
        prepare(Path(sys.argv[2]), Path(sys.argv[3]))
        return
    if sys.argv[1:2] == ["--child"]:
        child(Path(sys.argv[2]), sys.argv[3])
        return
    if sys.argv[1:2] == ["--check"]:
        if len(sys.argv) < 3:
            raise SystemExit("supply at least one archived result")
        for path in sys.argv[2:]:
            result = json.loads(Path(path).read_bytes())
            check(result)
            print(f"{result['os']}: verified {len(result['trials'])} runs.")
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("work", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--worker", type=Path, default=Path(sys.executable))
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--cgroup", type=Path)
    parser.add_argument("--before", type=Path)
    args = parser.parse_args()
    if (platform.system(), bool(args.cgroup)) not in {("Darwin", False), ("Linux", True)}:
        parser.error("use macOS for the normal run or Linux with a delegated --cgroup")
    if args.rounds <= 0 or args.output.exists():
        parser.error("supply a positive number of rounds and a new output path")
    run(args)


if __name__ == "__main__":
    main()
