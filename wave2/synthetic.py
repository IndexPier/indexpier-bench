"""Deterministic scaling fixtures. Store raw and analyzed streams outside git."""

import sys
from collections import Counter
from hashlib import sha256
from random import Random

from reopen_bench import documents
from text_analysis import get_analyzer

from .common import ROOT, SEED, dump, guard


def mixed(n):
    import numpy as np

    rng = np.random.default_rng(SEED)
    size = min(250000, max(20000, n // 2))
    languages = [(65, 0), (25, 0xAC00), (5, 0x4E00), (5, 0x3041)]
    lang = np.repeat(np.arange(4), [n * w // 100 for w, _ in languages])
    rng.shuffle(lang)
    lengths = np.clip(np.rint(rng.lognormal(4.45, 0.60, n)), 40, 250).astype(int)
    tables = []
    for j, (weight, offset) in enumerate(languages):
        count = size * weight // 100
        p = np.arange(1, count + 1, dtype=float) ** -1.1
        # Two or three syllables per lexical item. Stay within CJK runs.
        alphabet = [1, 400, 160, 80][j]
        vocab = [
            (
                "term" + str(x)
                if not offset
                else "".join(
                    chr(offset + x // alphabet**k % alphabet)
                    for k in range(3 if j == 3 else 2)
                )
            )
            for x in range(count)
        ]
        tables.append((vocab, np.cumsum(p / p.sum())))
    for start in range(0, n, 4096):
        group = lang[start : start + 4096]
        blocks = lengths[start : start + 4096] - 1
        draws = {}
        for j, (vocab, cdf) in enumerate(tables):
            total = int(blocks[group == j].sum())
            draws[j] = iter(np.searchsorted(cdf, rng.random(total)).tolist())
        for i, (j, length) in enumerate(zip(group.tolist(), blocks.tolist()), start):
            vocab = tables[j][0]
            it = draws[j]
            yield f"# doc{i}\n" + " ".join(vocab[next(it)] for _ in range(length))


def prepare(track, n):
    target = ROOT / f"{track}-{n}"
    target.mkdir(exist_ok=True)
    analyzer = get_analyzer("multilingual")
    cache = {}
    df = Counter()
    raw = sha256()
    byte_count = words = 0
    docs = documents(n) if track == "S1" else mixed(n)
    with (target / "runs").open("wb") as run, (target / "terms").open("wb") as terms:
        for i, doc in enumerate(docs):
            data = doc.encode()
            raw.update(len(data).to_bytes(4, "little") + data)
            byte_count += len(data)
            tokens = doc.lstrip("# ").split()
            words += len(tokens)
            if track == "S2":
                df.update(t for t in set(tokens) if t.startswith("term"))
            for token in tokens:
                if token not in cache and not token.startswith("doc"):
                    cache[token] = (
                        " ".join(analyzer.runs(token)).encode(),
                        " ".join(analyzer.document(token)).encode(),
                    )
            if track == "S1":
                encoded = " ".join(analyzer.runs(doc)).encode()
                flat = encoded
            else:
                pairs = [cache[t] for t in tokens[1:]]
                prefix = b"w" + tokens[0].encode() + b" "
                encoded = prefix + b" ".join(a for a, b in pairs)
                flat = prefix + b" ".join(b for a, b in pairs)
            if i < 128:
                assert flat.decode().split() == analyzer.document(doc)
                assert encoded.decode().split() == analyzer.runs(doc)
            run.write(encoded + b"\n")
            terms.write(flat + b"\n")
    rng = Random(SEED)
    queries = [f"doc{i}" for i in rng.sample(range(n), 256)]
    if track == "S1":
        queries.extend(
            f"file{i % 64} zone{i % 1000}" for i in rng.sample(range(n), 256)
        )
        queries.extend(
            f"request zone{i % 1000} team{i % 10000} issue{(i * 331) % 8192}"
            for i in rng.sample(range(n), 256)
        )
    else:
        mids = sorted(t for t, f in df.items() if 0.01 * n <= f <= 0.033 * n)
        common = sorted(t for t, f in df.items() if 0.25 * n <= f <= 0.5 * n)
        rare = sorted(t for t, f in df.items() if f <= 10)
        print(n, len(mids), len(common), len(rare), flush=True)
        queries.extend(" ".join(rng.sample(mids, 2 + i % 2)) for i in range(256))
        queries.extend(
            " ".join([rng.choice(common), *rng.sample(rare, 3 + i % 3)])
            for i in range(256)
        )
    wanted = set(" ".join(queries).split())
    if track == "S1":
        for doc in documents(n):
            df.update(wanted.intersection(doc.split()))
    else:
        df.update(t for t in wanted if t.startswith("doc"))
    sums = [sum(df[t] for t in q.split()) for q in queries]
    assert len(queries) == 768 and max(sums[:256]) <= 10
    assert (
        min(sums[256:512]) >= 0.01 * n
        and max(sums[256:512]) <= 0.1 * n
        and min(sums[512:]) >= 0.25 * n
    )
    dump(
        target / "fixture.json",
        {
            "track": track,
            "n": n,
            "queries": queries,
            "df_sums": sums,
            "raw_corpus_bytes": byte_count,
            "mean_tokens": words / n,
            "input_sha256": raw.hexdigest(),
        },
    )


if __name__ == "__main__":
    guard()
    prepare(sys.argv[1], int(sys.argv[2]))
