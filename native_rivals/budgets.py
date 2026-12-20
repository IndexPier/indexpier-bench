"""Run fresh search workers under delegated Linux cgroup v2 memory limits."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from random import Random
from struct import pack
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns as now, sleep

ROOT = Path(__file__).resolve().parents[1]
NAMES = ("en", "ko", "zh", "ja", "es", "scifact", "arguana", "fiqa")
LIMITS = (32, 64, 128, 256)
SEED = 20261220
MODES = ("indexpier", "snapshot-1", "snapshot-4", "snapshot-16", "pisa-maxscore", "tantivy", "lucene")
PROTOTYPES = ("mapped", "packed")
ADVICE = ("packed-random", "packed-pairs")
READ_AHEAD = ("packed", *ADVICE, "pisa-maxscore", "tantivy")
EXTRA = (*PROTOTYPES, *ADVICE, "lucene-small")
PAIRED = {
    32: (*PROTOTYPES, "pisa-maxscore", "tantivy"),
    64: (*PROTOTYPES, "snapshot-16", "pisa-maxscore", "tantivy"),
    128: (*PROTOTYPES, "indexpier", "pisa-maxscore", "tantivy", "lucene-small"),
    256: (*PROTOTYPES, "indexpier", "pisa-maxscore", "tantivy", "lucene"),
}


def configuration(mode):
    if mode.startswith("snapshot-"):
        return "snapshot", int(mode.removeprefix("snapshot-"))
    if mode in ADVICE:
        return "packed", None
    if mode == "lucene-small":
        return "lucene", None
    return mode, None


def pack_queries(queries, path):
    """Keep the load generator's question strings out of the search heap."""
    offsets = [8 * (len(queries) + 1)]
    digest = sha256()
    with path.open("xb") as f:
        f.seek(offsets[0])
        for q in queries:
            raw = q.encode()
            f.write(raw)
            digest.update(pack("<Q", len(raw)))
            digest.update(raw)
            offsets.append(f.tell())
        f.seek(0)
        f.write(pack(f"<{len(offsets)}Q", *offsets))
    return digest.hexdigest()


def plan(modes, limits, names, rounds):
    for r in range(rounds):
        cells = [(b, n) for b in limits for n in names]
        Random(SEED + r).shuffle(cells)
        for b, n in cells:
            order = list(PAIRED[b] if modes is None else modes)
            Random(SEED + b + NAMES.index(n)).shuffle(order)
            shift = r * max(1, len(order) // rounds) % len(order)
            for mode in order[shift:] + order[:shift]:
                yield r, b, n, mode


def number(path):
    return int(path.read_text().strip())


def counters(path):
    return {key: int(value) for key, value in
            (line.split() for line in path.read_text().splitlines())}


def readiness(target_ms):
    """Delay a new trial if a fixed, engine-independent loop runs slowly."""
    if not target_ms:
        return {}
    started = now()
    trials = 0
    while True:
        begin = now()
        total = sum(range(1_000_000))
        end = now()
        if total != 499_999_500_000:
            raise RuntimeError("invalid calibration sum")
        trials += 1
        # Never reject or retry a measured result. After 20 s, run even on a busy host.
        if end - begin <= target_ms * 1_000_000 or end - started >= 20_000_000_000:
            return dict(probe_ns=end - begin, probe_count=trials, preparation_ns=end - started)
        sleep(1)


def limited(parent, cap, python, cfg, timeout):
    leaf = parent / f"indexpier-{os.getpid()}-{now()}"
    leaf.mkdir()
    try:
        for name, value in (("memory.max", cap << 20), ("memory.swap.max", 0)):
            (leaf / name).write_text(str(value))
            if number(leaf / name) != value:
                raise RuntimeError("limit was not applied")
        # Move only the new child. The monitor lives outside the leaf.
        cmd = ["/bin/sh", "-ec", 'echo "$$" > "$1/cgroup.procs"; shift; exec "$@"',
               "worker", str(leaf), python, "-B", "-m", "native_rivals.budget_worker"]
        cfg["launch"] = now()
        try:
            p = subprocess.run(cmd, input=json.dumps(cfg), capture_output=True, text=True,
                               timeout=timeout, cwd=ROOT)
        except subprocess.TimeoutExpired:
            p = None
        wall = now() - cfg["launch"]
        events = counters(leaf / "memory.events")
        if (leaf / "cgroup.procs").read_text().strip():
            raise RuntimeError("worker left a child process")
        stats = counters(leaf / "memory.stat")
        row = dict(cap_bytes=number(leaf / "memory.max"), peak=number(leaf / "memory.peak"),
                   swap=number(leaf / "memory.swap.peak"), max_events=events["max"],
                   pgmajfault=stats["pgmajfault"], pgscan=stats["pgscan"],
                   oom=events["oom"], kills=events["oom_kill"], wall_ns=wall)
        if row["swap"] or row["peak"] <= 0:
            raise ValueError("invalid cgroup measurement")
        if events["oom_kill"]:
            return dict(row, status="oom")
        if p is None:
            return dict(row, status="timeout")
        if p.returncode:
            raise RuntimeError(f"worker exited {p.returncode}: {p.stderr[-1600:]}")
        return dict(row, status="ok", **json.loads(p.stdout))
    finally:
        leaf.rmdir()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("--bin", type=Path, required=True)
    parser.add_argument("--jar", type=Path, required=True)
    parser.add_argument("--parent", type=Path, required=True,
                        help="delegated cgroup with +memory already enabled")
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument("--before", type=Path, help="optional VM-only preparation executable")
    parser.add_argument("--names", nargs="+", choices=NAMES, default=NAMES)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--modes", nargs="+", choices=MODES + EXTRA, default=MODES)
    group.add_argument("--paired", action="store_true", help="compare both prototypes with fresh controls")
    parser.add_argument("--limits", nargs="+", choices=LIMITS, type=int, default=LIMITS)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--scratch", type=Path, required=True, help="disk-backed scratch directory")
    parser.add_argument("--timeout", type=int, default=45)
    parser.add_argument("--probe-ms", type=int, default=0,
                        help="before each worker, wait up to 20 s for the CPU probe to reach this time")
    args = parser.parse_args()
    if args.probe_ms < 0:
        parser.error("probe time must be nonnegative")
    if args.rounds <= 0 or args.timeout <= 0:
        parser.error("rounds and timeout must be positive")
    for seq in (args.names, args.modes, args.limits):
        if len(set(seq)) != len(seq):
            parser.error("duplicate setting")
    if args.paired:
        args.modes = None
    if sys.platform != "linux" or "memory" not in (args.parent / "cgroup.subtree_control").read_text().split():
        parser.error("enable the cgroup v2 memory controller in a delegated subtree")
    with TemporaryDirectory(dir=args.scratch.resolve()) as staging:
        run(args, Path(staging))


def run(args, staging):
    spec = {}
    for name in args.names:
        folder = args.data.resolve() / name
        inputs = json.loads((folder / "inputs.json").read_bytes())
        queries = json.loads((folder / "queries.json").read_bytes())
        if len(queries) != inputs["questions"]:
            raise ValueError("query count")
        packed = staging / name
        digest = pack_queries(queries, packed)
        spec[name] = dict(inputs, data=str(folder), bin=str(args.bin.resolve()), digest=digest,
                          queries_file=str(packed), jar=str(args.jar.resolve()), first=queries[0])
        del queries
    failed = set()
    for r, cap, name, mode in plan(args.modes, args.limits, args.names, args.rounds):
        # A single failure disqualifies the cell. Never re-run until it passes.
        if (cap, name, mode) in failed:
            continue
        engine, cache = configuration(mode)
        cfg = dict(spec[name], engine=engine, cache_mib=cache, mib=cap, seed=SEED+r)
        cfg["small_java"] = mode == "lucene-small" or cap <= 64
        if mode in ADVICE:
            cfg["advice"] = mode
        probe = readiness(args.probe_ms)
        if args.before:
            subprocess.run([args.before], check=True)
        row = limited(args.parent.resolve(), cap, args.python.absolute(), cfg, args.timeout)
        if row["status"] != "ok":
            failed.add((cap, name, mode))
        print(json.dumps(dict(round=r, mib=cap, name=name, mode=mode, inputs=cfg["digest"], **probe, **row),
                         separators=(",", ":"), allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
