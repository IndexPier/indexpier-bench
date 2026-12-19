"""Text features for the optional evidence scorer. All positions refer to term order."""

from array import array
from bisect import bisect_left
from math import log


def parameters(term, idf):
    """Return weight, frequency saturation k1, and length normalization b."""
    if term[0] == "w":
        return idf**1.25, .7, .9
    if "가" <= term[1] <= "힣":
        return idf, .5, .9
    return (.5*idf if term[0] == "u" else idf), 1.2, .75


def width(size):
    return 2 if size <= 65536 else 4


class WordOrder:
    """Save dense word IDs instead of repeating their strings in a pair dictionary."""

    def __init__(self):
        self.ids = {}
        self.stream = array("I")

    def add(self, terms):
        # 0 ends a document, 1 interrupts a run of words at a script boundary.
        in_run = False
        for t in terms:
            if t[0] == "w":
                self.stream.append(self.ids.setdefault(t, len(self.ids)+2))
                in_run = True
            elif in_run:
                self.stream.append(1)
                in_run = False
        self.stream.append(0)

    def packed(self):
        return array("H", self.stream) if width(len(self.ids)+2) == 2 else self.stream


class Adjacency:
    """An ordered set of (left word, right word, doc) triples with no hash collisions."""

    def __init__(self, raw, offsets, n):
        import numpy as np
        self.n = n
        # The posting dictionary and the word stream use first occurrence order.
        words = [(t, count) for t, (_, count) in offsets.items() if t[0] == "w"]
        size = len(words)+2
        if size*size*n >= 2**64:
            raise ValueError("word pairs exceed the 64-bit key space")
        seq = np.frombuffer(raw, dtype=f"<u{width(size)}")
        if (len(seq) < n or seq[-1] != 0 or np.count_nonzero(seq == 0) != n
                or int(seq.max()) >= size):
            raise ValueError("invalid word order")
        self.vocab = {t: (i*size, i, max(1e-6, log((n-df+.5)/(df+.5))))
                      for i, (t, df) in enumerate(words, 2)}
        left, right = seq[:-1], seq[1:]
        valid = (left > 1) & (right > 1)
        docs = np.cumsum(left == 0, dtype=np.uint64)[valid]
        pairs = left[valid].astype(np.uint64)*size + right[valid]
        self.records = np.unique(pairs*n + docs)

    def bonuses(self, terms):
        """Both the analyzer's runs and its terms mark word boundaries with 'w'."""
        bonuses = {}
        prev = None
        for term in terms:
            if term[0] == "w":
                current = self.vocab.get(term)
                if current and prev:
                    key = (prev[0]+current[1])*self.n
                    bonuses[key] = .375*(prev[2]+current[2])
                prev = current
            else:
                prev = None
        return tuple(bonuses.items())

    @staticmethod
    def expand(terms):
        extra = []
        for term in terms:
            if term[0] == "b" and not ("가" <= term[1] <= "힣"):
                extra.append("u"+term[1])
                extra.append("u"+term[2])
        return terms + extra

    def add_scores(self, scores, bonuses):
        for start, weight in bonuses:
            a = bisect_left(self.records, start)
            b = bisect_left(self.records, start+self.n, lo=a)
            ids = (self.records[a:b]-start).astype("intp")
            scores[ids] += weight
