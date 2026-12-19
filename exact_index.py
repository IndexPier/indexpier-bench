"""Small file-backed exact indexes for normalized, space-separated test corpora."""

from array import array
from collections import Counter, defaultdict
from contextlib import closing
from itertools import chain
from mmap import ACCESS_READ, mmap
import sqlite3
from struct import Struct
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


def collect(paths):
    postings = defaultdict(lambda: array("I"))
    for i, path in enumerate(chain.from_iterable(paths)):
        for token in set(path.read_bytes().split()):
            postings[token].append(i)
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
