"""Compare single-query retrieval and prompt construction on the same annotated input.

The comparison packages and the native backend are optional. See research/efficiency.md.
"""
import argparse
from contextlib import ExitStack, closing
from importlib.metadata import version
import json
from pathlib import Path
import platform
import random
import sqlite3
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns as clock

import bm25s
import numba
import numpy as np
import tantivy
import tiktoken

from context_bench import PROMPTS, packet, retained
from impact_index import ImpactIndex
from passage_rank import Ranker
from qa_data import add_input_args, load_qa
from text_analysis import get_analyzer

# Each row has an independent index and English word cache. No query cache.
METHODS = ("fp64", "sqlite", "tantivy", "bm25s-numpy", "bm25s", "native",
           "tantivy-7", "bm25s-7", "native-7", "evidence-7")
ANALYZER = "multilingual"
REPEATS = 4000

class BM25S:
    def __init__(self, folder, backend):
        self.folder = folder
        self.backend = backend
        self.analyzer = get_analyzer(ANALYZER)
        self.export_ns = 0

    def build(self, docs):
        self.engine = bm25s.BM25(k1=1.2, b=.75, method="lucene", backend=self.backend,
                                 csc_backend="numpy", dtype="float32")
        self.engine.index([self.analyzer.document(d) for d in docs], show_progress=False)
        start = clock()
        self.engine.save(str(self.folder), show_progress=False)
        self.export_ns = clock() - start

    def rank(self, question, k):
        terms = list(dict.fromkeys(self.analyzer.query(question)))
        if not terms:
            return []
        result = self.engine.retrieve([terms], k=k, sorted=True, show_progress=False, n_threads=0)
        # The library pads the result to k with zero-score entries. They are not matches.
        return [(int(i), float(score)) for i, score in zip(result.documents[0], result.scores[0])
                if score > 0]

    def close(self):
        self.engine = None


class Tantivy:
    def __init__(self, folder):
        self.folder = folder
        self.analyzer = get_analyzer(ANALYZER)

    def build(self, docs):
        builder = tantivy.SchemaBuilder()
        builder.add_text_field("body", tokenizer_name="whitespace", index_option="freq")
        builder.add_unsigned_field("id", fast=True)
        self.schema = builder.build()
        self.index = tantivy.Index(self.schema, path=str(self.folder))
        tokenizer = tantivy.TextAnalyzerBuilder(tantivy.Tokenizer.whitespace()).build()
        self.index.register_tokenizer("whitespace", tokenizer)
        writer = self.index.writer(num_threads=1)
        for i, text in enumerate(docs):
            doc = tantivy.Document()
            doc.add_text("body", " ".join(self.analyzer.document(text)))
            doc.add_unsigned("id", i)
            writer.add_document(doc)
        writer.commit()
        writer.wait_merging_threads()
        self.index.reload()
        self.searcher = self.index.searcher()
        assert self.searcher.num_docs == len(docs)

    def rank(self, question, k):
        terms = dict.fromkeys(self.analyzer.query(question))
        if not terms:
            return []
        query = tantivy.Query.boolean_query([
            (tantivy.Occur.Should, tantivy.Query.term_query(self.schema, "body", t, "freq"))
            for t in terms])
        top = self.searcher.search(query, limit=k, count=False).hits
        docs = self.searcher.fast_field_values("id", [addr for score, addr in top])
        return [(i, score) for i, (score, _) in zip(docs, top)]

    def close(self):
        self.searcher = self.index = None



def create(name, root):
    engine = name.removesuffix("-7")
    if engine == "sqlite":
        return Ranker(root, ANALYZER)
    if engine == "fp64":
        return ImpactIndex(root, 64, ANALYZER)
    if engine in ("native", "evidence"):
        return ImpactIndex(root, 32, ANALYZER, backend="native",
                           scoring="evidence" if engine == "evidence" else "sqlite")
    if engine == "tantivy":
        return Tantivy(root)
    if engine in ("bm25s", "bm25s-numpy"):
        return BM25S(root, "numpy" if engine == "bm25s-numpy" else "numba")
    raise ValueError(name)


def verify_scores(rows, cases):
    """Reopen the same files with NumPy. Check every returned ID and score outside timing."""
    for i, (engine, k, _) in rows.items():
        if METHODS[i] not in ("native", "native-7", "evidence-7"):
            continue
        with closing(ImpactIndex(engine.path.parent, 32, ANALYZER, scoring=engine.scoring)) as ref:
            ref.open()
            for j, case in enumerate(cases):
                if ref.rank(case.question, k) != engine.rank(case.question, k):
                    raise RuntimeError(f"native/NumPy score mismatch for {METHODS[i]} at {j}")


def measure(docs, cases, lang, seed, warmup, verify):
    """Include analysis, ID lookup and prompt text. Collect labels and token counts later."""
    rng = random.Random(seed)
    order = list(range(len(METHODS)))
    rng.shuffle(order)
    sequence = list(range(len(cases)))
    rng.shuffle(sequence)
    shape = len(METHODS), len(cases)
    rank_ns = np.zeros(shape, dtype=np.int64)
    elapsed_ns = np.zeros_like(rank_ns)
    ids = np.full((*shape, 7), -1, dtype=np.int32)
    selected = np.zeros(shape, dtype=np.uint8)
    stats, rows = {}, {}
    with TemporaryDirectory() as scratch, ExitStack() as cleanup:
        for i in order:
            name = METHODS[i]
            sub = Path(scratch) / name
            sub.mkdir()
            k, policy = (7, "adaptive7") if name.endswith("-7") else (5, "gate60")
            start = clock()
            engine = cleanup.enter_context(closing(create(name, sub)))
            engine.build(docs)
            if isinstance(engine, ImpactIndex):
                engine.open()
            built = clock() - start
            size = sum(f.stat().st_size for f in sub.rglob("*") if f.is_file())
            export = getattr(engine, "export_ns", 0)
            start = clock()
            engine.rank(cases[0].question, k)
            first = clock() - start
            for ix in sequence[:warmup]:
                engine.rank(cases[ix].question, k)
            stats[name] = dict(build_ns=built, optional_export_ns=export, index_bytes=size,
                               dense_bytes=getattr(engine, "dense_bytes", 0), first_query_ns=first)
            if isinstance(engine, ImpactIndex) and engine.adjacency is not None:
                stats[name]["pair_array_bytes"] = engine.adjacency.records.nbytes
            rows[i] = engine, k, policy
        for ix in sequence:
            q = cases[ix].question
            rng.shuffle(order)
            for i in order:
                engine, k, policy = rows[i]
                start = clock()
                hits = engine.rank(q, k)
                middle = clock()
                prompt, ranges = packet(q, docs, hits, policy, analyzer=engine.analyzer,
                                        prompt_language=lang)
                end = clock()
                rank_ns[i, ix] = middle - start
                elapsed_ns[i, ix] = end - start
                docs_found = [doc for doc, _ in hits]
                if (not prompt or len(set(docs_found)) != len(hits) or len(hits) > k
                        or any(not 0 <= d < len(docs) or not 0 < s < float("inf") for d, s in hits)
                        or any(a[1] < b[1] for a, b in zip(hits, hits[1:]))
                        or [r[0] for r in ranges] != docs_found[:len(ranges)]):
                    raise RuntimeError(f"invalid hits or selection for {METHODS[i]} at {ix}")
                ids[i, ix, :len(hits)] = docs_found
                selected[i, ix] = len(ranges)
        if verify:
            verify_scores(rows, cases)
    for i, name in enumerate(METHODS):
        r, e = rank_ns[i], elapsed_ns[i]
        stats[name].update(rank_p95_ns=int(np.quantile(r, .95, method="inverted_cdf")),
                           p50_ns=int(np.quantile(e, .5, method="inverted_cdf")),
                           p95_ns=int(np.quantile(e, .95, method="inverted_cdf")),
                           total_ns=int(e.sum()))
    return stats, ids, selected, rank_ns, elapsed_ns


def count_prompts(docs, cases, ids, selected, lang, enc):
    """Count each distinct output once per question, including all citations and offsets."""
    tokens = np.zeros_like(selected, dtype=np.int32)
    keep = np.zeros_like(selected, dtype=np.int8)
    overhead = 0
    analyzer = get_analyzer(ANALYZER)
    for j, case in enumerate(cases):
        overhead += len(enc.encode_ordinary(PROMPTS[lang].format(question=case.question)))
        cache = {}
        for i in range(len(METHODS)):
            key = tuple(int(d) for d in ids[i, j, :selected[i, j]])
            if key not in cache:
                # Uniform scores keep every selected item, including the sixth and seventh.
                hits = [(d, 1.) for d in key]
                text, ranges = packet(case.question, docs, hits, "adaptive7", analyzer=analyzer,
                                      prompt_language=lang)
                if len(ranges) != len(key) or any(d < 0 for d in key):
                    raise RuntimeError("failed to reconstruct prompt")
                cache[key] = len(enc.encode_ordinary(text)), int(retained(case, ranges))
            tokens[i, j], keep[i, j] = cache[key]
    return tokens, keep, overhead


def paired(cases, tokens, keep, seed):
    """Resample articles jointly. Positive coverage and negative token deltas favor evidence."""
    tags, groups = np.unique([q.article for q in cases], return_inverse=True)
    n = np.bincount(groups)
    arrays, result = [n], {}
    for i, name in enumerate(METHODS[:-1]):
        dh, dt = keep[-1] - keep[i], tokens[-1] - tokens[i]
        arrays.extend([np.bincount(groups, weights=dh), np.bincount(groups, weights=dt)])
        result[name] = dict(gained=int((dh > 0).sum()), lost=int((dh < 0).sum()),
                            coverage_pp=100*float(dh.mean()), mean_tokens=float(dt.mean()))
    sums = np.stack(arrays, axis=1)
    rng = np.random.default_rng(seed)
    pieces = []
    for begin in range(0, REPEATS, 200):
        draws = rng.integers(0, len(n), size=(min(200, REPEATS-begin), len(n)))
        total = sums[draws].sum(axis=1)
        pieces.append(total[:, 1:]/total[:, :1])
    bounds = np.quantile(np.concatenate(pieces), [.025, .975], axis=0)
    for i, row in enumerate(result.values()):
        row.update(coverage_95_pp=(100*bounds[:, 2*i]).tolist(),
                   mean_tokens_95=bounds[:, 2*i+1].tolist())
    return len(tags), result


def run(args):
    docs, cases, hashes = load_qa(args.folder, args.split, args.seed)
    if len(docs) < 7:
        raise ValueError("the comparison needs at least seven passages")
    lang = args.prompt_language
    if args.traces:
        args.traces.mkdir(parents=True, exist_ok=False)
    trials = []
    for trial in range(args.trials):
        print(f"{lang} trial {trial+1}/{args.trials}", file=sys.stderr, flush=True)
        stats, ids, selected, rank, elapsed = measure(
            docs, cases, lang, args.seed + trial, args.warmup, verify=trial == args.trials-1)
        trials.append(stats)
        if trial == 0:
            reference = ids, selected
        elif not (np.array_equal(ids, reference[0]) and np.array_equal(selected, reference[1])):
            raise RuntimeError("ranking or selection changed across trials")
        if args.traces:
            np.savez_compressed(args.traces / f"time-{trial}.npz", rank_ns=rank, elapsed_ns=elapsed)
    enc = tiktoken.get_encoding("o200k_base")
    tokens, keep, overhead = count_prompts(docs, cases, ids, selected, lang, enc)
    articles, differences = paired(cases, tokens, keep, args.seed)
    if args.traces:
        np.savez_compressed(args.traces / "queries.npz", ids=ids, selected=selected, tokens=tokens,
                            keep=keep, article=[q.article for q in cases], methods=METHODS)
    target = np.array([q.target for q in cases])[:, None]
    rows = {}
    for i, name in enumerate(METHODS):
        total, hits = int(tokens[i].sum()), int(keep[i].sum())
        matches = ids[i] == target
        times = [trial[name] for trial in trials]
        rows[name] = dict(policy="adaptive7" if name.endswith("-7") else "gate60",
                          top1=int(matches[:, 0].sum()), top5=int(matches[:, :5].any(axis=1).sum()),
                          hits=hits, coverage=hits/len(cases), mean_passages=float(selected[i].mean()),
                          total_tokens=total, mean_tokens=total/len(cases),
                          p95_tokens=int(np.quantile(tokens[i], .95, method="inverted_cdf")),
                          estimated_usd=total*args.price/1e6,
                          ordered_top5_changes_vs_fp64=int((ids[i, :, :5] != ids[0, :, :5]).any(axis=1).sum()),
                          median={k: median(t[k] for t in times) for k in times[0]}, trials=times)
    env = {name: version(name) for name in ("tiktoken", "numpy", "snowballstemmer", "scipy",
                                            "tantivy", "bm25s", "numba", "llvmlite")}
    env.update(python=platform.python_version(), sqlite=sqlite3.sqlite_version,
               os=platform.platform(), arch=platform.machine(), numba_threads=numba.get_num_threads())
    return dict(env=env, split=args.split, prompt_language=lang, input_sha256=hashes, seed=args.seed,
                files=len(docs), questions=len(cases), articles=articles, analyzer=ANALYZER,
                warmup=min(args.warmup, len(cases)), trials=args.trials, encoding=enc.name,
                native_numpy_checks=3*len(cases),
                usd_per_million=args.price, prompt_without_sources_tokens=overhead,
                metrics=rows, bootstrap_repeats=REPEATS, evidence_minus=differences)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    add_input_args(parser)
    parser.add_argument("--prompt-language", choices=PROMPTS, required=True)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--warmup", type=int, default=100)
    parser.add_argument("--price", type=float, default=.15, help="USD per million input tokens")
    parser.add_argument("--traces", type=Path, help="new local folder for optional per-query arrays")
    args = parser.parse_args()
    if args.trials < 1 or args.warmup < 0 or not 0 <= args.price < float("inf") or args.seed < 0:
        parser.error("use positive trials and nonnegative warmup, price and seed")
    if numba.get_num_threads() != 1:
        parser.error("set NUMBA_NUM_THREADS=1 for the single-thread comparison")
    print(json.dumps(run(args), indent=2, allow_nan=False))
