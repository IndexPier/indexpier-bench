"""Precompute single-term FTS5 BM25 contributions in a sparse file-backed index."""

from array import array
from collections import Counter, defaultdict
from math import log
from mmap import ACCESS_READ, mmap
from struct import Struct
import sys

import evidence_weights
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

    def __init__(self, root, precision=64, method="pairs", *, backend="numpy", scoring="sqlite"):
        if precision not in (32, 64):
            raise ValueError("expected 32 or 64")
        if backend not in ("numpy", "native"):
            raise ValueError("expected numpy or native")
        if scoring not in ("sqlite", "evidence"):
            raise ValueError("expected sqlite or evidence")
        if scoring == "evidence" and method not in ("cjk", "multilingual"):
            raise ValueError("evidence scoring requires the built-in cjk or multilingual analyzer")
        self.native = None
        if backend == "native":
            try:
                import _impact_native
            except ImportError as exc:
                raise ImportError("compile the optional backend with python -m build_native") from exc
            self.native = _impact_native
        self.precision = precision
        self.analyzer = get_analyzer(method)
        self.scoring = scoring
        suffix = "-evidence" if scoring == "evidence" else ""
        self.key = (self.analyzer.name + (":evidence-v2" if suffix else "")).encode()
        self.adjacency = None
        self.path = root / f"contrib-{precision}{suffix}.bin"
        self.data = None
        self.offsets = {}
        self.dense_bytes = 0

    def build(self, docs):
        n = len(docs)
        if not n:
            raise ValueError("empty corpus")
        self.close()
        postings = defaultdict(lambda: array("I"))
        order = evidence_weights.WordOrder() if self.scoring == "evidence" else None
        lengths = []
        for i, doc in enumerate(docs):
            terms = self.analyzer.document(doc)
            lengths.append(len(terms))
            if order is not None:
                order.add(terms)
            for word, tf in Counter(terms).items():
                postings[word].extend((i, tf))
        avg = sum(lengths)/n or 1
        norms_by_param = {}
        with self.path.open("wb") as dest:
            # IPW1 is the recorded pairs format. Other indexes store their analyzer.
            name = self.key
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
                k1, b = 1.2, .75
                if self.scoring == "evidence":
                    idf, k1, b = evidence_weights.parameters(term, idf)
                if (k1, b) not in norms_by_param:
                    norms_by_param[k1, b] = [k1*(1-b+b*length/avg) for length in lengths]
                norms = norms_by_param[k1, b]
                scale = k1+1
                raw = term.encode()
                dest.write(TERM.pack(len(raw), df))
                dest.write(raw)
                ids = array("H" if n <= 65536 else "I")
                weights = array("d" if self.precision == 64 else "f")
                it = iter(pairs)
                for i, tf in zip(it, it):
                    ids.append(i)
                    weights.append(idf*((tf*scale)/(tf+norms[i])))
                dest.write(little_endian(ids))
                dest.write(little_endian(weights))
            if order is not None:
                dest.write(little_endian(order.packed()))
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
        if not self.n or magic not in (b"IPW1", b"IPW2") or bits != self.precision:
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
        if name != self.key:
            raise ValueError("analyzer does not match the index, rebuild it or select the original analyzer")
        for _ in range(terms):
            length, df = TERM.unpack_from(self.data, pos)
            pos += TERM.size
            if not 0 < df <= self.n or not length:
                raise ValueError("invalid term or posting count")
            term = self.data[pos:pos+length].decode()
            pos += length
            self.offsets[term] = (pos, df)
            pos += df*(self.id_bytes + bits//8)
        if self.scoring == "evidence" and self.n and pos < len(self.data):
            self.adjacency = evidence_weights.Adjacency(self.data[pos:], self.offsets, self.n)
            pos = len(self.data)
        elif self.scoring == "evidence":
            raise ValueError("missing word order")
        if pos != len(self.data) or len(self.offsets) != terms:
            raise ValueError("wrong contribution file size")
        if self.native is not None:
            self._dense_views()

    def _dense_views(self):
        """Keep a contiguous score vector for common terms. Limit extra storage to 16 MiB."""
        try:
            import numpy as np
        except ImportError:
            return
        size = self.n * (self.precision//8)
        for term, (pos, df) in self.offsets.items():
            if self.dense_bytes + size > 16*1024**2:
                break
            if 2*df < self.n:
                continue
            middle = pos + df*self.id_bytes
            end = middle + df*(self.precision//8)
            ids = np.frombuffer(self.data[pos:middle], self.id_type)
            if int(ids[-1]) >= self.n or np.any(ids[1:] <= ids[:-1]):
                raise ValueError("invalid document IDs")
            values = np.zeros(self.n, self.weight_type)
            values[ids] = np.frombuffer(self.data[middle:end], self.weight_type)
            self.offsets[term] = values.tobytes()
            self.dense_bytes += size

    def rank(self, question, k=5):
        if k <= 0:
            return []
        fast = self.native is not None and k <= 64
        if fast and self.analyzer.runs is not None and not question.isascii():
            terms = self.analyzer.runs(question)
            unique = self.native.query_terms(terms, self.adjacency is not None)
        else:
            terms = self.analyzer.query(question)
            expanded = self.adjacency and not question.isascii()
            unique = dict.fromkeys(self.adjacency.expand(terms) if expanded else terms)
        bonuses = self.adjacency.bonuses(terms) if self.adjacency else ()
        if fast:
            locations = tuple(filter(None, map(self.offsets.get, unique)))
            if bonuses:
                return self.native.rank(self.data, locations, self.n, self.precision, k,
                                        self.adjacency.records, bonuses)
            return self.native.rank(self.data, locations, self.n, self.precision, k)
        import numpy as np
        scores = np.zeros(self.n, dtype=np.float64)
        for term in unique:
            posting = self.offsets.get(term)
            if posting is None:
                continue
            if isinstance(posting, bytes):
                scores += np.frombuffer(posting, self.weight_type)
                continue
            offset, df = posting
            ids = np.frombuffer(self.data, self.id_type, df, offset)
            values = np.frombuffer(self.data, self.weight_type, df, offset+df*self.id_bytes)
            # Each posting list contains a document at most once.
            scores[ids] += values
        if bonuses:
            self.adjacency.add_scores(scores, bonuses)
        return topk(scores, k)

    def close(self):
        self.offsets.clear()
        self.dense_bytes = 0
        self.adjacency = None
        if self.data is not None:
            self.data.close()
            self.data = None
