"""Text analysis shared by the rankers and the evidence selector."""

from dataclasses import dataclass
from functools import lru_cache, partial
import re
from typing import Callable
import unicodedata

WORD = re.compile(r"[^\W_]+")
HANGUL = re.compile("[가-힣]+")
# Common Han, Hangul syllables, hiragana and katakana, including supplementary Han.
CJK = re.compile(r"[ぁ-ゖァ-ヺー々가-힣㐀-䶿一-鿿豈-﫿\U00020000-\U0002ee5f\U00030000-\U000323af]+")
BREAK = re.compile(r"(?<=[.!?。！？])\s+")
CJK_BREAK = re.compile(r"(?<=[.!?])\s+|(?<=[。！？])(?![。！？])\s*")
LEGACY = ("words", "pairs", "mixed")
METHODS = (*LEGACY, "cjk", "multilingual")


def words(text):
    return WORD.findall(unicodedata.normalize("NFC", text.casefold()))


def tokens(text):
    """Byte tokens for the exact-match experiments."""
    return [word.encode() for word in words(text)]


@dataclass(frozen=True)
class Analyzer:
    """A stable name and functions that return lowercase alphanumeric terms."""

    name: str
    document: Callable[[str], list[str]]
    question: Callable[[str], list[str]] | None = None
    boundary: re.Pattern = BREAK
    runs: Callable[[str], list[str]] | None = None

    def query(self, text):
        return (self.question or self.document)(text)


def _legacy(text, *, method):
    # Preserve the original features, including the fallback for single syllables.
    result = []
    for word in words(text):
        pairs = ["b"+part[i:i+2] for part in HANGUL.findall(word)
                 for i in range(len(part)-1)] if method != "words" else []
        if method != "pairs" or not pairs:
            result.append("w"+word)
        result.extend(pairs)
    return result


def _script_runs(text, *, stem):
    """Use 'w' for a word. Keep each CJK run intact until term generation."""
    if text.isascii():
        return ["w"+stem(word) for word in words(text)]
    result = []
    for word in words(text):
        if word.isascii():
            result.append("w"+stem(word))
        elif CJK.fullmatch(word):
            result.append(word)
        else:
            start = 0
            for match in CJK.finditer(word):
                if start < match.start():
                    result.append("w"+stem(word[start:match.start()]))
                result.append(match.group())
                start = match.end()
            if start < len(word):
                result.append("w"+stem(word[start:]))
    return result


def _script_terms(text, *, query, runs):
    parts = runs(text)
    if text.isascii():
        return parts
    result = []
    for part in parts:
        if part[0] == "w":
            result.append(part)
        else:
            # For longer queries, use pairs by default. The evidence scorer
            # can also use individual character postings at a reduced weight.
            if not query or len(part) == 1:
                result.extend("u"+ch for ch in part)
            result.extend("b"+part[i:i+2] for i in range(len(part)-1))
    return result


def get_analyzer(method):
    if isinstance(method, Analyzer):
        return method
    if method in LEGACY:
        return Analyzer(method, partial(_legacy, method=method))
    if method not in ("cjk", "multilingual"):
        raise ValueError(f"unknown analyzer: {method}")
    stem = str
    if method == "multilingual":
        try:
            import snowballstemmer
        except ImportError as exc:
            raise ImportError("multilingual requires snowballstemmer from requirements-research.txt") from exc

        @lru_cache(maxsize=65536)
        def stem(word):
            if word.isascii() and word.isalpha():
                return snowballstemmer.stemmer("english").stemWord(word)
            return word

    runs = partial(_script_runs, stem=stem)
    return Analyzer(method, partial(_script_terms, query=False, runs=runs),
                    partial(_script_terms, query=True, runs=runs), CJK_BREAK, runs)


def features(text, method):
    """Compatibility entry point for the original passage experiments."""
    return get_analyzer(method).document(text)
