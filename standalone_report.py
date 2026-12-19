"""Recompute the reader-memory and relevance tables from the JSON records."""
import argparse
import csv
import json
from pathlib import Path
from statistics import median

from standalone_cli import STAGES
from standalone_memory import PASSES, PUBLIC, READERS, SYNTHETIC
from standalone_run import ENGINES, SEED, matrix, summarize, validate

ARCHIVES = Path(__file__).resolve().parent / "results/2026-12-19/live/index"
SOURCES = SYNTHETIC + PUBLIC
QUALITY = ("ko", "en", "zh", "ja", "es", "fiqa")


def inputs(source):
    if source in SYNTHETIC:
        return int(source), 768, {}
    ref = json.loads((ARCHIVES / (source+".json")).read_text())
    return ref["documents"], ref["questions"], ref["input_sha256"]


def memory(root, sources=SOURCES):
    for source in sources:
        for name in READERS:
            result = json.loads((root / f"{name}-{source}.json").read_text())
            rows = result["samples"]
            count, queries, hashes = inputs(source)
            if result["seed"] != SEED or result["input_sha256"] != hashes or result["index_bytes"] <= 0:
                raise ValueError("invalid reader dataset")
            if (result["engine"], result["corpus"], result["documents"], result["queries"]) != (
                    name, source, count, queries):
                raise ValueError("wrong reader input")
            if len(rows) != 3 or len(set(r["hits"] for r in rows)) != 1 or rows[0]["hits"] < 1:
                raise ValueError("missing or inconsistent readers")
            expected = {"10000": 3164, "100000": 5376, "1000000": 5376}
            if source in expected and rows[0]["hits"] != expected[source]:
                raise ValueError("unexpected synthetic result count")
            if rows[0]["hits"] > 10 * queries:
                raise ValueError("more than ten results per query")
            metrics = {}
            for metric in ("rss_baseline", "rss_ready", "rss_open", "rss_warm", "peak_bytes", "open_ns", "pass_ns"):
                if min(r[metric] for r in rows) <= 0:
                    raise ValueError("nonpositive measurement")
                metrics[metric] = median(r[metric] for r in rows)
            metrics["warm_minus_ready"] = median(r["rss_warm"] - r["rss_ready"] for r in rows)
            metrics["rss_warm_min"] = min(r["rss_warm"] for r in rows)
            metrics["rss_warm_max"] = max(r["rss_warm"] for r in rows)
            metrics["freeze_ns"] = result.get("freeze_ns")
            metrics["source_bytes"] = result.get("source_bytes")
            metrics["export_process_peak"] = result.get("export_process_peak")
            if name == "snapshot" and any(not metrics[k] or metrics[k] < 1 for k in
                                          ("freeze_ns", "source_bytes", "export_process_peak")):
                raise ValueError("incomplete snapshot costs")
            for key in ("rss_common", "peak_common"):
                metrics[key] = median(r[key] for r in rows) if source == "1000000" else None
            for i, title in enumerate(("one", "two", "three")):
                metrics[f"common_{title}_ns"] = (
                    median(r["common_ns"][i] for r in rows) if source == "1000000" else None)
            if source == "1000000" and any(len(r["common_ns"]) != 3 or min(r["common_ns"]) < 1
                                           or min(r["rss_common"], r["peak_common"]) < 1 for r in rows):
                raise ValueError("invalid common-term measurements")
            yield dict(corpus=source, engine=name, documents=count, queries=queries,
                       index_bytes=result["index_bytes"], **metrics)


def quality(root):
    for name in ENGINES:
        rows = list(map(json.loads, (root / f"{name}.jsonl").read_text().splitlines()))
        if sorted(r["corpus"] for r in rows) != sorted(QUALITY):
            raise ValueError("incomplete set of corpora")
        for row in rows:
            ref = json.loads((ARCHIVES / (row["corpus"]+".json")).read_text())
            if row["engine"] != name or any(row[k] != ref[k] for k in
                                            ("questions", "documents", "input_sha256")):
                raise ValueError("corpus mismatch")
            if min(row[k] for k in ("rss_before", "rss_built", "rss_warm")) <= 0:
                raise ValueError("missing evaluation RSS")
            if not all(0 <= row[k] <= 1 for k in ("recall_at_10", "ndcg_at_10")):
                raise ValueError("metric out of range")
            if row["corpus"] != "fiqa":
                if not (row["input_tokens"] > 0 and 0 <= row["retained"] <= row["questions"]):
                    raise ValueError("prompt validation failed")
            yield {k: row.get(k) for k in ("engine", "corpus", "documents", "questions", "recall_at_10",
                                           "ndcg_at_10", "empty", "input_tokens", "retained",
                                           "rss_before", "rss_built", "rss_warm")}


def concurrent(root):
    for name in READERS:
        for count in (1, 2):
            sample = json.loads((root / f"{name}-{count}.json").read_text())
            trials = sample["trials"]
            if (sample["engine"], sample["documents"], sample["workers"], sample["seed"],
                    len(trials), sample["warmups"], sample["queries_per_reader"]) != (
                    name, 1000000, count, SEED, 3, 96, 768):
                raise ValueError("unexpected concurrent workload")
            elapsed, rss = [], []
            for row in trials:
                if row["elapsed_ns"] <= 0 or len(row["readers"]) != count:
                    raise ValueError("incomplete trial")
                if any(r["hits"] != 5376 or r["rss_warm"] < 1 for r in row["readers"]):
                    raise ValueError("unexpected reader result")
                elapsed.append(row["elapsed_ns"])
                rss.append(sum(r["rss_warm"] for r in row["readers"]))
            yield dict(engine=name, workers=count, queries=count*768, elapsed_ns=median(elapsed),
                       queries_per_second=round(1e9 * count * 768 / median(elapsed), 1),
                       sum_rss_warm=median(rss), min_sum_rss=min(rss), max_sum_rss=max(rss))


def sustained(root):
    """Summarize each checkpoint across three independent reader lifetimes."""
    for name in READERS:
        run = json.loads((root / f"{name}.json").read_text())
        samples = run["samples"]
        if (run["engine"], run["corpus"], run["documents"], run["seed"], run["queries"],
                run["passes"], len(samples)) != (name, "1000000", 1000000, SEED, 768, PASSES, 3):
            raise ValueError("wrong sustained search workload")
        for r in samples:
            series = r["passes"]
            if len(series) != PASSES or any(r[k] != series[0][k] for k in
                                            ("hits", "rss_warm", "peak_bytes", "pass_ns")):
                raise ValueError("missing or inconsistent search batch")
            peak = 0
            for row in series:
                if (row["hits"] != 5376 or min(row["rss_warm"], row["pass_ns"]) < 1
                        or row["peak_bytes"] < max(1, peak)):
                    raise ValueError("invalid sustained measurement")
                peak = row["peak_bytes"]

        totals = [0] * len(samples)
        for i, checkpoint in enumerate(zip(*(r["passes"] for r in samples), strict=True), 1):
            for j, r in enumerate(checkpoint):
                totals[j] += r["pass_ns"]
            rss = [r["rss_warm"] for r in checkpoint]
            yield dict(engine=name, batch=i, queries=i*768,
                       rss_warm=median(rss), rss_warm_min=min(rss), rss_warm_max=max(rss),
                       peak_bytes=median(r["peak_bytes"] for r in checkpoint),
                       pass_ns=median(r["pass_ns"] for r in checkpoint),
                       cumulative_ns=median(totals))


def cli(root):
    signature = None
    for label in ("baseline", "current"):
        runs = []
        for trial in range(1, 5):
            record = json.loads((root / f"{label}-{trial}.json").read_text())
            if ((record["trial"], record["seed"], record["queries"]) != (trial, SEED, 768)
                    or record["passages"] not in (10000, 100000, 1000000)
                    or min(record["editable_bytes"], record["snapshot_bytes"]) < 1
                    or len(bytes.fromhex(record["hit_sha256"])) != 32):
                raise ValueError("invalid folder measurements")
            observed = (record["passages"], record["hit_sha256"])
            if signature and observed != signature:
                raise ValueError("folder inputs or ranked results changed")
            signature = observed
            runs.append(record)
        if len({r["version"] for r in runs}) != 1:
            raise ValueError("mixed CLI versions")
        for stage in STAGES:
            times = [r[stage]["elapsed_ns"] for r in runs]
            peaks = [r[stage]["peak_bytes"] for r in runs]
            if min(*times, *peaks) < 1:
                raise ValueError("invalid folder process measurement")
            yield dict(label=label, version=runs[0]["version"], stage=stage,
                       passages=signature[0], trials=len(runs), elapsed_ns=median(times),
                       peak_bytes=median(peaks), peak_min=min(peaks), peak_max=max(peaks))


def check_parity(path):
    rows = list(map(json.loads, path.read_text().splitlines()))
    if sorted(r["corpus"] for r in rows) != sorted(PUBLIC):
        raise ValueError("incomplete parity coverage")
    for r in rows:
        if (r["documents"], r["queries"], r["input_sha256"]) != inputs(r["corpus"]):
            raise ValueError("unexpected parity inputs")
        if r["k"] != (7 if r["corpus"] in QUALITY[:-1] else 11):
            raise ValueError("wrong parity depth")
        if r["old_database"] != r["new_database"] or r["after_edit"] != r["reopened"]:
            raise ValueError("inconsistent score digests")
        for k in ("old_database", "after_edit"):
            if len(bytes.fromhex(r[k])) != 32:
                raise ValueError("invalid digest")


def history(folder):
    # Only the editable IndexPier implementation changed in the two pilots.
    keys = [key for key in matrix() if key[0] == "indexpier"]
    for revision in ("6d02426", "a6d7e51"):
        rows = list(map(json.loads, (folder / f"{revision}.jsonl").read_text().splitlines()))
        if len(rows) != len(keys) + len(SYNTHETIC) + 1:
            raise ValueError("missing historical records")
        for record, key in zip(rows, keys):
            validate(record, key)
        for reader, source in zip(rows[len(keys):], (*SYNTHETIC, "fiqa"), strict=True):
            if (reader["engine"], reader["corpus"]) != ("indexpier", source):
                raise ValueError("wrong historical reader")
            samples = reader["samples"]
            if len(samples) != 3 or not all(s["rss_warm"] > 0 for s in samples):
                raise ValueError("missing historical RSS")
            trials = [t for t in rows[:len(keys)] if str(t["documents"]) == source]
            yield dict(revision=revision, corpus=source, documents=reader["documents"],
                       first_before=trials[0]["rss_before"] if trials else None,
                       first_warm=trials[0]["rss_warm"] if trials else None,
                       reader_warm=median(s["rss_warm"] for s in samples),
                       reader_delta=median(s["rss_warm"]-s["rss_ready"] for s in samples),
                       writer_warm=median(t["rss_warm"] for t in trials) if trials else None,
                       writer_delta=median(t["rss_warm"]-t["rss_before"] for t in trials) if trials else None)


def write(rows, dest):
    rows = list(rows)
    with dest.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def render(folder, path, raw=None):
    """Refresh only the data in the self-contained bilingual report."""
    def numbers(file):
        with (folder / file).open(newline="") as stream:
            keys = ("engine", "corpus", "revision", "version", "label", "stage")
            return [{k: v if k in keys else float(v) if v else None
                     for k, v in row.items()} for row in csv.DictReader(stream)]

    raw = raw or folder
    env = json.loads((raw / "readers/lucene-1000000.json").read_text())["environment"]
    system = json.loads((raw / "host.json").read_text())
    data = {"host": system, "versions": env,
            "history": numbers("history.csv") if (raw / "history").is_dir() else [],
            "cli": numbers("cli.csv") if (raw / "cli").is_dir() else [],
            "compiled": numbers("compiled.csv") if (raw / "compiled").is_dir() else [],
            "memory": numbers("memory.csv"), "throughput": numbers("concurrent.csv"),
            "sustained": numbers("sustained.csv"),
            "build": numbers("m4/summary.csv"), "quality": numbers("quality.csv")}
    template = Path(__file__).with_name("research") / "standalone.html"
    start = '<script id="measurements" type="application/json">'
    prefix, rest = template.read_text().split(start)
    _, suffix = rest.split("</script>", 1)
    encoded = json.dumps(data, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    path.write_text(prefix + start + encoded + "</script>" + suffix)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--html", type=Path, help="also write the offline report to this path")
    parser.add_argument("--cli-only", action="store_true", help="summarize just the cli/ directory")
    args = parser.parse_args()
    if args.cli_only and args.html:
        parser.error("the offline report needs the full reader and quality records")
    args.output.mkdir(parents=True, exist_ok=True)
    if args.cli_only:
        write(cli(args.root / "cli"), args.output / "cli.csv")
        raise SystemExit(0)
    check_parity(args.root / "parity.jsonl")
    if (args.root / "history").is_dir():
        write(history(args.root / "history"), args.output / "history.csv")
    if (args.root / "cli").is_dir():
        write(cli(args.root / "cli"), args.output / "cli.csv")
    if (args.root / "compiled").is_dir():
        write(memory(args.root / "compiled", ("1000000",)), args.output / "compiled.csv")
    (args.output / "m4").mkdir(exist_ok=True)
    write(summarize(args.root / "m4"), args.output / "m4" / "summary.csv")
    write(memory(args.root / "readers"), args.output / "memory.csv")
    write(concurrent(args.root / "concurrent"), args.output / "concurrent.csv")
    write(sustained(args.root / "sustained"), args.output / "sustained.csv")
    write(quality(args.root / "quality"), args.output / "quality.csv")
    if args.html:
        render(args.output, args.html, args.root)
