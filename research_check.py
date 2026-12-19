"""Offline consistency checks and paired, article-level resampling of recorded results."""

from collections import Counter
from gzip import decompress
import json
from math import ceil, isclose
from pathlib import Path
import random
from statistics import median

ROOT = Path(__file__).resolve().parent / "results" / "2026-12-19"


def load(name):
    path = ROOT / f"{name}.json"
    if path.exists():
        return json.loads(path.read_text())
    return json.loads(decompress(path.with_suffix(".json.gz").read_bytes()))


def check(condition, message):
    if not condition:
        raise ValueError(message)


def pct(values, p):
    return sorted(values)[ceil(len(values)*p)-1]


def check_exact():
    groups = load("group-audit")
    raw = load("group-times")
    check(len(groups["audits"]) == 20 and len(raw["runs"]) == 12, "missing group trials")
    reference = json.loads((ROOT.parent / "macos-arm64-seeds-100k.json").read_text())
    for row in groups["audits"]:
        if row["group_size"] == 5000:
            old = next(r for r in reference["audits"] if r["mapping"] == row["mapping"])
            check(all(row[k] == old[k] for k in row if k in old), "baseline drift")
    for row in raw["runs"]:
        audit = next(a for a in groups["audits"] if a["mapping"] == 0
                     and a["group_size"] == row["group_size"])
        check(row["index_bytes"] == 6400000 and row["fp_per_query"] == audit["trace_fp"]
              and [x["fp"] for x in row["stress"]] == audit["stress_fp"], "group mismatch")
    freq = load("frequency")
    for row in freq["runs"]:
        check(row["index_bytes"] <= freq["budget"], "dictionary exceeds budget")
        if row["config"] == "frequency":
            expected = next(a for a in freq["audits"]
                            if a["mapping"] == row["mapping"] and a["probes"] == freq["probes"])
            check(expected["trace_fp"] == row["fp_per_query"], "frequency mismatch")
    total = 0
    for tag in ("search-synthetic", "search-train", "search-dev", "front-train", "front-dev",
                "length-times-train", "length-times-dev", "scan-train"):
        data = load(tag)
        n = len(data["labels"])
        check(len(data["hits"]) == n, tag)
        check(set(data["configs"]) == {r["config"] for r in data["runs"]}, tag)
        check(data["trials"]*len(data["configs"]) == len(data["runs"]), tag)
        check(data["checked_queries"] == 2*n*len(data["runs"]), tag)
        total += data["checked_queries"]
        if tag.startswith("length-times"):
            audit = load("length-"+tag.rsplit("-", 1)[1])
            check(audit["hits"] == data["hits"] and audit["labels"] == data["labels"], tag)
            stats = {f"{v['budget_per_doc']}-{v['policy']}": v for v in audit["runs"]}
        for r in data["runs"]:
            for mode in ("first", "repeat"):
                x = r[mode]
                check(len(x["query_ns"]) == n and sum(x["query_ns"]) == x["total_ns"], tag)
                check(pct(x["query_ns"], .95) == x["p95_ns"], tag)
                check(sum(x["fp_per_query"]) == x["false_positives"], tag)
                if tag.startswith("length-times"):
                    expected = stats[r["config"]]
                    check(x["fp_per_query"] == expected["fp_per_query"], tag)
                    check(r["index_bytes"] == expected["index_bytes"], tag)
    return total


def check_packets(data):
    n = data["questions"]
    for row in data["runs"]:
        key = row.get("config", row.get("policy"))
        times = row["query_ns"] if "query_ns" in row else data["query_ns"]
        check(all(len(x) == n for x in (times, row["pack_ns"], row["count_ns"],
                                        row["input_tokens"], row["retained"])), key)
        lat = [q+s for q, s in zip(times, row["pack_ns"])]
        check(pct(lat, .95) == row["p95_ns"], key)
        check(pct([t+c for t, c in zip(lat, row["count_ns"])], .95)
              == row["p95_including_count_ns"], key)
        check(sum(row["retained"]) == row["hits"], key)
        check(sum(row["input_tokens"]) == row["total_tokens"], key)
        check(isclose(row["coverage"], row["hits"]/n), key)
        check(isclose(row["estimated_input_usd"], row["total_tokens"]*data["usd_per_million"]/1e6), key)


def intervals(base, other, articles, *, seed=20261219, iterations=10000):
    """Resample article groups with replacement. Preserve both responses on each question."""
    groups = {}
    for i, article in enumerate(articles):
        values = groups.setdefault(article, [0, 0, 0, 0])
        values[0] += 1
        values[1] += base["retained"][i] - other["retained"][i]
        values[2] += base["input_tokens"][i]
        values[3] += other["input_tokens"][i]
    rng = random.Random(seed)
    grouped = list(groups.values())
    lost = []
    saved = []
    for _ in range(iterations):
        n = delta = raw = selected = 0
        for size, diff, x, y in rng.choices(grouped, k=len(grouped)):
            n += size
            delta += diff
            raw += x
            selected += y
        lost.append(100*delta/n)
        saved.append(100*(1-selected/raw))
    failures = Counter(a for a, x, y in zip(articles, base["retained"], other["retained"]) if x and not y)
    return dict(articles_affected=len(failures), max_losses_in_one_article=max(failures.values(), default=0),
                loss_pp=[pct(lost, p) for p in (.025, .975)],
                tokens_saved_percent=[pct(saved, p) for p in (.025, .975)])


def analyze():
    total = check_exact()
    policy_data = load("gates-dev")
    baseline = load("context-dev")
    selected = {r["policy"]: r for r in policy_data["runs"]}
    for split in ("train", "dev"):
        bench = load("context-"+split)
        pruned = load("prune-"+split)
        ranks = load("rank-"+split)
        for data in (bench, pruned):
            check_packets(data)
        check(bench["rank"] == pruned["runs"][0]["rank"] ==
              next(r["rank"] for r in ranks["runs"] if r["method"] == "pairs"), split)
        gate = next(r for r in bench["runs"] if r["policy"] == "gate70")
        check(gate["retained"] == pruned["runs"][0]["retained"], split)
        check(gate["input_tokens"] == pruned["runs"][0]["input_tokens"], split)
    check_packets(policy_data)
    alternate = load("context-alt-dev")
    check_packets(alternate)
    check(baseline["article"] == policy_data["article"] and baseline["rank"] ==
          alternate["rank"] == policy_data["rank"], "rank or split drift")
    for row in baseline["runs"]:
        if row["policy"] in selected:
            for key in ("retained", "input_tokens"):
                check(row[key] == selected[row["policy"]][key], "packet drift")
    train = load("impact-train")
    check_packets(train)
    ref_train = {r["policy"]: r for r in load("context-train")["runs"]}
    for row in train["runs"]:
        expected = ref_train[row["policy"]]
        check(row["order_differences"] == 0 and row["retained"] == expected["retained"]
              and row["input_tokens"] == expected["input_tokens"], "training score drift")
    trials = [load(name) for name in ("impact-dev", "impact-dev-20261220", "impact-dev-20261221")]
    reserved = load("reserved")
    extra = [load(f"impact-reserved-{seed}") for seed in range(20261219, 20261222)]
    check(len(set(reserved["article"])) == 770 and reserved["questions"] == 18573,
          "reserved question split changed")
    second_encoding = load("reserved-alt")
    check_packets(second_encoding)
    check(second_encoding["rank"] == reserved["rank"], "encoding changed ranking")
    choices = {r["policy"]: r for r in reserved["runs"]}
    for r in second_encoding["runs"]:
        check(r["retained"] == choices[r["policy"]]["retained"], "encoding changed packet")
    memory = load("memory")
    rss = {}
    for r in memory["runs"]:
        sizes = [s["after_kib"]-s["before_kib"] for s in r["samples"]]
        check(median(sizes) == r["median_delta_kib"] and len(sizes) == memory["trials"],
              "inconsistent memory probe")
        rss[r["config"]] = median(sizes)/1024
    return dict(exact_two_pass_checks=total, rss_delta_mib=rss, dev=compare_trials(trials, policy_data),
                reserved=compare_trials(extra, reserved))


def compare_trials(trials, baseline):
    check_packets(baseline)
    selected = {r["policy"]: r for r in baseline["runs"]}
    order_seeds = {d.get("order_seed", d["seed"]) for d in trials}
    check(order_seeds == set(range(20261219, 20261222)), "missing paired run")
    by_engine = {}
    for trial in trials:
        check_packets(trial)
        check(trial["files"] == baseline["files"] and trial["split"] == baseline["split"],
              "wrong trial input")
        check({r["config"] for r in trial["runs"]} == {"fts5", "fts5-full", "fp64", "fp32"}
              and len(trial["runs"]) == 4, "unexpected set of rankers")
        for row in trial["runs"]:
            name = row["config"]
            ref = selected[row["policy"]]
            check(row["order_differences"] == 0 and row["rank"] == baseline["rank"], name)
            check(row["retained"] == ref["retained"] and row["input_tokens"] == ref["input_tokens"], name)
            if row["policy"] != "full5":
                check(row["packet_differences"] == 0, name)
            by_engine.setdefault(name, []).append(row)
    stats = {}
    for name, rows in by_engine.items():
        stats[name] = dict(index_bytes=rows[0]["index_bytes"], policy=rows[0]["policy"],
                           mean_tokens=rows[0]["mean_tokens"], hits=rows[0]["hits"],
                           p95_ms=[r["p95_ns"]/1e6 for r in rows],
                           p50_ms=median(r["p50_ns"] for r in rows)/1e6,
                           p95_counted_ms=median(r["p95_including_count_ns"] for r in rows)/1e6,
                           build_open_ms=median(r["build_ns"]+r["reopen_ns"] for r in rows)/1e6)
    ratios, amortization = [], []
    for a, b in zip(by_engine["fts5-full"], by_engine["fp64"]):
        ratios.append(a["p95_ns"]/b["p95_ns"])
        startup = b["build_ns"]+b["reopen_ns"]-a["build_ns"]
        per_query = (sum(a["query_ns"])+sum(a["pack_ns"])-sum(b["query_ns"])-sum(b["pack_ns"]))
        amortization.append(ceil(startup*baseline["questions"]/per_query))
    base = selected["full5"]
    return dict(questions=baseline["questions"],
                files=baseline["files"], articles=len(set(baseline["article"])), trials=len(trials),
                engines=stats, paired_p95_ratio=ratios, amortization_queries=amortization,
                bootstrap_seed=20261219, bootstrap_resamples=10000,
                choices={k: dict(tokens=r["total_tokens"], hits=r["hits"], p95_tokens=r["p95_tokens"])
                         for k, r in selected.items()},
                intervals={k: intervals(base, selected[k], baseline["article"])
                           for k in selected if k != "full5" and selected[k]["hits"] < base["hits"]})


if __name__ == "__main__":
    print(json.dumps(analyze(), indent=2))
