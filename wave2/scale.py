"""Isolated builds, then three fresh-process warm samples per reader."""

import sqlite3
import subprocess

from .common import (
    ENGINES,
    ROOT,
    SIZE,
    core,
    digest,
    dump,
    guard,
    load,
    now,
    peak,
    percentiles,
    rss,
    shuffled,
    sys,
)


def size(path):
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def build(folder, engine, n):
    from indexpier import Index

    from native_rivals.controls import Tantivy

    base = folder / engine
    base.mkdir(exist_ok=True)
    start = now()
    if engine == "indexpier":
        with Index(base) as idx, (folder / "runs").open("rb") as rows:
            idx._encode = lambda line: line.rstrip(b"\n")
            idx.build(rows, codec="zstd")
    elif engine.startswith("indexpier-"):
        with Index(folder / "indexpier") as idx:
            idx.open()
            start = now()
            idx.freeze(
                base / "snapshot",
                format="mapped" if engine.endswith("mapped") else "sqlite",
            )
    elif engine == "tantivy":
        tv = Tantivy()
        tv.open(base, True)
        with (folder / "terms").open() as stream:
            for i, row in enumerate(stream):
                tv.put(i, row.rstrip())
        tv.commit(n)
        tv.close()
    else:
        conn = sqlite3.connect(base / "rank.db")
        with conn, (folder / "terms").open() as stream:
            conn.execute(
                "CREATE VIRTUAL TABLE corpus USING fts5(body,content='',tokenize='ascii')"
            )
            conn.executemany(
                "INSERT INTO corpus(body) VALUES(?)", ((s,) for s in stream)
            )
            conn.execute("INSERT INTO corpus(corpus) VALUES('optimize')")
        conn.execute("VACUUM")
        conn.close()
    return {"build_ns": now() - start, "disk_bytes": size(base), "build_peak": peak()}


def measure(folder, engine, n, r):
    from indexpier import Index, Snapshot

    from native_rivals.controls import Tantivy
    from passage_rank import Ranker

    base = folder / engine
    queries = load(folder / "fixture.json")["queries"]
    order = shuffled(range(len(queries)), r)
    start = now()
    if engine.startswith("indexpier"):
        if engine == "indexpier":
            idx = Index(base)
            idx.open()
        else:
            idx = Snapshot(base / "snapshot")
        rank = idx.search
        assert len(idx) == n
    elif engine == "tantivy":
        idx = Tantivy()
        assert idx.open(base, False) == n
        rank = idx.rank
    else:
        idx = Ranker(base, "multilingual")
        idx.db = sqlite3.connect(idx.path.as_uri() + "?mode=ro", uri=True)
        assert idx.db.execute("SELECT count(*) FROM corpus").fetchone()[0] == n
        rank = idx.rank
    elapsed = now() - start
    opened = rss()
    start = now()
    rank(queries[order[0]], 10)
    first = now() - start
    for i in order[1:25]:
        rank(queries[i], 10)
    times = [0] * len(order)
    results = [None] * len(order)
    for i in order:
        start = now()
        results[i] = rank(queries[i], 10)
        times[i] = now() - start
    memory = rss()
    high = peak()
    idx.close()
    assert all(results)
    return {
        "open_ns": elapsed,
        "first_query_ns": first,
        "rss_open_bytes": opened,
        "rss_warm_bytes": memory,
        "rss_peak_bytes": high,
        "warm": percentiles(times),
        "buckets": [percentiles(times[i : i + 256]) for i in range(0, 768, 256)],
        "times_ns": times,
        "ranking_sha256": digest(results),
    }


def run():
    points = [(t, n, e) for n in SIZE for t in ["S1", "S2"] for e in ENGINES]
    for r in [-1, 0, 1, 2]:
        for t, n, e in points if r < 0 else shuffled(points, r):
            folder = ROOT / f"{t}-{n}"
            target = folder / f"{e}-{r}.json"
            if target.exists():
                continue
            if r >= 0 and load(folder / f"{e}--1.json")["status"] != "ok":
                continue
            print(t, n, e, r, flush=True)
            try:
                p = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "wave2.scale",
                        folder.name,
                        e,
                        str(n),
                        str(r),
                    ],
                    check=True,
                    capture_output=True,
                    timeout=300,
                )
                row = dict(status="ok", **__import__("json").loads(p.stdout))
            except subprocess.TimeoutExpired:
                row = {"status": "timeout", "limit_s": 300}
            except subprocess.CalledProcessError as ex:
                print(ex.stderr.decode()[-700:], flush=True)
                row = {
                    "status": "failed",
                    "code": ex.returncode,
                    "reason": ex.stderr.decode().splitlines()[-1:] or ["signal"],
                }
            dump(target, row)


if __name__ == "__main__":
    guard()
    if len(sys.argv) == 1:
        run()
    else:
        core()
        _, name, engine, count, round_id = sys.argv
        f = ROOT / name
        print(
            __import__("json").dumps(
                build(f, engine, int(count))
                if round_id == "-1"
                else measure(f, engine, int(count), int(round_id))
            )
        )
