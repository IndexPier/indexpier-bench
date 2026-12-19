"""Measure readers in fresh processes, without a writer or the original corpus."""

from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns as now

SYNTHETIC = ("10000", "100000", "1000000")
READERS = ("indexpier", "snapshot", "lucene", "tantivy", "fts5")
PUBLIC = ("en", "ko", "zh", "ja", "es", "scifact", "arguana", "fiqa")
PASSES = 32


def rss():
    return int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())])) * 1024


def peak():
    high = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return high if sys.platform == "darwin" else high*1024


def read(name, root, spec):
    # Do not import the benchmark framework, NumPy or competing engines here.
    baseline = rss()
    with ExitStack() as stack:
        if name == "snapshot":
            from indexpier import Snapshot
        elif name == "indexpier":
            from indexpier import Index
        else:
            from text_analysis import get_analyzer
            analyzer = get_analyzer("multilingual")
            if name == "lucene":
                import jpype
                jpype.startJVM(*spec["flags"], classpath=spec["classpath"])
                stack.callback(jpype.shutdownJVM)
                lucene = jpype.JClass("LiveLucene")
            elif name == "tantivy":
                import tantivy
            elif name == "fts5":
                import sqlite3
            else:
                raise ValueError(name)
        ready = rss()
        start = now()
        if name == "snapshot":
            index = stack.enter_context(Snapshot(root / "snapshot.sqlite"))
            count = len(index)
        elif name == "indexpier":
            index = stack.enter_context(Index(root))
            index.open()
            count = len(index)
        elif name == "lucene":
            index = stack.enter_context(closing(lucene(str(root), True)))
            count = index.count()
        elif name == "tantivy":
            index = tantivy.Index.open(str(root))
            schema = index.schema
            searcher = index.searcher()
            count = searcher.num_docs
        else:
            db = stack.enter_context(closing(sqlite3.connect(
                (root / "rank.db").as_uri()+"?mode=ro", uri=True)))
            # Touch the schema without scanning the FTS docsize table.
            db.execute("SELECT rowid FROM corpus WHERE rowid=1").fetchone()
            count = None
        open_ns = now()-start
        opened = rss()
        if count is not None and count != spec["documents"]:
            raise ValueError("failed to reopen")

        def search(question):
            if name in ("indexpier", "snapshot"):
                ids = [i for i, _ in index.search(question, 10)]
            else:
                terms = list(dict.fromkeys(analyzer.query(question)))
                if not terms:
                    return 0
                if name == "lucene":
                    ids = [int(i) for i in list(index.rank(" ".join(terms), 10))[::2]]
                elif name == "tantivy":
                    q = tantivy.Query.boolean_query([
                        (tantivy.Occur.Should, tantivy.Query.term_query(schema, "body", t, "freq"))
                        for t in terms])
                    top = searcher.search(q, limit=10, count=False).hits
                    ids = searcher.fast_field_values("id", [addr for _, addr in top])
                else:
                    expr = " OR ".join(f'"{t}"' for t in terms)
                    ids = [i-1 for i, in db.execute("SELECT rowid FROM corpus WHERE corpus MATCH ? "
                           "ORDER BY bm25(corpus), rowid LIMIT 10", (expr,))]
            if len(ids) > 10 or any(i < 0 or i >= spec["documents"] for i in ids):
                raise ValueError("invalid result")
            return len(ids)

        questions = spec["queries"]
        if spec.get("synchronize"):
            for question in questions[:96]:
                search(question)
            questions = questions[96:]
            print("ready", flush=True)
            input()
        start = now()
        hits = sum(search(q) for q in questions)
        elapsed = now()-start
        if spec.get("synchronize"):
            print("done", flush=True)
            input()
        warm = rss()
        if not hits:
            raise ValueError("no results")
        result = dict(rss_baseline=baseline, rss_ready=ready, rss_open=opened, rss_warm=warm,
                      peak_bytes=peak(), open_ns=open_ns, hits=hits, pass_ns=elapsed)
        if spec.get("sustained"):
            # The parent streams one batch at a time. Do not retain the query
            # history or charge input parsing and RSS sampling to search time.
            passes = [{k: result[k] for k in ("rss_warm", "peak_bytes", "hits", "pass_ns")}]
            for _ in range(1, PASSES):
                batch = json.loads(sys.stdin.readline())
                if len(batch) != len(questions):
                    raise ValueError("wrong search batch size")
                start = now()
                matches = sum(search(q) for q in batch)
                elapsed = now() - start
                if matches != hits:
                    raise ValueError("unexpected hit count in sustained search")
                passes.append(dict(rss_warm=rss(), peak_bytes=peak(), hits=matches, pass_ns=elapsed))
            result["passes"] = passes
        elif spec.get("stress"):
            # These terms match every generated document. Keep their cost
            # separate from the selective mix. Each reader runs each query once.
            timings = []
            for text in ("request", "system audit", "cache retry log"):
                start = now()
                if search(text) != 10:
                    raise ValueError("unexpected result for a common term")
                timings.append(now()-start)
            result.update(common_ns=timings, rss_common=rss(), peak_common=peak())
        return result


def parallel(name, root, spec, workers, trials):
    """Start all readers before timing. Stop the clock when the last one replies."""
    from random import Random
    from live_bench import SEED
    rows = []
    for trial in range(trials):
        with ExitStack() as stack:
            children = []
            for j in range(workers):
                args = [sys.executable, str(Path(__file__).resolve()), "--reader", name, str(root)]
                proc = stack.enter_context(subprocess.Popen(
                    args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
                queries = list(spec["queries"])
                Random(SEED + trial*2+j).shuffle(queries)
                data = dict(spec, synchronize=True, queries=spec["queries"][:96] + queries)
                print(json.dumps(data), file=proc.stdin, flush=True)
                if proc.stdout.readline().strip() != "ready":
                    raise RuntimeError("reader startup failed")
                children.append(proc)
            start = now()
            for child in children:
                print(file=child.stdin, flush=True)
            for child in children:
                if child.stdout.readline().strip() != "done":
                    raise RuntimeError("reader failed")
            elapsed = now()-start
            for child in children:
                print(file=child.stdin, flush=True)
            measurements = [json.loads(child.stdout.readline()) for child in children]
            if any(p.wait() for p in children):
                raise RuntimeError("reader exited with an error")
            rows.append(dict(elapsed_ns=elapsed, readers=measurements))
    return rows


def measure(kind, name, data, jar, trials, workers, sustained=False):
    from random import Random
    from live_bench import corpus
    from standalone_scale import (document, engine, runtime, environment, query, SEED,
                                  FAMILIES, FLAGS, JAR_HASH, disk_bytes)
    from hashlib import sha256
    def batch(count, seed):
        rng = Random(seed)
        texts = [query(k, i) for k in FAMILIES for i in rng.sample(range(count), 256)]
        rng.shuffle(texts)
        return texts

    if name in PUBLIC:
        docs, queries, _, hashes = corpus(name, data)
        n = len(docs)
    else:
        n = int(name)
        docs = (document(i) for i in range(n))
        queries = batch(n, SEED)
        hashes = {}
    with TemporaryDirectory() as folder, TemporaryDirectory() as classes:
        root = Path(folder).resolve()
        spec = dict(queries=queries, documents=n)
        if kind == "lucene":
            if sha256(jar.read_bytes()).hexdigest() != JAR_HASH:
                raise ValueError("wrong Lucene jar")
            src = Path(__file__).with_name("LiveLucene.java")
            subprocess.run(["javac", "-proc:none", "-cp", str(jar), "-d", classes, str(src)], check=True)
            spec.update(flags=FLAGS, classpath=[str(jar.resolve()), classes])
        extra = {}
        with runtime(kind, jar) as env:
            with closing(engine("indexpier" if kind == "snapshot" else kind, root)) as builder:
                builder.build(docs)
                if kind == "snapshot":
                    start = now()
                    builder.index.freeze(root / "snapshot.sqlite")
                    extra["freeze_ns"] = now() - start
                    extra["source_bytes"] = builder.index.index_bytes
                    extra["export_process_peak"] = peak()
        del docs, builder
        size = (root / "snapshot.sqlite").stat().st_size if kind == "snapshot" else disk_bytes(root)
        if workers:
            return dict(engine=kind, corpus=name, documents=n, queries_per_reader=len(queries),
                        input_sha256=hashes, workers=workers, warmups=96, index_bytes=size, **extra,
                        trials=parallel(kind, root, spec, workers, trials), seed=SEED,
                        environment=environment() | env)
        spec["stress"] = name == "1000000" and not sustained
        if sustained:
            spec["sustained"] = True
            extra["passes"] = PASSES
        payload = json.dumps(spec) + "\n"
        if sustained:
            payload += "".join(json.dumps(batch(n, SEED+i)) + "\n" for i in range(1, PASSES))
        samples = []
        for _ in range(trials):
            result = subprocess.check_output(
                [sys.executable, str(Path(__file__).resolve()), "--reader", kind, str(root)],
                input=payload, text=True)
            samples.append(json.loads(result))
        if len(set(s["hits"] for s in samples)) != 1:
            raise ValueError("reader result count changed")
        return dict(engine=kind, corpus=name, documents=n, queries=len(queries),
                    index_bytes=size, samples=samples, seed=SEED, **extra,
                    input_sha256=hashes, environment=environment() | env)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--reader"]:
        print(json.dumps(read(sys.argv[2], Path(sys.argv[3]), json.loads(sys.stdin.readline()))))
    else:
        import argparse
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("engine", choices=READERS)
        parser.add_argument("corpus", choices=SYNTHETIC + PUBLIC)
        parser.add_argument("--data", type=Path)
        parser.add_argument("--jar", type=Path)
        parser.add_argument("--trials", type=int, default=3)
        parser.add_argument("--workers", type=int, choices=(1, 2),
                            help="measure synchronized throughput instead of reader startup")
        parser.add_argument("--sustained", action="store_true",
                            help="run 32 different batches on a single 1M reader")
        args = parser.parse_args()
        if args.sustained and (args.corpus != "1000000" or args.workers):
            parser.error("--sustained needs 1000000 and no --workers")
        if args.corpus in PUBLIC and args.data is None:
            parser.error("provide --data for public datasets")
        if args.engine == "lucene" and args.jar is None:
            parser.error("provide --jar for Lucene")
        if args.trials < 1:
            parser.error("--trials must be positive")
        print(json.dumps(measure(args.engine, args.corpus, args.data, args.jar, args.trials,
                                 args.workers, args.sustained)))
