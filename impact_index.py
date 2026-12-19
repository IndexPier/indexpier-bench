"""Precompute single-term FTS5 BM25 contributions in a sparse file-backed index."""

from array import array
from collections import Counter, defaultdict
from math import log
from mmap import ACCESS_READ, mmap
from struct import Struct
import sys

from text_analysis import get_analyzer

HEADER = Struct("<4sIBI")
NAME_LENGTH = Struct("<H")
TERM = Struct("<HI")


def little_endian(values):
    if sys.byteorder == "big":
        values.byteswap()
    return values.tobytes()


def topk(scores, k):
    """Include all cutoff ties, then use ascending document ID as the tiebreaker."""
    import numpy as np
    if k <= 0 or not len(scores):
        return []
    kth = np.partition(scores, len(scores)-k)[-k] if len(scores) > k else 0
    ids = np.flatnonzero(scores >= kth) if kth > 0 else np.flatnonzero(scores > 0)
    ranked = ids[np.argsort(-scores[ids], kind="stable")[:k]]
    return [(int(i), float(scores[i])) for i in ranked]


class ImpactIndex:
    """Built for a fixed corpus, with the tokenizer and single-column scoring in passage_rank."""

    def __init__(self, root, precision=64, method="pairs"):
        if precision not in (32, 64):
            raise ValueError("expected 32 or 64")
        self.precision = precision
        self.analyzer = get_analyzer(method)
        self.path = root / f"contrib-{precision}.bin"
        self.data = None
        self.offsets = {}

    def build(self, docs):
        n = len(docs)
        if not n:
            raise ValueError("empty corpus")
        postings = defaultdict(lambda: array("I"))
        lengths = []
        for i, doc in enumerate(docs):
            terms = self.analyzer.document(doc)
            lengths.append(len(terms))
            for word, tf in Counter(terms).items():
                postings[word].extend((i, tf))
        avg = sum(lengths)/n or 1
        norms = [1.2*(1-.75+.75*length/avg) for length in lengths]
        with self.path.open("wb") as dest:
            # IPW1 is the recorded pairs format. Other indexes store their analyzer.
            name = self.analyzer.name.encode()
            magic = b"IPW1" if name == b"pairs" else b"IPW2"
            dest.write(HEADER.pack(magic, n, self.precision, len(postings)))
            if magic == b"IPW2":
                dest.write(NAME_LENGTH.pack(len(name)))
                dest.write(name)
            for term, pairs in postings.items():
                df = len(pairs)//2
                idf = log((n-df+.5)/(df+.5))
                if idf <= 0:
                    idf = 1e-6
                raw = term.encode()
                dest.write(TERM.pack(len(raw), df))
                dest.write(raw)
                ids = array("H" if n <= 65536 else "I")
                weights = array("d" if self.precision == 64 else "f")
                it = iter(pairs)
                for i, tf in zip(it, it):
                    ids.append(i)
                    weights.append(idf*((tf*2.2)/(tf+norms[i])))
                dest.write(little_endian(ids))
                dest.write(little_endian(weights))
        self.index_bytes = self.path.stat().st_size

    def open(self):
        self.close()
        with self.path.open("rb") as src:
            self.data = mmap(src.fileno(), 0, access=ACCESS_READ)
        try:
            self._read_offsets()
        except Exception:
            self.close()
            raise

    def _read_offsets(self):
        magic, self.n, bits, terms = HEADER.unpack_from(self.data)
        if magic not in (b"IPW1", b"IPW2") or bits != self.precision:
            raise ValueError("wrong contribution index format")
        self.id_bytes = 2 if self.n <= 65536 else 4
        self.id_type, self.weight_type = f"<u{self.id_bytes}", f"<f{bits//8}"
        pos = HEADER.size
        name = b"pairs"
        if magic == b"IPW2":
            length, = NAME_LENGTH.unpack_from(self.data, pos)
            pos += NAME_LENGTH.size
            name = self.data[pos:pos+length]
            pos += length
        if name != self.analyzer.name.encode():
            raise ValueError("analyzer does not match the index, rebuild it or select the original analyzer")
        for _ in range(terms):
            length, df = TERM.unpack_from(self.data, pos)
            pos += TERM.size
            term = self.data[pos:pos+length].decode()
            pos += length
            self.offsets[term] = (pos, df)
            pos += df*(self.id_bytes + bits//8)
        if pos != len(self.data) or len(self.offsets) != terms:
            raise ValueError("wrong contribution file size")

    def rank(self, question, k=5):
        import numpy as np
        scores = np.zeros(self.n, dtype=np.float64)
        for term in dict.fromkeys(self.analyzer.query(question)):
            posting = self.offsets.get(term)
            if posting is None:
                continue
            offset, df = posting
            ids = np.frombuffer(self.data, self.id_type, df, offset)
            values = np.frombuffer(self.data, self.weight_type, df, offset+df*self.id_bytes)
            # Each posting list contains a document at most once.
            scores[ids] += values
        return topk(scores, k)

    def close(self):
        self.offsets.clear()
        if self.data is not None:
            self.data.close()
            self.data = None
