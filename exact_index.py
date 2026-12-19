"""Small file-backed exact indexes for normalized, space-separated test corpora."""

from array import array
from collections import Counter, defaultdict
from contextlib import closing
from itertools import chain
from mmap import ACCESS_READ, mmap
import os
import sqlite3
from struct import Struct
import sys
from time import perf_counter

from indexpier_bench import set_bits

HEADER = Struct("<4sII")
OFFSET = Struct("<I")
SIZE = Struct("<H")
GAPS, BITMAP, MISSING = range(3)


def gaps(ids):
    """Positive differences from -1, encoded as unsigned base-128, low bits first."""
    out = bytearray()
    previous = -1
    for doc in ids:
        gap = doc - previous
        if gap <= 0:
            raise ValueError("document IDs must increase")
        previous = doc
        while gap >= 128:
            out.append(128 | (gap & 127))
            gap >>= 7
        out.append(gap)
    return out


def ungap(data):
    doc = -1
    gap = shift = 0
    for b in data:
        gap |= (b & 127) << shift
        if b < 128:
            if gap == 0:
                raise ValueError("zero gap")
            doc += gap
            yield doc
            gap = shift = 0
        else:
            shift += 7
    if shift:
        raise ValueError("incomplete gap")


def complement(ids, count):
    start = 0
    for doc in ids:
        yield from range(start, doc)
        start = doc + 1
    yield from range(start, count)


def encode(ids, count, adaptive=True):
    if not adaptive:
        return GAPS, gaps(ids)
    if count and len(ids) == count:
        return MISSING, b""
    # Every gap takes at least one byte. Skip encodings that cannot win.
    stride = (count + 7)//8
    if len(ids) <= stride:
        data = gaps(ids)
        if len(data) <= stride:
            return GAPS, data
    if count - len(ids) <= stride:
        data = gaps(complement(ids, count))
        if len(data) <= stride:
            return MISSING, data
    data = bytearray(stride)
    for i in ids:
        data[i // 8] |= 1 << (i % 8)
    return BITMAP, data


def decode(mode, data, count):
    if mode == GAPS:
        return list(ungap(data))
    if mode == MISSING:
        return list(complement(ungap(data), count))
    if mode == BITMAP:
        # Bound the size of the Python integers as result lists grow.
        return [j*8 + k for j in range(0, len(data), 64)
                for k in set_bits(int.from_bytes(data[j:j+64], "little"))]
    raise ValueError("unknown postings representation")


def collect(paths, labels=None):
    postings = defaultdict(lambda: array("I")) if labels is None else defaultdict(list)
    for i, path in enumerate(chain.from_iterable(paths)):
        value = i if labels is None else labels[i]
        for token in set(path.read_bytes().split()):
            postings[token].append(value)
    return postings


class PackedIndex:
    """Sorted on-disk dictionary. All term, offset and posting bytes are charged."""

    def __init__(self, root, paths, adaptive=True):
        self.path = root / "terms.idx"
        self.paths = paths
        self.adaptive = adaptive
        self.data = None
        self.stats = {}

    def build(self):
        postings = collect(self.paths)
        count = sum(map(len, self.paths))
        modes = Counter()
        offsets = bytearray()
        payload_bytes = 0
        with self.path.open("wb") as f:
            f.write(HEADER.pack(b"IPP1", count, len(postings)))
            f.seek((len(postings)+1) * OFFSET.size, 1)
            for term in sorted(postings):
                offsets += OFFSET.pack(f.tell())
                mode, packed = encode(postings[term], count, self.adaptive)
                modes[mode] += 1
                payload_bytes += len(packed)
                f.write(SIZE.pack(len(term)) + term + bytes([mode]) + packed)
            offsets += OFFSET.pack(f.tell())
            f.seek(HEADER.size)
            f.write(offsets)
        self.index_bytes = self.path.stat().st_size
        self.stats = dict(terms=len(postings), gaps=modes[GAPS], bitmap=modes[BITMAP],
                          complement=modes[MISSING], postings_bytes=payload_bytes,
                          dictionary_bytes=self.index_bytes - payload_bytes)

    def open(self):
        self.close()
        with self.path.open("rb") as source:
            self.data = mmap(source.fileno(), 0, access=ACCESS_READ)
        magic, self.count, self.terms = HEADER.unpack_from(self.data)
        if magic != b"IPP1" or self.count != sum(map(len, self.paths)):
            raise ValueError("wrong file format or document count")
        if self._offset(self.terms) != len(self.data):
            raise ValueError("wrong index length")

    def _offset(self, i):
        return OFFSET.unpack_from(self.data, HEADER.size + OFFSET.size*i)[0]

    def entries(self):
        """Read all terms and decoded IDs in dictionary order."""
        previous = None
        for i in range(self.terms):
            pos, end = self._offset(i), self._offset(i+1)
            size = SIZE.unpack_from(self.data, pos)[0]
            start = pos + SIZE.size
            mode = start + size
            if mode >= end or end > len(self.data):
                raise ValueError("invalid term extent")
            token = self.data[start:mode]
            ids = decode(self.data[mode], self.data[mode+1:end], self.count)
            if not ids or ids[-1] >= self.count or (previous is not None and token <= previous):
                raise ValueError("invalid term or document ID")
            previous = token
            yield token, ids

    def lookup(self, token):
        low, high = 0, self.terms
        data = self.data
        while low < high:
            mid = (low + high) // 2
            offset = self._offset(mid)
            size = SIZE.unpack_from(data, offset)[0]
            start = offset + SIZE.size
            word = data[start:start+size]
            if word < token:
                low = mid+1
            elif word > token:
                high = mid
            else:
                pos = start+size
                return decode(data[pos], data[pos+1:self._offset(mid+1)], self.count)
        return []

    def close(self):
        if self.data is not None:
            self.data.close()
            self.data = None


class ResidentIndex(PackedIndex):
    """Load all IPP1 postings into RAM for repeated exact searches on a fixed snapshot."""

    def load_paths(self, labels):
        """Read the source files once without writing a disk index."""
        if len(labels) != sum(map(len, self.paths)):
            raise ValueError("expected one label per document")
        self.close()
        self.index_bytes = 0
        self.by_term = collect(self.paths, labels)
        self.stats = dict(terms=len(self.by_term), resident_estimate_bytes=self._size())

    def _size(self):
        return sys.getsizeof(self.by_term) + sum(
            sys.getsizeof(t) + sys.getsizeof(ids) for t, ids in self.by_term.items())

    def open(self, labels=None):
        """Return IDs by default, or accept one immutable path label per document."""
        super().open()
        try:
            # A document can occur in many lists. Share its ID or path across those lists.
            pool = tuple(range(self.count)) if labels is None else tuple(labels)
            if len(pool) != self.count:
                raise ValueError("expected one label per document")
            by_term = {}
            for token, ids in self.entries():
                by_term[token] = tuple(map(pool.__getitem__, ids))
            self.by_term = by_term
            # A CPython object-size estimate, excluding the shared source path list.
            self.stats["resident_estimate_bytes"] = self._size()
            if labels is None:
                self.stats["resident_estimate_bytes"] += sum(map(sys.getsizeof, pool))
        finally:
            super().close()

    def lookup(self, token):
        # Return a fresh list, as the disk reader does.
        return list(self.by_term.get(token, ()))

    def close(self):
        self.by_term = None
        super().close()


class ParallelIndex:
    """Build an in-memory exact index over whitespace-separated byte tokens."""

    def __init__(self, paths, threads=4):
        try:
            import _file_native
        except ImportError as exc:
            raise ImportError("compile the optional index with python -m build_native --files") from exc
        self.native = _file_native
        self.paths = paths
        self.threads = threads
        self.data = None
        self.index_bytes = 0
        self.stats = dict(threads=threads)

    def load_paths(self, labels):
        sources = tuple(map(os.fsencode, chain.from_iterable(self.paths)))
        self.data = self.native.build(sources, tuple(labels), self.threads)

    def lookup(self, token):
        if self.data is None:
            raise RuntimeError("load the file index first")
        return self.native.lookup(self.data, token)

    def close(self):
        self.data = None


class FtsIndex:
    """One global contentless FTS5 file, with and without positional detail."""

    def __init__(self, root, paths, minimal=True, timeout=5):
        self.path = root / "terms.sqlite"
        self.paths = paths
        self.minimal = minimal
        self.db = None
        self.timeout = timeout

    def build(self):
        options = ", detail=none, columnsize=0" if self.minimal else ""
        with closing(sqlite3.connect(self.path, timeout=self.timeout)) as db:
            db.execute("CREATE VIRTUAL TABLE terms USING fts5(body, content='', "
                       f"tokenize='ascii'{options})")
            db.executemany("INSERT INTO terms(rowid, body) VALUES(?,?)",
                           ((i, path.read_text(encoding="utf-8"))
                            for i, path in enumerate(chain.from_iterable(self.paths), 1)))
            db.commit()
            original = self.path.stat().st_size
            start = perf_counter()
            db.execute("INSERT INTO terms(terms) VALUES('optimize')")
            db.commit()
            db.execute("VACUUM")
            self.stats = dict(before_compaction_bytes=original,
                              compaction_ms=(perf_counter()-start)*1000)
        self.index_bytes = self.path.stat().st_size

    def open(self):
        self.close()
        self.db = sqlite3.connect(self.path.as_uri()+"?mode=ro", uri=True, timeout=self.timeout)

    def lookup(self, token):
        literal = '"' + token.decode().replace('"', '""') + '"'
        return [rowid-1 for rowid, in self.db.execute(
            "SELECT rowid FROM terms WHERE terms MATCH ? ORDER BY rowid", (literal,))]

    def close(self):
        if self.db is not None:
            self.db.close()
            self.db = None
