"""Blocked, front-coded UTF-8 byte dictionaries with exact posting lists."""

from collections import Counter
from mmap import ACCESS_READ, mmap
from struct import Struct

from exact_index import BITMAP, GAPS, MISSING, OFFSET, collect, decode, encode

HEADER = Struct("<4sIII")
SINGLE = 3


def append_integer(buf, value):
    if value < 0:
        raise ValueError("nonnegative integer required")
    while value >= 128:
        buf.append(128 | (value & 127))
        value >>= 7
    buf.append(value)


def integer(data, pos):
    value = shift = 0
    while True:
        byte = data[pos]
        pos += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, pos
        shift += 7


def common_prefix(a, b):
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return i


class FrontIndex:
    """One offset per block. A singleton posting is folded into the record tag."""

    def __init__(self, root, paths, block=16):
        if block < 1:
            raise ValueError("positive block size required")
        self.block = block
        self.paths = paths
        self.path = root / "terms.front"
        self.data = None

    def build(self):
        postings = collect(self.paths)
        count = sum(map(len, self.paths))
        terms = sorted(postings)
        blocks = (len(terms)+self.block-1)//self.block
        offsets = bytearray()
        modes = Counter()
        prefixes = body = 0
        with self.path.open("wb") as f:
            f.write(HEADER.pack(b"IPD1", count, len(terms), self.block))
            f.seek((blocks+1)*OFFSET.size, 1)
            for start in range(0, len(terms), self.block):
                offsets += OFFSET.pack(f.tell())
                prev = b""
                buf = bytearray()
                for term in terms[start:start+self.block]:
                    length = common_prefix(prev, term)
                    prefixes += length
                    append_integer(buf, length)
                    append_integer(buf, len(term)-length)
                    buf.extend(term[length:])
                    prev = term
                    ids = postings[term]
                    if len(ids) == 1:
                        modes[SINGLE] += 1
                        append_integer(buf, (ids[0] << 2) | SINGLE)
                    else:
                        mode, packed = encode(ids, count)
                        modes[mode] += 1
                        append_integer(buf, (len(packed) << 2) | mode)
                        buf.extend(packed)
                        body += len(packed)
                f.write(buf)
            offsets += OFFSET.pack(f.tell())
            f.seek(HEADER.size)
            f.write(offsets)
        self.index_bytes = self.path.stat().st_size
        self.stats = dict(block=self.block, blocks=blocks, terms=len(terms),
                          singles=modes[SINGLE], gaps=modes[GAPS], bitmap=modes[BITMAP],
                          complement=modes[MISSING], prefix_bytes_saved=prefixes,
                          non_inline_postings_bytes=body, offsets_bytes=len(offsets))

    def _offset(self, i):
        return OFFSET.unpack_from(self.data, HEADER.size + i*OFFSET.size)[0]

    def open(self):
        self.close()
        with self.path.open("rb") as source:
            self.data = mmap(source.fileno(), 0, access=ACCESS_READ)
        magic, self.count, terms, self.block = HEADER.unpack_from(self.data)
        if magic != b"IPD1" or not self.block or self.count != sum(map(len, self.paths)):
            raise ValueError("wrong dictionary or document count")
        self.blocks = (terms+self.block-1)//self.block
        if self._offset(self.blocks) != len(self.data):
            raise ValueError("wrong dictionary size")

    def lookup(self, token):
        # Find the last restart term <= the needle. Prefix zero takes one byte.
        data = self.data
        low, high = 0, self.blocks
        while low < high:
            mid = (low+high)//2
            n, start = integer(data, self._offset(mid)+1)
            if data[start:start+n] <= token:
                low = mid+1
            else:
                high = mid
        if not low:
            return []
        pos, stop = self._offset(low-1), self._offset(low)
        prev = b""
        while pos < stop:
            prefix, pos = integer(data, pos)
            size, pos = integer(data, pos)
            word = prev[:prefix] + data[pos:pos+size]
            if word > token:
                return []
            tag, pos = integer(data, pos+size)
            mode, value = tag & 3, tag >> 2
            if word == token:
                if mode == SINGLE:
                    return [value]
                return decode(mode, data[pos:pos+value], self.count)
            if mode != SINGLE:
                pos += value
            prev = word
        return []

    def close(self):
        if self.data is not None:
            self.data.close()
            self.data = None
