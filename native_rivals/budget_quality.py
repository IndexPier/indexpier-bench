"""Verify and score guest rankings on the host. Keep queries and hits local."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .budget_worker import fingerprint
from .budgets import NAMES, MODES, configuration, pack_queries

ENGINES = tuple(dict.fromkeys(configuration(mode)[0] for mode in MODES))


def digest_hits(path, n, k, count):
    ranking, timed, scores = sha256(), sha256(), sha256()
    seen = 0
    with path.open("rb") as rows:
        for line in rows:
            scores.update(line)
            data = fingerprint(json.loads(line), n, k)
            ranking.update(data)
            timed.update(sha256(data).digest())
            seen += 1
    if seen != count:
        raise ValueError("wrong number of rankings")
    return dict(ranking=ranking.hexdigest(), timed=timed.hexdigest(), scores=scores.hexdigest())


def index_info(folder):
    contents = sha256()
    size = 0
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            raise ValueError("expected plain files")
        if path.is_file():
            contents.update(path.relative_to(folder).as_posix().encode() + b"\0")
            contents.update(sha256(path.read_bytes()).digest())
            size += path.stat().st_size
    if not size:
        raise ValueError("empty index")
    return dict(disk_bytes=size, index_sha256=contents.hexdigest())


def score(inputs, indexes, audits):
    import tiktoken
    from .quality import compute
    from .run import checked_inputs

    result = {}
    enc = tiktoken.get_encoding("o200k_base")
    for name in NAMES:
        print("Scoring", name, flush=True)
        folder = indexes / name
        docs, queries, _, hashes = checked_inputs(name, inputs)
        n, count, k = len(docs), len(queries), 11 if name == "arguana" else 10
        spec = dict(documents=n, questions=count, depth=k, input_sha256=hashes)
        if spec != json.loads((folder / "inputs.json").read_bytes()):
            raise ValueError(f"wrong public input {name}")
        if queries != json.loads((folder / "queries.json").read_bytes()):
            raise ValueError("queries changed")
        del docs
        with TemporaryDirectory() as scratch:
            spec["inputs"] = pack_queries(queries, Path(scratch) / "queries")
        scores = compute(name, inputs, audits / name, enc, ENGINES)
        spec["readers"] = {}
        for engine in ENGINES:
            src = audits / name / engine
            audit = json.loads((src / "audit.json").read_bytes())
            checks = digest_hits(src / "hits.jsonl", n, k, count)
            if (audit["checked"] != count or checks["scores"] != audit["ranking_sha256"]
                    or audit["exhaustive"] != (count if engine == "pisa-maxscore" else 0)
                    or audit["different_ids"] or audit["different_floats"]):
                raise ValueError(f"unverified ranking {name}/{engine}")
            spec["readers"][engine] = dict(**checks, **index_info(folder / engine / "index"),
                                           exhaustive=audit["exhaustive"], quality=scores[engine])
        result[name] = spec
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("inputs", "indexes", "audits", "output"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    result = score(args.inputs, args.indexes, args.audits)
    with args.output.open("x") as f:
        json.dump(result, f, indent=2, allow_nan=False)
        f.write("\n")
