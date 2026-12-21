"""Run rankers on identical, pre-analyzed public inputs in fresh processes."""

import json
import sqlite3
import subprocess

from .common import (
    NEW,
    ROOT,
    Path,
    core,
    digest,
    dump,
    guard,
    load,
    now,
    percentiles,
    rss,
    shuffled,
    sys,
)
from .scale import size

MODES = ("A0", "A1", "A2", "A3", "A4")
CONTROLS = ("sqlite-fts5", "lucene", "tantivy")
CHECKS = (1, 10, 100, 1000, 5000)


def peak():
    # Linux ru_maxrss can include the high-water mark inherited from the
    # fixture-preparing parent. VmHWM starts with the exec'd address space.
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1]) * 1024
    raise RuntimeError("VmHWM missing")


def prepare(name):
    from native_rivals.run import checked_inputs
    from text_analysis import get_analyzer

    path = ROOT / name
    path.mkdir(exist_ok=True)
    docs, questions, _, hashes = checked_inputs(name, ROOT)
    analyzer = get_analyzer("multilingual")
    for stream, texts in [("docs", docs), ("queries", questions)]:
        flat, runs = [], []
        for doc in texts:
            parts = analyzer.runs(doc)
            terms = (
                analyzer.document(doc)
                if stream == "docs"
                else list(dict.fromkeys(analyzer.query(doc)))
            )
            check = []
            for p in parts:
                if p.startswith("w"):
                    check.append(p)
                else:
                    if stream == "docs" or len(p) == 1:
                        check.extend("u" + c for c in p)
                    check.extend("b" + p[j : j + 2] for j in range(len(p) - 1))
            assert (check if stream == "docs" else list(dict.fromkeys(check))) == terms
            flat.append(" ".join(terms))
            runs.append(parts)
        dump(path / (stream + "-terms.json"), flat)
        dump(path / (stream + "-runs.json"), runs)
        hashes[stream + "-terms"] = digest(flat)
    dump(
        path / "meta.json",
        {"input_sha256": hashes, "n": len(docs), "queries": len(questions)},
    )


def setup(mode, path):
    if mode in MODES:
        core(NEW if mode == "A4" else mode)
        from indexpier import Index

        return Index(path)
    if mode == "sqlite-fts5":
        from passage_rank import Ranker

        return Ranker(path, "multilingual")
    from native_rivals.controls import Lucene, Tantivy

    return (
        Tantivy()
        if mode == "tantivy"
        else Lucene(ROOT / "bin", ROOT / "lucene-core-10.6.1.jar")
    )


def build(name, mode):
    folder = ROOT / name
    base = folder / mode
    base.mkdir(exist_ok=True)
    idx = setup(mode, base)
    docs = load(folder / ("docs-runs.json" if mode in MODES else "docs-terms.json"))
    if mode in MODES:
        docs = [" ".join(x).encode() for x in docs]
        idx._encode = lambda row: row
    start = now()
    if mode in MODES:
        idx.build(docs, codec="zstd")
    elif mode == "sqlite-fts5":
        with sqlite3.connect(idx.path) as db:
            db.execute(
                "CREATE VIRTUAL TABLE corpus USING fts5(body,content='',tokenize='ascii')"
            )
            db.executemany("INSERT INTO corpus(body) VALUES(?)", ((s,) for s in docs))
            db.execute("INSERT INTO corpus(corpus) VALUES('optimize')")
        db.execute("VACUUM")
        db.close()
    else:
        idx.open(base, True)
        for i, row in enumerate(docs):
            idx.put(i, row)
        idx.commit(len(docs))
    idx.close()
    return {
        "build_ns": now() - start,
        "disk_bytes": size(base),
        "build_rss_peak": peak(),
        "peak_source": "VmHWM",
    }


def search(name, mode, r, spawned):
    folder = ROOT / name
    base = folder / mode
    idx = setup(mode, base)
    proc = now() - spawned
    n = load(folder / "meta.json")["n"]
    queries = load(
        folder / ("queries-runs.json" if mode in MODES else "queries-terms.json")
    )
    depth = 11 if name == "arguana" else 10
    if mode in MODES:

        def rank(q):
            return idx._native.rank(idx._index, q, depth)
    elif mode == "sqlite-fts5":

        def rank(q):
            if not q:
                return []
            expr = " OR ".join(f'"{t}"' for t in q.split())
            return [
                (i - 1, -s)
                for i, s in idx.db.execute(
                    "SELECT rowid,bm25(corpus) FROM corpus WHERE corpus MATCH ? "
                    "ORDER BY bm25(corpus),rowid LIMIT ?",
                    (expr, depth),
                )
            ]
    else:

        def rank(q):
            return idx.search(q, depth)

    m = len(queries)
    order = shuffled(range(m), r)
    start = now()
    if mode in MODES:
        idx.open()
        assert len(idx) == n
    elif mode == "sqlite-fts5":
        idx.db = sqlite3.connect(idx.path.as_uri() + "?mode=ro", uri=True)
        assert idx.db.execute("SELECT count(*) FROM corpus").fetchone()[0] == n
    else:
        assert idx.open(base, False) == n
    opening = now() - start
    opened = rss()
    start = now()
    rank(queries[order[0]])
    first = now() - start
    session = {}
    for i in range(1, max(4096, m, 5000 if name in ("ko", "fiqa") else 0)):
        if i in CHECKS:
            session[i] = now() - start if i > 1 else first
        rank(queries[order[i % m]])
    if name in ("ko", "fiqa"):
        session.setdefault(5000, now() - start)
    times = [0] * m
    hits = [None] * m
    begin = now()
    for j in order:
        start = now()
        hits[j] = rank(queries[j])
        times[j] = now() - start
    total = now() - begin
    warm = rss()
    high = peak()
    idx.close()
    if r == 0:
        dump(folder / (mode + "-hits.json"), hits)
    return {
        "proc_ns": proc,
        "open_ns": opening,
        "first_query_ns": first,
        "launch_ns": proc + opening + first,
        "rss_open": opened,
        "rss_warm": warm,
        "rss_peak": high,
        "peak_source": "VmHWM",
        "warm_total_ns": total,
        "warm": percentiles(times),
        "ranking_sha256": digest(hits),
        "session_query_ns": session,
    }


def run():
    from native_rivals.run import NAMES

    for name in NAMES:
        if not (ROOT / name / "meta.json").exists():
            print("prepare", name, flush=True)
            prepare(name)
    for r in [-1, 0, 1, 2]:
        for name, mode in shuffled(
            [(n, e) for n in NAMES for e in MODES + CONTROLS], r
        ):
            path = ROOT / name / f"{mode}-{r}.json"
            if path.exists():
                continue
            print(name, mode, r, flush=True)
            p = subprocess.run(
                [sys.executable, "-m", "wave2.fair", name, mode, str(r), str(now())],
                stdout=subprocess.PIPE,
                check=True,
            )
            dump(
                path,
                json.loads(
                    next(
                        line for line in p.stdout.splitlines() if line.startswith(b"{")
                    )
                ),
            )


if __name__ == "__main__":
    guard()
    if len(sys.argv) == 1:
        run()
    else:
        _, name, mode, r, spawned = sys.argv
        print(
            json.dumps(
                build(name, mode)
                if r == "-1"
                else search(name, mode, int(r), int(spawned))
            )
        )
