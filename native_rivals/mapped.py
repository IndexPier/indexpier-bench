"""Experimental read-only index for the budget experiment. Only use trusted v1 snapshots."""

from array import array
from mmap import ACCESS_READ, mmap
from struct import Struct

HEADER = Struct("<4sIII")  # magic, hash slots, start of word pairs, document count
TERM = Struct("<HHIIId")   # family + key length, word ID, counts, pair offset, pair count, weight
MAGIC = b"IPM3"
PACKED = b"IPM4"
BLOCK = 64
DIRECTORY = Struct("<II")
PARAMETERS = ((.7, .9), (.5, .9), (1.2, .75))


def hash_slot(name, mask):
    h = 2166136261
    for byte in name:
        h = ((h ^ byte) * 16777619) & 0xffffffff
    return (h ^ (h >> 16)) & mask


def features(name):
    if name.startswith(b"w"):
        return "w"
    if len(name) != 8 or name[0] != 0:
        raise ValueError("invalid character key")
    code = int.from_bytes(name, "little") >> 8
    return ("b" if code & 0xffffffff else "u") + chr(code >> 32)


def postings(name, rows, wide, lengths, average):
    from math import log
    from evidence_weights import parameters

    n = len(lengths)
    deltas = memoryview(rows).cast("I")
    freq = memoryview(wide).cast("I")
    df = len(deltas)
    if not 0 < df <= n or (wide and len(freq) != df):
        raise ValueError("invalid posting count")
    token = features(name)
    idf = max(1.e-6, log((n - df + .5) / (df + .5)))
    weight, k, b = parameters(token, idf)
    dense = df * 3 >= 2 * n
    family = 3 if dense else PARAMETERS.index((k, b))
    docids, singles = array("H"), bytearray()
    scores = array("f", [0]) * n if dense else array("f")
    last, next_single, value = -1, 0, 0
    for i, delta in enumerate(deltas):
        value = (value + delta) & 0xffffffff
        doc, tf = (value, freq[i]) if wide else (value >> 8, value & 255)
        if not last < doc < n or not 0 < tf <= lengths[doc]:
            raise ValueError("invalid posting")
        last = doc
        if tf == 1 and not dense:
            # A gap code of 255 precedes an absolute 16-bit document ID.
            gap = doc - next_single
            singles.append(min(gap, 255))
            if gap >= 255:
                singles.extend(doc.to_bytes(2, "little"))
            next_single = doc + 1
            continue
        norm = k * (1 - b + b * lengths[doc] / average)
        score = weight * ((tf * (k + 1)) / (tf + norm))
        if dense:
            scores[doc] = score
        else:
            docids.append(doc)
            scores.append(score)
    counts = (len(docids) << 16) | (df - len(docids))
    # The adjacency bonus uses the original IDF of each word.
    return family, counts, idf if token == "w" else weight, singles, docids, scores


def encode_pairs(ids, n):
    """Partitioned Elias–Fano. Subtract the block base and position before splitting."""
    if len(ids) < 32:
        return ids.tobytes()
    size = (len(ids) + BLOCK - 1) // BLOCK
    out = bytearray(size * DIRECTORY.size)
    for r in range(0, len(ids), BLOCK):
        values = [(x >> 16) * n + (x & 65535) for x in ids[r:r+BLOCK]]
        base, count = values[0], len(values)
        width = max(0, ((values[-1] - base - count + 1) // count).bit_length() - 1)
        DIRECTORY.pack_into(out, r // BLOCK * DIRECTORY.size, base, len(out))
        low, high, mask = 0, 0, (1 << width) - 1
        for i, value in enumerate(values):
            x = value - base - i
            high |= 1 << ((x >> width) + i)
            low |= (x & mask) << (width * i)
        out.append(width)
        out.extend(low.to_bytes((width * count + 7) // 8, "little"))
        out.extend(high.to_bytes((high.bit_length() + 7) // 8, "little"))
    return out


def edges(db, ordinal, adjacent, words, n, pairs, compress):
    from indexpier._snapshot import _unpack

    start = pairs.tell()
    if adjacent is None:
        blocks = (_unpack(row[0]) for row in db.execute(
            "SELECT edges FROM neighbors WHERE term=? ORDER BY boundary", (ordinal,)))
    else:
        blocks = (adjacent,)
    prior = -1
    packed = array("I")
    for block in blocks:
        value = 0
        for delta in memoryview(block).cast("Q"):
            value += delta
            doc = value & 0xffffffff
            if doc >= n or value <= prior or (value >> 32) not in words:
                raise ValueError("invalid word pair")
            prior = value
            packed.append((words[value >> 32] << 16) | doc)
    if compress:
        pairs.write(encode_pairs(packed, n))
    else:
        packed.tofile(pairs)
    return start, len(packed)


def encode(source, out, pairs, compress):
    from shutil import copyfileobj
    from indexpier._snapshot import _unpack

    # The research converter depends on the private layout of indexpier-snapshot-1.
    db = source._db
    n = len(source)
    lengths = memoryview(_unpack(db.execute("SELECT lengths FROM meta").fetchone()[0])).cast("I")
    if not 0 < n <= 65535 or len(lengths) != n or 0xffffffff in lengths:
        raise ValueError("need 1..65535 live, consecutive IDs")
    average = sum(lengths) / n or 1.
    words = {row[0]: i for i, row in enumerate(db.execute(
        "SELECT ordinal FROM terms WHERE substr(name,1,1)=x'77' ORDER BY ordinal"), 1)}
    if len(words) > 65535 or source.analyzer.name != "multilingual":
        raise ValueError("need the multilingual analyzer and at most 65535 word keys")
    terms = db.execute("SELECT COUNT(*) FROM terms").fetchone()[0]
    slots = 1 << (2 * terms).bit_length()
    if slots >= 1 << 30:
        raise ValueError("slot table too large")
    table = array("I", [0]) * slots
    out.seek(HEADER.size + slots * 4)
    # Single occurrences share a normalization factor for each family and document.
    for k, b in PARAMETERS:
        array("d", ((k + 1) / (1 + k * (1 - b + b * length / average))
                    for length in lengths)).tofile(out)
    for name, in db.execute("SELECT name FROM terms ORDER BY length(rows) DESC, name"):
        if len(name) >= 16384:
            raise ValueError("key too long")
        ordinal, rows, wide, adjacent = source._lookup(name)
        mode, counts, weight, singles, ids, values = postings(name, rows, wide, lengths, average)
        start, size = edges(db, ordinal, adjacent, words, n, pairs, compress)
        slot = hash_slot(name, slots - 1)
        while table[slot]:
            slot = (slot + 1) & (slots - 1)
        table[slot] = out.tell()
        out.write(TERM.pack(len(name) | (mode << 14), words.get(ordinal, 0),
                            counts, start, size, weight))
        out.write(name)
        out.write(singles)
        ids.tofile(out)
        values.tofile(out)
    pair_start = out.tell()
    if pair_start + pairs.tell() >= 1 << 32:
        raise ValueError("the experiment uses 32-bit offsets")
    pairs.seek(0)
    copyfileobj(pairs, out)
    out.seek(0)
    out.write(HEADER.pack(PACKED if compress else MAGIC, slots, pair_start, n))
    table.tofile(out)


def make(path, target, *, compress=False):
    import os
    import sys
    from tempfile import NamedTemporaryFile, TemporaryFile
    from indexpier import Snapshot

    if sys.byteorder != "little":
        raise ValueError("little-endian only")
    with Snapshot(path) as source, TemporaryFile(dir=target.parent) as pairs:
        with NamedTemporaryFile(dir=target.parent) as out:
            encode(source, out, pairs, compress)
            out.flush()
            os.link(out.name, target)


class Mapped:
    """This reader needs immutable local files. The benchmark never edits a mapped file."""

    def __init__(self, *, compress=False):
        self.magic = PACKED if compress else MAGIC
        from indexpier import Hit
        from indexpier._analysis import Analyzer
        from . import _mapped

        self.analyzer = Analyzer("multilingual")
        self.hit = Hit
        self.rank = _mapped.rank
        self.mapping = None
        self.n = 0

    def open(self, path):
        self.close()
        with path.open("rb") as f:
            header = f.read(HEADER.size)
            if len(header) != HEADER.size:
                raise ValueError("truncated header")
            magic, slots, pairs, n = HEADER.unpack(header)
            if (magic != self.magic or not 0 < n <= 65535 or not slots or slots & (slots - 1)
                    or not HEADER.size + 4 * slots + 24 * n <= pairs <= f.seek(0, 2)):
                raise ValueError("invalid header")
            self.mapping = mmap(f.fileno(), 0, access=ACCESS_READ)
            self.n = n

    def __len__(self):
        return self.n

    def search(self, query, limit):
        if self.mapping is None:
            raise RuntimeError("closed mapping")
        return [self.hit(*h) for h in self.rank(self.mapping, self.analyzer.runs(query), limit)]

    def close(self):
        if self.mapping is not None:
            self.mapping.close()
            self.mapping = None
            self.n = 0


if __name__ == "__main__":
    import argparse
    from hashlib import file_digest
    import json
    from pathlib import Path
    import resource
    import sys
    from time import perf_counter_ns as now

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--compress", action="store_true", help="compress runs of word pairs")
    args = parser.parse_args()
    start = now()
    make(args.snapshot, args.destination, compress=args.compress)
    elapsed = now() - start
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    with args.destination.open("rb") as blob:
        digest = file_digest(blob, "sha256").hexdigest()
    print(json.dumps(dict(conversion_ns=elapsed, rss_bytes=peak if sys.platform == "darwin" else peak * 1024,
                          bytes=args.destination.stat().st_size, sha256=digest)))
