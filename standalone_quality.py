"""Real retrieval evaluation for the installed release and the scale controls."""

import argparse
from collections import defaultdict
from contextlib import closing
from importlib.metadata import version
import json
from math import log2
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import tiktoken

from context_bench import packet, retained
from live_bench import corpus, QA, rss
from standalone_scale import ENGINES, engine, environment, runtime

ARCHIVE = Path(__file__).resolve().parent / "results/2026-12-19/live/index"


def labels(name, folder, cases):
    if cases is not None:
        return [{case.target} for case in cases]
    # live_bench.corpus preserves the original zip order for docs and queries.
    with ZipFile(folder / (name + ".zip")) as data:
        with data.open(name + "/corpus.jsonl") as rows:
            docs = {str(json.loads(row)["_id"]): i for i, row in enumerate(rows)}
        relevant = defaultdict(set)
        with data.open(name + "/qrels/test.tsv") as rows:
            next(rows)
            for row in rows:
                qid, doc_id, score = row.decode().split()
                if int(score) != 1:
                    raise ValueError("expected binary labels")
                relevant[qid].add(docs[doc_id])
        with data.open(name + "/queries.jsonl") as rows:
            ids = [str(json.loads(row)["_id"]) for row in rows]
    return [relevant[qid] for qid in ids if qid in relevant]


def metrics(hits, relevant):
    found = [rank for rank, (i, _) in enumerate(hits, 1) if i in relevant]
    recall = len(found) / len(relevant)
    gain = sum(1/log2(rank+1) for rank in found)
    ideal = sum(1/log2(rank+1) for rank in range(1, min(len(relevant), 10)+1))
    return recall, gain / ideal


def evaluate(name, folder, kind, encoder):
    docs, queries, cases, hashes = corpus(name, folder)
    archive = json.loads((ARCHIVE / f"{name}.json").read_text())
    if (hashes, len(docs), len(queries)) != (archive["input_sha256"], archive["documents"],
                                             archive["questions"]):
        raise ValueError(f"wrong inputs for {name}")
    truth = labels(name, folder, cases)
    recall = ndcg = 0.
    tokens = kept = empty = 0
    base = rss()
    with TemporaryDirectory() as root, closing(engine(kind, Path(root))) as idx:
        idx.build(docs)
        built = rss()
        for j, (q, relevant) in enumerate(zip(queries, truth, strict=True)):
            hits = idx.rank(q, 10)
            if len(hits) > 10 or len(set(i for i, _ in hits)) != len(hits):
                raise ValueError("invalid top 10")
            r, gain = metrics(hits, relevant)
            recall += r
            ndcg += gain
            empty += not hits
            if cases is not None:
                prompt, ranges = packet(q, docs, hits[:7], "adaptive7", prompt_language=name)
                tokens += len(encoder.encode_ordinary(prompt))
                kept += retained(cases[j], ranges)
        warm = rss()
    row = dict(corpus=name, engine=kind, documents=len(docs), questions=len(queries),
               rss_before=base, rss_built=built, rss_warm=warm,
               input_sha256=hashes, recall_at_10=recall / len(queries),
               ndcg_at_10=ndcg / len(queries), empty=empty)
    if cases is not None:
        row.update(encoding=encoder.name, tiktoken=version("tiktoken"),
                   input_tokens=tokens, retained=kept)
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", choices=ENGINES)
    parser.add_argument("folder", type=Path, help="the five QA inputs plus fiqa.zip")
    parser.add_argument("--jar", type=Path)
    args = parser.parse_args()
    enc = tiktoken.get_encoding("o200k_base")
    with runtime(args.engine, args.jar) as runtime_env:
        for name in (*QA, "fiqa"):
            result = evaluate(name, args.folder, args.engine, enc)
            result["environment"] = environment() | runtime_env
            print(json.dumps(result, separators=(",", ":")), flush=True)
