"""Linux-only Track A experiments. Use with the archived live_bench commands."""
import json
import os
import platform
import sqlite3
import subprocess
import sys
from contextlib import ExitStack, closing
from pathlib import Path
from random import Random
from shutil import copyfile
from tempfile import TemporaryDirectory
from time import perf_counter_ns as now

import numpy as np

from impact_index import ImpactIndex
from live_bench import SEED, corpus, create, marks, search, verify
from live_index import BLOCK, LiveIndex, _features, zstd


def environment():
    affinity = sorted(os.sched_getaffinity(0))
    return dict(affinity_cpu=affinity[0] if len(affinity) == 1 else None,
        platform=platform.platform(), cpu=next(
        line.split(":")[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
        if line.startswith("model name")), python=platform.python_version(),
        sqlite=sqlite3.sqlite_version, numpy=np.__version__, zstd=zstd.zstd_version,
        gcc=subprocess.check_output(["g++", "--version"], text=True).splitlines()[0],
        threads={k: os.environ[k] for k in ("PYTHONHASHSEED", "PYTHONDONTWRITEBYTECODE",
                                           "OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS",
                                           "MKL_NUM_THREADS")}, cache_flushed=False)


def train(rows, kib):
    if not kib or len(rows) < 256 or sum(map(len, rows)) < kib * 2048:
        return None
    return zstd.train_dict(Random(SEED).sample(rows, min(len(rows), 8192)), kib * 1024)


def pilot_case(docs, block, kib):
    # Experimental databases never go through the product reader. Include
    # analysis, native ingestion, training, SQLite FULL commits and lookups.
    with TemporaryDirectory() as folder, closing(LiveIndex(folder)) as idx:
        start = now()
        idx._connect(True)
        db = idx._db
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE blocks (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)")
        db.execute("CREATE TABLE meta (id INTEGER PRIMARY KEY, format TEXT, analyzer TEXT, "
                   "codec TEXT, revision INTEGER, slots INTEGER, dictionary BLOB)")
        rows = [idx._encode(doc) for doc in docs]
        t = now()
        dictionary = train(rows, kib)
        training = now() - t
        db.execute("INSERT INTO meta VALUES(1,?,?,?,1,?,?)",
                   ("pilot", idx.analyzer.name, "zstd", len(rows),
                    dictionary.dict_content if dictionary else None))

        def pack(chunk):
            return zstd.compress(b"\n".join(chunk),
                                 zstd_dict=dictionary.as_digested_dict if dictionary else None,
                                 options={zstd.CompressionParameter.checksum_flag: 1,
                                          zstd.CompressionParameter.compression_level: 3})

        for i in range(0, len(rows), block):
            db.execute("INSERT INTO blocks VALUES(?,?)", (i // block, pack(rows[i:i+block])))
            for j in range(i, min(i+block, len(rows))):
                idx._native.change(idx._index, j, None, _features(rows[j]))
        idx._native.finish(idx._index)
        db.commit()
        result = dict(block=block, requested_kib=kib, dictionary_bytes=len(dictionary) if dictionary else 0,
                      training_ns=training, build_ns=now()-start, index_bytes=idx.index_bytes,
                      one_edit=[])
        for i, payload in db.execute("SELECT id,payload FROM blocks"):
            raw = zstd.decompress(payload, zstd_dict=dictionary)
            if raw.split(b"\n") != rows[i*block:(i+1)*block]:
                raise ValueError("pilot round trip")

        def edit():
            db.execute("BEGIN IMMEDIATE")
            new = idx._encode(docs[j] + " " + marker)
            data, = db.execute("SELECT payload FROM blocks WHERE id=?", (j // block,)).fetchone()
            chunk = zstd.decompress(data, zstd_dict=dictionary).split(b"\n")
            old, chunk[j % block] = chunk[j % block], new
            db.execute("UPDATE blocks SET payload=? WHERE id=?", (pack(chunk), j // block))
            db.execute("UPDATE meta SET revision=revision+1")
            idx._native.change(idx._index, j, _features(old), _features(new))
            db.commit()

        for j, _, marker in marks(docs, 7):
            # Append one unique token. Same IDs and workload for every variant.
            t = now()
            edit()
            ready = now()
            hits = idx.rank(marker)
            end = now()
            if [i for i, _ in hits] != [j]:
                raise ValueError("marker")
            result["one_edit"].append(dict(ready_ns=ready-t, total_ns=end-t))
        return result


def pilot(name, folder):
    docs, _, _, hashes = corpus(name, folder)
    return dict(corpus=name, input_sha256=hashes, documents=len(docs),
                trials=[pilot_case(docs, b, k) for b in (32, 64) for k in (0, 32, 64, 112)],
                small=[pilot_case(docs[:64], 32, k) for k in (0, 32, 64, 112)])


def strip_prefix(row):
    # ASCII-leading words are unambiguous. Escape a non-ASCII word so
    # the reader can distinguish it from a bare CJK run.
    def encode(token):
        if not token.startswith(b"w"):
            return token
        return (b"" if token[1:2].isascii() else b"\1") + token[1:]

    return b" ".join(map(encode, row.split()))


def expand_prefix(row):
    def decode(token):
        if token.startswith(b"\1"):
            return b"w" + token[1:]
        return b"w" + token if token[:1].isascii() else token

    return b" ".join(map(decode, row.split()))


def prefix(name, folder):
    # Storage-only upper bound. Omit SQLite overhead but count dictionary bytes.
    docs, _, _, hashes = corpus(name, folder)
    with closing(LiveIndex(folder)) as idx:
        rows = [idx._encode(doc) for doc in docs]
    stripped = [strip_prefix(row) for row in rows]
    if any(expand_prefix(s) != row for row, s in zip(rows, stripped)):
        raise RuntimeError("lossy encoding")
    trials = []
    for kib in (0, 32, 64, 112):
        dictionary = train(stripped, kib)
        for b in (32, 64):
            total = len(dictionary) if dictionary else 0
            for i in range(0, len(rows), b):
                raw = b"\n".join(stripped[i:i+b])
                payload = zstd.compress(raw, zstd_dict=dictionary.as_digested_dict if dictionary else None,
                                        options={zstd.CompressionParameter.checksum_flag: 1,
                                                 zstd.CompressionParameter.compression_level: 3})
                if zstd.decompress(payload, zstd_dict=dictionary) != raw:
                    raise RuntimeError("frame mismatch")
                total += len(payload)
            trials.append(dict(block=b, kib=kib, bytes_excluding_sqlite=total))
    return dict(corpus=name, input_sha256=hashes, trials=trials)


def synthetic():
    rng = Random(SEED)
    words = [f"term{i}" for i in range(2048)] + ["서울", "東京", "한글", "𠀂", "café"]
    docs = [" ".join(rng.choices(words, k=48)) for _ in range(10000)]
    return docs, [" ".join(rng.choices(words, k=3)) for _ in range(1000)], None, {}


def oracle(indexes, queries, k, **kwargs):
    ref = indexes["static"]
    with closing(ImpactIndex(ref.path.parent, 32, "multilingual", scoring="evidence")) as numpy:
        numpy.open()
        verify({"static": ref, "numpy": numpy}, queries, k)
    return verify(indexes, queries, k, **kwargs)


def compact_trial(docs, queries, percent):
    removed = Random(SEED).sample(range(len(docs)), len(docs)*percent//100)
    keep = sorted(set(range(len(docs))).difference(removed))
    rows = {}
    with ExitStack() as stack:
        def make(mode):
            path = Path(stack.enter_context(TemporaryDirectory()))
            return stack.enter_context(closing(create(mode, path)))

        ref = make("static")
        ref.build([docs[i] for i in keep])
        ref.open()
        indexes = {}
        for label in ("deleted", "stable", "dense"):
            idx = make("zstd")
            indexes[label] = idx
            if label == "deleted":
                idx.build(docs, codec="zstd")
                idx.apply(dict.fromkeys(removed))
            else:
                # Identical file layout and freelist. Use a fresh handle for each copy.
                copyfile(indexes["deleted"].path, idx.path)
                idx.open()
            start = now()
            mapping = None
            if label != "deleted":
                mapping = idx.compact(preserve_ids=label == "stable")
            elapsed = now()-start
            if mapping != (keep if label == "dense" else None):
                raise RuntimeError("incorrect mapping")
            remap = keep if label != "dense" else None
            checked = verify({"static": ref, label: idx}, queries, 7, remap=remap)
            idx.open()
            again = verify({"static": ref, label: idx}, queries, 7, remap=remap)
            raw = subprocess.check_output(
                [sys.executable, "-c", "from live_bench import probe; probe()",
                 "zstd", str(idx.path.parent), "7"], input=json.dumps(queries).encode())
            rows[label] = dict(compact_ns=elapsed if label != "deleted" else None,
                               live=idx.n, slots=idx.slots, index_bytes=idx.index_bytes,
                               fresh_process=json.loads(raw), exact=[checked, again])
        oracle({"static": ref}, queries, 7)
        for label, passes in search(indexes, queries, 7, 6).items():
            rows[label].update(first_pass_ns=passes[0], warm_pass_ns=passes[1:])
    return rows


def compact(name, folder):
    docs, queries, _, hashes = synthetic() if name == "synthetic" else corpus(name, folder)
    return dict(corpus=name, documents=len(docs), questions=len(queries), input_sha256=hashes,
                results={p: compact_trial(docs, queries, p) for p in (50, 80)})


def compatibility(name, folder):
    """Read and edit compacted v1 databases with the archived main binary."""
    reader = """
from contextlib import closing
import json
import sys
from live_index import LiveIndex

with closing(LiveIndex(sys.argv[1], "cjk")) as idx:
    idx.open()
    hits = idx.rank("anchor 서울", 100)
    idx.replace(0, "legacyedit")
    appended = idx.append("legacyappend")
    print(json.dumps([hits, appended]))
"""
    trials = []
    for codec in ("zlib", "zstd"):
        for mode in ("stable", "trim", "dense"):
            with TemporaryDirectory() as root, closing(LiveIndex(root, "cjk")) as idx:
                idx.build(["anchor 서울"]*(3*BLOCK+1), codec=codec)
                idx.apply(dict.fromkeys([*range(BLOCK, 2*BLOCK), 3*BLOCK]))
                idx.compact(preserve_ids=mode != "dense", trim_tail=mode == "trim")
                expected = idx.rank("anchor 서울", 100)
                slots = idx.slots
                idx.close()
                hits, appended = json.loads(subprocess.check_output(
                    [sys.executable, "-c", reader, root], cwd=folder / "main-code"))
                if list(map(tuple, hits)) != expected or appended != slots:
                    raise RuntimeError("baseline reader mismatch")
                idx.open()
                for term, doc in (("legacyedit", 0), ("legacyappend", slots)):
                    if [i for i, _ in idx.rank(term)] != [doc]:
                        raise RuntimeError("baseline write mismatch")
                trials.append(dict(codec=codec, mode=mode, appended_id=appended))
    return dict(format=name, baseline="d6ef152", trials=trials)


def check(name, folder):
    # Reuse the exact edit protocol, including marker swaps, length changes,
    # reopen and delete/append. No timed results from this run are reported.
    import live_bench
    docs, queries, cases, hashes = corpus(name, folder)
    k = 7 if cases else 11
    with TemporaryDirectory() as root, closing(create("static", Path(root))) as ref, \
            closing(create("zstd", Path(root))) as live:
        indexes = dict(static=ref, zstd=live)
        ref.build(docs)
        ref.open()
        live.build(docs, codec="zstd")
        checked = dict(original=oracle(indexes, queries, k))
        live.open()
        checked["original_reopened"] = oracle(indexes, queries, k)
        # Also check the exact databases made by the untouched baseline.
        legacy = folder / ("v1-" + name) / "live.sqlite"
        live.close()
        copyfile(legacy, live.path)
        live.open()
        checked["main_v1"] = oracle(indexes, queries, k)
        live.replace(0, docs[0] + " idxlegacyedit")
        live.open()
        if [i for i, _ in live.rank("idxlegacyedit")] != [0]:
            raise ValueError("v1 edit did not persist")
        previous = live_bench.verify
        try:
            live_bench.verify = oracle
            checked.update(live_bench.edits(indexes, docs, queries, k, 7, {"static": {}, "zstd": {}}))
        finally:
            live_bench.verify = previous
        return dict(corpus=name, input_sha256=hashes, exact_queries=checked)


def query_cost(name, folder):
    # Isolate fixed analysis cost, with the same analyzer and warmed stem cache.
    docs, queries, _, hashes = synthetic() if name == "synthetic" else corpus(name, folder)
    removed = set(Random(SEED).sample(range(len(docs)), len(docs)*80//100))
    with TemporaryDirectory() as tmp, closing(LiveIndex(tmp)) as idx:
        idx.build([doc for i, doc in enumerate(docs) if i not in removed], codec="zstd")
        runs = [idx.analyzer.runs(q) for q in queries]
        for q, features in zip(queries, runs):
            if idx.rank(q) != idx._native.rank(idx._index, features, 7):
                raise RuntimeError("prepared query mismatch")
        times = dict(analyze=[], preanalyzed_rank=[], full_rank=[])
        order = list(times)
        rng = Random(SEED)
        sequence = list(range(len(queries)))
        for _ in range(6):
            rng.shuffle(sequence)
            for stage in order:
                start = now()
                if stage == "analyze":
                    for j in sequence:
                        idx.analyzer.runs(queries[j])
                elif stage == "preanalyzed_rank":
                    for j in sequence:
                        idx._native.rank(idx._index, runs[j], 7)
                else:
                    for j in sequence:
                        idx.rank(queries[j])
                times[stage].append(now()-start)
            order = order[1:] + order[:1]
    return dict(corpus=name, input_sha256=hashes, times_ns=times)


def paired(name, folder):
    _, queries, cases, hashes = corpus(name, folder)
    root = (folder / ("v1-" + name)).resolve()
    samples = []
    order = ["before", "after"]
    for trial in range(6):
        for label in order:
            cwd = folder / "main-code" if label == "before" else Path.cwd()
            raw = subprocess.check_output(
                [sys.executable, "-c", "from live_bench import probe; probe()",
                 "zstd", str(root), "7" if cases else "11"],
                cwd=cwd, input=json.dumps(queries).encode())
            samples.append(dict(trial=trial, version=label, **json.loads(raw)))
        order.reverse()
    return dict(corpus=name, input_sha256=hashes, samples=samples)


def profile(name, folder):
    # Read the same v1 files on both branches. Keep timers outside each
    # phase, including materialization. This deliberately uses extra RAM.
    from live_index import _unpack
    root = folder / ("v1-" + name)
    samples = []
    with closing(LiveIndex(root)) as idx:
        batch = hasattr(idx._native, "load_block")
        for _ in range(3):
            idx._connect(False)
            codec, _, slots = idx._metadata()
            t = now()
            blocks = list(idx._db.execute("SELECT id,payload FROM blocks ORDER BY id"))
            read = now()
            if batch:
                from live_index import _decompress
                data = [_decompress(p, codec) for _, p in blocks]
            else:
                data = [_unpack(p, min(BLOCK, slots-i*BLOCK), codec) for i, p in blocks]
            unpack = now()
            if not batch:
                data = [_features(row) for chunk in data for row in chunk]
            split = now()
            for i, item in enumerate(data):
                if batch:
                    idx._native.load_block(idx._index, item, min(BLOCK, slots-i*BLOCK))
                else:
                    idx._native.change(idx._index, i, None, item)
            ingest = now()
            idx._native.finish(idx._index)
            samples.append(dict(read_ns=read-t, decompress_ns=unpack-read,
                                features_ns=split-unpack, native_ingest_ns=ingest-split,
                                finish_ns=now()-ingest))
    return dict(corpus=name, batch=batch, samples=samples)


if __name__ == "__main__":
    action, dataset, source = sys.argv[1:]
    methods = dict(cost=query_cost, paired=paired, prefix=prefix, profile=profile,
                   pilot=pilot, compact=compact, check=check, compat=compatibility)
    result = methods[action](dataset, Path(source))
    print(json.dumps(dict(environment=environment(), seed=SEED, **result), indent=2))
