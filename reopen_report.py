"""Check the paired run and the independent engine comparison in the offline view."""

import argparse
import json
from pathlib import Path
from statistics import median

from native_rivals.check import check as check_engines
from reopen_bench import PUBLIC, READERS, REFERENCE, SIDES, check

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "results/2026-12-20"
VIEW = ROOT / "research/reopen.html"
MARK = '<script id="measurements" type="application/json">'
STAGES = ("index", "refresh", "edit", "status", "freeze", "editable", "snapshot", "verify")
FOLDER_HITS = "1613d014e1278ab6935edd3b4b4ce9c38bdd0fa20c1e753a126cea9ed4b7a190"


def folder_metrics(samples):
    """Check the million-passage CLI experiment against the archived hit digest."""
    result = {}
    sizes = set()
    for side in SIDES:
        rows = samples[side]
        if [r["trial"] for r in rows] != [1, 2, 3, 4]:
            raise ValueError("expected four CLI trials per build")
        for row in rows:
            if (row["passages"], row["queries"], row["seed"], row["hit_sha256"]) != (
                    1_000_000, 768, 20261219, FOLDER_HITS):
                raise ValueError("unexpected folder inputs or results")
            sizes.add((row["editable_bytes"], row["snapshot_bytes"]))
            if any(row[stage][k] <= 0 for stage in STAGES for k in ("elapsed_ns", "peak_bytes")):
                raise ValueError("empty folder measurement")
        result[side] = {stage: [median(r[stage][k] for r in rows)
                                for k in ("elapsed_ns", "peak_bytes")] for stage in STAGES}
    if len(sizes) != 1:
        raise ValueError("folder index sizes changed across trials")
    return result


def collect(folder, output):
    samples = {s: [json.loads((folder / f"{label}-{j}.json").read_bytes()) for j in range(1, 5)]
               for s, label in zip(SIDES, ("baseline", "current"), strict=True)}
    folder_metrics(samples)
    with output.open("x") as file:
        json.dump(samples, file, indent=2, allow_nan=False)
        file.write("\n")


def display_data(pairs, engines, folder):
    check(pairs)
    if pairs["rounds"] != 6:
        raise ValueError("the archived view expects six paired rounds")
    profiles = check_engines(engines)
    reference = json.loads(REFERENCE.read_bytes())["collections"]
    metrics = ("total_ns", "open_ns", "warm_rss", "disk_bytes", "build_ns", "build_peak",
               "ndcg10", "input_tokens")
    peers = {}
    paired = {}
    for name, modes in pairs["profiles"].items():
        names = PUBLIC if name == "public" else (name,)
        cases = [pairs["collections"][n] for n in names]
        row = {k: sum(c[k] for c in cases) for k in ("documents", "questions")}
        for reader in READERS:
            row[reader] = {s: {k: v for k, v in modes[reader][s].items()
                                if k in ("open_ns", "open_first_ns", "reopen_ns", "pass_ns",
                                         "warm", "open_peak", "disk_bytes")} for s in SIDES}
            for side in SIDES:
                row[reader][side]["rounds"] = [
                    sum(c["readers"][reader][side][j]["open_ns"] for c in cases)
                    for j in range(pairs["rounds"])]
        paired[name] = row
        if name == "public" or name in PUBLIC:
            source = profiles["all" if name == "public" else name]
            peers[name] = {e: {k: r[k] for k in metrics if k in r} for e, r in source.items()}
            # Add the two measured intervals in each round before taking
            # the median. Setup and the unmeasured warmup stay outside it.
            for engine, metrics_for_engine in peers[name].items():
                series = [engines["collections"][n]["rows"][engine]["trials"] for n in names]
                metrics_for_engine["open_pass_ns"] = median(
                    sum(t[j]["open_ns"] + t[j]["total_ns"] for t in series)
                    for j in range(engines["rounds"]))
    for name in PUBLIC:
        case = pairs["collections"][name]
        rival = engines["collections"][name]
        if (rival["input_sha256"] != case["input_sha256"] or
                rival["rows"]["indexpier"]["audit"]["ranking_sha256"] != case["ranking"]):
            raise ValueError("paired and independent rankings differ on " + name)
        for engine, row in rival["rows"].items():
            original = reference[name]["rows"][engine]
            if (row["audit"]["ranking_sha256"] != original["audit"]["ranking_sha256"]
                    or row["quality"] != original["quality"]):
                raise ValueError(f"ranking or quality changed on {name}/{engine}")
    cli = {r: {s: [median(t), min(t), max(t)] for s, t in samples.items()}
           for r, samples in pairs["cli"]["samples_ns"].items()}
    return dict(paired=paired, peers=peers, cli=cli, folder=folder_metrics(folder))


def render(data, update):
    source = VIEW.read_text()
    if source.count(MARK) != 1:
        raise ValueError("expected one embedded measurement block")
    prefix, rest = source.split(MARK)
    existing, end = rest.split("</script>", 1)
    body = json.dumps(data, allow_nan=False, separators=(",", ":"))
    if "<" in body:
        raise ValueError("invalid embedded data")
    if update:
        VIEW.write_text(prefix + MARK + body + "</script>" + end)
    elif existing != body:
        raise ValueError("stale measurements in HTML")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--update-html", action="store_true")
    mode.add_argument("--collect-cli", type=Path, metavar="DIR", help="combine four paired CLI runs")
    parser.add_argument("--output", type=Path, help="new JSON path for --collect-cli")
    args = parser.parse_args()
    if bool(args.collect_cli) != bool(args.output):
        parser.error("use --collect-cli DIR and --output NEW_JSON together")
    if args.collect_cli:
        collect(args.collect_cli, args.output)
        raise SystemExit
    measured = json.loads((DATA / "reopen.json").read_bytes())
    control = json.loads((DATA / "reopen-rivals.json").read_bytes())
    folder = json.loads((DATA / "reopen-cli.json").read_bytes())
    render(display_data(measured, control, folder), args.update_html)
    print("Verified all three experiments and the offline view.")
