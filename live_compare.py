"""Optional in-process edit test against Lucene, Tantivy and SQLite FTS5."""

import argparse
from contextlib import ExitStack, closing
from functools import partial
from hashlib import sha256
from importlib.metadata import version
import json
from math import isfinite
from pathlib import Path
import platform
from random import Random
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter_ns as now

import jpype
import tantivy

from context_bench import packet, retained
from efficiency_bench import Tantivy
from live_bench import BEIR, QA, SEED, check_marker, corpus, marks, timed_edit
from live_index import LiveIndex
from passage_rank import Ranker
from text_analysis import get_analyzer

JAR_HASH = "13a83b0285b887009bc9f5c02bef91638bf762dc43a74b612cb0cbcc8fe9606c"
MODES = ("lucene", "lucene-nrt", "tantivy", "fts5", "zlib", "zstd")


class Lucene:
    def __init__(self, root, *, commit):
        self.index = jpype.JClass("LiveLucene")(str(root))
        self.analyzer = get_analyzer("multilingual")
        self.commit = commit

    def build(self, docs):
        for i, text in enumerate(docs):
            self.index.put(i, " ".join(self.analyzer.document(text)), False)
        self.index.refresh(True)

    def replace(self, i, text):
        self.index.put(i, " ".join(self.analyzer.document(text)), True)
        self.index.refresh(self.commit)

    def rank(self, question, k):
        terms = " ".join(dict.fromkeys(self.analyzer.query(question)))
        flat = iter(self.index.rank(terms, k))
        return [(int(i), float(score)) for i, score in zip(flat, flat)]

    def close(self):
        self.index.close()


class MutableTantivy(Tantivy):
    writer = None

    def build(self, docs):
        schema = tantivy.SchemaBuilder()
        schema.add_text_field("body", tokenizer_name="whitespace", index_option="freq")
        schema.add_unsigned_field("id", fast=True)
        schema.add_text_field("key", tokenizer_name="raw", index_option="basic")
        self.schema = schema.build()
        self.index = tantivy.Index(self.schema, path=str(self.folder))
        tokenizer = tantivy.TextAnalyzerBuilder(tantivy.Tokenizer.whitespace()).build()
        self.index.register_tokenizer("whitespace", tokenizer)
        self.writer = self.index.writer(num_threads=1)
        for i, text in enumerate(docs):
            self.add(i, text)
        self.commit()

    def add(self, i, text):
        doc = tantivy.Document()
        doc.add_text("body", " ".join(self.analyzer.document(text)))
        doc.add_unsigned("id", i)
        doc.add_text("key", str(i))
        self.writer.add_document(doc)

    def commit(self):
        self.writer.commit()
        self.index.reload()
        self.searcher = self.index.searcher()

    def replace(self, i, text):
        self.writer.delete_documents_by_term("key", str(i))
        self.add(i, text)
        self.commit()

    def close(self):
        if self.writer is not None:
            self.writer.wait_merging_threads()
            self.writer = None
        super().close()


class FTS5(Ranker):
    def build(self, docs):
        super().build(docs)
        self.close()
        self.db = sqlite3.connect(self.path)
        self.db.execute("PRAGMA synchronous=FULL")
        self.docs = docs.copy()

    def replace(self, i, text):
        # Contentless FTS5 needs the old analyzed text for a delete.
        before, after = (" ".join(self.analyzer.document(t)) for t in (self.docs[i], text))
        with self.db:
            self.db.execute("INSERT INTO corpus(corpus,rowid,body) VALUES('delete',?,?)",
                            (i + 1, before))
            self.db.execute("INSERT INTO corpus(rowid,body) VALUES(?,?)", (i + 1, after))
        self.docs[i] = text


def create(name, root):
    if name.startswith("lucene"):
        return Lucene(root, commit=name == "lucene")
    if name == "tantivy":
        return MutableTantivy(root)
    if name == "fts5":
        return FTS5(root, "multilingual")
    return LiveIndex(root)


def disk_bytes(root):
    # A background merge can remove an old file between list and stat.
    size = 0
    for path in root.iterdir():
        try:
            if path.is_file():
                size += path.stat().st_size
        except FileNotFoundError:
            pass
    return size


def count_prompts(result, docs, cases, trace):
    """Replay the same source versions after timing. Suffixes preserve QA offsets."""
    import tiktoken
    enc = tiktoken.get_encoding("o200k_base")
    rows = {mode: dict(tokens=0, retained=0) for mode in MODES}
    for i, text, ids, ranked in trace:
        docs[i] = text
        for mode, batch in ranked.items():
            for qid, top in zip(ids, batch, strict=True):
                case = cases[qid]
                prompt, spans = packet(case.question, docs, top, "adaptive7",
                                       prompt_language=result["dataset"])
                rows[mode]["tokens"] += len(enc.encode_ordinary(prompt))
                rows[mode]["retained"] += retained(case, spans)
    result["adaptive7"] = dict(encoding=enc.name, tiktoken=version("tiktoken"),
                              questions=sum(len(ids) for _, _, ids, _ in trace), results=rows)


def compare(name, source, count, tokens):
    original, queries, cases, hashes = corpus(name, source)
    if count < 1 or 2*count > len(original):
        raise ValueError("need at least two passages per trial")
    docs = original.copy()
    changes = marks(docs, 2*count)
    for i, before, _ in changes:
        docs[i] += " " + before
    rng = Random(SEED)
    trace = []
    order = list(MODES)
    rng.shuffle(order)
    result = dict(dataset=name, documents=len(docs), input_sha256=hashes, edits_per_type=count,
                  seed=SEED, engine_order=order.copy(), trials={})
    with ExitStack() as cleanup:
        engines, roots = {}, {}
        for mode in order:
            root = Path(cleanup.enter_context(TemporaryDirectory()))
            roots[mode] = root
            idx = cleanup.enter_context(closing(create(mode, root)))
            if isinstance(idx, LiveIndex):
                idx.build(docs, codec=mode)
            else:
                idx.build(docs)
            for q in queries[:64]:
                idx.rank(q, 7)
            engines[mode] = idx
            result["trials"][mode] = dict(initial_bytes=disk_bytes(root), swap=[], extend=[])

        # Keep marker setup, validation, text assembly and JVM startup outside the timer.
        # Alternate swaps and extensions, and rotate which engine goes first.
        for j, (i, before, after) in enumerate(changes):
            extend = bool(j % 2)
            new_text = original[i]
            if extend:
                new_text += " " + original[rng.randrange(len(docs))][:180] + " idxlong" + str(i)
            new_text += " " + after
            ids = rng.sample(range(len(queries)), 32)
            sample = [queries[q] for q in ids]
            ranked = {}
            expected = None
            for mode in (reversed(order) if extend else order):
                idx = engines[mode]
                row = timed_edit(idx, partial(idx.replace, i, new_text), i, before, after)
                start = now()
                hits = [idx.rank(q, 7) for q in sample]
                elapsed = now() - start
                for top in hits:
                    if (len(top) > 7 or len({d for d, s in top}) != len(top)
                            or any(not (0 <= d < len(docs) and s > 0 and isfinite(s)) for d, s in top)):
                        raise RuntimeError(f"invalid results from {mode}")
                ranked[mode] = hits
                if isinstance(idx, LiveIndex):
                    if expected is not None and expected != hits:
                        raise RuntimeError("codec ranking mismatch")
                    expected = hits
                if isinstance(idx, Lucene) and idx.index.count() != len(docs):
                    raise RuntimeError("Lucene live document count changed")
                if isinstance(idx, MutableTantivy) and idx.searcher.num_docs != len(docs):
                    raise RuntimeError("Tantivy live document count changed")
                result["trials"][mode]["extend" if extend else "swap"].append(
                    [row["ready_ns"], row["lookup_ns"], elapsed])
            if tokens and cases:
                trace.append((i, new_text, ids, ranked))
            if extend:
                order = order[1:] + order[:1]
        for mode, idx in engines.items():
            for i, before, after in changes:
                check_marker(idx, before, [])
                check_marker(idx, after, [i])
            result["trials"][mode]["edited_bytes"] = disk_bytes(roots[mode])
    if trace:
        count_prompts(result, docs, cases, trace)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", choices=(*QA, *BEIR))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--jar", type=Path, required=True, help="lucene-core-10.6.1.jar")
    parser.add_argument("--count", type=int, default=30, help="trials per type of edit")
    parser.add_argument("--tokens", action="store_true", help="count QA inputs after the timed edits")
    args = parser.parse_args()
    jar = args.jar.resolve()
    if sha256(jar.read_bytes()).hexdigest() != JAR_HASH:
        parser.error("expected the unmodified Apache Lucene Core 10.6.1 JAR")
    flags = ["-Xms128m", "-Xmx1g", "--enable-native-access=ALL-UNNAMED", "--add-modules=jdk.incubator.vector"]
    with TemporaryDirectory() as classes:
        source = Path(__file__).with_name("LiveLucene.java")
        subprocess.run(["javac", "-proc:none", "-cp", str(jar), "-d", classes, str(source)], check=True)
        jpype.startJVM(*flags, classpath=[str(jar), classes])
        try:
            result = compare(args.dataset, args.folder, args.count, args.tokens)
            result["environment"] = dict(
                platform=platform.platform(), python=platform.python_version(),
                lucene=str(jpype.JClass("org.apache.lucene.util.Version").LATEST),
                jdk=str(jpype.java.lang.System.getProperty("java.version")), jvm_flags=flags,
                jpype=version("jpype1"), tantivy=version("tantivy"), sqlite=sqlite3.sqlite_version,
                snowballstemmer=version("snowballstemmer"))
        finally:
            jpype.shutdownJVM()
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
