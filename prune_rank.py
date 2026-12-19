"""Ablate common query features, with the packet threshold fixed at 70%."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import random
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from context_bench import packet, retained, summarize
from passage_rank import Ranker, examples, features, rank_of

LEVELS = (100, 20, 10, 5, 2, 1)


def frequencies(db, count, minimum):
    # An ordinary contentless FTS5 index already stores postings. No extra disk table.
    db.execute("CREATE VIRTUAL TABLE temp.lexicon USING fts5vocab(main, corpus, row)")
    return dict(db.execute("SELECT term, doc FROM lexicon WHERE doc > ?", (count*minimum//100,)))


def filter_terms(terms, frequent, n, level):
    if level == 100:
        return terms
    limit = n*level//100
    kept = [t for t in terms if frequent.get(t, 0) <= limit]
    if len(kept) < 2:
        return sorted(terms, key=lambda t: frequent.get(t, 0))[:2]
    return kept


def search(db, question, frequent, n, level):
    terms = list(dict.fromkeys(features(question, "pairs")))
    kept = filter_terms(terms, frequent, n, level)
    if not kept:
        return [], 0
    query = " OR ".join(f'"{term}"' for term in kept)
    rows = db.execute("SELECT rowid, bm25(corpus) FROM corpus WHERE corpus MATCH ? "
                      "ORDER BY bm25(corpus), rowid LIMIT 5", (query,))
    return [(idx-1, -score) for idx, score in rows], len(kept)


def run(folder, split, seed, levels=LEVELS, price=.15):
    import tiktoken
    enc = tiktoken.get_encoding("o200k_base")
    enc.encode_ordinary("토큰 수 측정")
    docs, cases = examples(folder, split, seed)
    rows = {level: dict(level=level, policy="gate70", query_ns=[], terms=[], rank=[],
                        input_tokens=[], retained=[], pack_ns=[], count_ns=[]) for level in levels}
    order = random.Random(seed)
    with TemporaryDirectory() as d, closing(Ranker(Path(d), "pairs")) as engine:
        start = perf_counter_ns()
        engine.build(docs)
        build = perf_counter_ns()-start
        start = perf_counter_ns()
        frequent = frequencies(engine.db, len(docs), min(levels))
        extra = perf_counter_ns()-start
        for case in cases:
            jobs = list(levels)
            order.shuffle(jobs)
            for level in jobs:
                row = rows[level]
                start = perf_counter_ns()
                hits, size = search(engine.db, case.question, frequent, len(docs), level)
                row["query_ns"].append(perf_counter_ns()-start)
                start = perf_counter_ns()
                text, ranges = packet(case.question, docs, hits, "gate70")
                row["pack_ns"].append(perf_counter_ns()-start)
                start = perf_counter_ns()
                count = len(enc.encode_ordinary(text))
                row["count_ns"].append(perf_counter_ns()-start)
                row["input_tokens"].append(count)
                row["terms"].append(size)
                row["retained"].append(int(retained(case, ranges)))
                row["rank"].append(rank_of(hits, case.target))
    for row in rows.values():
        summarize(row, row["query_ns"], price)
    return dict(split=split, seed=seed, files=len(docs), questions=len(cases), method="pairs",
                encoding="o200k_base", tiktoken=tiktoken.__version__, sqlite=sqlite3.sqlite_version,
                index_bytes=engine.index_bytes, build_ns=build, vocabulary_ns=extra,
                vocabulary_size=len(frequent), usd_per_million=price,
                article=[q.article for q in cases], runs=list(rows.values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=("train", "dev"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--seed", type=int, default=20261219)
    parser.add_argument("--levels", nargs="+", type=int, choices=LEVELS, default=LEVELS)
    args = parser.parse_args()
    if len(set(args.levels)) != len(args.levels):
        parser.error("levels must be distinct")
    print(json.dumps(run(args.folder, args.split, args.seed, args.levels), separators=(",", ":")))
