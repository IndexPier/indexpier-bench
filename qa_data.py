"""Reproducible benchmark inputs. Answer offsets always refer to the original text."""

from hashlib import sha256
import json
from pathlib import Path
import random
from typing import NamedTuple

OFFICIAL = {
    "train": "40d5115879a701751781df721d901abfa736d8db5f89000f2619433f39bf2dd2",
    "dev": "25ffeb51e6c51ec02c071b60a10188e10005c144110f0d876b26079d80a35bdf",
}
SQUAD_DEV = "95aa6a52d5d6a735563366753ca50492a658031da74f301ac5238b03966972c9"
SPLITS = ("train", "dev", "reserved", "squad-dev", "json")


class Example(NamedTuple):
    question: str
    target: int
    answers: tuple
    article: int


def official(path, split):
    data = path.read_bytes()
    if sha256(data).hexdigest() != OFFICIAL[split]:
        raise ValueError(f"input differs from the recorded KorQuAD 1.0 {split} file")
    return json.loads(data)["data"]


def _append(articles, docs, cases, *, include_questions=True):
    for article_no, article in enumerate(articles):
        for p in article["paragraphs"]:
            ctx = p["context"]
            idx = len(docs)
            docs.append(ctx)
            if not include_questions:
                continue
            for qa in p["qas"]:
                spans = set()
                for ans in qa["answers"]:
                    start = ans["answer_start"]
                    end = start+len(ans["text"])
                    if 0 <= start < end <= len(ctx) and ctx[start:end] == ans["text"]:
                        spans.add((start, end))
                if not spans:
                    raise ValueError(f"no valid annotated answer span in passage {idx}")
                cases.append(Example(qa["question"], idx, tuple(sorted(spans)), article_no))


def load_qa(source, split, seed, sample=1200):
    """Return passages, scored questions and the digests of all input files."""
    if split not in SPLITS:
        raise ValueError(f"unknown split: {split}")
    docs, cases, hashes = [], [], {}
    if split in ("squad-dev", "json"):
        path = source / "dev-v1.1.json" if split == "squad-dev" else source
        data = path.read_bytes()
        hashes[split] = sha256(data).hexdigest()
        if split == "squad-dev" and hashes[split] != SQUAD_DEV:
            raise ValueError("input differs from the recorded SQuAD 1.1 dev file")
        try:
            _append(json.loads(data)["data"], docs, cases)
        except (KeyError, TypeError) as exc:
            raise ValueError("expected SQuAD-style data with contexts, questions and answer offsets") from exc
    else:
        # Both dev and reserved search train passages followed by dev passages.
        train = []
        hashes["train"] = OFFICIAL["train"]
        _append(official(source / "KorQuAD_v1.0_train.json", "train"), docs, train,
                include_questions=split != "dev")
        if split == "train":
            cases = random.Random(seed).sample(train, sample) if sample is not None else train
        else:
            hashes["dev"] = OFFICIAL["dev"]
            _append(official(source / "KorQuAD_v1.0_dev.json", "dev"), docs, cases)
            if split == "reserved":
                # Exclude whole articles and questions seen during selection.
                chosen = random.Random(seed).sample(train, sample)
                articles_seen = {case.article for case in chosen}
                seen = {case.question for case in chosen + cases}
                cases = [q for q in train if q.article not in articles_seen and q.question not in seen]
    if not cases:
        raise ValueError("input has no questions with annotated answers")
    return docs, cases, hashes


def examples(folder, split, seed, sample=1200):
    return load_qa(folder, split, seed, sample)[:2]


def add_input_args(parser):
    parser.add_argument("split", choices=SPLITS,
                        help="KorQuAD train, dev or reserved, SQuAD 1.1 dev, or annotated JSON")
    parser.add_argument("folder", type=Path, metavar="source",
                        help="dataset folder, or a SQuAD-style JSON file for the json split")
    parser.add_argument("--seed", type=int, default=20261219)


def default_method(split):
    return {"squad-dev": "words", "json": "cjk"}.get(split, "pairs")
