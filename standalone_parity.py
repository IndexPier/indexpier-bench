"""Check ranked IDs and scores against the pre-extraction engine at 1662530."""

import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from indexpier import Index, Snapshot


def compare(old_index, corpus, name, data):
    docs, queries, _, hashes = corpus(name, data)
    k = 11 if name in ("fiqa", "arguana", "scifact") else 7
    result = dict(corpus=name, input_sha256=hashes, documents=len(docs), queries=len(queries), k=k)
    reference = json.loads((Path(__file__).parent / f"results/2026-12-19/live/index/{name}.json").read_text())
    if (hashes, len(queries), len(docs)) != (reference["input_sha256"], reference["questions"],
                                           reference["documents"]):
        raise ValueError("unexpected input")
    with TemporaryDirectory() as path, closing(old_index(path)) as before, Index(path) as after:
        def check(state):
            file = Path(path) / f"{state}.sqlite"
            after.freeze(file)
            with Snapshot(file) as reader:
                compare_queries(state, reader)

        def compare_queries(state, reader):
            digest = sha256()
            for j, question in enumerate(queries):
                expected = before.rank(question, k)
                if after.search(question, k) != expected or reader.search(question, k) != expected:
                    raise ValueError(f"{name} {state} mismatch at query {j}")
                digest.update(repr(expected).encode())
                digest.update(b"\n")
            result[state] = digest.hexdigest()

        before.build(docs, codec="zstd")
        after.open()
        check("old_database")
        after.apply({0: docs[0] + " editcheck", 1: None}, additions=["서울 東京 newentry"])
        before.open()
        check("after_edit")
        after.open()
        check("reopened")
        if result["after_edit"] != result["reopened"]:
            raise ValueError("nonrepeatable results")
        after.build(docs, codec="zstd")
        before.open()
        check("new_database")
        if result["old_database"] != result["new_database"]:
            raise ValueError("build mismatch")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path, help="built archive of 1662530")
    parser.add_argument("data", type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(args.old.resolve()))
    from live_index import LiveIndex
    from live_bench import BEIR, QA, corpus
    for name in (*QA, *BEIR):
        print(json.dumps(compare(LiveIndex, corpus, name, args.data)), flush=True)
