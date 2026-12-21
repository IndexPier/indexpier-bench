"""Wave 2 shared, Linux-only measurement helpers."""

import json
import math
import os
import resource
import sys
import time
from hashlib import sha256
from pathlib import Path
from random import Random

now = time.perf_counter_ns

BASE = "c850881f1010ce9d59c5bf9305177eb5ad3f1a44"
NEW = "c77f55e4864afc9b224142400aaa9777301fd56a"
SEED = 20261219
ROOT = Path("local-results").resolve()
OUT = Path("results/wave2b")
ENGINES = [
    "indexpier",
    "indexpier-snapshot",
    "indexpier-mapped",
    "tantivy",
    "sqlite-fts5",
]
SIZE = (10000, 100000, 500000, 1000000)
THREADS = ["OMP", "OPENBLAS", "MKL", "NUMEXPR", "RAYON"]


def guard():
    if (
        os.sched_getaffinity(0) != {2}
        or os.getenv("PYTHONHASHSEED") != str(SEED)
        or any(os.getenv(k + "_NUM_THREADS") != "1" for k in THREADS)
    ):
        raise RuntimeError("run with taskset -c 2 and the pinned environment")


def core(version=NEW):
    sys.path.insert(0, str(ROOT / version[:7] / "src"))


def shuffled(items, r=0):
    seq = list(items)
    Random(SEED + r).shuffle(seq)
    return seq


def encode(x):
    return json.dumps(
        x, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def dump(path, obj):
    temp = path.with_suffix(".tmp")
    temp.write_bytes(encode(obj) + b"\n")
    temp.replace(path)


def load(path):
    return json.loads(path.read_bytes())


def digest(x):
    return sha256(encode(x)).hexdigest()


def percentiles(seq):
    a = sorted(seq)
    return {f"p{i}_ns": a[math.ceil(len(a) * i / 100) - 1] for i in (50, 95, 99)}


def rss():
    return int(Path("/proc/self/statm").read_text().split()[1]) * os.sysconf(
        "SC_PAGE_SIZE"
    )


def peak():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
