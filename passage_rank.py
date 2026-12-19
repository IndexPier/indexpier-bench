"""Rank Korean Wikipedia passages for questions without reading answers at query time."""

import argparse
from contextlib import closing
import json
from math import ceil
from pathlib import Path
import random
import re
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from typing import NamedTuple

from korquad_bench import OFFICIAL, official, tokens

METHODS = ("words", "pairs", "mixed")
HANGUL = re.compile("[가-힣]+")


class Example(NamedTuple):
    question: str
    target: int
    answers: tuple
    article: int


def examples(folder, split, seed, sample=1200):
    if split == "reserved":
        # Hold out entire articles, not just individual questions from the same source.
        _, train = examples(folder, "train", seed, sample=None)
        chosen = random.Random(seed).sample(train, sample)
        articles = {case.article for case in chosen}
        docs, dev = examples(folder, "dev", seed)
        seen = {case.question for case in chosen + dev}
        return docs, [q for q in train if q.article not in articles and q.question not in seen]
    docs, cases = [], []
    splits = ["train", "dev"] if split == "dev" else ["train"]
    for name in splits:
        articles = official(folder / f"KorQuAD_v1.0_{name}.json", name)
        for article_no, article in enumerate(articles):
            for p in article["paragraphs"]:
                ctx = p["context"]
                idx = len(docs)
                docs.append(ctx)
                if name != split:
                    continue
                for qa in p["qas"]:
                    spans = set()
                    for ans in qa["answers"]:
                        start = ans["answer_start"]
                        end = start+len(ans["text"])
                        if 0 <= start < end <= len(ctx) and ctx[start:end] == ans["text"]:
                            spans.add((start, end))
                    if not spans:
                        raise ValueError("no valid annotated answer span")
                    cases.append(Example(qa["question"], idx, tuple(sorted(spans)), article_no))
    if split == "train" and sample is not None:
        cases = random.Random(seed).sample(cases, sample)
    return docs, cases


def features(text, method):
    if method not in METHODS:
        raise ValueError(method)
    result = []
    for raw in tokens(text):
        word = raw.decode()
        pairs = ["b"+part[i:i+2] for part in HANGUL.findall(word)
                 for i in range(len(part)-1)] if method != "words" else []
        if method != "pairs" or not pairs:
            result.append("w"+word)
        result.extend(pairs)
    return result


class Ranker:
    def __init__(self, root, method):
        self.path = root / "rank.db"
        self.method = method
        self.db = None

    def build(self, docs):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE VIRTUAL TABLE corpus USING fts5(body,content='',tokenize='ascii')")
            db.executemany("INSERT INTO corpus(rowid,body) VALUES (?,?)",
                           ((i, " ".join(features(doc, self.method)))
                            for i, doc in enumerate(docs, 1)))
            db.execute("INSERT INTO corpus(corpus) VALUES('optimize')")
            db.commit()
            db.execute("VACUUM")
        self.index_bytes = self.path.stat().st_size
        self.db = sqlite3.connect(self.path.as_uri()+"?mode=ro", uri=True)

    def rank(self, question, k=5):
        terms = dict.fromkeys(features(question, self.method))
        if not terms:
            return []
        query = " OR ".join(f'"{term}"' for term in terms)
        return [(doc-1, -score) for doc, score in self.db.execute(
            "SELECT rowid, bm25(corpus) FROM corpus WHERE corpus MATCH ? "
            "ORDER BY bm25(corpus), rowid LIMIT ?", (query, k))]

    def close(self):
        if self.db is not None:
            self.db.close()
            self.db = None


def percentile(values, p):
    return sorted(values)[ceil(len(values)*p)-1]


def rank_of(hits, target):
    return next((i+1 for i, (doc, _) in enumerate(hits) if doc == target), 0)


def run(folder, split, seed, methods=METHODS):
    docs, cases = examples(folder, split, seed)
    rows = []
    for method in methods:
        with TemporaryDirectory() as tmp, closing(Ranker(Path(tmp), method)) as engine:
            start = perf_counter_ns()
            engine.build(docs)
            build = perf_counter_ns()-start
            ranks, times = [], []
            for case in cases:
                start = perf_counter_ns()
                hits = engine.rank(case.question)
                times.append(perf_counter_ns()-start)
                ranks.append(rank_of(hits, case.target))
            rows.append(dict(method=method, index_bytes=engine.index_bytes, build_ns=build,
                             rank=ranks, query_ns=times, p95_ns=percentile(times, .95),
                             top1=ranks.count(1), top3=sum(0 < r <= 3 for r in ranks),
                             top5=sum(r > 0 for r in ranks)))
    return dict(seed=seed, split=split, files=len(docs), questions=len(cases),
                input_sha256={s: OFFICIAL[s] for s in (("train", "dev") if split == "dev" else ("train",))},
                sqlite=sqlite3.sqlite_version, runs=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=tuple(OFFICIAL))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--seed", type=int, default=20261219)
    args = parser.parse_args()
    print(json.dumps(run(args.folder, args.split, args.seed), separators=(",", ":")))
