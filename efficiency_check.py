"""Verify the recorded trial summaries and refresh the offline comparison page."""
import argparse
from collections import Counter
import json
from math import ceil, isclose
from pathlib import Path
from statistics import median

from render_report import render
from research_check import ROOT, check

FOLDER = ROOT / "efficiency"
PAGE = Path(__file__).parent / "research" / "efficiency.html"
SOURCES = ("en", "ko", "zh", "ja", "es")
FILE_GROUPS = {
    "files": {"rg", "rg-batch", "ram-scan", "fts5", "fts5-mmap", "packed", "resident-ids", "resident"},
    "controls": {"once", "pipe", "pipe-ids", "memory", "rg1-batch"},
    "long": {"rg", "rg-batch", "fts5-mmap", "resident", "pipe-ids"},
    "startup": {"ram1", "ram4", "memory", "fts5-ram", "rg-batch"},
}


def read_questions(lang):
    row = json.loads((FOLDER / f"prompt-{lang}.json").read_bytes())
    n = row["questions"]
    expected = {"fp64", "sqlite", "tantivy", "bm25s-numpy", "bm25s", "native",
                "tantivy-7", "bm25s-7", "native-7", "evidence-7"}
    check(set(row["metrics"]) == expected and set(row["evidence_minus"]) == expected - {"evidence-7"},
          f"missing comparison for {lang}")
    if lang != "es":
        original = json.loads((ROOT / f"language-{lang}.json").read_bytes())
        check(original["questions"] == n and original["files"] == row["files"]
              and original["input_sha256"] == row["input_sha256"], f"different input for {lang}")
        for key in ("fp64", "native", "sqlite"):
            ref, measured = original["candidate"]["gate60"], row["metrics"][key]
            check(ref["tokens"] == measured["total_tokens"] and ref["hits"] == measured["hits"]
                  and measured["ordered_top5_changes_vs_fp64"] == 0, f"gate60 changed for {key} {lang}")
    check(row["prompt_language"] == lang and row["native_numpy_checks"] == 3*n,
          f"missing native checks for {lang}")
    methods, changes = {}, {}
    for name, stats in row["metrics"].items():
        runs = stats["trials"]
        check(len(runs) == row["trials"] == 3, f"missing runs for {name}")
        for field, value in stats["median"].items():
            check(value == median(r[field] for r in runs), f"median mismatch for {name} {field}")
        hits, tokens = stats["hits"], stats["total_tokens"]
        check(stats["top1"] <= hits <= n and isclose(hits/n, stats["coverage"])
              and isclose(tokens/n, stats["mean_tokens"])
              and isclose(tokens*row["usd_per_million"]/1e6, stats["estimated_usd"]),
              f"bad coverage, tokens or cost for {name}")
        methods[name] = dict(hits=hits, tokens=tokens, p95=stats["median"]["p95_ns"],
                             elapsed=stats["median"]["total_ns"], build=stats["median"]["build_ns"])
    for name, delta in row["evidence_minus"].items():
        a, b = methods["evidence-7"], methods[name]
        gain, loss = delta["gained"], delta["lost"]
        check(gain-loss == a["hits"]-b["hits"] and isclose((gain-loss)*100/n, delta["coverage_pp"])
              and isclose((a["tokens"]-b["tokens"])/n, delta["mean_tokens"]),
              f"unpaired results for {name} {lang}")
        changes[name] = [gain, loss]
    return dict(files=row["files"], n=n, methods=methods, changes=changes)


def read_files(corpus, extended=False, startup=False):
    methods = {}
    first = None
    reference = "long" if extended else "files"
    tags = (reference,) if extended else ("files", "controls")
    if startup:
        first = json.loads((FOLDER / f"{reference}-{corpus}.json").read_bytes())
        tags = ("startup",)
    for tag in tags:
        suffix = "300" if startup and extended else ""
        doc = json.loads((FOLDER / f"{tag}-{corpus}{suffix}.json").read_bytes())
        check(doc["corpus"] == corpus and set(doc["median"]) == FILE_GROUPS[tag] and
              all(set(r) == FILE_GROUPS[tag] for r in doc["trials"]), f"incomplete {tag} for {corpus}")
        if first is None:
            first = doc
        for k in ("corpus", "seed", "files", "queries", "corpus_bytes", "hits", "groups", "input_sha256"):
            check(doc.get(k) == first.get(k), f"different {k} in {corpus} control")
        n = doc["queries"]
        count = 5 if startup else 3
        check(len(doc["trials"]) == count and len(doc["groups"]) == len(doc["hits"]) == n,
              f"missing queries for {corpus}")
        if startup:
            check(doc["balanced"] and all(set(pos) == FILE_GROUPS[tag] for pos in zip(*doc["trials"])),
                  f"unbalanced run order for {corpus}")
        for name, stats in doc["median"].items():
            check(name not in methods, f"duplicate method {name}")
            runs = [r[name] for r in doc["trials"]]
            for r in runs:
                if not name.endswith("-batch"):
                    times = sorted(r["query_ns"])
                    check(len(times) == n and sum(times) == r["total_ns"]
                          and times[ceil(.95*n)-1] == r["p95_ns"]
                          and times[ceil(.5*n)-1] == r["p50_ns"], f"bad times for {name}")
                check(r["total_ns"]+r.get("build_ns", 0)+r.get("open_ns", 0) == r["with_setup_ns"],
                      f"setup mismatch for {name}")
            check(all(value == median(r[k] for r in runs) for k, value in stats.items()),
                  f"median mismatch for {name}")
            methods[name] = {k: stats[k] for k in ("total_ns", "with_setup_ns", "p50_ns",
                                                   "p95_ns", "build_ns", "open_ns") if k in stats}
            if startup:
                times = [r["with_setup_ns"] for r in runs]
                methods[name].update(low=min(times), high=max(times))
    if corpus == "synthetic":
        check(first["files"] == 100000 and first["hits"] == [20]*60, "expected 20 paths per key")
    else:
        size = 60 if extended else 12
        check(Counter(first["groups"]) == {g: size for g in ("absent", "once", "few", "many", "top")},
              "incomplete frequency groups")
    if extended:
        short = json.loads((FOLDER / f"files-{corpus}.json").read_bytes())
        for key in ("seed", "input_sha256", "files", "corpus_bytes"):
            check(first[key] == short[key], f"different {key} in long trace for {corpus}")
        seen, subset = Counter(), []
        for group, count in zip(first["groups"], first["hits"]):
            if seen[group] < 12:
                subset.append((group, count))
            seen[group] += 1
        check(subset == list(zip(short["groups"], short["hits"])), f"different subset for {corpus}")
    return dict(files=first["files"], n=n, paths=sum(first["hits"]), methods=methods)


def read_resources(corpus):
    """Compare whole-process peak RSS only for the 60-term, single-process runs."""
    data = json.loads((FOLDER / f"usage-{corpus}.json").read_bytes())
    ref = json.loads((FOLDER / f"startup-{corpus}.json").read_bytes())
    for k in ("corpus", "seed", "files", "queries", "hits", "corpus_bytes", "input_sha256"):
        check(data.get(k) == ref.get(k), f"different {k} for {corpus} resource trial")
    methods = FILE_GROUPS["startup"] - {"rg-batch"}
    check(len(data["trials"]) == 3 and set(data["median"]) == methods, "missing resource trials")
    result = {}
    for name, stats in data["median"].items():
        trials = [t[name] for t in data["trials"]]
        for r in trials:
            check(r["peak_bytes"] >= r["before_peak_bytes"] > 0 and
                  r["cpu_us"] == r["user_us"]+r["system_us"] > 0, f"invalid usage for {name}")
        check(all(v == median(t[k] for t in trials) for k, v in stats.items()),
              f"wrong usage median for {name}")
        result[name] = dict(peak=stats["peak_bytes"], cpu=stats["cpu_us"])
    return result


def summary():
    prompts = {lang: read_questions(lang) for lang in SOURCES}
    usage = {k: read_resources(k) for k in ("synthetic", "korquad", "squad")}

    def file_groups(startup):
        return {key: read_files(key.removesuffix("300"), key.endswith("300"), startup)
                for key in ("synthetic", "korquad", "squad", "korquad300", "squad300")}

    return dict(prompts=prompts, files=file_groups(False), startup=file_groups(True), usage=usage)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="replace the embedded measurements")
    args = parser.parse_args()
    source = PAGE.read_text(encoding="utf-8")
    updated = render(source, summary())
    if args.refresh:
        PAGE.write_text(updated, encoding="utf-8")
    else:
        check(source == updated, "run python -m efficiency_check --refresh")
    print("Verified retrieval, cost, file paths and timing summaries.")
