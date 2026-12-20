"""Time one reader in a fresh process. No documents or labels enter this process."""

from array import array
from hashlib import sha256
import json
import math
from mmap import ACCESS_READ, mmap
from pathlib import Path
from random import Random
import resource
from struct import unpack_from
import sys
from time import perf_counter_ns as now

from . import controls

JAVA = ["-Xms8m", "-Xmx48m", "-XX:+UseSerialGC", "-XX:ActiveProcessorCount=1",
        *controls.JAVA_FLAGS[2:]]
SMALL_JAVA = ["-Xms8m", "-Xmx24m", "-XX:+UseSerialGC", "-XX:ActiveProcessorCount=1",
              "-XX:TieredStopAtLevel=1", "--enable-native-access=ALL-UNNAMED"]


def fingerprint(hits, n, k):
    """Cover rank metrics and the exact ordered prefix selected by adaptive7."""
    if len(hits) > k:
        raise ValueError("too many results")
    seen, ids = set(), bytearray()
    previous = math.inf
    floor = .6 * hits[0][1] + (.2 * hits[6][1] if len(hits) >= 7 else 0.) if hits else 0.
    for pos, (doc, score) in enumerate(hits):
        if not 0 <= doc < n or doc in seen or not math.isfinite(score) or score > previous:
            raise ValueError("invalid ID, score or order")
        seen.add(doc)
        previous = score
        ids.extend(doc.to_bytes(4, "little"))
        ids.append(pos < 7 and score >= floor)
    return bytes([len(hits)]) + ids


def prepare(engine, binary, jar, small_java):
    if engine in ("mapped", "packed"):
        from .mapped import Mapped
        return Mapped(compress=engine == "packed")
    if engine in ("snapshot", "indexpier"):
        from indexpier import Index, Snapshot
        return Index if engine == "indexpier" else Snapshot
    if engine == "lucene":
        controls.JAVA_FLAGS[:] = SMALL_JAVA if small_java else JAVA
        return controls.Lucene(binary, jar)
    if engine == "tantivy":
        return controls.Tantivy()
    return controls.Native(engine, binary)


def query_at(blob, i):
    start, end = unpack_from("<QQ", blob, 8*i)
    return blob[start:end].decode()


def open_reader(engine, reader, path, cache_mib):
    if engine in ("mapped", "packed"):
        reader.open(path / "mapped.ipm")
        return reader, len(reader), reader.search
    if engine == "snapshot":
        idx = reader(path / "snapshot.sqlite", cache_bytes=cache_mib << 20)
        return idx, len(idx), idx.search
    if engine == "indexpier":
        idx = reader(path)
        idx.open()
        return idx, len(idx), idx.search
    return reader, reader.open(path, False), reader.rank


def measure(cfg):
    engine = cfg["engine"]
    source = Path(cfg["data"])
    path = source / engine / "index"
    n, k, count = (cfg[key] for key in ("documents", "depth", "questions"))
    start = now()
    reader = prepare(engine, Path(cfg["bin"]), Path(cfg["jar"]), cfg["small_java"])
    ready = now()
    idx, size, rank = open_reader(engine, reader, path, cfg["cache_mib"])
    hint = {}
    if "advice" in cfg:
        # Per mapping only. Do not change block device or global kernel settings.
        from mmap import MADV_RANDOM, PAGESIZE
        if engine != "packed":
            raise ValueError("expected the packed reader")
        start_at = 0
        if cfg["advice"] == "packed-pairs":
            start_at = unpack_from("<I", idx.mapping, 8)[0] // PAGESIZE * PAGESIZE
        if start_at < len(idx.mapping):
            idx.mapping.madvise(MADV_RANDOM, start_at, len(idx.mapping) - start_at)
        hint = dict(page_size=PAGESIZE, advised_start=start_at, advised_end=len(idx.mapping))
    opened = now()
    if size != n:
        raise ValueError("wrong number of documents")
    first = rank(cfg["first"], k)
    answered = now()
    with open(cfg["queries_file"], "rb") as f:
        questions = mmap(f.fileno(), 0, access=ACCESS_READ)
    if query_at(questions, 0) != cfg["first"]:
        raise ValueError("wrong first query")

    # One first pass in source order. The launch timer stops before we load the
    # other questions. Hashing and reading inputs are outside the rank timers.
    ranking = sha256()
    scores = sha256()
    first_pass = answered - opened
    hits = first
    for i in range(count):
        if i:
            question = query_at(questions, i)
            t = now()
            hits = rank(question, k)
            first_pass += now() - t
        ranking.update(fingerprint(hits, n, k))
        scores.update(json.dumps(hits, separators=(",", ":"), allow_nan=False).encode() + b"\n")
        del hits

    order = array("I", range(count))
    Random(cfg["seed"]).shuffle(order)
    elapsed = array("Q", [0]) * count
    # Keep no result lists in memory. A compact per-query digest checks the
    # randomized pass against the reference without timing serialization.
    checks = bytearray(32 * count)
    for i in order:
        question = query_at(questions, i)
        t = now()
        hits = rank(question, k)
        elapsed[i] = now() - t
        checks[32*i:32*i+32] = sha256(fingerprint(hits, n, k)).digest()
        del hits
    questions.close()
    idx.close()
    times = sorted(elapsed)
    if times[0] <= 0:
        raise ValueError("non-positive time")
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return dict(queries=count, first_pass_ns=first_pass, setup_ns=ready-start, open_ns=opened-ready,
                query1_ns=answered-opened, launch_ns=answered-cfg["launch"], total_ns=sum(elapsed),
                p50_ns=times[(count-1)//2], p95_ns=times[(95*count-1)//100],
                p99_ns=times[(99*count-1)//100], rss_bytes=peak if sys.platform=="darwin" else peak*1024,
                ranking=ranking.hexdigest(), scores=scores.hexdigest(),
                timed=sha256(checks).hexdigest(), samples=sha256(elapsed).hexdigest(), **hint)


if __name__ == "__main__":
    print(json.dumps(measure(json.load(sys.stdin)), allow_nan=False))
