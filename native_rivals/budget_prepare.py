"""Convert eight snapshots and verify all top IDs and scores before a capped run."""

import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path
import platform
import sqlite3
import subprocess
import sys

from .budgets import NAMES, PROTOTYPES
from .budget_worker import JAVA, SMALL_JAVA
from .controls import JAR_SHA256


def check(path, questions, depth, *, compress=False):
    from .mapped import Mapped
    from contextlib import closing

    digest = sha256()
    with closing(Mapped(compress=compress)) as reader:
        reader.open(path)
        for q in questions:
            hits = reader.search(q, depth)
            digest.update(json.dumps(hits, separators=(",", ":"), allow_nan=False).encode() + b"\n")
    return digest.hexdigest()


def prepare(data, audits, jar, dest):
    with jar.open("rb") as f:
        if file_digest(f, "sha256").hexdigest() != JAR_SHA256:
            raise ValueError("expected lucene-core-10.6.1.jar")
    env = dict(jar_sha256=JAR_SHA256, java=JAVA, small_java=SMALL_JAVA,
               kernel=platform.release(), arch=platform.machine(), python=platform.python_version(),
               sqlite=sqlite3.sqlite_version)
    dest.mkdir(exist_ok=True)
    # Finish every conversion before mapping any output. A large verification
    # process can influence ru_maxrss in a subsequent fork/exec child.
    conversions = {}
    for name in NAMES:
        folder = data / name
        source = folder / "snapshot/index/snapshot.sqlite"
        conversions[name] = {}
        for key in PROTOTYPES:
            target = folder / key / "index/mapped.ipm"
            target.parent.mkdir(parents=True)
            flags = ["--compress"] if key == "packed" else []
            conversions[name][key] = json.loads(subprocess.check_output(
                [sys.executable, "-m", "native_rivals.mapped", source, target, *flags]))

    for name in NAMES:
        folder = data / name
        questions = json.loads((folder / "queries.json").read_bytes())
        spec = json.loads((folder / "inputs.json").read_bytes())
        ref = json.loads((audits / name / "indexpier/audit.json").read_bytes())
        for key, stats in conversions[name].items():
            target = folder / key / "index/mapped.ipm"
            stats["scores"] = check(target, questions, spec["depth"], compress=key == "packed")
            if len(questions) != spec["questions"] or stats["scores"] != ref["ranking_sha256"]:
                raise ValueError(f"{key} ranking mismatch for {name}")
            print(name, key, len(questions), stats["bytes"], flush=True)
    for key, value in (("environment", env), ("conversions", conversions)):
        with (dest / (key + ".json")).open("x") as f:
            json.dump(value, f, indent=2)
            f.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for item in ("data", "audits", "jar", "dest"):
        parser.add_argument(item, type=Path)
    args = parser.parse_args()
    prepare(args.data, args.audits, args.jar, args.dest)
