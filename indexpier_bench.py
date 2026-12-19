"""Compare folder indexing policies on the same synthetic query trace."""

import argparse
from collections import Counter, deque
from contextlib import ExitStack
from functools import lru_cache
from hashlib import blake2b
import json
from math import ceil
from mmap import ACCESS_READ, mmap
from pathlib import Path
import platform
import random
import sqlite3
from statistics import median
from struct import Struct
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

FOLDERS = 20
FILES = 100
QUERIES = 60
CAPACITY = 4
POLICIES = ("scan", "full", "lazy", "fixed4", "adapt4", "bloom", "sliced")
BLOOM_POLICIES = ("bloom", "mapped", "sliced")
BLOOM_BYTES = 64
PROBES = Struct("<6H")
ALL = tuple(range(FOLDERS))
WORDS = (
    "프로젝트 검색 워커 설정 서비스 개발 기록 문서 회의 백엔드 작업 서버 검색엔진 설계 "
    "업데이트 응답 자료 생성 파일 요청 마감 오류 원인 재시작 데이터 테스트 결과 분리 "
    "검토 자동화 색인 버전 계획 평가 코드 저장"
).split()


def document_bytes(rng, number):
    body = " ".join(rng.choices(WORDS, k=300))
    return f" {body} key{number:03} ".encode()


def make_corpus(root, seed, files_per_folder=FILES):
    rng = random.Random(seed)
    paths = []
    size = 0
    for folder in ALL:
        directory = root / str(folder)
        directory.mkdir()
        docs = []
        for number in range(files_per_folder):
            path = directory / f"{number}.txt"
            size += path.write_bytes(document_bytes(rng, number))
            docs.append(path)
        paths.append(docs)
    # Read each file once before timing. OS cache residency is not guaranteed.
    for docs in paths:
        for path in docs:
            path.read_bytes()
    return paths, size, rng.sample(range(files_per_folder), QUERIES)


def trace(terms, global_percent, seed):
    """Keep query terms and global positions paired across policies."""
    count = len(terms) * global_percent // 100
    positions = random.Random(seed).sample(range(len(terms)), len(terms))
    global_steps = set(positions[:count])
    steps = []
    for n, term in enumerate(terms):
        start = 0 if n < len(terms) // 2 else CAPACITY
        local = (start + n % CAPACITY,)
        steps.append((ALL if n in global_steps else local, term))
    return steps


def bloom_mask(token, width=BLOOM_BYTES, probes=6):
    digest = blake2b(token, digest_size=PROBES.size).digest()
    positions = PROBES.unpack(digest)
    if probes > 6:
        # Preserve the original six positions when adding more probes.
        extra = blake2b(token, digest_size=PROBES.size, person=b"extra").digest()
        positions += PROBES.unpack(extra)
    mask = 0
    for value in positions[:probes]:
        mask |= 1 << (value % (8 * width))
    return mask


def set_bits(bits):
    while bits:
        low = bits & -bits
        yield low.bit_length() - 1
        bits ^= low


def folder_prefix(seed, folder):
    """Derive a reproducible namespace from the stable synthetic folder ID."""
    return b"" if seed is None else f"indexpier/{seed}/{folder}/".encode("ascii")


def sliced_data(docs, width, probes, prefix=b"", *, dedicated=None):
    """Pack Bloom columns followed by optional exact, zero-based term columns."""
    stride = (len(docs) + 7) // 8
    column_count = width * 8 + (len(dedicated) if dedicated else 0)
    data = bytearray(stride * column_count)
    # Bound the transient token-to-file map. Blocks start on byte boundaries.
    mask_for = lru_cache(maxsize=2048)(bloom_mask)
    for start in range(0, len(docs), 1024):
        block = docs[start:start + 1024]
        size = (len(block) + 7) // 8
        postings = {}
        for j, path in enumerate(block):
            byte, bit = divmod(j, 8)
            for token in set(path.read_bytes().split()):
                if token not in postings:
                    postings[token] = bytearray(size)
                postings[token][byte] |= 1 << bit
        columns = [0] * column_count
        for token, ids in postings.items():
            files = int.from_bytes(ids, "little")
            if dedicated and token in dedicated:
                columns[width * 8 + dedicated[token]] = files
                continue
            for position in set_bits(mask_for(prefix + token, width, probes)):
                columns[position] |= files
        for position, files in enumerate(columns):
            offset = position * stride + start // 8
            data[offset:offset + size] = files.to_bytes(size, "little")
    return data


class FolderIndexes:
    def __init__(self, root, paths, *, width=BLOOM_BYTES, probes=6, folder_seed=None):
        if width <= 0 or not 1 <= probes <= 12:
            raise ValueError("Bloom filters require a positive byte width and 1–12 probes")
        self.width = width
        self.probes = probes
        self.root = root
        self.paths = paths
        self.prefixes = [folder_prefix(folder_seed, i) for i in range(len(paths))]
        self.folder_seed = folder_seed
        self.indexes = {}
        self.maps = {}
        self.builds = 0
        self.peak_bytes = 0
        self.scanned = 0
        self.bloom_checks = 0
        self.false_positives = 0
        self.recent = deque(maxlen=12)

    def build_bloom(self, folder, policy="bloom"):
        docs = self.paths[folder]
        path = self.root / f"{folder}.bloom"
        if policy == "sliced":
            data = sliced_data(docs, self.width, self.probes, self.prefixes[folder])
        else:
            data = self.row_data(docs, self.prefixes[folder])
        self.peak_bytes += path.write_bytes(data)
        if policy in ("mapped", "sliced") and data:
            with path.open("rb") as source:
                self.maps[folder] = mmap(source.fileno(), 0, access=ACCESS_READ)
        self.builds += 1

    def row_data(self, docs, prefix):
        # The same identifiers appear in every folder. Use one filter per file.
        mask_for = lru_cache(maxsize=2048)(bloom_mask)
        data = bytearray()
        for path in docs:
            signature = 0
            for token in set(path.read_bytes().split()):
                signature |= mask_for(prefix + token, self.width, self.probes)
            data.extend(signature.to_bytes(self.width, "little"))
        return data

    def candidates(self, folder, mask, policy):
        count = len(self.paths[folder])
        if not count:
            return
        data = (self.root / f"{folder}.bloom").read_bytes() if policy == "bloom" else self.maps[folder]
        if policy == "sliced":
            stride = (count + 7) // 8
            if len(data) != self.width * 8 * stride:
                raise RuntimeError(f"Invalid sliced index size for folder {folder}")
            remaining = (1 << count) - 1
            for position in set_bits(mask):
                offset = position * stride
                remaining &= int.from_bytes(data[offset:offset + stride], "little")
                if not remaining:
                    return
            yield from set_bits(remaining)
        else:
            if len(data) != count * self.width:
                raise RuntimeError(f"Invalid Bloom index size for folder {folder}")
            for j in range(count):
                offset = j * self.width
                bits = int.from_bytes(data[offset:offset + self.width], "little")
                if bits & mask == mask:
                    yield j

    def bloom_search(self, scope, token, needle, policy, capture):
        if self.folder_seed is None:
            mask = bloom_mask(token, self.width, self.probes)
        matches = []
        for folder in scope:
            if self.folder_seed is not None:
                mask = bloom_mask(self.prefixes[folder] + token, self.width, self.probes)
            docs = self.paths[folder]
            self.bloom_checks += len(docs)
            for j in self.candidates(folder, mask, policy):
                if capture is not None:
                    capture.append((folder, j))
                self.scanned += 1
                if needle in docs[j].read_bytes():
                    matches.append((folder, j))
                else:
                    self.false_positives += 1
        return matches

    def build(self, folder):
        db = sqlite3.connect(self.root / f"{folder}.db")
        self.indexes[folder] = db
        db.execute("CREATE VIRTUAL TABLE items USING fts5(t, content='')")
        rows = ((j + 1, path.read_text(encoding="utf-8"))
                for j, path in enumerate(self.paths[folder]))
        db.executemany("INSERT INTO items(rowid,t) VALUES(?,?)", rows)
        db.commit()
        self.builds += 1
        size = sum((self.root / f"{i}.db").stat().st_size for i in self.indexes)
        self.peak_bytes = max(self.peak_bytes, size)

    def close(self):
        for mapping in self.maps.values():
            mapping.close()
        for db in self.indexes.values():
            db.close()

    def adapt(self, scope):
        self.recent.append(scope)
        counts = Counter(i for group in self.recent for i in group)
        top = sorted(counts, key=lambda i: (-counts[i], i not in self.indexes, i))
        for folder in top[:CAPACITY]:
            if counts[folder] < 3 or folder in self.indexes:
                continue
            if len(self.indexes) == CAPACITY:
                victim = min(self.indexes, key=lambda i: (counts[i], i))
                self.indexes.pop(victim).close()
                (self.root / f"{victim}.db").unlink()
            self.build(folder)

    def search(self, scope, number, policy, capture=None):
        token = f"key{number:03}"
        needle = f" {token} ".encode()
        if policy in BLOOM_POLICIES:
            return self.bloom_search(scope, token.encode(), needle, policy, capture)
        matches = []
        for folder in scope:
            if policy == "lazy" and folder not in self.indexes:
                self.build(folder)
            if folder in self.indexes:
                rows = self.indexes[folder].execute(
                    "SELECT rowid FROM items WHERE items MATCH ?", (token,)
                )
                matches.extend((folder, row - 1) for row, in rows)
            else:
                docs = self.paths[folder]
                self.scanned += len(docs)
                matches.extend((folder, j) for j, path in enumerate(docs)
                               if needle in path.read_bytes())
        return matches


def run(paths, steps, policy, *, width=BLOOM_BYTES, probes=6, absent=(), captures=None):
    with TemporaryDirectory() as tmp, ExitStack() as stack:
        store = FolderIndexes(Path(tmp), paths, width=width, probes=probes)
        stack.callback(store.close)
        times = []
        start = perf_counter()
        if policy == "full":
            for i in ALL:
                store.build(i)
        elif policy == "fixed4":
            for i in range(CAPACITY):
                store.build(i)
        elif policy in BLOOM_POLICIES:
            for i in ALL:
                store.build_bloom(i, policy)
        setup = perf_counter() - start
        hits = 0
        fp_counts = []
        for scope, number in steps:
            before = perf_counter()
            previous_fp = store.false_positives
            capture = [] if captures is not None else None
            matches = store.search(scope, number, policy, capture)
            expected = [] if number in absent else [(i, number) for i in scope]
            if sorted(matches) != expected:
                raise RuntimeError(f"Incorrect results for {policy}, {scope}, {number}")
            hits += len(matches)
            if policy == "adapt4":
                store.adapt(scope)
            times.append((perf_counter() - before) * 1000)
            if captures is not None:
                captures.append(capture)
            if policy in BLOOM_POLICIES:
                fp_counts.append(store.false_positives - previous_fp)
        total = perf_counter() - start
        return dict(total_ms=total * 1000, setup_ms=setup * 1000, hits=hits,
                    search_ms=sum(times), max_ms=max(times), fp_per_query=fp_counts,
                    first_ms=setup * 1000 + times[0],
                    p95_ms=sorted(times)[ceil(0.95 * len(times)) - 1],
                    scans=store.scanned, builds=store.builds, peak_db_bytes=store.peak_bytes,
                    bloom_checks=store.bloom_checks, false_positives=store.false_positives)


def benchmark(seed, trials, percentages):
    with TemporaryDirectory() as tmp:
        paths, size, terms = make_corpus(Path(tmp), seed)
        traces = {p: trace(terms, p, seed) for p in percentages}
        order = random.Random(seed)
        runs = []
        for trial in range(1, trials + 1):
            jobs = [(p, name) for p in percentages for name in POLICIES]
            order.shuffle(jobs)
            for p, policy in jobs:
                result = run(paths, traces[p], policy)
                runs.append(dict(trial=trial, global_percent=p, policy=policy, **result))
        return dict(seed=seed, trials=trials, python=platform.python_version(),
                    sqlite=sqlite3.sqlite_version, os=platform.system(), arch=platform.machine(),
                    files=FOLDERS * FILES, corpus_bytes=size, queries_per_run=QUERIES,
                    checked_queries=len(runs) * QUERIES, runs=runs)


def display(report):
    print(f"{report['files']} files   {report['checked_queries']} queries verified   "
          f"{report['trials']} trial(s)   median times in ms")
    print("global  policy    total    setup    first      p95   peak KiB   scans   FP")
    for p in sorted({r["global_percent"] for r in report["runs"]}):
        for policy in POLICIES:
            rows = [r for r in report["runs"]
                    if r["global_percent"] == p and r["policy"] == policy]
            if not rows:  # Reports from before the sliced policy have six policies.
                continue
            total, setup, first, p95, peak, scans, fp = (
                median(r[k] for r in rows)
                for k in ("total_ms", "setup_ms", "first_ms", "p95_ms", "peak_db_bytes",
                          "scans", "false_positives")
            )
            fp_label = str(int(fp)) if policy in BLOOM_POLICIES else "-"
            print(f"{p:>4}%   {policy:<7} {total:>7.2f}  {setup:>7.2f}  "
                  f"{first:>7.2f}  {p95:>7.2f}  {peak / 1024:>9.1f}  {scans:>6.0f}  {fp_label:>3}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20261219)
    parser.add_argument("--global-percent", type=int, choices=(0, 25, 50, 75, 100),
                        nargs="+", default=[0, 100], help="Share of all-folder queries")
    parser.add_argument("--json", action="store_true", help="Write each trial to stdout")
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("--trials must be positive")
    try:
        report = benchmark(args.seed, args.trials, sorted(set(args.global_percent)))
    except sqlite3.OperationalError as exc:
        if "no such module: fts5" in str(exc).lower():
            parser.error("SQLite with FTS5 support is required")
        raise
    if args.json:
        json.dump(report, sys.stdout, indent=2)
        print()
    else:
        display(report)


if __name__ == "__main__":
    main()
