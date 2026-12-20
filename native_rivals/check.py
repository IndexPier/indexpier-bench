"""Reconcile the shareable aggregate with its per-collection records and the offline view."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

from .controls import ENGINES, JAR_SHA256, NATIVE, PROBES
from .report import GROUPS, combine
from .run import ARCHIVE, NAMES, ROOT, SEED

RESULT = ROOT / "results/2026-12-20/native-rivals.json"
VIEW = ROOT / "research/native-rivals.html"
MARK = '<script type="application/json" id="results">'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check(result):
    require(result["rounds"] == 3 and result["protocol"] == "native-rivals-1", "protocol")
    require(result["seed"] == SEED and result["encoding"] == "o200k_base"
            and result["prompt_rule"] == "adaptive7", "run settings")
    require(result["environment"]["jar_sha256"] == JAR_SHA256, "Lucene jar")
    require(result["groups"] == {k: list(v) for k, v in GROUPS.items()}, "groups")
    lock = (ROOT / "native_rivals/sources.json").read_bytes()
    require(sha256(lock).hexdigest() == result["environment"]["sources_sha256"], "source pins")
    data = result["collections"]
    require(set(data) == set(NAMES), "collections")
    for name, spec in data.items():
        known = json.loads((ARCHIVE / (name + ".json")).read_text())
        for field in ("documents", "questions", "input_sha256"):
            require(spec[field] == known[field], f"{name}/{field}")
        require(set(spec["rows"]) == set(ENGINES), "engines")
        require(spec["depth"] == (11 if name == "arguana" else 10), "depth")
        for left, right in (("indexpier", "snapshot"), ("pisa", "pisa-maxscore")):
            rows = spec["rows"]
            require(rows[left]["audit"]["ranking_sha256"] == rows[right]["audit"]["ranking_sha256"],
                    f"ranking mismatch {name}/{left}/{right}")
            require(rows[left]["quality"] == rows[right]["quality"], "identical rankings")
        for engine, row in spec["rows"].items():
            n = spec["questions"]
            audit = row["audit"]
            require(audit["checked"] == n, "audit size")
            require(audit["exhaustive"] == (n if engine in NATIVE else 0), "pruning check")
            if engine != "pisa-fp32":
                require(audit["different_ids"] == audit["different_floats"] == 0, "pruning")
            else:
                require(audit["tied_reorders"] + audit["tied_set_changes"]
                        == audit["different_ids"] <= n, "FP32 ties")
            require(len(row["trials"]) == 3, "rounds")
            m = row["quality"]
            require(m["unavailable"] == (5 if name == "arguana" else 0), "missing labels")
            require(0 <= m["first"] <= m["hit10"] <= n, "hit counts")
            require(0 <= m["recall_sum"] <= n and 0 <= m["ndcg_sum"] <= n, "quality")
            if name in GROUPS["qa"]:
                require(0 < m["input_tokens"] and 0 <= m["retained"] <= m["hit10"], "spans")
                require(0 <= m["prefix512"] <= m["hit10"], "budget")
            for trial in row["trials"]:
                require(trial["searches"] == n and trial["warm_count"] >= max(n, 4096), "warm trial")
                require(0 < trial["p50_ns"] <= trial["p95_ns"] <= trial["p99_ns"]
                        <= trial["total_ns"], "latency percentiles")
                require(trial["rss_warm"] > 0 and trial["rss_peak"] > 0, "RSS")
    profiles = result["profiles"]
    require(set(profiles) == set(GROUPS) | set(NAMES), "profile names")
    for key, names in {**GROUPS, **{n: (n,) for n in NAMES}}.items():
        require(set(profiles[key]) == set(ENGINES), "profile engines")
        for engine in ENGINES:
            spec = profiles[key][engine]
            rows = [data[n]["rows"][engine] for n in names]
            metrics = combine([dict(documents=data[n]["documents"], questions=data[n]["questions"],
                                    **data[n]["rows"][engine]["quality"]) for n in names])
            for metric, value in metrics.items():
                require(value == spec[metric], f"{key}/{engine}/{metric}")
            for metric in ("build_ns", "disk_bytes"):
                require(sum(r["build"][metric] for r in rows) == spec[metric] > 0, metric)
            totals = [sum(r["trials"][j]["total_ns"] for r in rows) for j in range(3)]
            require(spec["total_ns"] == median(totals) and totals == spec["total_by_round_ns"],
                    "pass totals")
            require(spec["total_range_ns"] == [min(totals), max(totals)], "pass range")
            trials = [r["trials"] for r in rows]
            require(spec["open_ns"] == sum(median(t["open_ns"] for t in g) for g in trials),
                    "open duration")
            require(spec["warm_rss"] == max(median(t["rss_warm"] for t in g) for g in trials),
                    "warm RSS")
            require(spec["build_peak"] == max(r["build"]["rss_peak"] for r in rows),
                    "build peak")
            require(spec["peak_rss"] == max(t["rss_peak"] for g in trials for t in g), "peak RSS")
            if len(rows) == 1:
                for percentile in ("p50_ns", "p95_ns", "p99_ns"):
                    require(spec[percentile] == median(t[percentile] for t in trials[0]), percentile)
            if engine in PROBES:
                probe = PROBES[engine]
                times = [sum(r["trials"][j][probe]["total_ns"] for r in rows)
                         for j in range(3)]
                require(median(times) == spec[probe]["total_ns"] and
                        times == spec[probe]["total_by_round_ns"], "standalone totals")
    return profiles


def render(profiles, update=False):
    source = VIEW.read_text()
    require(source.count(MARK) == 1, "missing results element")
    prefix, rest = source.split(MARK)
    original, suffix = rest.split("</script>", 1)
    body = json.dumps(profiles, separators=(",", ":"), allow_nan=False)
    require("<" not in body, "unexpected chart data")
    if update:
        VIEW.write_text(prefix + MARK + body + "</script>" + suffix)
    else:
        require(original == body, "stale report")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--update-html", action="store_true")
    args = p.parse_args()
    profiles = check(json.loads(RESULT.read_text()))
    render(profiles, args.update_html)
    print("Verified 8 configurations across 8 collections and 3 timed passes.")
