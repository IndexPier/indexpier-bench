"""Compare peak RSS for two installed IndexPier CLIs on generated folder data."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from random import Random
import resource
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from standalone_run import FAMILIES, SEED, document, query

STAGES = ("index", "refresh", "edit", "status", "freeze", "editable", "snapshot", "verify")


def worker(args):
    # One fresh parent per command so RUSAGE_CHILDREN covers exactly one CLI.
    data = sys.stdin.buffer.read()
    start = perf_counter_ns()
    result = subprocess.run(args, input=data, stdout=subprocess.PIPE, check=True)
    elapsed = perf_counter_ns() - start
    high = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    info = dict(elapsed_ns=elapsed, peak_bytes=high if sys.platform == "darwin" else high*1024)
    sys.stdout.buffer.write(json.dumps(info).encode() + b"\n" + result.stdout)


def fixture(first):
    return [document(i) + "\n"*32 for i in range(first, first+1000)]


def trial(tool, n, number):
    result = dict(version=subprocess.check_output([tool, "--version"], text=True).strip(),
                  passages=n, trial=number, seed=SEED, queries=768)

    def run(stage, *args, payload=b""):
        cmd = [sys.executable, "-S", str(Path(__file__).resolve()), "--worker", tool, *args]
        raw = subprocess.check_output(cmd, input=payload)
        metric, output = raw.split(b"\n", 1)
        result[stage] = json.loads(metric)
        return [json.loads(line) for line in output.splitlines()]

    rng = Random(SEED)
    texts = [query(k, i) for k in FAMILIES for i in rng.sample(range(n), 256)]
    rng.shuffle(texts)
    data = ("\n".join(texts) + "\n").encode()
    with TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        src, db, frozen = root / "docs", root / "db", root / "v1.sqlite"
        src.mkdir()
        for i in range(0, n, 1000):
            (src / f"events-{i:07d}.txt").write_text("".join(fixture(i)))
        build = ["index", src, "--db", db, "--json"]
        initial, = run("index", *build)
        refresh, = run("refresh", *build)
        info, = run("status", "status", "--db", db, "--json")
        export, = run("freeze", "freeze", frozen, "--db", db, "--json")
        if any(r["passages"] != n for r in (initial, refresh, info, export)):
            raise ValueError("wrong passage count")
        if (initial["files"], initial["added"], info["revision"], export["revision"]) != (n//1000, n, 1, 1):
            raise ValueError("wrong file count or revision")
        if any(refresh[k] for k in ("added", "updated", "removed", "skipped")):
            raise ValueError("unchanged folder caused a write")
        result.update(editable_bytes=initial["bytes"], snapshot_bytes=export["bytes"])
        search = ["search", "--stdin", "-k", "10"]
        before = run("editable", *search, "--db", db, payload=data)
        # A snapshot must answer without reading the live database or the files.
        src.rename(root / "offline")
        db.rename(root / "offline-db")
        after = run("snapshot", *search, "--snapshot", frozen, payload=data)
        if len(before) != len(texts) or before != after:
            raise ValueError("different CLI results")
        hits = [r["hits"] for r in before]
        if sum(map(len, hits)) != (3164 if n == 10000 else 5376):
            raise ValueError("unexpected result count")
        # Include every score, line, relative file name and preview. Omit local roots.
        result["hit_sha256"] = sha256(json.dumps(hits, sort_keys=True).encode()).hexdigest()
        (root / "offline").rename(src)
        (root / "offline-db").rename(db)
        changes = fixture(0)
        changes[0] = changes[0].replace("doc0 ", "editzero ")
        changes[1] = "\n"*32
        changes.append(document(n) + "\n"*32)
        (src / "events-0000000.txt").write_text("".join(changes))
        edited, = run("edit", *build)
        if [edited[k] for k in ("updated", "removed", "added", "passages")] != [1, 1, 1, n]:
            raise ValueError("wrong change count")
        checks = f"editzero\ndoc0\ndoc1\ndoc{n}\n".encode()
        rows = run("verify", *search, "--db", db, payload=checks)
        if [[item["line"] for item in row["hits"]] for row in rows] != [[1], [], [], [32001]]:
            raise ValueError("edits were not visible")
    return result


def compare(dest, baseline, current, size):
    dest.mkdir(parents=True)
    for number in range(4):
        order = [("baseline", baseline), ("current", current)]
        for name, tool in (order if number % 2 == 0 else reversed(order)):
            print(name, number+1, flush=True)
            record = trial(tool, size, number+1)
            with (dest / f"{name}-{number+1}.json").open("x") as file:
                print(json.dumps(record), file=file)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(sys.argv[2:])
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("output", type=Path)
        parser.add_argument("baseline", type=Path)
        parser.add_argument("current", type=Path)
        parser.add_argument("--size", type=int, choices=(10_000, 100_000, 1_000_000), default=1_000_000)
        args = parser.parse_args()
        compare(args.output, args.baseline.resolve(), args.current.resolve(), args.size)
