"""Randomly interleave the same questions on FTS5 and two contribution layouts."""

import argparse
from contextlib import ExitStack, closing
import json
from pathlib import Path
import random
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from context_bench import PROMPTS, add_bench_args, packet, retained, settings, summarize
from impact_index import ImpactIndex
from passage_rank import Ranker, rank_of
from qa_data import load_qa


def run(folder, split, seed, policy="gate70", order_seed=None, method=None, prompt_language=None):
    import numpy as np
    import tiktoken
    analyzer, language = settings(split, method, prompt_language)
    docs, cases, hashes = load_qa(folder, split, seed)
    enc = tiktoken.get_encoding("o200k_base")
    enc.encode_ordinary(PROMPTS[language])
    order = random.Random(seed if order_seed is None else order_seed)
    rows = {}
    with TemporaryDirectory() as tmp, ExitStack() as stack:
        root = Path(tmp)
        # Resolve named profiles separately to avoid sharing a stem cache.
        engines = {"fts5": Ranker(root, analyzer),
                   "fp64": ImpactIndex(root, 64, method or analyzer.name),
                   "fp32": ImpactIndex(root, 32, method or analyzer.name)}
        for name, engine in engines.items():
            stack.enter_context(closing(engine))
            start = perf_counter_ns()
            engine.build(docs)
            built = perf_counter_ns()-start
            reload_ns = 0
            if name != "fts5":
                start = perf_counter_ns()
                engine.open()
                reload_ns = perf_counter_ns()-start
            rows[name] = dict(config=name, policy=policy, build_ns=built, reopen_ns=reload_ns,
                              index_bytes=engine.index_bytes, input_tokens=[], retained=[],
                              query_ns=[], pack_ns=[], count_ns=[], order_differences=0,
                              packet_differences=0, rank=[], max_shared_score_delta=0.)
            print(name, engine.index_bytes, "bytes", file=sys.stderr, flush=True)
        rows["fts5-full"] = dict(rows["fts5"], config="fts5-full", policy="full5",
                                 input_tokens=[], retained=[], pack_ns=[], count_ns=[])
        for case in cases:
            jobs = list(engines)
            order.shuffle(jobs)
            comparisons = {}
            for name in jobs:
                row, engine = rows[name], engines[name]
                start = perf_counter_ns()
                hits = engine.rank(case.question)
                row["query_ns"].append(perf_counter_ns()-start)
                start = perf_counter_ns()
                prompt, ranges = packet(case.question, docs, hits, policy,
                                        analyzer=engine.analyzer, prompt_language=language)
                row["pack_ns"].append(perf_counter_ns()-start)
                start = perf_counter_ns()
                size = len(enc.encode_ordinary(prompt))
                row["count_ns"].append(perf_counter_ns()-start)
                row["rank"].append(rank_of(hits, case.target))
                row["input_tokens"].append(size)
                row["retained"].append(int(retained(case, ranges)))
                comparisons[name] = (dict(hits), ranges)
            ref, sent = comparisons["fts5"]
            # Reuse exactly the same FTS5 retrieval. Only the packet and token count differ.
            baseline = rows["fts5-full"]
            original = list(ref.items())
            start = perf_counter_ns()
            prompt, ranges = packet(case.question, docs, original, "full5",
                                    analyzer=analyzer, prompt_language=language)
            baseline["pack_ns"].append(perf_counter_ns()-start)
            start = perf_counter_ns()
            size = len(enc.encode_ordinary(prompt))
            baseline["count_ns"].append(perf_counter_ns()-start)
            baseline["input_tokens"].append(size)
            baseline["retained"].append(int(retained(case, ranges)))
            baseline["packet_differences"] += ranges != sent
            for name, (scores, ranges) in comparisons.items():
                row = rows[name]
                row["order_differences"] += list(scores) != list(ref)
                row["packet_differences"] += ranges != sent
                delta = max((abs(ref[t]-scores[t]) for t in ref.keys() & scores.keys()), default=0.)
                row["max_shared_score_delta"] = max(row["max_shared_score_delta"], delta)
    for row in rows.values():
        summarize(row, row["query_ns"], .15)
    return dict(split=split, method=analyzer.name, prompt_language=language, input_sha256=hashes,
                seed=seed, order_seed=seed if order_seed is None else order_seed,
                files=len(docs), questions=len(cases), reference="fts5",
                numpy=np.__version__, tiktoken=tiktoken.__version__, sqlite=sqlite3.sqlite_version,
                encoding="o200k_base", usd_per_million=.15, runs=list(rows.values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    add_bench_args(parser)
    parser.add_argument("--order-seed", type=int)
    parser.add_argument("--policy", choices=("gate60", "gate70"), default="gate70")
    args = parser.parse_args()
    print(json.dumps(run(args.folder, args.split, args.seed, args.policy, args.order_seed,
                         args.method, args.prompt_language),
                     separators=(",", ":")))
