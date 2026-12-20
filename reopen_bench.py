"""Compare two installed IndexPier builds against the same committed SQLite files."""

import argparse
from array import array
from hashlib import file_digest, sha256
import json
from math import ceil
import os
from pathlib import Path
import platform
from random import Random
import resource
from statistics import median
import subprocess
import sys
from time import perf_counter_ns as now

SEED = 20261220
PUBLIC = ("en", "ko", "zh", "ja", "es", "scifact", "arguana", "fiqa")
SCALE = ("100000", "1000000")
SIDES = ("before", "after")
READERS = ("live", "snapshot")
REFERENCE = Path(__file__).with_name("results") / "2026-12-20/native-rivals.json"
NOTES = "b438babeb38859b7b64c391e8f7a304d2aa2ddd3f5ec3123001853b24a2705ec"


def rss():
    return 1024 * int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())]))


def peak():
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return value if sys.platform == "darwin" else value * 1024


def fingerprint(path):
    with path.open("rb") as f:
        return dict(bytes=path.stat().st_size, sha256=file_digest(f, "sha256").hexdigest())


def documents(n):
    for i in range(n):
        yield (f"request doc{i} system audit trace zone{i%1000} component team{i%10000} "
               f"cache retry log ticket queue change{(i*167)%65537} issue{(i*331)%8192} file{i%64}")


def queries(n):
    rng = Random(20261219)
    result = [f"doc{i}" for i in rng.sample(range(n), 256)]
    result.extend(f"team{i%10000} issue{(i*331)%8192}" for i in rng.sample(range(n), 256))
    result.extend(f"zone{i%1000} file{i%64}" for i in rng.sample(range(n), 256))
    rng.shuffle(result)
    return result


def build(root, side):
    from indexpier import Index
    target = root / side
    target.mkdir()
    docs = (documents(int(root.name)) if root.name in SCALE
            else json.loads((root / "docs.json").read_bytes()))
    with Index(target) as index:
        start = now()
        index.build(docs, codec="zstd")
        build_ns = now() - start
        build_peak = peak()
        n = len(index)
        start = now()
        index.freeze(target / "snapshot.sqlite")
        export_ns = now() - start
        export_peak = peak()
    files = {kind: fingerprint(target / f"{kind}.sqlite") for kind in READERS}
    return dict(documents=n, build_ns=build_ns, build_peak=build_peak,
                export_ns=export_ns, export_peak=export_peak, files=files)


def measure(root, kind, seed):
    questions = json.loads((root / "questions.json").read_bytes())
    k = 11 if root.name == "arguana" else 10
    order = list(range(len(questions)))
    Random(seed).shuffle(order)
    directory = root / "before"
    start = now()
    from indexpier import Index, Snapshot
    setup = now() - start
    ready = rss()

    def open_reader():
        if kind == "snapshot":
            return Snapshot(directory / "snapshot.sqlite")
        index = Index(directory)
        index.open()
        return index

    start = now()
    reader = open_reader()
    opened_ns = now() - start
    with reader:
        open_peak = peak()
        opened = rss()
        rank = reader.search
        q = questions[order[0]]
        start = now()
        first = rank(q, k)
        first_ns = now() - start
        digest = sha256()
        warmup = max(4096, len(questions))
        for i in range(warmup):
            hits = rank(questions[i % len(questions)], k)
            if i < len(questions):
                digest.update((json.dumps(hits, separators=(",", ":"), allow_nan=False) + "\n").encode())
        if first != rank(q, k):
            raise ValueError("first and warm results differ")
        warm = rss()
        times = array("Q", [0]) * len(order)
        for i in order:
            q = questions[i]
            start = now()
            hits = rank(q, k)
            times[i] = now() - start
            del hits
        after = rss()
        high = peak()
        n = len(reader)
    # Repeat after imports, ranking and close. Keep this second run out of
    # first-open latency and the first search process's peak RSS.
    del rank, reader
    start = now()
    again = open_reader()
    reopen_ns = now() - start
    with again:
        if len(again) != n or again.search(questions[order[0]], k) != first:
            raise ValueError("result changed after reopening")
    ordered = sorted(times)
    if ordered[0] <= 0:
        raise ValueError("invalid query time")
    return dict(documents=n, ranking=digest.hexdigest(), setup_ns=setup, open_ns=opened_ns,
                first_ns=first_ns, open_first_ns=opened_ns+first_ns, reopen_ns=reopen_ns,
                pass_ns=sum(times),
                p50_ns=ordered[ceil(.50*len(order))-1], p95_ns=ordered[ceil(.95*len(order))-1],
                ready=ready, opened=opened, open_peak=open_peak, warm=warm, after=after,
                warm_delta=warm-ready, peak=high)


def info():
    import indexpier
    from importlib.metadata import version
    folder = Path(indexpier.__file__).parent
    return dict(python=platform.python_version(), indexpier=version("indexpier"),
                stemmer=version("snowballstemmer"), native=fingerprint(Path(indexpier._native.__file__)),
                sources={name: fingerprint(folder / name) for name in
                         ("index.py", "_snapshot.py", "_files.py", "cli.py", "_native.cpp")})


def child(interpreter, *argv):
    cmd = [str(interpreter), "-I", str(Path(__file__).absolute()), "--child", *map(str, argv)]
    return json.loads(subprocess.check_output(cmd))


def dump(path, record):
    with path.open("x") as f:
        json.dump(record, f, indent=2, allow_nan=False)
        f.write("\n")


def prepare(args, name, reference):
    from native_rivals.run import checked_inputs
    root = args.work / name
    root.mkdir()
    if name in PUBLIC:
        docs, questions, _, hashes = checked_inputs(name, args.inputs)
        n = len(docs)
        dump(root / "docs.json", docs)
        expected = reference[name]["rows"]["indexpier"]["audit"]["ranking_sha256"]
    else:
        n = int(name)
        questions = queries(n)
        hashes = {}
        expected = None
    dump(root / "questions.json", questions)
    builds = {side: child(getattr(args, side), "build", root, side) for side in SIDES}
    if any(b["documents"] != n for b in builds.values()):
        raise ValueError("document count changed")
    if builds["before"]["files"] != builds["after"]["files"]:
        raise ValueError(f"stored files differ on {name}")
    return dict(documents=n, questions=len(questions), input_sha256=hashes, ranking=expected,
                builds=builds, readers={r: {s: [] for s in SIDES} for r in READERS})


def profile(cases, reader, side, rounds):
    series = [c["readers"][reader][side] for c in cases]
    result = {}
    for key in ("setup_ns", "open_ns", "open_first_ns", "reopen_ns", "pass_ns"):
        totals = [sum(r[j][key] for r in series) for j in range(rounds)]
        result[key] = median(totals)
        result[key + "_range"] = [min(totals), max(totals)]
    for key in ("opened", "open_peak", "warm", "warm_delta", "peak"):
        result[key] = max(median(t[key] for t in r) for r in series)
    result["highest_peak"] = max(t["peak"] for r in series for t in r)
    result["disk_bytes"] = sum(c["builds"][side]["files"][reader]["bytes"] for c in cases)
    return result


def summaries(records, rounds):
    groups = {"public": PUBLIC, **{k: (k,) for k in records}}
    return {k: {r: {s: profile([records[n] for n in names], r, s, rounds)
                    for s in SIDES} for r in READERS} for k, names in groups.items()}


def cli(args):
    """Time an installed command including process creation, output and exit."""
    root = args.work / "cli"
    notes, db, snap = root / "notes", root / "db", root / "frozen.sqlite"
    source = {name: (args.notes / name).read_bytes() for name in
              ("alerts.md", "delivery.md", "restore.md", "tickets.md", "uploads.md")}
    payload = b"".join(k.encode() + b"\0" + v + b"\0" for k, v in source.items())
    if sha256(payload).hexdigest() != NOTES:
        raise ValueError("expected the five IndexPier example files")
    notes.mkdir(parents=True)
    for name, body in source.items():
        (notes / name).write_bytes(body)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    env.update(PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")

    def call(side, *params):
        cmd = [getattr(args, side).with_name("indexpier"), *params, "--json"]
        start = now()
        stdout = subprocess.check_output(cmd, env=env)
        ns = now() - start
        return json.loads(stdout), ns

    call("before", "index", notes, "--db", db)
    call("before", "freeze", snap, "--db", db)
    options = {"live": ("--db", db), "snapshot": ("--snapshot", snap)}
    trials = {r: {s: [] for s in SIDES} for r in READERS}
    expected, _ = call("before", "search", "retry", "--db", db)
    if [h["path"] for h in expected["hits"]] != ["uploads.md"]:
        raise ValueError("unexpected example ranking")
    for j in range(4 * args.rounds):
        for kind in reversed(READERS) if j // 2 % 2 else READERS:
            for side in reversed(SIDES) if (j + READERS.index(kind)) % 2 else SIDES:
                result, ns = call(side, "search", "retry", *options[kind])
                if result != expected:
                    raise ValueError(f"CLI output changed on {kind}/{side}")
                trials[kind][side].append(ns)
    return dict(input_sha256=NOTES, samples_ns=trials)


def run(args):
    if args.result.exists():
        raise FileExistsError(args.result)
    args.work.mkdir(parents=True)
    versions = {s: child(getattr(args, s), "info") for s in SIDES}
    for field in ("python", "stemmer"):
        if versions["before"][field] != versions["after"][field]:
            raise ValueError("use identical interpreters and stemmers")
    commands = cli(args)
    dump(args.work / "cli.json", commands)
    print("Verified CLI results", flush=True)
    records = {}
    reference = json.loads(REFERENCE.read_text())["collections"]
    for name in (*PUBLIC, *SCALE):
        records[name] = prepare(args, name, reference)
        dump(args.work / name / "prepared.json", records[name])
        print("Identical index files", name, flush=True)
    for j in range(args.rounds):
        tasks = [(name, r) for name in records for r in READERS]
        Random(SEED+j).shuffle(tasks)
        for name, reader in tasks:
            case = records[name]
            reverse = (j + list(records).index(name) + READERS.index(reader)) % 2
            for side in reversed(SIDES) if reverse else SIDES:
                row = child(getattr(args, side), "measure", args.work / name, reader, SEED+j)
                if case["ranking"] is None:
                    case["ranking"] = row["ranking"]
                if row["ranking"] != case["ranking"] or row["documents"] != case["documents"]:
                    raise ValueError(f"ranking or document count changed on {name}/{reader}/{side}")
                case["readers"][reader][side].append(row)
                dump(args.work / name / f"{reader}-{side}-{j}.json", row)
            print("Pass", j+1, name, reader, flush=True)
    data = dict(protocol="reopen-v1", platform=platform.platform(), seed=SEED,
                rounds=args.rounds, versions=versions, profiles=summaries(records, args.rounds),
                collections=records, cli=commands)
    check(data)
    dump(args.result, data)


def check(data):
    """Check the archived evidence without the corpora or either installed wheel."""
    def require(condition, label):
        if not condition:
            raise ValueError(label)

    rounds = data["rounds"]
    require(data["protocol"] == "reopen-v1" and data["seed"] == SEED, "protocol")
    require(type(rounds) is int and rounds >= 2 and rounds % 2 == 0, "rounds")
    versions = data["versions"]
    for key in ("stemmer", "python"):
        require(versions["before"][key] == versions["after"][key], key)
    require(data["cli"]["input_sha256"] == NOTES, "example data")
    for reader in READERS:
        for side in SIDES:
            times = data["cli"]["samples_ns"][reader][side]
            require(len(times) == 4 * rounds and all(t > 0 for t in times), "CLI samples")
    ref = json.loads(REFERENCE.read_text())["collections"]
    cases = data["collections"]
    require(set(cases) == {*PUBLIC, *SCALE}, "collections")
    for name, case in cases.items():
        if name in PUBLIC:
            for key in ("documents", "questions", "input_sha256"):
                require(case[key] == ref[name][key], f"{name}/{key}")
            expected = ref[name]["rows"]["indexpier"]["audit"]["ranking_sha256"]
            require(case["ranking"] == expected, f"{name}/ranking")
        else:
            require(case["documents"] == int(name) and case["questions"] == len(queries(int(name))),
                    f"{name}/scale")
        builds = case["builds"]
        files = builds["before"]["files"]
        require(files == builds["after"]["files"], f"{name}/file mismatch")
        for reader in READERS:
            require(files[reader]["bytes"] > 0 and len(files[reader]["sha256"]) == 64,
                    f"{name}/{reader}/file")
            for side in SIDES:
                label = f"{name}/{reader}/{side}"
                require(builds[side]["documents"] == case["documents"], label + "/build")
                rows = case["readers"][reader][side]
                require(len(rows) == rounds, label + "/rounds")
                for i, row in enumerate(rows):
                    tag = f"{label}/{i}"
                    require(row["ranking"] == case["ranking"] and row["documents"] == case["documents"],
                            tag + "/results")
                    require(row["open_first_ns"] == row["open_ns"] + row["first_ns"]
                            and min(row["first_ns"], row["open_ns"], row["reopen_ns"]) > 0,
                            tag + "/open")
                    require(0 < row["p50_ns"] <= row["p95_ns"] <= row["pass_ns"], tag + "/warm")
                    require(row["warm_delta"] == row["warm"] - row["ready"]
                            and 0 < row["open_peak"] <= row["peak"], tag + "/RSS")
    require(data["profiles"] == summaries(cases, rounds), "summaries differ from trials")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        action, *argv = sys.argv[2:]
        if action == "info":
            result = info()
        elif action == "build":
            result = build(Path(argv[0]), argv[1])
        else:
            result = measure(Path(argv[0]), argv[1], int(argv[2]))
        print(json.dumps(result, allow_nan=False))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--check", type=Path, metavar="JSON", help="verify a saved result offline")
        paths = (*SIDES, "inputs", "notes", "work", "result")
        for label in paths:
            parser.add_argument("--" + label, type=Path)
        parser.add_argument("--rounds", type=int, default=6)
        options = parser.parse_args()
        if options.check:
            if any(getattr(options, k) for k in paths):
                parser.error("use --check on its own")
            check(json.loads(options.check.read_bytes()))
            print("Verified rankings, file digests, CLI samples and paired summaries.")
            sys.exit()
        for label in paths:
            if not getattr(options, label):
                parser.error("missing --" + label)
        if options.rounds < 2 or options.rounds % 2:
            parser.error("use a positive even number of paired rounds")
        run(options)
