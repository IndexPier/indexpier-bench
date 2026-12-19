"""Compare two text analyzers on the same questions with fixed prompt policies."""

import argparse
from importlib.metadata import version
import json
from math import isfinite
import platform
from statistics import median

from context_bench import PROMPTS, run
from qa_data import add_input_args
from text_analysis import METHODS

POLICIES = ("full5", "gate60")


def measurements(data):
    full, filtered = data["runs"]
    return dict(build_ms=data["build_ns"]/1e6, full5_p95_ms=full["p95_ns"]/1e6,
                gate60_p95_ms=filtered["p95_ns"]/1e6,
                gate60_counted_p95_ms=filtered["p95_including_count_ns"]/1e6)


def summarize(data, times):
    full, filtered = data["runs"]
    return dict(method=data["method"], index_bytes=data["index_bytes"],
                top1=data["rank"].count(1), top5=full["hits"], empty_results=data["empty_results"],
                **{r["policy"]: dict(hits=r["hits"], tokens=r["total_tokens"],
                                     mean_tokens=r["mean_tokens"],
                                     tokens_per_retained=r["tokens_per_retained"],
                                     estimated_input_usd=r["estimated_input_usd"])
                   for r in (full, filtered)},
                removed_answers=full["hits"]-filtered["hits"],
                tokens_saved_percent=100*(1-filtered["total_tokens"]/full["total_tokens"]),
                trials=times, medians={k: median(t[k] for t in times) for k in times[0]})


def compare(folder, split, seed, *, baseline="pairs", analyzer="multilingual",
            prompt_language=None, trials=3, price=.15):
    if trials < 1 or baseline == analyzer:
        raise ValueError("use two different analyzers and at least one trial")
    if price < 0 or not isfinite(price):
        raise ValueError("use a finite nonnegative price")
    methods = (baseline, analyzer)
    first, times = {}, {name: [] for name in methods}
    for trial in range(trials):
        for name in methods if trial % 2 == 0 else reversed(methods):
            data = run(folder, split, seed, POLICIES, method=name, precompute=True, price=price,
                       prompt_language=prompt_language)
            ref = first.setdefault(name, data)
            if any(data[k] != first[baseline][k] for k in (
                    "input_sha256", "questions", "files", "article", "prompt_language", "encoding")):
                raise RuntimeError("the benchmark inputs changed between runs")
            if trial:
                if any(data[k] != ref[k] for k in ("rank", "empty_results", "index_bytes")):
                    raise RuntimeError(f"ranking or index size changed for {name}")
                for r, old in zip(data["runs"], ref["runs"]):
                    if r["retained"] != old["retained"] or r["input_tokens"] != old["input_tokens"]:
                        raise RuntimeError(f"evidence or token count changed for {name}")
            times[name].append(measurements(data))
    paired = {}
    for a, b in zip(first[baseline]["runs"], first[analyzer]["runs"]):
        changes = [y-x for x, y in zip(a["retained"], b["retained"])]
        paired[a["policy"]] = dict(gained=changes.count(1), lost=changes.count(-1))
    ref = first[baseline]
    env = dict(python=platform.python_version(), os=platform.system(), arch=platform.machine(),
               numpy=version("numpy"), tiktoken=ref["tiktoken"])
    if "multilingual" in methods:
        env["snowballstemmer"] = version("snowballstemmer")
    return dict(environment=env, split=split, seed=seed, input_sha256=ref["input_sha256"],
                questions=ref["questions"], files=ref["files"], ranker=ref["ranker"],
                prompt_language=ref["prompt_language"], encoding=ref["encoding"],
                usd_per_million=ref["usd_per_million"], paired=paired,
                baseline=summarize(first[baseline], times[baseline]),
                candidate=summarize(first[analyzer], times[analyzer]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    add_input_args(parser)
    parser.add_argument("--baseline", choices=METHODS, default="pairs")
    parser.add_argument("--analyzer", choices=METHODS, default="multilingual")
    parser.add_argument("--prompt-language", choices=PROMPTS)
    parser.add_argument("--price", type=float, default=.15, help="USD per million input tokens")
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    if args.trials < 1 or args.baseline == args.analyzer:
        parser.error("use two different analyzers and at least one trial")
    if args.price < 0 or not isfinite(args.price):
        parser.error("use a finite nonnegative price")
    print(json.dumps(compare(args.folder, args.split, args.seed, baseline=args.baseline,
                             analyzer=args.analyzer, prompt_language=args.prompt_language,
                             trials=args.trials, price=args.price), indent=2))
