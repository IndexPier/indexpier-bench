"""One engine per fresh process. Measure build, search and committed writes."""

import argparse
from contextlib import contextmanager, closing
from hashlib import sha256
from importlib.metadata import version
import json
from math import isfinite
from pathlib import Path
import platform
from random import Random
import resource
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns as now

import jpype

from live_compare import FTS5, JAR_HASH, Lucene, MutableTantivy, disk_bytes
from live_bench import rss
from indexpier import Index

from standalone_run import ENGINES, FAMILIES, SEED

FLAGS = ["-Xms128m", "-Xmx1g", "--enable-native-access=ALL-UNNAMED",
         "--add-modules=jdk.incubator.vector"]


def document(i):
    return (f"request doc{i} system audit trace zone{i%1000} component team{i%10000} "
            f"cache retry log ticket queue change{(i*167)%65537} issue{(i*331)%8192} file{i%64}")


def query(kind, i):
    if kind == "id":
        return f"doc{i}"
    if kind == "pair":
        return f"team{i%10000} issue{(i*331)%8192}"
    if kind == "broad":
        return f"zone{i%1000} file{i%64}"
    raise ValueError(kind)


class Embedded:
    def __init__(self, root):
        self.index = Index(root)

    def build(self, docs):
        self.index.build(docs, codec="zstd")

    def rank(self, text, k):
        return self.index.search(text, k)

    def change(self, op, i, text):
        if op == "insert":
            if self.index.append(text) != i:
                raise RuntimeError("assigned ID")
        elif op == "delete":
            self.index.delete(i)
        else:
            self.index.replace(i, text)

    def close(self):
        self.index.close()


class Java(Lucene):
    def change(self, op, i, text):
        if op == "delete":
            self.index.delete(i)
        else:
            self.index.put(i, " ".join(self.analyzer.document(text)), op == "replace")
        self.index.refresh(True)


class Rust(MutableTantivy):
    def change(self, op, i, text):
        if op != "insert":
            self.writer.delete_documents_by_term("key", str(i))
        if op != "delete":
            self.add(i, text)
        self.commit()


class SQLite(FTS5):
    def build(self, docs):
        self.db = sqlite3.connect(self.path)
        self.db.execute("PRAGMA synchronous=FULL")
        with self.db:
            self.db.execute("CREATE VIRTUAL TABLE corpus USING fts5("
                            "body, content='', contentless_delete=1, tokenize='ascii')")
            self.db.executemany("INSERT INTO corpus(rowid,body) VALUES (?,?)",
                                ((i, " ".join(self.analyzer.document(text)))
                                 for i, text in enumerate(docs, 1)))

    def change(self, op, i, text):
        with self.db:
            if op != "insert":
                self.db.execute("DELETE FROM corpus WHERE rowid=?", (i+1,))
            if op != "delete":
                self.db.execute("INSERT INTO corpus(rowid,body) VALUES (?,?)",
                                (i+1, " ".join(self.analyzer.document(text))))


def engine(name, root):
    if name == "indexpier":
        return Embedded(root)
    if name == "fts5":
        return SQLite(root, "multilingual")
    if name == "lucene":
        return Java(root, commit=True)
    if name == "tantivy":
        return Rust(root)
    raise ValueError(name)


@contextmanager
def runtime(name, jar):
    if name != "lucene":
        yield {}
        return
    if jar is None or sha256(jar.read_bytes()).hexdigest() != JAR_HASH:
        raise ValueError("expected lucene-core-10.6.1.jar")
    with TemporaryDirectory() as classes:
        src = Path(__file__).with_name("LiveLucene.java")
        subprocess.run(["javac", "-proc:none", "-cp", str(jar), "-d", classes, str(src)], check=True)
        jpype.startJVM(*FLAGS, classpath=[str(jar), classes])
        try:
            yield dict(lucene=str(jpype.JClass("org.apache.lucene.util.Version").LATEST),
                       jdk=str(jpype.java.lang.System.getProperty("java.version")), jvm_flags=FLAGS)
        finally:
            jpype.shutdownJVM()


def check_hits(hits, n, target=None):
    if not hits or len(hits) > 10 or len(set(i for i, _ in hits)) != len(hits):
        raise ValueError("invalid hits")
    if any(not (0 <= i < n and isfinite(value)) for i, value in hits):
        raise ValueError("invalid result")
    if target is not None and hits[0][0] != target:
        raise ValueError(f"expected {target}, got {hits[0][0]}")


def mutations(idx, n, count, rng):
    samples = {op: [] for op in ("insert", "replace", "delete")}
    for j, target in enumerate(rng.sample(range(n), count)):
        added = n+j
        for op, i, text, test, expected in (
            ("insert", added, document(added), f"doc{added}", [added]),
            ("replace", target, document(target).replace(f"doc{target} ", f"edit{target} "),
             f"edit{target}", [target]),
            ("delete", added, None, f"doc{added}", []),
        ):
            start = now()
            idx.change(op, i, text)
            ready = now()
            hits = idx.rank(test, 10)
            end = now()
            if [doc for doc, _ in hits] != expected:
                raise ValueError(f"{op} not visible")
            if op == "replace" and idx.rank(f"doc{target}", 10):
                raise ValueError("old token survived")
            samples[op].append([ready-start, end-ready])
    return samples


def trial(name, n, seed, count, edits):
    rng = Random(seed)
    queries = [(kind, i, query(kind, i)) for kind in FAMILIES for i in rng.sample(range(n), count)]
    rng.shuffle(queries)
    with TemporaryDirectory() as folder:
        root = Path(folder)
        base = rss()
        start = now()
        with closing(engine(name, root)) as idx:
            idx.build(document(i) for i in range(n))
            build = now() - start
            built = rss()
            size = disk_bytes(root)
            for kind, i, text in queries[:96]:
                check_hits(idx.rank(text, 10), n, None if kind == "broad" else i)
            latency = {kind: [] for kind in FAMILIES}
            for kind, i, text in queries:
                start = now()
                hits = idx.rank(text, 10)
                elapsed = now() - start
                check_hits(hits, n, None if kind == "broad" else i)
                latency[kind].append(elapsed)
            warm = rss()
            changes = mutations(idx, n, edits, rng)
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            return dict(engine=name, documents=n, seed=seed, build_ns=build, index_bytes=size,
                        rss_before=base, rss_built=built, rss_warm=warm,
                        peak_bytes=peak if sys.platform == "darwin" else peak*1024,
                        query_ns=latency, edit_lookup_ns=changes)


def environment():
    return dict(platform=platform.platform(), python=platform.python_version(),
                sqlite=sqlite3.sqlite_version, **{k: version(k) for k in
                ("jpype1", "tantivy", "snowballstemmer", "indexpier")})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", choices=ENGINES)
    parser.add_argument("--jar", type=Path)
    parser.add_argument("--size", type=int, default=10_000)
    parser.add_argument("--count", type=int, default=256)
    parser.add_argument("--edits", type=int, default=12)
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()
    with runtime(args.engine, args.jar) as runtime_env:
        result = trial(args.engine, args.size, args.seed, args.count, args.edits)
        result["environment"] = environment() | runtime_env
    print(json.dumps(result, separators=(",", ":")))
