"""Count real tokens and retained annotated spans for alternative evidence packets."""

import argparse
from contextlib import ExitStack, closing
from importlib.metadata import version
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from passage_rank import Ranker, percentile, rank_of
from qa_data import add_input_args, default_method, load_qa
from text_analysis import BREAK, METHODS, get_analyzer

POLICIES = ("full5", "full3", "full1", "lead", "sentence", "window",
            "gate25", "gate40", "gate50", "gate60", "gate70", "gate80",
            "gate40-window", "gate60-window")
TEMPLATE = "다음 근거 안에서 답하고 출처 번호를 적어 주세요.\n질문 {question}\n"
PROMPTS = {
    "ko": TEMPLATE,
    "en": "Answer using only the evidence below and cite the source number.\nQuestion {question}\n",
    "zh": "请仅根据以下资料回答问题，并注明来源编号。\n问题 {question}\n",
    "ja": "以下の資料だけを使って回答し、出典番号を示してください。\n質問 {question}\n",
}


def add_bench_args(parser):
    add_input_args(parser)
    parser.add_argument("--analyzer", "--method", choices=METHODS, dest="method",
                        help="search terms for ranking and excerpts (KorQuAD: pairs, "
                             "squad-dev: words, json: cjk)")
    parser.add_argument("--prompt-language", choices=PROMPTS,
                        help="instruction language only (KorQuAD: ko, squad-dev and json: en)")


def settings(split, method, prompt_language):
    analyzer = get_analyzer(method if method is not None else default_method(split))
    if prompt_language is None:
        prompt_language = "en" if split in ("squad-dev", "json") else "ko"
    if prompt_language not in PROMPTS:
        raise ValueError(f"unknown prompt language: {prompt_language}")
    return analyzer, prompt_language


def sentences(text, boundary=BREAK):
    start = 0
    for match in boundary.finditer(text):
        yield start, match.start()
        start = match.end()
    if start < len(text):
        yield start, len(text)


def excerpt(text, query, mode, analyzer):
    if mode == "all" or not text:
        return 0, len(text)
    spans = list(sentences(text, analyzer.boundary))
    if mode == "lead" or len(spans) == 1:
        return spans[0]
    overlap = [len(query.intersection(analyzer.document(text[a:b]))) for a, b in spans]
    best = max(range(len(spans)), key=overlap.__getitem__)
    radius = 1 if mode == "window" else 0
    return spans[max(0, best-radius)][0], spans[min(len(spans)-1, best+radius)][1]


def packet(question, docs, hits, policy, *, analyzer="pairs", prompt_language="ko"):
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
    analyzer = get_analyzer(analyzer)
    query = set(analyzer.query(question)) if mode in ("sentence", "window") else set()
    ranges = []
    parts = [PROMPTS[prompt_language].format(question=question)]
    for doc, _ in hits:
        a, b = excerpt(docs[doc], query, mode, analyzer)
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


def run(folder, split, seed, policies, encoding="o200k_base", price=.15, method=None,
        precompute=False, prompt_language=None):
    import tiktoken
    analyzer, language = settings(split, method, prompt_language)
    docs, cases, hashes = load_qa(folder, split, seed)
    enc = tiktoken.get_encoding(encoding)
    enc.encode_ordinary(PROMPTS[language])
    rows = {p: dict(policy=p, input_tokens=[], retained=[], pack_ns=[], count_ns=[])
            for p in policies}
    times, ranks, groups = [], [], []
    empty_results = 0
    rng = random.Random(seed)
    with TemporaryDirectory() as tmp, ExitStack() as stack:
        if precompute:
            from impact_index import ImpactIndex
            engine = ImpactIndex(Path(tmp), method=analyzer)
        else:
            engine = Ranker(Path(tmp), analyzer)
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
            if not hits:
                empty_results += 1
            ranks.append(rank_of(hits, case.target))
            groups.append(case.article)
            order = list(rows)
            rng.shuffle(order)
            for policy in order:
                row = rows[policy]
                start = perf_counter_ns()
                text, ranges = packet(case.question, docs, hits, policy,
                                      analyzer=analyzer, prompt_language=language)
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
    return dict(split=split, method=analyzer.name, prompt_language=language, input_sha256=hashes,
                seed=seed, files=len(docs), questions=len(cases),
                encoding=enc.name, tiktoken=version("tiktoken"), usd_per_million=price,
                ranker="fp64" if precompute else "fts5", empty_results=empty_results,
                index_bytes=engine.index_bytes, build_ns=build, query_ns=times, rank=ranks,
                article=groups, runs=list(rows.values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    add_bench_args(parser)
    parser.add_argument("--policies", nargs="+", choices=POLICIES, default=POLICIES)
    parser.add_argument("--encoding", choices=("o200k_base", "cl100k_base"), default="o200k_base")
    parser.add_argument("--price", type=float, default=.15, help="USD per million input tokens")
    parser.add_argument("--precompute", action="store_true")
    args = parser.parse_args()
    if args.price < 0 or len(args.policies) != len(set(args.policies)):
        parser.error("use a nonnegative price and distinct policies")
    print(json.dumps(run(args.folder, args.split, args.seed, args.policies, args.encoding,
                         args.price, args.method, args.precompute, args.prompt_language),
                     separators=(",", ":")))
