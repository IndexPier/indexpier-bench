"""Benchmark normalized Korean passage search. Read an explicit official JSON file."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import random
import re
from tempfile import TemporaryDirectory
import unicodedata

from frequency_index import FrequencyIndex
from front_index import FrontIndex
from indexpier_bench import FOLDERS
from search_bench import SYNTHETIC, compare, engine

OFFICIAL = {
    "train": "40d5115879a701751781df721d901abfa736d8db5f89000f2619433f39bf2dd2",
    "dev": "25ffeb51e6c51ec02c071b60a10188e10005c144110f0d876b26079d80a35bdf",
}
CONFIGS = ("bloom64", "frequent5", "frequency128", *SYNTHETIC)
DICTIONARIES = ("adaptive", "front4", "front16", "front64", "fts-ids")
WORD = re.compile(r"[^\W_]+")


def tokens(text):
    return [word.encode() for word in WORD.findall(unicodedata.normalize("NFC", text.casefold()))]


def official(path, split):
    data = path.read_bytes()
    if sha256(data).hexdigest() != OFFICIAL[split]:
        raise ValueError(f"input differs from the recorded KorQuAD 1.0 {split} file")
    return json.loads(data)["data"]


def select(df, question_terms, seed, per_group=60):
    rng = random.Random(seed)
    buckets = {"absent": [], "once": [], "few": [], "many": [], "top": []}
    for word in sorted(question_terms):
        f = df.get(word, 0)
        group = "absent" if f == 0 else "once" if f == 1 else "few" if f < 10 else "many"
        buckets[group].append(word)
    popular = sorted(buckets["many"], key=lambda word: (-df[word], word))
    buckets["top"], buckets["many"] = popular[:per_group], popular[per_group:]
    sizes = {name: len(terms) for name, terms in buckets.items()}
    queries = [(word, name) for name, terms in buckets.items()
               for word in rng.sample(terms, per_group)]
    rng.shuffle(queries)
    return queries, sizes


def prepare(articles, root, seed, per_group=60):
    n = sum(len(a["paragraphs"]) for a in articles)
    paths = [[] for _ in range(FOLDERS)]
    questions, df, lengths = set(), Counter(), []
    total = i = 0
    for article in articles:
        for paragraph in article["paragraphs"]:
            words = tokens(paragraph["context"])
            unique = set(words)
            df.update(unique)
            lengths.append(len(unique))
            path = root / f"{i}.txt"
            total += path.write_bytes(b" " + b" ".join(words) + b" ")
            paths[i * FOLDERS // n].append(path)
            for qa in paragraph["qas"]:
                questions.update(tokens(qa["question"]))
            i += 1
    pairs, pool = select(df, questions, seed, per_group)
    # Independent scan of the serialized text. Engines only receive paths.
    truth = {word: [] for word, _ in pairs}
    for j, path in enumerate(p for docs in paths for p in docs):
        for word in set(path.read_bytes().split()).intersection(truth):
            truth[word].append(j)
    if any(len(docs) != df[word] for word, docs in truth.items()):
        raise RuntimeError("document frequency disagrees with serialized corpus")
    lengths.sort()
    meta = dict(corpus_bytes=total, articles=len(articles), vocabulary=len(df),
                question_vocabulary=len(questions), query_pool=pool, unique_per_file=dict(
                    p50=lengths[ceil(n*.5)-1], p95=lengths[ceil(n*.95)-1], maximum=lengths[-1]),
                unicode_version=unicodedata.unidata_version, postings=sum(df.values()))
    return paths, [(word, label, truth[word]) for word, label in pairs], meta


def korean_engine(name, root, paths):
    if name.startswith("front"):
        return FrontIndex(root, paths, int(name[5:]))
    if name == "bloom64":
        return FrequencyIndex(root, paths, term_limit=0)
    if name == "frequent5":
        return FrequencyIndex(root, paths, threshold=.05)
    if name == "frequency128":
        return FrequencyIndex(root, paths, budget=128*sum(map(len, paths)))
    return engine(name, root, paths)


def bench(source, split, seed, trials, configs=CONFIGS):
    articles = official(source, split)
    with TemporaryDirectory() as tmp:
        paths, queries, meta = prepare(articles, Path(tmp), seed)
        meta.update(corpus=f"KorQuAD-1.0-{split}", input_sha256=OFFICIAL[split])
        return compare(paths, queries, configs, trials, seed, meta, korean_engine)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=tuple(OFFICIAL))
    parser.add_argument("source", type=Path)
    parser.add_argument("--seed", type=int, default=20261219)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--dictionaries", action="store_true")
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("at least one trial is required")
    configs = DICTIONARIES if args.dictionaries else CONFIGS
    print(json.dumps(bench(args.source, args.split, args.seed, args.trials, configs),
                     separators=(",", ":")))
