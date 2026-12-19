"""Check the archived live-index runs and recompute medians. Standard library only."""

import argparse
import json
from math import ceil
from pathlib import Path
from statistics import median

SIZES = {"ko": (10645, 18573), "en": (2067, 10570), "zh": (240, 1190), "ja": (1431, 3939),
         "es": (634, 1910), "scifact": (5183, 300), "arguana": (8674, 1406), "fiqa": (57638, 648)}
QA = {"ko", "en", "zh", "ja", "es"}
STATES = ("original", "after_marker_swaps", "after_length_changes", "after_reopen",
          "after_delete_append_reopen")
INDEXES = ("static", "zlib", "zstd")
ENGINES = ("zstd", "zlib", "fts5", "lucene", "lucene-nrt", "tantivy")


def check(ok, name):
    if not ok:
        raise ValueError(f"Inconsistent live benchmark records for {name}")


def quantiles(values):
    return dict(median_ns=median(values), p95_ns=sorted(values)[ceil(.95*len(values))-1])


def summarize(data, controls):
    name = data["corpus"]
    docs, queries = SIZES[name]
    check((docs, queries) == (data["documents"], data["questions"]), name)
    check(data["exact_queries"] == dict.fromkeys(STATES, queries), name)
    check(data["block"] == 32 and data["k"] == (7 if name in QA else 11), name)
    check(set(data["results"]) == set(INDEXES), name)
    check(name == controls["dataset"] and docs == controls["documents"], name)
    check(data["input_sha256"] == controls["input_sha256"] and data["seed"] == controls["seed"], name)
    check(controls["edits_per_type"] == 30 and set(controls["trials"]) == set(ENGINES), name)
    rows, edits = {}, {}
    for mode in INDEXES:
        row = data["results"][mode]
        fresh = row["fresh_process"]
        trials = row["one_edit"]
        check(all(t > 0 for t in row["build_ns"] + row["warm_pass_ns"]), name)
        check(min(row["index_bytes"], row["edited_bytes"], fresh["open_ns"], row["first_pass_ns"]) > 0, name)
        check(len(trials) == 7 and len(row["warm_pass_ns"]) == 6 and len(row["build_ns"]) == 3, name)
        check(all(t["ready_ns"] + t["lookup_ns"] == t["total_ns"] > 0 for t in trials), name)
        rows[mode] = dict(build_ns=median(row["build_ns"]), index_bytes=row["index_bytes"],
                          edited_bytes=row["edited_bytes"], reopen_ns=fresh["open_ns"],
                          rss_delta_bytes=fresh["rss_warm"] - fresh["rss_before"],
                          first_ns=row["first_pass_ns"], warm_ns=median(row["warm_pass_ns"]),
                          edit_ns=median(t["total_ns"] for t in trials))
        if mode != "static":
            samples = row["change_length"]
            check(len(samples) == 31 and all(0 < a + b <= c and d > 0 for a, b, c, d in samples), name)
            rows[mode].update(write_and_32_ns=median(r[2] for r in samples),
                              replay_32_ns=median(r[3] for r in samples))
    for mode in ENGINES:
        row = controls["trials"][mode]
        edits[mode] = dict(initial_bytes=row["initial_bytes"], edited_bytes=row["edited_bytes"])
        for kind in ("swap", "extend"):
            samples = row[kind]
            check(len(samples) == 30 and all(a > 0 and b > 0 and c > 0 for a, b, c in samples), name)
            edits[mode][kind] = dict(lookup=quantiles([a+b for a, b, c in samples]),
                                     followup=quantiles([a+b+c for a, b, c in samples]))
    result = dict(documents=docs, questions=queries, k=data["k"], indexes=rows, edits=edits)
    if name in QA:
        qa = controls["adaptive7"]
        check(0 <= data["adaptive7"]["retained"] <= queries and data["adaptive7"]["tokens"] > 0, name)
        check(qa["questions"] == 1920 and qa["encoding"] == data["adaptive7"]["encoding"], name)
        check(qa["results"]["zlib"] == qa["results"]["zstd"], name)
        for mode in ENGINES:
            score = qa["results"][mode]
            check(0 <= score["retained"] <= qa["questions"] and score["tokens"] > 0, name)
        result.update(original=data["adaptive7"], post_edit=qa)
    return result


def report(folder):
    def load(part, name):
        value = json.loads((folder / part / (name + ".json")).read_text(encoding="utf-8"))
        check(name == value.get("corpus", value.get("dataset")), name)
        return value

    datasets = {name: summarize(load("index", name), load("engines", name)) for name in SIZES}
    qa = [item for item in datasets.values() if "original" in item]
    totals = dict(documents=sum(n for n, _ in SIZES.values()), questions=sum(q for _, q in SIZES.values()),
                  states=len(STATES), qa_questions=sum(row["questions"] for row in qa),
                  qa_tokens=sum(row["original"]["tokens"] for row in qa),
                  qa_retained=sum(row["original"]["retained"] for row in qa),
                  post_questions=sum(row["post_edit"]["questions"] for row in qa))
    totals["indexes"] = {
        mode: {k: sum(r["indexes"][mode][k] for r in datasets.values())
               for k in ("build_ns", "index_bytes", "edited_bytes", "first_ns", "warm_ns", "reopen_ns")}
        for mode in INDEXES}
    totals["post_edit"] = {
        mode: {k: sum(r["post_edit"]["results"][mode][k] for r in qa)
               for k in ("tokens", "retained")} for mode in ENGINES}
    return dict(totals=totals, datasets=datasets)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=Path("results/2026-12-19/live"))
    parser.add_argument("--all", action="store_true", help="include per-dataset medians and p95")
    parser.add_argument("--html", type=Path, help="also verify the data in the offline report")
    args = parser.parse_args()
    checked = report(args.folder)
    if args.html:
        document = args.html.read_text(encoding="utf-8")
        raw = document.partition('<script type="application/json" id="measurements">')[2]
        check(json.loads(raw.partition("</script>")[0]) == checked, "the offline report")
    print(json.dumps(checked if args.all else checked["totals"], indent=2))
