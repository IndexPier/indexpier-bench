"""Count real tokens and retained annotated spans for alternative evidence packets."""

import argparse
from contextlib import ExitStack, closing
from importlib.metadata import version
import json
from pathlib import Path
import random
import re
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from passage_rank import Ranker, examples, features, percentile, rank_of

BREAK = re.compile(r"(?<=[.!?。！？])\s+")
POLICIES = ("full5", "full3", "full1", "lead", "sentence", "window",
            "gate25", "gate40", "gate50", "gate60", "gate70", "gate80",
            "gate40-window", "gate60-window")
TEMPLATE = "다음 근거 안에서 답하고 출처 번호를 적어 주세요.\n질문 {question}\n"


def sentences(text):
    start = 0
    for match in BREAK.finditer(text):
        yield start, match.start()
        start = match.end()
    if start < len(text):
        yield start, len(text)


def excerpt(text, query, mode):
    if mode == "all":
        return 0, len(text)
    spans = list(sentences(text))
    if mode == "lead" or len(spans) == 1:
        return spans[0]
    overlap = [len(query.intersection(features(text[a:b], "pairs"))) for a, b in spans]
    best = max(range(len(spans)), key=overlap.__getitem__)
    radius = 1 if mode == "window" else 0
    return spans[max(0, best-radius)][0], spans[min(len(spans)-1, best+radius)][1]


def packet(question, docs, hits, policy):
    """No labels or answer text are provided to the selector."""
    if policy not in POLICIES:
        raise ValueError(policy)
    mode = "all"
    if policy.startswith("full"):
        hits = hits[:int(policy[4:])]
    elif policy.startswith("gate"):
        threshold = int(policy[4:].split("-")[0])/100
        hits = [(doc, score) for doc, score in hits if score >= hits[0][1]*threshold]
        if policy.endswith("-window"):
            mode = "window"
    else:
        mode = policy
    query = set(features(question, "pairs")) if mode in ("sentence", "window") else set()
    ranges = []
    parts = [TEMPLATE.format(question=question)]
    for doc, _ in hits:
        a, b = excerpt(docs[doc], query, mode)
        ranges.append((doc, a, b))
        parts.append(f"[{doc} {a}-{b}] {docs[doc][a:b]}\n")
    return "".join(parts), ranges


def retained(case, ranges):
    return any(doc == case.target and any(a <= left and right <= b for left, right in case.answers)
               for doc, a, b in ranges)


def summarize(row, query_ns, price):
    counts, keep = row["input_tokens"], row["retained"]
    total = sum(counts)
    latencies = [q+p for q, p in zip(query_ns, row["pack_ns"])]
    row.update(total_tokens=total, mean_tokens=total/len(counts),
               p95_tokens=percentile(counts, .95), hits=sum(keep), coverage=sum(keep)/len(keep),
               p50_ns=percentile(latencies, .50), p95_ns=percentile(latencies, .95),
               p95_including_count_ns=percentile(
                   [a+b for a, b in zip(latencies, row["count_ns"])], .95),
               estimated_input_usd=total*price/1e6,
               tokens_per_retained=total/sum(keep) if sum(keep) else None)


def run(folder, split, seed, policies, encoding="o200k_base", price=.15, method="pairs",
        precompute=False):
    import tiktoken
    enc = tiktoken.get_encoding(encoding)
    enc.encode_ordinary("토큰 수 측정")
    docs, cases = examples(folder, split, seed)
    rows = {p: dict(policy=p, input_tokens=[], retained=[], pack_ns=[], count_ns=[])
            for p in policies}
    times, ranks, groups = [], [], []
    rng = random.Random(seed)
    with TemporaryDirectory() as tmp, ExitStack() as stack:
        if precompute:
            from impact_index import ImpactIndex
            if method != "pairs":
                raise ValueError("precomputed ranking requires pairs")
            engine = ImpactIndex(Path(tmp))
        else:
            engine = Ranker(Path(tmp), method)
        stack.enter_context(closing(engine))
        start = perf_counter_ns()
        engine.build(docs)
        if precompute:
            engine.open()
        build = perf_counter_ns()-start
        for case in cases:
            start = perf_counter_ns()
            hits = engine.rank(case.question)
            times.append(perf_counter_ns()-start)
            ranks.append(rank_of(hits, case.target))
            groups.append(case.article)
            order = list(rows)
            rng.shuffle(order)
            for policy in order:
                row = rows[policy]
                start = perf_counter_ns()
                text, ranges = packet(case.question, docs, hits, policy)
                row["pack_ns"].append(perf_counter_ns()-start)
                start = perf_counter_ns()
                count = len(enc.encode_ordinary(text))
                row["count_ns"].append(perf_counter_ns()-start)
                row["input_tokens"].append(count)
                row["retained"].append(int(retained(case, ranges)))
    for row in rows.values():
        summarize(row, times, price)
    if "full5" in rows and rows["full5"]["retained"] != [int(r != 0) for r in ranks]:
        raise RuntimeError("full context should retain all retrieved annotations")
    return dict(split=split, method=method, seed=seed, files=len(docs), questions=len(cases),
                encoding=enc.name, tiktoken=version("tiktoken"), usd_per_million=price,
                ranker="fp64" if precompute else "fts5",
                index_bytes=engine.index_bytes, build_ns=build, query_ns=times, rank=ranks,
                article=groups, runs=list(rows.values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=("train", "dev", "reserved"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--seed", type=int, default=20261219)
    parser.add_argument("--policies", nargs="+", choices=POLICIES, default=POLICIES)
    parser.add_argument("--encoding", choices=("o200k_base", "cl100k_base"), default="o200k_base")
    parser.add_argument("--price", type=float, default=.15, help="USD per million input tokens")
    parser.add_argument("--method", choices=("pairs", "words", "mixed"), default="pairs")
    parser.add_argument("--precompute", action="store_true")
    args = parser.parse_args()
    if args.price < 0 or len(args.policies) != len(set(args.policies)):
        parser.error("use a nonnegative price and distinct policies")
    print(json.dumps(run(args.folder, args.split, args.seed, args.policies, args.encoding,
                         args.price, args.method, args.precompute), separators=(",", ":")))
