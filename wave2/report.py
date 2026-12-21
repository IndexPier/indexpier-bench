"""Collect isolated measurements and regenerate every summary offline."""

import csv
import io
import math
import platform
import sqlite3
import subprocess
from collections import Counter
from hashlib import sha256
from importlib.metadata import version
from random import Random
from statistics import mean, median

from native_rivals.run import NAMES

from .agents import AGENTS
from .common import (
    BASE,
    ENGINES,
    NEW,
    OUT,
    ROOT,
    SEED,
    SIZE,
    THREADS,
    Path,
    digest,
    dump,
    guard,
    load,
    percentiles,
    sys,
)
from .fair import CHECKS, CONTROLS, MODES
from .golden import BUDGETS, fixture, pins

DOCS = Path("results/wave2-fair-ai")
TIMES = [
    "proc_ns",
    "open_ns",
    "first_query_ns",
    "launch_ns",
    "warm_total_ns",
    "rss_open",
    "rss_warm",
    "rss_peak",
]
AXES = ("fair-bm25", "ablation", "cold-warm", "scale-curve", "ai-eval")
SUMMARY = {}


def shell(*args):
    return subprocess.check_output(args, text=True).splitlines()[0]


def environment():
    return {
        "cpu": next(
            s.split(":")[1].strip()
            for s in Path("/proc/cpuinfo").read_text().splitlines()
            if s.startswith("model name")
        ),
        "ram": Path("/proc/meminfo").read_text().splitlines()[0],
        "os": platform.platform(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "compiler": shell("g++", "--version"),
        "java": shell("java", "--version"),
        "rg": shell("rg", "--version"),
        "packages": {
            p: version(p)
            for p in (
                "tantivy",
                "jpype1",
                "tiktoken",
                "numpy",
                "snowballstemmer",
                "pathspec",
            )
        },
        "jar": sha256((ROOT / "lucene-core-10.6.1.jar").read_bytes()).hexdigest(),
        "core": [BASE, NEW],
        "bench_base": "a5e425765f73d1204b0c1caf3e37e1e3687ee8ef",
        "report_commit": shell("git", "rev-parse", "HEAD"),
        "generator_sha256": sha256(Path("wave2/synthetic.py").read_bytes()).hexdigest(),
        "seed": SEED,
        "core_id": 2,
        "threads": {k + "_NUM_THREADS": 1 for k in THREADS},
        "cache_state": "os-warm",
        "rounds": 3,
    }


def builds(folder, mode):
    return [
        load(folder / f"{mode}-{suffix}.json") for suffix in ("-1", "build1", "build2")
    ]


def build_stats(samples):
    valid = [s for s in samples if "build_ns" in s]
    stats_ = (
        stats([{k: s[k] for k in ("build_ns", "disk_bytes")} for s in valid])
        if valid
        else {}
    )
    return dict(build_status="/".join(s.get("status", "ok") for s in samples), **stats_)


def collect():
    OUT.mkdir(exist_ok=True, parents=True)
    DOCS.mkdir(exist_ok=True, parents=True)
    env = environment()

    def write(axis, inputs, rankings, data):
        dump(
            OUT / (axis + ".json"),
            {
                "environment": env,
                "input_sha256": inputs,
                "ranking_sha256": rankings,
                "data": data,
                "data_sha256": digest(data),
            },
        )

    raw, inputs, rankings = {}, {}, {}
    for name in NAMES:
        folder = ROOT / name
        meta = load(folder / "meta.json")
        inputs[name] = meta.pop("input_sha256")
        q = load(folder / "quality.json")
        raw[name] = dict(**meta, reference=q["reference"], engines={})
        rankings[name] = {}
        for mode in MODES + CONTROLS:
            runs = [load(folder / f"{mode}-{r}.json") for r in range(3)]
            rankings[name][mode] = [s["ranking_sha256"] for s in runs]
            raw[name]["engines"][mode] = dict(
                builds=builds(folder, mode), runs=runs, **q["quality"][mode]
            )
    for axis, modes in zip(
        AXES, [("A0",) + CONTROLS, MODES + CONTROLS, MODES + CONTROLS]
    ):
        data = {
            n: {**v, "engines": {m: v["engines"][m] for m in modes}}
            for n, v in raw.items()
        }
        if axis == "cold-warm":
            data = {
                n: {m: e["runs"] for m, e in record["engines"].items()}
                for n, record in data.items()
            }
            data = {
                n: {"engines": {m: {"runs": r} for m, r in engines.items()}}
                for n, engines in data.items()
            }
        write(
            axis,
            inputs,
            {n: {m: v[m] for m in modes} for n, v in rankings.items()},
            data,
        )
    raw, inputs, rankings = {}, {}, {}
    for track in ("S1", "S2"):
        for n in SIZE:
            key = f"{track}-{n}"
            path = ROOT / key
            meta = load(path / "fixture.json")
            inputs[key] = meta.pop("input_sha256")
            raw[key] = dict(**meta, engines={})
            rankings[key] = {}
            for mode in ENGINES:
                build = load(path / f"{mode}--1.json")
                runs = (
                    [load(path / f"{mode}-{r}.json") for r in range(3)]
                    if build["status"] == "ok"
                    else []
                )
                raw[key]["engines"][mode] = {"builds": builds(path, mode), "runs": runs}
                rankings[key][mode] = [r.get("ranking_sha256") for r in runs]
    write("scale-curve", inputs, rankings, raw)
    raw = {
        engine: [load(ROOT / f"ai-{engine}-{r}.json") for r in range(3)]
        for engine in AGENTS
    }
    files, cases = fixture()
    write(
        "ai-eval",
        {"files": pins(files), "cases": digest(cases)},
        {e: [r["ranking_sha256"] for r in rr] for e, rr in raw.items()},
        raw,
    )


def summary(name, rows):
    buf = io.StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=list(dict.fromkeys(k for row in rows for k in row)),
        lineterminator="\n",
    )
    writer.writeheader()
    writer.writerows(rows)
    SUMMARY[name] = buf.getvalue()


def stats(rows):
    return {
        k + suffix: f([r[k] for r in rows])
        for k in rows[0]
        for suffix, f in [("", median), ("_min", min), ("_max", max)]
    }


def qs(a, b):
    diff = b["warm_ns"] - a["warm_ns"]
    if diff <= 0:
        return "infinity", "infinity"
    return (
        max(1, math.ceil((a["open_ns"] - b["open_ns"]) / diff)),
        max(1, 1 + math.ceil((a["launch_ns"] - b["launch_ns"]) / diff)),
    )


def score_rows(data):
    scores, times, packets, checkpoints, audit, totals = [], [], [], [], [], []
    assert sum(d["queries"] for d in data.values()) == 38536
    assert sum(d["n"] for d in data.values()) == 86512
    for name, corpus in data.items():
        count = corpus["queries"]
        audit.append(dict(corpus=name, **corpus["reference"]))
        base = None
        cold = {}
        for mode, raw in corpus["engines"].items():
            runs = raw["runs"]
            assert len(runs) == 3
            result = raw["scores"]
            row = dict(
                corpus=name,
                mode=mode,
                queries=count,
                ndcg=result["ndcg_sum"] / count,
                recall=result["recall_sum"] / count,
                **build_stats(raw["builds"]),
                ranking_variants=len({r["ranking_sha256"] for r in runs}),
            )
            timing = stats([{**{k: r[k] for k in TIMES}, **r["warm"]} for r in runs])
            times.append(dict(corpus=name, mode=mode, **timing))
            row.update({k: timing[k] for k in TIMES + ["p50_ns", "p95_ns", "p99_ns"]})
            row["warm_ns"] = timing["warm_total_ns"] / count
            cold[mode] = row
            if base is None:
                base = row
            for k in ("ndcg", "recall"):
                row["delta_" + k] = row[k] - base[k]
            for k in ("warm_total_ns", "p95_ns", "open_ns", "disk_bytes", "rss_warm"):
                row["pct_" + k] = 100 * (row[k] / base[k] - 1)
            scores.append(row)
            if name in ("fiqa", "ko"):
                for q in CHECKS:
                    errors = []
                    for r in runs:
                        actual = r["session_query_ns"][str(q)] + r["open_ns"]
                        pred = r["open_ns"] + q * r["warm_total_ns"] / count
                        cli = actual + r["proc_ns"]
                        cli_pred = r["launch_ns"] + (q - 1) * r["warm_total_ns"] / count
                        errors.append(
                            {
                                "open_actual": actual,
                                "open_pred": pred,
                                "open_pct": 100 * (pred / actual - 1),
                                "cli_actual": cli,
                                "cli_pred": cli_pred,
                                "cli_pct": 100 * (cli_pred / cli - 1),
                            }
                        )
                    checkpoints.append(
                        dict(corpus=name, mode=mode, Q=q, **stats(errors))
                    )
        for m in ("A0", "A4"):
            for other in CONTROLS:
                a, b = qs(cold[m], cold[other])
                totals.append(
                    {
                        "corpus": name,
                        "engine": m,
                        "control": other,
                        "Q_open": a,
                        "Q_cli": b,
                    }
                )
    for mode in ("A0", "A4") + CONTROLS:
        for policy in ("adaptive7", "full3", "full5", "500", "1000", "2000"):
            c = Counter()
            for row in data.values():
                c.update(row["engines"][mode]["packets"].get(policy, {}))
            assert c["queries"] == 36182
            packets.append(
                dict(
                    mode=mode,
                    policy=policy,
                    **c,
                    rate=c["retained"] / c["queries"],
                    mean_tokens=c["tokens"] / c["queries"],
                )
            )
    overall = []
    for mode in MODES + CONTROLS:
        rr = [r for r in scores if r["mode"] == mode]
        row = {"mode": mode}
        for k in ("ndcg", "recall"):
            row[k] = sum(s[k] * s["queries"] for s in rr) / 38536
            row["macro_" + k] = mean(s[k] for s in rr)
        for k in ("warm_total_ns", "open_ns", "disk_bytes", "build_ns"):
            row[k] = sum(s[k] for s in rr)
        for k in ("rss_warm", "p95_ns"):
            row["max_" + k] = max(s[k] for s in rr)
        for k in list(row)[1:]:
            ref = overall[0][k] if overall else row[k]
            if "ndcg" in k or "recall" in k:
                row["delta_" + k] = row[k] - ref
            else:
                row["pct_" + k] = 100 * (row[k] / ref - 1)
        if mode in CONTROLS:
            row["tolerance"] = 0.001 if mode == "sqlite-fts5" else 0.003
            row["pass"] = abs(row["delta_ndcg"]) <= row["tolerance"]
        overall.append(row)
    for name, rows in [
        ("overall", overall),
        ("scores", scores),
        ("timings", times),
        ("packets", packets),
        ("checkpoints", checkpoints),
        ("break-even", totals),
        ("impact-check", audit),
    ]:
        summary(name, rows)


def triggers(current, previous, control):
    reasons = []
    if current["rss_peak_bytes"] >= 512 * (1 << 20):
        reasons.append("512MiB")
    if current["rss_ratio"] >= 3:
        reasons.append("3x_raw")
    for b in ["B2", "B3"]:
        k = b + "_p95_ns"
        if current[k] >= 10000000:
            reasons.append(b + "_10ms")
        if control and current[k] > 1.5 * control[k]:
            reasons.append(b + "_1.5x_tantivy")
        if previous and current[k] / previous[k] > 1.25 * current["n"] / previous["n"]:
            reasons.append(b + "_superlinear")
    return reasons


def scale_rows(data):
    rows = []
    for t in ("S1", "S2"):
        last = None
        for n in SIZE:
            point = data[f"{t}-{n}"]
            df = point["df_sums"]
            assert len(df) == 768 and max(df[:256]) <= 10
            assert (
                min(df[256:512]) >= n * 0.01
                and max(df[256:512]) <= n * 0.10
                and min(df[512:]) >= 0.25 * n
            )
            group = {}
            for mode, e in point["engines"].items():
                build = e["builds"][0]
                samples = [r for r in e["runs"] if r["status"] == "ok"]
                statuses = [r["status"] for r in e["runs"]] or [build["status"]]
                raw = point["raw_corpus_bytes"]
                row = dict(
                    track=t,
                    n=n,
                    mode=mode,
                    status="/".join(statuses),
                    raw_bytes=raw,
                    **build_stats(e["builds"]),
                )
                rows.append(row)
                if len(samples) != 3:
                    continue
                values = []
                for r in samples:
                    times = r["times_ns"]
                    assert r["warm"] == percentiles(times)
                    entry = {
                        k: r[k]
                        for k in [
                            "open_ns",
                            "first_query_ns",
                            "rss_open_bytes",
                            "rss_warm_bytes",
                            "rss_peak_bytes",
                        ]
                    }
                    entry.update(r["warm"])
                    for i, p in enumerate(r["buckets"]):
                        assert p == percentiles(times[256 * i : 256 * i + 256])
                        entry.update({f"B{i + 1}_" + k: v for k, v in p.items()})
                    values.append(entry)
                row.update(stats(values))
                row.update(
                    disk_ratio=row["disk_bytes"] / raw,
                    rss_ratio=row["rss_peak_bytes"] / raw,
                )
                group[mode] = row
            current = group.get("indexpier")
            if current:
                current["triggers"] = " ".join(
                    triggers(current, last, group.get("tantivy"))
                )
            last = current
    summary("scale", rows)


def paired(sample, draws=10000):
    """Resample queries together, keeping all rounds for each query."""
    rng = Random(SEED)

    def delta(rows):
        return sum(a - b for a, b, _ in rows) / sum(c for _, _, c in rows)

    estimates = sorted(delta(rng.choices(sample, k=len(sample))) for _ in range(draws))
    return {
        "recall_delta": delta(sample),
        "lower": estimates[math.ceil(draws * 0.025) - 1],
        "upper": estimates[math.ceil(draws * 0.975) - 1],
        "wins": sum(a > b for a, b, _ in sample),
        "ties": sum(a == b for a, b, _ in sample),
        "losses": sum(a < b for a, b, _ in sample),
    }


def agent_gates(data):
    """Report failures, including those in the extra first responses after edits."""
    rows = [row for run in data[NEW[:7]] for row in run["rows"]]
    findings = []
    for name, edit in [
        ("stale_citations", "edit_stale"),
        ("filter_violations", "edit_filter_violations"),
        ("budget_overflows", "edit_budget_overflows"),
        ("mismatches", "edit_mismatches"),
    ]:
        count = sum(v[name] + v.get(edit, 0) for v in rows)
        findings.append(
            {"metric": name, "value": count, "rule": "==0", "passed": count == 0}
        )

    def s1(engine):
        rr = [
            row
            for run in data[engine]
            for row in run["rows"]
            if row["id"].startswith("S1-") and row["budget"] == 1000
        ]
        return mean(int(v["retained"] == v["required"]) for v in rr)

    gain = s1(NEW[:7]) - s1(BASE[:7])
    findings.append(
        {
            "metric": "S1_all_required_gain_1000",
            "value": gain,
            "rule": ">=0.30",
            "passed": gain >= 0.30,
        }
    )
    return findings


def agent_rows(data):
    rows, bad, ids = [], [], {}
    for engine, runs in data.items():
        assert len(runs) == 3
        for b in BUDGETS:
            for group in ("all", "S1", "S2", "S3", "S4", "S5", "S6"):
                samples = []
                for r, run in enumerate(runs):
                    values = [
                        x
                        for x in run["rows"]
                        if x["budget"] == b
                        and (group == "all" or x["id"].startswith(group))
                    ]
                    assert len(values) == len({v["id"] for v in values})
                    c = Counter()
                    for v in values:
                        c.update(
                            {
                                k: v[k]
                                for k in (
                                    "tokens",
                                    "required",
                                    "retained",
                                    "with_heading",
                                    "sources",
                                    "duplicates",
                                    "stale_citations",
                                    "mismatches",
                                    "filter_violations",
                                    "budget_overflows",
                                )
                            }
                        )
                        c["complete"] += v["retained"] == v["required"]
                        if group == "all":
                            ids.setdefault((r, b, v["id"]), {})[engine] = v["retained"]
                    edits = [x for x in values if "edit_ns" in x]
                    if edits:
                        ok = [x["edit_ns"] for x in edits if x["edit_success"]]
                        c["edit_failures"] = len(edits) - len(ok)
                        for metric in (
                            "edit_stale",
                            "edit_mismatches",
                            "edit_budget_overflows",
                            "edit_filter_violations",
                        ):
                            c[metric] = sum(x[metric] for x in edits)
                        c.update(
                            {"edit_" + k: v for k, v in percentiles(ok).items()}
                            if ok
                            else {}
                        )
                    samples.append(
                        dict(
                            queries=len(values),
                            recall=c["retained"] / c["required"],
                            all_required=c["complete"] / len(values),
                            duplicate_pct=100 * c["duplicates"] / max(1, c["sources"]),
                            tokens_per_span=c["tokens"] / c["retained"]
                            if c["retained"]
                            else 0,
                            **percentiles([v["ns"] for v in values]),
                            **c,
                        )
                    )
                aggregate = stats(samples)
                if not aggregate["retained_min"]:
                    for key in (
                        "tokens_per_span",
                        "tokens_per_span_min",
                        "tokens_per_span_max",
                    ):
                        aggregate[key] = "undefined"
                rows.append(dict(engine=engine, budget=b, group=group, **aggregate))
    for r, run in enumerate(data[NEW[:7]]):
        for v in run["rows"]:
            if v["retained"] == v["required"]:
                continue
            counts = ids[r, v["budget"], v["id"]]
            bad.append(
                dict(
                    round=r,
                    budget=v["budget"],
                    id=v["id"],
                    required=v["required"],
                    with_heading=v["with_heading"],
                    behind_control=max(counts.values()) > v["retained"],
                    **counts,
                )
            )
    comparisons = []
    for b in BUDGETS:
        denominator = Counter()
        for run in data[NEW[:7]]:
            for v in run["rows"]:
                if v["budget"] == b:
                    denominator[v["id"]] += v["required"]
        for baseline in AGENTS:
            if baseline == NEW[:7]:
                continue
            pairs = []
            for case, count in sorted(denominator.items()):
                totals = Counter()
                for r in range(3):
                    totals.update(ids[r, b, case])
                pairs.append((totals[NEW[:7]], totals[baseline], count))
            comparisons.append(dict(budget=b, control=baseline, **paired(pairs)))
    summary("paired", comparisons)
    summary("ai", rows)
    summary("ai-gates", agent_gates(data))
    summary("misses", bad)


def main(check):
    if not check:
        guard()
        collect()
    raw = {}
    for axis in AXES:
        j = load(OUT / (axis + ".json"))
        assert j["environment"]["seed"] == SEED and j["data_sha256"] == digest(
            j["data"]
        )
        env = j["environment"]
        assert env["core"] == [BASE, NEW] and env["core_id"] == 2
        assert env["threads"] == {k + "_NUM_THREADS": 1 for k in THREADS}
        assert env["rounds"] == 3 and env["cache_state"] == "os-warm"
        assert (
            env["generator_sha256"]
            == sha256(Path("wave2/synthetic.py").read_bytes()).hexdigest()
        )
        inputs, rankings = j["input_sha256"], j["ranking_sha256"]
        raw[axis] = j["data"]
        if axis == "ai-eval":
            files, cases = fixture()
            assert inputs == {"files": pins(files), "cases": digest(cases)}
            assert set(j["data"]) == set(AGENTS)
            expected = {
                (case["id"], b): len(case["required_spans"])
                for case in cases
                for b in BUDGETS
            }
            for e, rr in j["data"].items():
                for run in rr:
                    assert len(run["rows"]) == len(expected)
                    assert {
                        (v["id"], v["budget"]): v["required"] for v in run["rows"]
                    } == expected
                    for v in run["rows"]:
                        assert v["retained"] <= v["with_heading"] <= v["required"]
                        assert (v["tokens"] > v["budget"]) == v["budget_overflows"]
                        assert ("edit_ns" in v) == (
                            v["id"].startswith("S6") and v["budget"] == 1000
                        )
                assert all(x["input_sha256"] == digest(inputs["files"]) for x in rr)
                assert rankings[e] == [x["ranking_sha256"] for x in rr]
        else:
            for n, corpus in j["data"].items():
                assert inputs[n]
                if axis != "scale-curve":
                    from native_rivals.run import ARCHIVE

                    pinned = load(ARCHIVE / f"{n}.json")["input_sha256"]
                    assert pinned.items() <= inputs[n].items()
                for e, rec in corpus["engines"].items():
                    assert rankings[n][e] == [
                        v.get("ranking_sha256") for v in rec["runs"]
                    ]
    for n, rec in raw["fair-bm25"].items():
        for m, measure in rec["engines"].items():
            assert measure == raw["ablation"][n]["engines"][m]
    for n, rec in raw["ablation"].items():
        for m, measure in rec["engines"].items():
            for v in measure["runs"]:
                assert v["peak_source"] == "VmHWM"
                if "peak_replay" in v:
                    assert v["peak_replay"]["ranking_sha256"] == v["ranking_sha256"]
                    assert v["peak_replay"]["rss_peak"] == v["rss_peak"]
                assert (
                    v["proc_ns"] + v["open_ns"] + v["first_query_ns"] == v["launch_ns"]
                )
            assert measure["runs"] == raw["cold-warm"][n]["engines"][m]["runs"]
    score_rows(raw["ablation"])
    scale_rows(raw["scale-curve"])
    agent_rows(raw["ai-eval"])
    for name, content in SUMMARY.items():
        path = DOCS / (name + ".csv")
        if check:
            assert path.read_bytes() == content.encode(), name
        else:
            path.write_text(content)
    print("Verified five JSON records and", len(SUMMARY), "CSV tables.")


if __name__ == "__main__":
    main("--check" in sys.argv)
