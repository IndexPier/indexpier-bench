"""Compare the same exact-token file path results, with and without a persistent index."""
import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
from itertools import chain
import json
from math import ceil
from pathlib import Path
import platform
import random
import re
import sqlite3
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns as clock

from exact_index import FtsIndex, PackedIndex, ParallelIndex, ResidentIndex
from indexpier_bench import ALL, QUERIES, make_corpus
from korquad_bench import prepare
from qa_data import OFFICIAL, official
from scan_bench import Scan

SQUAD_TRAIN = "3527663986b8295af4f7fcdff1ba1ff3f72d07d61a20f487cb238a6ef92fd955"
RG = ("rg", "--no-config", "--no-ignore", "--hidden", "--color=never", "--null")


def rg_output(root, options, stdin=b""):
    result = subprocess.run([*RG, *options, "."], input=stdin, stdout=subprocess.PIPE, cwd=root)
    if result.returncode not in (0, 1):
        raise RuntimeError(f"ripgrep exited with {result.returncode}")
    return result.stdout


def rg_single(root, token):
    # Both corpora store one normalized line per file, including outer spaces.
    out = rg_output(root, ("--fixed-strings", "--files-with-matches", "--", b" " + token + b" "))
    return out.removesuffix(b"\0").split(b"\0") if out else []


def rg_batch(root, tokens, options=(), *, simple_words=False):
    # Adjacent tokens share a separator. Only the generated vocabulary guarantees
    # that -w agrees with ASCII spaces (e.g. "km²의" must not match "의").
    result = {t: set() for t in tokens}
    if simple_words:
        flags = ("--fixed-strings", "--word-regexp")
        patterns = b"\n".join(tokens)
    else:
        flags = ("--pcre2", "--no-unicode")
        patterns = b"(?<= )(?:" + b"|".join(map(re.escape, tokens)) + b")(?= )"
    out = rg_output(root, (*options, *flags, "--with-filename", "--no-line-number", "--no-heading",
                           "--only-matching", "--file", "-"), patterns+b"\n")
    for line in out.splitlines():
        path, term = line.split(b"\0")
        result[term].add(path)
    return result


def inputs(args, root):
    if args.corpus == "synthetic":
        n = args.files_per_folder
        paths, size, numbers = make_corpus(root, args.seed, n)
        # All keys are present. Each one must return one path from every folder.
        trace = [(f"key{i:03}".encode(), "present", [f*n+i for f in ALL]) for i in numbers]
        return paths, trace, dict(corpus_bytes=size)
    if args.corpus == "korquad":
        articles = official(args.source, "train")
        digest = OFFICIAL["train"]
    else:
        data = args.source.read_bytes()
        digest = sha256(data).hexdigest()
        if digest != SQUAD_TRAIN:
            raise ValueError("expected the original SQuAD v1.1 training file")
        articles = json.loads(data)["data"]
    # Use the same balanced trace as scan_bench. Keep the 60-word sampling pools
    # fixed when shortening the trace, including the pool of frequent terms.
    paths, trace, meta = prepare(articles, root, args.seed, max(60, args.per_group))
    seen, selected = Counter(), []
    for row in trace:
        if seen[row[1]] < args.per_group:
            seen[row[1]] += 1
            selected.append(row)
    meta["input_sha256"] = digest
    return paths, selected, meta


class MappedFts(FtsIndex):
    def open(self):
        self.close()
        self.db = sqlite3.connect(self.path.as_uri()+"?immutable=1", uri=True)
        limit = self.db.execute(f"PRAGMA mmap_size={self.index_bytes}").fetchone()
        self.stats["mmap_bytes"] = limit[0] if limit else 0


class MemoryFts(FtsIndex):
    """Disposable index for one session, without file export, optimize or vacuum."""

    def build(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("CREATE VIRTUAL TABLE terms USING fts5(body, content='', "
                        "tokenize='ascii', detail=none, columnsize=0)")
        self.db.executemany("INSERT INTO terms(rowid, body) VALUES(?,?)",
                            ((i, p.read_text(encoding="utf-8"))
                             for i, p in enumerate(chain.from_iterable(self.paths), 1)))
        self.db.commit()
        self.index_bytes = 0
        pages = self.db.execute("PRAGMA page_count").fetchone()[0]
        self.stats = dict(database_bytes=pages*self.db.execute("PRAGMA page_size").fetchone()[0])

    def open(self):
        pass  # Keep the live connection.


ENGINES = {"ram-scan": lambda root, paths: Scan(paths, memory=True),
           "fts5": FtsIndex, "fts5-mmap": MappedFts, "packed": PackedIndex,
           "resident-ids": ResidentIndex, "resident": ResidentIndex, "memory": ResidentIndex,
           "fts5-ram": MemoryFts, "ram1": lambda root, paths: ParallelIndex(paths, 1),
           "ram4": lambda root, paths: ParallelIndex(paths, 4)}
RAM_READERS = ("memory", "ram1", "ram4")


def searches(lookup, questions):
    times = []
    for word, expected in questions:
        start = clock()
        matches = lookup(word.encode())
        times.append(clock() - start)
        if len(matches) != len(expected) or set(matches) != expected:
            raise RuntimeError("incorrect file paths")
    ordered = sorted(times)
    return dict(p50_ns=ordered[ceil(.50*len(times))-1], p95_ns=ordered[ceil(.95*len(times))-1],
                total_ns=sum(times), query_ns=times)


def unpack(line):
    if not line.endswith(b"\n"):
        raise RuntimeError("incomplete lookup response")
    return line[:-1].split(b"\0") if line != b"\n" else []


def id_lookup(proc, labels):
    from _impact_native import resolve_paths
    names = tuple(labels.read_bytes().split(b"\0"))
    width = 2 if len(names) <= 65536 else 4
    read = proc.stdout.read

    def lookup(token):
        proc.stdin.write(token+b"\n")
        proc.stdin.flush()
        header = read(4)
        size = int.from_bytes(header, "little")
        if len(header) != 4 or size > width*len(names):
            raise RuntimeError("invalid response header")
        body = read(size)
        if len(body) != size:
            raise RuntimeError("incomplete document IDs")
        return resolve_paths(body, names)
    return lookup


def worker(method, root, paths, questions):
    """Include Python startup per lookup or keep one separate process for all lookups."""
    with TemporaryDirectory() as tmp:
        snapshot = Path(tmp)
        start = clock()
        labels = snapshot / "names.bin"
        labels.write_bytes(b"\0".join(b"./"+p.relative_to(root).as_posix().encode()
                                      for p in chain.from_iterable(paths)))
        index = PackedIndex(snapshot, paths)
        index.build()
        built = clock()
        cmd = [sys.executable, "-S", str(Path(__file__).with_name("file_worker.py")), method, tmp]
        if method == "once":
            opened = built

            def lookup(token):
                return unpack(subprocess.check_output(cmd, input=token+b"\n"))
            result = searches(lookup, questions)
        else:
            with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=65536) as proc:
                if proc.stdout.readline() != b"READY\n":
                    raise RuntimeError("the resident reader did not start")
                if method == "pipe-ids":
                    lookup = id_lookup(proc, labels)
                else:
                    def lookup(token):
                        proc.stdin.write(token+b"\n")
                        proc.stdin.flush()
                        return unpack(proc.stdout.readline())
                opened = clock()
                result = searches(lookup, questions)
                proc.stdin.close()
            if proc.returncode != 0:
                raise RuntimeError("the resident reader did not stop cleanly")
        result.update(build_ns=built-start, open_ns=opened-built, index_bytes=index.index_bytes,
                      path_bytes=labels.stat().st_size)
        return result


def measure(method, root, paths, questions, *, simple_words=False):
    if method in ("once", "pipe", "pipe-ids"):
        return worker(method, root, paths, questions)
    if method in ("rg-batch", "rg1-batch"):
        options = ("--threads=1",) if method == "rg1-batch" else ()
        start = clock()
        matches = rg_batch(root, [q.encode() for q, _ in questions], options, simple_words=simple_words)
        elapsed = clock() - start
        if matches != {q.encode(): expected for q, expected in questions}:
            raise RuntimeError("incorrect batch results")
        return dict(total_ns=elapsed)
    if method == "rg":
        return searches(lambda token: rg_single(root, token), questions)
    with TemporaryDirectory() as scratch, closing(ENGINES[method](Path(scratch), paths)) as index:
        start = clock()
        names = tuple(b"./" + p.relative_to(root).as_posix().encode() for p in chain.from_iterable(paths))
        if method in RAM_READERS:
            index.load_paths(names)
        else:
            index.build()
        built = clock()
        if method in RAM_READERS:
            lookup = index.lookup
        elif method == "resident":
            index.open(labels=names)
            lookup = index.lookup
        else:
            index.open()

            def lookup(token):
                return [names[j] for j in index.lookup(token)]
        opened = clock()
        result = searches(lookup, questions)
        result.update(build_ns=built-start, open_ns=opened-built, index_bytes=index.index_bytes,
                      path_bytes=sum(map(sys.getsizeof, names)) + sys.getsizeof(names), **index.stats)
        return result


STANDARD = ["rg", "rg-batch", "ram-scan", "fts5", "fts5-mmap", "packed", "resident-ids", "resident"]
CONTROLS = ["once", "pipe", "pipe-ids", "memory", "rg1-batch"]
STARTUP = ["ram1", "ram4", "memory", "fts5-ram", "rg-batch"]


def run(args):
    version = None
    if any(name.startswith("rg") for name in args.methods):
        version = subprocess.check_output(["rg", "--version"], text=True).splitlines()[0]
    trials = []
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        paths, trace, meta = inputs(args, root)
        labels = [p.relative_to(root).as_posix() for p in chain.from_iterable(paths)]
        questions = [(t.decode(), {("./"+labels[i]).encode() for i in ids}) for t, _, ids in trace]
        if len(set(t for t, _ in questions)) != len(questions):
            raise ValueError("expected distinct queries")
        methods = args.methods
        for trial in range(args.trials):
            order = methods.copy()
            if args.balanced:
                random.Random(args.seed).shuffle(order)
                order = order[trial:] + order[:trial]
            else:
                random.Random(args.seed+trial).shuffle(order)
            rows = {}
            for method in order:
                result = measure(method, root, paths, questions, simple_words=args.corpus == "synthetic")
                result["with_setup_ns"] = (result["total_ns"] + result.get("build_ns", 0) +
                                           result.get("open_ns", 0))
                rows[method] = result
                print(args.corpus, trial+1, method, round(result["total_ns"]/1e6, 3), "ms",
                      file=sys.stderr, flush=True)
            trials.append(rows)
    summary = {m: {k: median(t[m][k] for t in trials) for k in trials[0][m] if k != "query_ns"}
               for m in methods}
    if args.balanced:
        meta["balanced"] = True
    return dict(corpus=args.corpus, seed=args.seed, files=len(labels), queries=len(questions),
                groups=[label for _, label, _ in trace], hits=[len(ids) for _, _, ids in trace],
                rg=version, python=platform.python_version(), sqlite=sqlite3.sqlite_version,
                os=platform.platform(), median=summary, trials=trials, **meta)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", choices=("synthetic", "squad", "korquad"))
    parser.add_argument("source", type=Path, nargs="?", help="original training JSON for squad or korquad")
    parser.add_argument("--files-per-folder", type=int, default=5000, help="synthetic files per folder")
    parser.add_argument("--per-group", type=int, default=12, help="words per frequency group in QA data")
    parser.add_argument("--methods", nargs="+", choices=list(dict.fromkeys(STANDARD+CONTROLS+STARTUP)),
                        default=STANDARD)
    parser.add_argument("--balanced", action="store_true", help="run each method once in each position")
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20261219)
    args = parser.parse_args()
    if args.balanced and args.trials != len(args.methods):
        parser.error("balanced order requires one trial per method")
    if len(set(args.methods)) != len(args.methods):
        parser.error("choose distinct methods")
    if (args.corpus == "synthetic") != (args.source is None):
        parser.error("give a source only for squad or korquad")
    if args.files_per_folder < QUERIES or args.trials < 1 or args.per_group < 1:
        parser.error(f"use at least {QUERIES} files per folder and positive trials and group sizes")
    print(json.dumps(run(args), indent=2))
