"""Recompute the budget report and verify the offline chart without third-party packages."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from statistics import median

from .budgets import (ADVICE, LIMITS, MODES, NAMES, PAIRED, PROTOTYPES, READ_AHEAD,
                      ROOT, SEED, configuration, plan)
from .budget_quality import ENGINES
from .budget_worker import JAVA, SMALL_JAVA
from .controls import JAR_SHA256

RESULT = ROOT / "results/2026-12-20/budgets.json"
VIEW = ROOT / "research/budgets.html"
MARK = '<script type="application/json" id="results">'
ROUNDS = 3
TIMEOUT = 45
STAGES = {"standard": (MODES, LIMITS), "paired": (None, LIMITS), "advice": (READ_AHEAD, (32,))}
QA = NAMES[:5]
SCOPES = {"all": NAMES, "qa": QA, "beir": NAMES[5:], **{name: (name,) for name in NAMES}}


def require(ok, what):
    if not ok:
        raise ValueError(what)


def digest(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def read(path):
    return json.loads(path.read_bytes())


def check_quality(collections):
    require(set(collections) == set(NAMES), "collections")
    for name, spec in collections.items():
        ref = read(ROOT / f"results/2026-12-19/live/index/{name}.json")
        require(all(spec[k] == ref[k] for k in ("documents", "questions", "input_sha256")),
                f"fixtures {name}")
        require(digest(spec["inputs"]) and spec["depth"] == (11 if name == "arguana" else 10),
                f"query metadata {name}")
        rows = spec["readers"]
        n = spec["questions"]
        require(set(rows) == set(ENGINES), "readers")
        for engine, r in rows.items():
            require(all(digest(r[k]) for k in ("ranking", "scores", "timed", "index_sha256"))
                    and r["disk_bytes"] > 0, "audit")
            require(r["exhaustive"] == (n if engine == "pisa-maxscore" else 0), "pruning check")
            q = r["quality"]
            require(0 <= q["ndcg_sum"] <= n and 0 <= q["recall_sum"] <= n
                    and 0 <= q["first"] <= q["hit10"] <= n, f"metrics {name}/{engine}")
            require(q["unavailable"] == (5 if name == "arguana" else 0), "missing labels")
            if name in QA:
                require(q["input_tokens"] > 0 and 0 <= q["retained"] <= q["hit10"]
                        and 0 <= q["prefix512"] <= q["hit10"], "prompt counts")
            else:
                require("input_tokens" not in q, "BEIR has no token data")
        for key in ("ranking", "timed", "scores", "quality"):
            require(rows["indexpier"][key] == rows["snapshot"][key], "snapshot parity")


def verify_trial(row, spec):
    cap = row["mib"] << 20
    require(row["inputs"] == spec["inputs"], "question order")
    require(row["cap_bytes"] == cap and 0 < row["peak"] <= cap and row["swap"] == 0,
            "memory or swap")
    require(row["wall_ns"] > 0 and all(row[k] >= 0 for k in
            ("pgscan", "pgmajfault", "max_events", "oom", "kills")), "accounting")
    if row["status"] == "oom":
        require(row["kills"] > 0 and "total_ns" not in row, "missing OOM kill")
        return
    require(not row["kills"], "unexpected OOM kill")
    if row["status"] == "timeout":
        require(row["wall_ns"] >= TIMEOUT * 10**9 and "total_ns" not in row, "short timeout")
        return
    require(row["status"] == "ok" and row["queries"] == spec["questions"], "incomplete search")
    if row["mode"] in ADVICE:
        start, end, unit = row["advised_start"], row["advised_end"], row["page_size"]
        require(0 <= start < end and unit > 0 and start % unit == 0 and
                (start == 0) == (row["mode"] == "packed-random"), "file advice")
    engine = configuration(row["mode"])[0]
    ref = spec["readers"]["indexpier" if engine in PROTOTYPES else engine]
    require(all(row[k] == ref[k] for k in ("ranking", "scores", "timed")), "ranking mismatch")
    require(digest(row["samples"]) and 0 < row["p50_ns"] <= row["p95_ns"] <= row["p99_ns"]
            <= row["total_ns"], "timing data")
    require(min(row["setup_ns"], row["open_ns"], row["query1_ns"], row["rss_bytes"]) > 0
            and row["setup_ns"] + row["open_ns"] + row["query1_ns"] <= row["launch_ns"]
            and row["query1_ns"] <= row["first_pass_ns"]
            and row["launch_ns"] + row["first_pass_ns"] - row["query1_ns"] + row["total_ns"]
            <= row["wall_ns"], "time intervals")


def group_trials(records, collections, stage):
    groups = defaultdict(list)
    stream = iter(records)
    failed = set()
    modes, limits = STAGES[stage]
    for r, cap, name, mode in plan(modes, limits, NAMES, ROUNDS):
        key = cap, name, mode
        if key in failed:
            continue
        row = next(stream, None)
        require(row and (row["round"], row["mib"], row["name"], row["mode"]) == (r, *key),
                f"unexpected or missing trial {r} {key}")
        if stage != "standard" and "probe_ns" in row:
            require(0 < row["probe_ns"] <= row["preparation_ns"] and row["probe_count"] > 0,
                    "invalid calibration record")
        verify_trial(row, collections[name])
        groups[key].append(row)
        if row["status"] != "ok":
            failed.add(key)
    require(next(stream, None) is None, "extra trial")
    return groups


def summary(groups, cap, mode, names):
    cells = [groups[cap, name, mode] for name in names]
    failed = {n: g[-1]["status"] for n, g in zip(names, cells, strict=True) if g[-1]["status"] != "ok"}
    result = dict(complete=len(names) - len(failed), failed=failed,
                  peak=max(r["peak"] for cell in cells for r in cell))
    if failed:
        return result
    # The same configuration must complete every collection. Sum aligned rounds
    # before taking medians. Never combine the fastest trials of different readers.
    require(all(len(g) == ROUNDS for g in cells), "missing repetition")
    rounds = list(zip(*cells, strict=True))
    result["rss"] = max(r["rss_bytes"] for cell in cells for r in cell)
    for key in ("total_ns", "launch_ns", "open_ns", "first_pass_ns"):
        result[key] = [sum(row[key] for row in run) for run in rounds]
    result["session_ns"] = [sum(row["launch_ns"] + row["first_pass_ns"] - row["query1_ns"]
                                for row in run) for run in rounds]
    result["major"] = [sum(row["pgmajfault"] for row in run) for run in rounds]
    if len(names) == 1:
        result["p95_ns"] = [row["p95_ns"] for row in cells[0]]
    return result


def quality(data, names, mode):
    engine = configuration(mode)[0]
    key = "indexpier" if engine in PROTOTYPES else engine
    rows = [data["collections"][name]["readers"][key] for name in names]
    qa = [row["quality"] for name, row in zip(names, rows, strict=True) if name in QA]
    n = sum(data["collections"][name]["questions"] for name in names)
    size = (sum(data["conversions"][name][engine]["bytes"] for name in names)
            if engine in PROTOTYPES else sum(row["disk_bytes"] for row in rows))
    return dict(disk=size, ndcg=sum(row["quality"]["ndcg_sum"] for row in rows) / n,
                recall=sum(row["quality"]["recall_sum"] for row in rows) / n,
                tokens=sum(q["input_tokens"] for q in qa), retained=sum(q["retained"] for q in qa),
                prefix512=sum(q["prefix512"] for q in qa))


def display(data):
    require(data["protocol"] == "memory-max-1" and data["seed"] == SEED and
            data["timeout_s"] == TIMEOUT and data["rounds"] == ROUNDS, "protocol")
    env = data["environment"]
    require(env["jar_sha256"] == JAR_SHA256 and env["java"] == JAVA and
            env["small_java"] == SMALL_JAVA, "Java settings")
    require(data["tokenizer"] == "o200k_base" and data["prompt"] == "adaptive7", "prompts")
    collections = data["collections"]
    check_quality(collections)
    require(set(data["conversions"]) == set(NAMES), "conversions")
    for name, entries in data["conversions"].items():
        require(set(entries) == set(PROTOTYPES), "prototype coverage")
        for info in entries.values():
            require(digest(info["sha256"]) and min(info[k] for k in ("bytes", "conversion_ns", "rss_bytes")) > 0,
                    "invalid conversion")
            require(info["scores"] == collections[name]["readers"]["indexpier"]["scores"],
                    "mapped score mismatch")
    if "first_conversions" in env:
        require(digest(env["conversion_recheck_sha256"]), "conversion script")
        for name, entries in data["conversions"].items():
            for mode, info in entries.items():
                prior = env["first_conversions"][name][mode]
                require(all(prior[k] == info[k] for k in ("sha256", "bytes", "scores")),
                        "repeated conversion mismatch")
    if "calibration" in env:
        probe = env["calibration"]
        require(probe["bytes_requested"] > probe["cap_bytes"] == probe["peak"]
                and probe["signal"] == 9 and probe["oom_kill"] > 0, "limit calibration")
    if env.get("paired_probe_ms"):
        limit = env["paired_probe_ms"] * 1_000_000
        require(all(r["probe_ns"] <= limit or r["preparation_ns"] >= 20_000_000_000
                    for stage in ("paired", "advice") for r in data[stage]), "incomplete CPU probe")
    series = {}
    for stage, (selected, limits) in STAGES.items():
        groups = group_trials(data[stage], collections, stage)
        series[stage] = {}
        for row in data[stage]:
            if row["mode"] in ADVICE and row["status"] == "ok":
                require(row["advised_end"] == data["conversions"][row["name"]]["packed"]["bytes"],
                        "wrong advised file")
        for cap in limits:
            modes = PAIRED[cap] if selected is None else selected
            series[stage][str(cap)] = {
                label: {mode: summary(groups, cap, mode, names) for mode in modes}
                for label, names in SCOPES.items()}
    sizes, metrics = {}, {}
    for label, names in SCOPES.items():
        sizes[label] = dict(documents=sum(collections[n]["documents"] for n in names),
                            questions=sum(collections[n]["questions"] for n in names),
                            qa=sum(collections[n]["questions"] for n in names if n in QA))
        metrics[label] = {key: quality(data, names, key) for key in (*ENGINES, *PROTOTYPES)}
    return dict(sizes=sizes, scopes=SCOPES, quality=metrics, series=series, conversions=data["conversions"])


def render(view, write=False):
    raw = VIEW.read_text()
    before, middle = raw.split(MARK)
    _, after = middle.split("</script>", 1)
    payload = json.dumps(view, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    expected = before + MARK + payload + "</script>" + after
    if write:
        VIEW.write_text(expected)
    else:
        require(raw == expected, "stale budget view")


def collect(folder):
    result = dict(protocol="memory-max-1", seed=SEED, rounds=ROUNDS, timeout_s=TIMEOUT,
                  tokenizer="o200k_base", prompt="adaptive7", environment=read(folder / "environment.json"),
                  collections=read(folder / "quality.json"), conversions=read(folder / "conversions.json"))
    for stage in STAGES:
        with (folder / f"{stage}.jsonl").open() as f:
            result[stage] = [json.loads(line) for line in f]
    return result


def save(path, data):
    # Keep the trial stream diffable without expanding each event into 25 lines.
    meta = {k: v for k, v in data.items() if k not in STAGES}
    head = json.dumps(meta, ensure_ascii=False, allow_nan=False, indent=2)
    with path.open("x") as out:
        out.write(head.removesuffix("\n}"))
        for key in STAGES:
            out.write(f',\n  "{key}": [\n    ')
            out.write(",\n    ".join(json.dumps(row, separators=(",", ":"), allow_nan=False)
                                      for row in data[key]))
            out.write("\n  ]")
        out.write("\n}\n")


def report(data, view):
    for stage, by_cap in view["series"].items():
        print(stage, dict(Counter(r["status"] for r in data[stage])))
        for cap, scopes in by_cap.items():
            modes = scopes["all"]
            ranked = sorted((median(m["total_ns"]) / 1e9, k) for k, m in modes.items() if not m["failed"])
            print(f"{cap} MiB", " ".join(f"{k}={v:.3f}s" for v, k in ranked) or "no complete reader")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", type=Path, metavar="DIR")
    parser.add_argument("--output", type=Path, default=RESULT)
    parser.add_argument("--update-html", action="store_true")
    args = parser.parse_args()
    data = collect(args.collect) if args.collect else read(args.output)
    view = display(data)
    if args.collect:
        save(args.output, data)
    if args.output.resolve() == RESULT.resolve() or args.update_html:
        render(view, args.update_html)
    report(data, view)
