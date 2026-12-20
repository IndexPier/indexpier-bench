"""Time Python extension calls on prepared queries, then verify the ordered IDs."""

from array import array
from contextlib import closing
import json
from pathlib import Path
from random import Random
import sys
from time import perf_counter_ns as now

from .run import SEED
from .worker import adapter


def prepare(name, idx, questions, depth):
    if name == "indexpier":
        # Pinned wheel only. This internal call skips the analyzer and Hit wrappers.
        index = idx.index
        requests = [index.analyzer.runs(q) for q in questions]
        rank = index._native.rank
        handle = index._index
        return requests, lambda q: rank(handle, q, depth), lambda hits: [i for i, _ in hits]
    if name != "tantivy":
        raise ValueError(name)
    tv = idx.tv
    requests = []
    for q in questions:
        terms = list(dict.fromkeys(idx.analyzer.query(q)))
        requests.append(tv.Query.boolean_query([
            (tv.Occur.Should, tv.Query.term_query(idx.schema, "body", term, "freq"))
            for term in terms]) if terms else tv.Query.empty_query())
    searcher = idx.searcher
    def search(q):
        return searcher.search(q, limit=depth, count=False)

    def resolve(results):
        return searcher.fast_field_values("id", [addr for _, addr in results.hits])

    return requests, search, resolve


def probe(base, name, trial):
    spec = json.loads((base / "inputs.json").read_bytes())
    queries = json.loads((base / "queries.json").read_bytes())
    dest = base / name
    with (dest / "hits.jsonl").open() as hits:
        expected = [[i for i, _ in json.loads(line)] for line in hits]
    if len(expected) != len(queries) or len(queries) != spec["questions"]:
        raise ValueError("missing reference rows")
    with closing(adapter(name, None, None)) as idx:
        if idx.open(dest / "index", False) != spec["documents"]:
            raise ValueError("wrong document count")
        rows, rank, ids = prepare(name, idx, queries, spec["depth"])
        order = list(range(len(rows)))
        Random(SEED + trial).shuffle(order)
        for j in range(max(4096, len(order))):
            rank(rows[order[j % len(order)]])
        times = array("Q", [0]) * len(rows)
        for j in order:
            request = rows[j]
            start = now()
            result = rank(request)
            times[j] = now() - start
            if ids(result) != expected[j]:
                raise ValueError(f"ID mismatch for {name} query {j}")
            del result
    with (dest / f"direct-{trial}.ns").open("xb") as f:
        times.tofile(f)
    print(base.name, name, trial, len(rows), sum(times), flush=True)


if __name__ == "__main__":
    probe(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]))
