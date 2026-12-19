"""Archive and cross-check local Linux Track A measurements, without text."""
import csv
import json
from pathlib import Path
from statistics import median
import sys

from live_check import SIZES, STATES
from track_a import SEED


def require(ok, label):
    if not ok:
        raise ValueError(f"inconsistent data: {label}")


def summary(source, dest):
    def read(path):
        data = json.loads(path.read_text())
        require(data["seed"] == SEED, path)
        return data

    trials = read(dest / "compat-v1.json")["trials"]
    require([(t["codec"], t["mode"], t["appended_id"]) for t in trials] ==
            [(codec, mode, slots) for codec in ("zlib", "zstd")
             for mode, slots in (("stable", 97), ("trim", 96), ("dense", 64))], "v1")
    rows = []
    for name in ("ko", "fiqa", "en"):
        docs, count = SIZES[name]
        oracle = read(dest / f"check-{name}.json")
        paired = read(dest / f"paired-{name}.json")
        require(paired["environment"]["affinity_cpu"] == 2 and
                paired["input_sha256"] == oracle["input_sha256"], name)
        require([(r["trial"], r["version"]) for r in paired["samples"]] ==
                [(i, v) for i in range(6) for v in (("after", "before") if i % 2
                                                   else ("before", "after"))], name)
        require(oracle["exact_queries"] == dict.fromkeys((*STATES, "main_v1", "original_reopened"),
                                                        count), name)
        for phase in ("before", "after"):
            filename = f"{phase}-{name}.json"
            data = read(source / filename)
            require(data["input_sha256"] == oracle["input_sha256"], filename)
            require((data["documents"], data["questions"]) == (docs, count), filename)
            require(data["exact_queries"] == dict.fromkeys(STATES, count), filename)
            env = oracle["environment"]
            require(env["affinity_cpu"] == 2, filename)
            require(all(env[k] == data["environment"][k] for k in env.keys() & data["environment"].keys()),
                    filename)
            data["environment"].update(env)
            with (dest / filename).open("x") as out:
                json.dump(data, out, indent=2)
                out.write("\n")
            for mode, item in data["results"].items():
                require((len(item["build_ns"]), len(item["warm_pass_ns"]), len(item["one_edit"])) ==
                        (3, 4, 7), filename)
                rows.append(dict(corpus=name, phase=phase, mode=mode, index_bytes=item["index_bytes"],
                                 **item["fresh_process"], build_ns=median(item["build_ns"]),
                                 one_edit_ns=median(x["total_ns"] for x in item["one_edit"]),
                                 warm_pass_ns=median(item["warm_pass_ns"]), compact_ns=None))

    for name in ("ko", "synthetic"):
        data = read(dest / f"compact-{name}.json")
        require(data["environment"]["affinity_cpu"] == 2, name)
        for pct in ("50", "80"):
            for mode in ("deleted", "stable", "dense"):
                item = data["results"][pct][mode]
                require(item["exact"] == [data["questions"]]*2 and len(item["warm_pass_ns"]) == 6,
                        (name, pct, mode))
                require(item["live"] == data["documents"] - data["documents"]*int(pct)//100,
                        (name, pct, mode))
                expected_slots = item["live"] if mode == "dense" else data["documents"]
                require(item["slots"] == expected_slots, (name, pct, mode))
                rows.append(dict(corpus=name, phase=pct+"%", mode=mode, index_bytes=item["index_bytes"],
                                 **item["fresh_process"], warm_pass_ns=median(item["warm_pass_ns"]),
                                 compact_ns=item["compact_ns"]))
    with (dest / "summary.csv").open("x", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    summary(*map(Path, sys.argv[1:]))
