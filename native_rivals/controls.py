"""Local, in-process controls. The C++ bridges are built from pinned sources."""

from ctypes import CDLL, POINTER, c_char_p, c_double, c_int
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys

from text_analysis import get_analyzer

JAR_SHA256 = "13a83b0285b887009bc9f5c02bef91638bf762dc43a74b612cb0cbcc8fe9606c"
JAVA_FLAGS = ["-Xms128m", "-Xmx1g", "--enable-native-access=ALL-UNNAMED",
              "--add-modules=jdk.incubator.vector"]
NATIVE = ("pisa", "pisa-fp32", "pisa-maxscore", "iresearch")
MODES = {"pisa": 1, "pisa-maxscore": 2, "pisa-fp32": 0, "iresearch": 0}
PROBES = {"indexpier": "prepared", "lucene": "java_only", "tantivy": "prepared",
          "pisa-maxscore": "cpp_only", "iresearch": "cpp_only"}
ENGINES = ("indexpier", "snapshot", "lucene", "tantivy", *NATIVE)


def compile_java(jar, binaries):
    if sha256(jar.read_bytes()).hexdigest() != JAR_SHA256:
        raise ValueError("expected lucene-core-10.6.1.jar")
    src = Path(__file__).resolve().parents[1] / "LiveLucene.java"
    subprocess.run(["javac", "-cp", str(jar), "-d", str(binaries), str(src)], check=True)


class Classic:
    def __init__(self):
        self.analyzer = get_analyzer("multilingual")

    def rank(self, question, k, *, exhaustive=False):
        query = " ".join(dict.fromkeys(self.analyzer.query(question)))
        return self.search(query, k, exhaustive=exhaustive)

    def build(self, docs):
        for i, doc in enumerate(docs):
            self.put(i, " ".join(self.analyzer.document(doc)))
        self.commit(len(docs))


class Native(Classic):
    def __init__(self, engine, binaries):
        super().__init__()
        self.mode = MODES[engine]
        suffix = ".dylib" if sys.platform == "darwin" else ".so"
        self.lib = CDLL(str(binaries / (engine.split("-")[0] + suffix)))
        self.lib.bench_error.restype = c_char_p
        self.lib.bench_init.argtypes = [c_char_p, c_int, c_int]
        self.lib.bench_add.argtypes = [c_char_p]
        self.lib.bench_rank.argtypes = [c_char_p, c_int, POINTER(c_double), c_int]

    def check(self, result):
        if result < 0:
            raise RuntimeError(self.lib.bench_error().decode(errors="replace"))
        return result

    def open(self, path, building):
        return self.check(self.lib.bench_init(os.fsencode(path), building, self.mode))

    def put(self, i, text):
        self.check(self.lib.bench_add(text.encode()))

    def commit(self, n):
        if self.check(self.lib.bench_commit()) != n:
            raise RuntimeError("native count after commit")

    def search(self, query, k, *, exhaustive=False):
        if not 1 <= k <= 100_000:
            raise ValueError("invalid depth")
        result = (c_double * (2 * k))()
        n = self.check(self.lib.bench_rank(query.encode(), k, result, exhaustive))
        return [(int(result[2*i]), result[2*i+1]) for i in range(n)]

    def close(self):
        self.check(self.lib.bench_close())


class Lucene(Classic):
    def __init__(self, binaries, jar):
        import jpype
        super().__init__()
        jpype.startJVM(*JAVA_FLAGS, classpath=[str(binaries), str(jar)])
        self.adapter = jpype.JClass("LiveLucene")

    def open(self, path, building):
        self.index = self.adapter(str(path), building)
        return 0 if building else self.index.count()

    def put(self, i, text):
        self.index.put(i, text, False)

    def commit(self, n):
        self.index.refresh(True)
        if self.index.count() != n:
            raise RuntimeError("Lucene count after commit")

    def search(self, query, k, *, exhaustive=False):
        flat = iter(self.index.rank(query, k))
        return [(int(doc), float(score)) for doc, score in zip(flat, flat)]

    def close(self):
        self.index.close()


class Tantivy(Classic):
    def __init__(self):
        import tantivy
        super().__init__()
        self.tv = tantivy

    def open(self, path, building):
        tv = self.tv
        if building:
            schema = tv.SchemaBuilder()
            schema.add_text_field("body", tokenizer_name="whitespace", index_option="freq")
            schema.add_unsigned_field("id", fast=True)
            self.index = tv.Index(schema.build(), path=str(path))
            analyzer = tv.TextAnalyzerBuilder(tv.Tokenizer.whitespace()).build()
            self.index.register_tokenizer("whitespace", analyzer)
            self.writer = self.index.writer(num_threads=1)
            return 0
        self.index = tv.Index.open(str(path))
        self.schema = self.index.schema
        self.searcher = self.index.searcher()
        return self.searcher.num_docs

    def put(self, i, text):
        doc = self.tv.Document()
        doc.add_text("body", text)
        doc.add_unsigned("id", i)
        self.writer.add_document(doc)

    def commit(self, n):
        self.writer.commit()
        self.writer.wait_merging_threads()
        self.index.reload()
        if self.index.searcher().num_docs != n:
            raise RuntimeError("Tantivy count after commit")

    def search(self, query, k, *, exhaustive=False):
        tv = self.tv
        if not query:
            return []
        q = tv.Query.boolean_query([
            (tv.Occur.Should, tv.Query.term_query(self.schema, "body", term, "freq"))
            for term in query.split(" ")])
        hits = self.searcher.search(q, limit=k, count=False).hits
        ids = self.searcher.fast_field_values("id", [addr for score, addr in hits])
        return [(i, score) for i, (score, _) in zip(ids, hits, strict=True)]

    def close(self):
        self.writer = self.index = self.searcher = None
