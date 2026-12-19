"""Reserve exact columns for terms frequent in a systematic document sample."""

from collections import Counter
from itertools import chain
from math import ceil
from mmap import ACCESS_READ, mmap
from struct import Struct

from indexpier_bench import BLOOM_BYTES, bloom_mask, folder_prefix, set_bits, sliced_data

HEADER = Struct("<4sHBBi")
LENGTH = Struct("<H")


def sample_terms(paths, sample_size=256, threshold=0.25, limit=48):
    """Select by document frequency only. Ties have a deterministic byte order."""
    if sample_size < 1 or not 0 < threshold <= 1 or not 0 <= limit <= 255:
        raise ValueError("invalid sampling parameters")
    n = sum(map(len, paths))
    size = min(n, sample_size)
    selected = {(2*i + 1)*n // (2*size) for i in range(size)}
    counts = Counter()
    for i, path in enumerate(chain.from_iterable(paths)):
        if i in selected:
            counts.update(set(path.read_bytes().split()))
    minimum = ceil(size * threshold)
    return [token for token, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
            if count >= minimum and len(token) <= 65535][:limit]


def layout(paths, terms, budget, probes, mapping):
    stride = sum((len(docs) + 7)//8 for docs in paths)
    if not stride or not 1 <= probes <= 12 or (mapping is not None and mapping < 0):
        raise ValueError("need documents, 1-12 probes and a nonnegative mapping or None")
    words = b"".join(LENGTH.pack(len(t)) + t for t in terms)
    width = ((budget - HEADER.size - len(words)) // stride - len(terms)) // 8
    if not 1 <= width <= 65535:
        raise ValueError("budget cannot represent a valid signature width")
    return HEADER.pack(b"IPF1", width, probes, len(terms), -1 if mapping is None else mapping) + words


def decode_header(data):
    magic, width, probes, count, mapping = HEADER.unpack_from(data)
    if magic != b"IPF1" or not width or not 1 <= probes <= 12 or mapping < -1:
        raise ValueError("invalid frequency index header")
    pos, terms = HEADER.size, {}
    for i in range(count):
        size, = LENGTH.unpack_from(data, pos)
        pos += LENGTH.size
        terms[data[pos:pos+size]] = i
        pos += size
    if len(terms) != count or pos != len(data):
        raise ValueError("invalid frequency dictionary")
    return width, probes, None if mapping < 0 else mapping, terms


class FrequencyIndex:
    """Read-only after construction. File IDs and path catalogs are supplied externally."""

    def __init__(self, root, paths, mapping=None, probes=6, budget=None, threshold=0.25,
                 term_limit=48):
        self.root = root
        self.paths = paths
        self.mapping = mapping
        self.probes = probes
        self.budget = BLOOM_BYTES * sum(map(len, paths)) if budget is None else budget
        self.threshold = threshold
        self.term_limit = term_limit
        self.maps = {}
        self.index_bytes = 0

    def build(self):
        terms = (sample_terms(self.paths, threshold=self.threshold, limit=self.term_limit)
                 if self.term_limit else [])
        meta = layout(self.paths, terms, self.budget, self.probes, self.mapping)
        (self.root / "meta").write_bytes(meta)
        width, probes, mapping, dedicated = decode_header(meta)
        for folder, docs in enumerate(self.paths):
            data = sliced_data(docs, width, probes, folder_prefix(mapping, folder),
                               dedicated=dedicated)
            (self.root / f"{folder}.bits").write_bytes(data)
        self.open()

    def open(self):
        self.close()
        meta = (self.root / "meta").read_bytes()
        self.width, self.probes, self.mapping, self.dedicated = decode_header(meta)
        self.meta_bytes = self.index_bytes = len(meta)
        self.prefixes = [folder_prefix(self.mapping, i) for i in range(len(self.paths))]
        for folder, docs in enumerate(self.paths):
            path = self.root / f"{folder}.bits"
            size = path.stat().st_size
            if size != (self.width*8 + len(self.dedicated)) * ((len(docs)+7)//8):
                raise ValueError("wrong frequency index length")
            self.index_bytes += size
            if size:
                with path.open("rb") as source:
                    self.maps[folder] = mmap(source.fileno(), 0, access=ACCESS_READ)

    def candidates(self, folder, token):
        stride = (len(self.paths[folder]) + 7) // 8
        if not stride:
            return
        data = self.maps[folder]
        if token in self.dedicated:
            col = self.width*8 + self.dedicated[token]
            found = int.from_bytes(data[col*stride:(col+1)*stride], "little")
        else:
            found = -1
            for col in set_bits(bloom_mask(self.prefixes[folder] + token, self.width, self.probes)):
                found &= int.from_bytes(data[col*stride:(col+1)*stride], "little")
                if not found:
                    return
        yield from set_bits(found)

    def close(self):
        for data in self.maps.values():
            data.close()
        self.maps.clear()
