"""Compare committed edits and exact rankings with the original FP32 evidence index."""

import argparse
from contextlib import ExitStack, closing
from functools import partial
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
from random import Random
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns as now
from zipfile import ZipFile
import zlib

from context_bench import packet, retained
from impact_index import ImpactIndex
from live_index import BLOCK, LiveIndex, zstd
from qa_data import load_qa

SEED = 20261219
QA = {"en": ("squad-dev", ""), "ko": ("reserved", ""),
      "zh": ("json", "xquad.zh.json"), "ja": ("json", "jaquad.json"),
      "es": ("json", "sqac-test.json")}
BEIR = {
    "scifact": "536e14446a0ba56ed1398ab1055f39fe852686ecad24a6306c80c490fa8e0165",
    "arguana": "cfdf79adce27a401b3cd3ea267903134dbfab2c6afeb95d7fe5724a00bf7557b",
    "fiqa": "32c7df99ed21252fdfb2cf3f5673502a8d245ee0c44c4a133570d92ce2b3ad02",
}


def corpus(name, folder):
    if name in QA:
        split, path = QA[name]
        docs, cases, hashes = load_qa(folder / path, split, SEED)
        return docs, [c.question for c in cases], cases, hashes
    archive = folder / (name + ".zip")
    digest = sha256(archive.read_bytes()).hexdigest()
    if digest != BEIR[name]:
        raise ValueError("unexpected BEIR archive")
    with ZipFile(archive) as data:
        with data.open(name + "/corpus.jsonl") as lines:
            docs = [(r.get("title", "").strip() + " " + r["text"].strip()).strip()
                    for r in map(json.loads, lines)]
        with data.open(name + "/qrels/test.tsv") as lines:
            next(lines)
            selected = {line.decode().split("\t")[0] for line in lines}
        with data.open(name + "/queries.jsonl") as lines:
            queries = [r["text"] for r in map(json.loads, lines) if str(r["_id"]) in selected]
    if len(queries) != len(selected) or not queries:
        raise ValueError("incomplete BEIR test split")
    # Compare unfiltered top 11. A downstream evaluator can exclude the query document.
    return docs, queries, None, {name: digest}


def create(mode, root):
    if mode == "static":
        return ImpactIndex(root, 32, "multilingual", backend="native", scoring="evidence")
    return LiveIndex(root)


def build(mode, index, docs):
    if mode == "static":
        index.build(docs)
        index.open()
    else:
        index.build(docs, codec=mode)


def rss():
    return int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())])) * 1024


def probe():
    """Run in a fresh process with questions and dependencies, without source documents."""
    import numpy  # Load before the baseline in both processes.
    mode, root, k = sys.argv[1:]
    k = int(k)
    queries = json.load(sys.stdin)
    with closing(create(mode, Path(root))) as index:
        before = rss()
        start = now()
        index.open()
        elapsed = now() - start
        loaded = rss()
        for q in queries:
            index.rank(q, k)
        warm = rss()
    print(json.dumps(dict(open_ns=elapsed, rss_before=before, rss_open=loaded, rss_warm=warm)))


def verify(indexes, queries, k, *, remap=None, prompt=None):
    """Compare every returned ID and float outside timing. Never log input strings."""
    for j, q in enumerate(queries):
        expected = indexes["static"].rank(q, k)
        if remap is not None:
            expected = [(remap[i], score) for i, score in expected]
        for mode, idx in indexes.items():
            if mode == "static":
                continue
            hits = idx.rank(q, k)
            if hits != expected:
                raise RuntimeError(f"{mode} rank mismatch at query {j}")
        if prompt is not None:
            prompt(j, q, expected)
    return len(queries)


def search(indexes, queries, k, repeats):
    rng = Random(SEED)
    times = {key: [] for key in indexes}
    order = list(indexes)
    sequence = queries.copy()
    # One first pass followed by a multiple of len(order) warm passes.
    for _ in range(repeats + 1):
        rng.shuffle(sequence)
        for name in order:
            idx = indexes[name]
            start = now()
            for q in sequence:
                idx.rank(q, k)
            times[name].append(now() - start)
        order = order[1:] + order[:1]
    return times


def marks(docs, count):
    targets = Random(SEED).sample(range(len(docs)), count)
    return [(i, f"idxedit{i}v0", f"idxedit{i}v1") for i in targets]


def check_marker(engine, marker, expected):
    if [i for i, _ in engine.rank(marker, 7)] != expected:
        raise RuntimeError("marker verification failed")


def timed_edit(index, replace, doc_id, old_mark, new_mark):
    check_marker(index, old_mark, [doc_id])
    check_marker(index, new_mark, [])
    start = now()
    replace()
    ready = now()
    hits = index.rank(new_mark, 7)
    end = now()
    if [i for i, _ in hits] != [doc_id]:
        raise RuntimeError("new marker is not visible")
    check_marker(index, old_mark, [])
    return {"ready_ns": ready - start, "lookup_ns": end - ready, "total_ns": end - start}


def edits(indexes, original, queries, k, count, rows):
    docs = original.copy()
    changes = marks(docs, count)
    for i, old, _ in changes:
        docs[i] += " " + old
    for mode, idx in indexes.items():
        build(mode, idx, docs)
        rows[mode]["one_edit"] = []
        if mode != "static":
            rows[mode]["change_length"] = []
    order = list(indexes)
    for i, old, new in changes:
        docs[i] = original[i] + " " + new
        for mode in order:
            idx = indexes[mode]
            action = (partial(build, mode, idx, docs) if mode == "static" else
                      partial(idx.replace, i, docs[i]))
            rows[mode]["one_edit"].append(timed_edit(idx, action, i, old, new))
        order = order[1:] + order[:1]
    for idx in indexes.values():
        for i, old, new in changes:
            check_marker(idx, old, [])
            check_marker(idx, new, [i])
    checked = {"after_marker_swaps": verify(indexes, queries, k)}

    # Length changes affect BM25 scores for terms outside the edited passage.
    # Follow each write with a real question, then the next 31 queries.
    rng = Random(SEED + 1)
    for i in rng.sample(range(len(docs)), min(len(docs), 31)):
        docs[i] += " " + original[rng.randrange(len(docs))][:180] + " idxlong" + str(i)
        sample = rng.sample(queries, min(len(queries), 32))
        for mode, idx in indexes.items():
            if mode == "static":
                continue
            start = now()
            idx.replace(i, docs[i])
            ready = now()
            idx.rank(sample[0], k)
            first = now()
            for q in sample[1:]:
                idx.rank(q, k)
            end = now()
            for q in sample:
                idx.rank(q, k)
            replay = now()
            rows[mode]["change_length"].append([ready-start, first-ready, end-start, replay-end])
    ref = indexes["static"]
    build("static", ref, docs)
    checked["after_length_changes"] = verify(indexes, queries, k)
    for mode, idx in indexes.items():
        rows[mode]["edited_bytes"] = idx.index_bytes
        idx.open()
    checked["after_reopen"] = verify(indexes, queries, k)

    # A compact rebuild has different document IDs. Compare in the live ID space.
    removed = {i for i, _, _ in changes}
    keep = [i for i in range(len(docs)) if i not in removed]
    extra = [docs[i] for i in sorted(removed)[:3]]
    remap = keep + list(range(len(docs), len(docs) + len(extra)))
    build("static", ref, [docs[i] for i in keep] + extra)
    for mode, idx in indexes.items():
        if mode != "static":
            added = idx.apply(dict.fromkeys(removed), additions=extra)
            if list(added) != remap[len(keep):] or idx.n != len(remap):
                raise RuntimeError("unexpected document IDs")
            idx.open()
    checked["after_delete_append_reopen"] = verify(indexes, queries, k, remap=remap)
    return checked


def run(name, folder, codecs, trials, count, tokens):
    import numpy
    docs, queries, cases, hashes = corpus(name, folder)
    if not 0 < count < len(docs):
        raise ValueError("expected fewer edits than documents")
    k = 7 if cases else 11
    modes = ["static", *codecs]
    rows = {mode: {"build_ns": []} for mode in modes}
    env = dict(platform=platform.platform(), python=platform.python_version(),
               sqlite=sqlite3.sqlite_version, numpy=numpy.__version__, zlib=zlib.ZLIB_RUNTIME_VERSION,
               snowballstemmer=version("snowballstemmer"))
    if "zstd" in codecs:
        if zstd is None:
            raise ImportError("--codecs zstd requires compression.zstd")
        env["zstd"] = zstd.zstd_version
    out = dict(corpus=name, documents=len(docs), questions=len(queries), input_sha256=hashes,
               environment=env, seed=SEED, block=BLOCK, k=k, results=rows)
    with ExitStack() as stack:
        indexes = {}
        for j in range(trials):
            for mode in modes:
                with ExitStack() as trial:
                    lifetime = stack if j == trials - 1 else trial
                    root = Path(lifetime.enter_context(TemporaryDirectory()))
                    start = now()
                    idx = lifetime.enter_context(closing(create(mode, root)))
                    build(mode, idx, docs)
                    row = rows[mode]
                    row["build_ns"].append(now()-start)
                    if j == trials - 1:
                        row["index_bytes"] = sum(f.stat().st_size for f in root.iterdir() if f.is_file())
                        indexes[mode] = idx
                    del idx
            modes = modes[1:] + modes[:1]
        times = search(indexes, queries, k, 2*len(modes))
        for mode, idx in indexes.items():
            rows[mode].update(first_pass_ns=times[mode][0], warm_pass_ns=times[mode][1:])
            raw = subprocess.check_output(
                [sys.executable, "-c", "from live_bench import probe; probe()",
                 mode, str(idx.path.parent), str(k)], input=json.dumps(queries).encode())
            rows[mode]["fresh_process"] = json.loads(raw)

        # Equal ordered scores give the same adaptive7 input. Count it once.
        prompt = None
        if cases and tokens:
            import tiktoken
            encoding = tiktoken.get_encoding("o200k_base")
            env["tiktoken"] = version("tiktoken")
            out["adaptive7"] = stats = {"encoding": encoding.name, "tokens": 0, "retained": 0}

            def prompt(j, q, hits):
                text, ranges = packet(q, docs, hits, "adaptive7", prompt_language=name)
                stats["tokens"] += len(encoding.encode_ordinary(text))
                stats["retained"] += retained(cases[j], ranges)

        checked = {"original": verify(indexes, queries, k, prompt=prompt)}
        checked.update(edits(indexes, docs, queries, k, count, rows))
        out["exact_queries"] = checked
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", choices=(*QA, *BEIR))
    parser.add_argument("folder", type=Path, help="local data folder, not an index")
    parser.add_argument("--codecs", choices=["zstd", "zlib"], nargs="+", default=["zlib"])
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--edits", type=int, default=7)
    parser.add_argument("--tokens", action="store_true", help="also count QA prompt tokens")
    args = parser.parse_args()
    if args.trials < 1 or len(set(args.codecs)) != len(args.codecs):
        parser.error("use positive trials and distinct codecs")
    result = run(args.dataset, args.folder, args.codecs, args.trials, args.edits, args.tokens)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
