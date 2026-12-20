"""Score saved rankings after all timing has finished. No model requests."""

from collections import defaultdict
from contextlib import ExitStack
from hashlib import sha256
import json
from math import log2
from zipfile import ZipFile

from context_bench import packet, retained
from .controls import ENGINES
from .run import checked_inputs
from .worker import validate


def labels(name, folder, docs, queries, cases):
    if cases is not None:
        return [({case.target}, None) for case in cases]
    with ZipFile(folder / (name + ".zip")) as archive:
        with archive.open(name + "/corpus.jsonl") as rows:
            ids = {str(json.loads(row)["_id"]): i for i, row in enumerate(rows)}
        relevant = defaultdict(set)
        missing = set()
        with archive.open(name + "/qrels/test.tsv") as rows:
            next(rows)
            for line in rows:
                qid, doc, score = line.decode().split()
                if int(score) != 1:
                    raise ValueError("this evaluator requires binary labels")
                # Five judgments in the pinned ArguAna archive reference absent
                # documents. Keep their original string IDs, which cannot match
                # an integer result row. Each remains a miss in the denominator.
                if doc not in ids:
                    missing.add((qid, doc))
                relevant[qid].add(ids.get(doc, doc))
        if len(missing) != (5 if name == "arguana" else 0):
            raise ValueError("unexpected missing judgments")
        with archive.open(name + "/queries.jsonl") as rows:
            selected = [(str(q["_id"]), q["text"]) for q in map(json.loads, rows)
                        if str(q["_id"]) in relevant]
    if [q for _, q in selected] != queries or len(ids) != len(docs):
        raise ValueError("label alignment")
    result = []
    for qid, query in selected:
        # ArguAna includes the actual query argument in its corpus. FiQA has
        # some coincident numeric IDs for unrelated questions and answers.
        own = ids.get(qid) if name == "arguana" else None
        if own is not None and (query.strip() not in docs[own] or own in relevant[qid]):
            raise ValueError("ambiguous self match")
        result.append((relevant[qid], own))
    return result


def rank_metrics(hits, gold):
    found = [r for r, (i, _) in enumerate(hits, 1) if i in gold]
    ideal = sum(1 / log2(r + 1) for r in range(1, min(10, len(gold)) + 1))
    gain = sum(1 / log2(r + 1) for r in found)
    return dict(recall_sum=len(found) / len(gold), ndcg_sum=gain / ideal,
                first=int(1 in found), hit10=int(bool(found)), empty=int(not hits))


def prompt_metrics(question, docs, hits, case, lang, enc, cache):
    prompt, ranges = packet(question, docs, hits[:7], "adaptive7", prompt_language=lang)
    tokens = cache.get(prompt)
    if tokens is None:
        tokens = cache[prompt] = len(enc.encode_ordinary(prompt))
    # Same full passages and citation format for every engine at a fixed budget.
    # An answer counts if the ranked prefix through its passage fits in 512 tokens.
    # Equal weights keep the complete prefix in packet() without a score threshold.
    fits = False
    for rank, (doc, _) in enumerate(hits[:7], 1):
        if doc != case.target:
            continue
        prefix = [(i, 1.) for i, _ in hits[:rank]]
        prompt, _ = packet(question, docs, prefix, "adaptive7", prompt_language=lang)
        if prompt not in cache:
            cache[prompt] = len(enc.encode_ordinary(prompt))
        fits = cache[prompt] <= 512
        break
    return dict(input_tokens=tokens, retained=int(retained(case, ranges)), prefix512=int(fits))


def compute(name, folder, parent, enc, engines=ENGINES):
    docs, queries, cases, _ = checked_inputs(name, folder)
    truth = labels(name, folder, docs, queries, cases)
    depth = 11 if name == "arguana" else 10
    rows = {engine: defaultdict(int) for engine in engines}
    with ExitStack() as stack:
        streams = {}
        for engine in engines:
            path = parent / engine
            digest = json.loads((path / "audit.json").read_text())["ranking_sha256"]
            hits = path / "hits.jsonl"
            if sha256(hits.read_bytes()).hexdigest() != digest:
                raise ValueError(f"ranking changed for {name}/{engine}")
            streams[engine] = stack.enter_context(hits.open())
        for j, (question, (gold, own)) in enumerate(zip(queries, truth, strict=True)):
            cache = {}
            for engine, stream in streams.items():
                raw = json.loads(next(stream))
                validate(raw, len(docs), depth)
                hits = [(i, s) for i, s in raw if i != own][:10]
                values = rank_metrics(hits, gold)
                values["unavailable"] = int(all(isinstance(i, str) for i in gold))
                if cases is not None:
                    values.update(prompt_metrics(question, docs, hits, cases[j], name, enc, cache))
                values["self_removed"] = int(any(i == own for i, _ in raw))
                for key, value in values.items():
                    rows[engine][key] += value
        if any(stream.readline() for stream in streams.values()):
            raise ValueError("extra rankings")
    return rows
