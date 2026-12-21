"""Audit top ten against the reference and evaluate prompt policies outside timing."""

import math
from collections import Counter
from functools import lru_cache

from context_bench import PROMPTS
from impact_index import ImpactIndex
from native_rivals.quality import labels, rank_metrics
from native_rivals.run import NAMES, checked_inputs

from .common import ROOT, digest, dump, guard, load
from .fair import CONTROLS, MODES


def audit(hits, ref, counts):
    assert len(hits) == len(ref)
    for (i, score), (j, gold) in zip(hits, ref, strict=True):
        counts["hits_checked"] += 1
        if not math.isclose(score, gold, rel_tol=1e-5, abs_tol=1e-7):
            counts["score_errors"] += 1
        if i != j:
            counts["tied_ids" if score == gold else "id_errors"] += 1


def lengths(hits, header, costs):
    sizes = [header]
    for doc, _ in hits:
        sizes.append(sizes[-1] + costs(doc))
    floor = (
        (0.6 * hits[0][1] + (0.2 * hits[6][1] if len(hits) >= 7 else 0)) if hits else 0
    )
    policies = {
        "adaptive7": sum(score >= floor for _, score in hits[:7]),
        "full3": min(3, len(hits)),
        "full5": min(5, len(hits)),
    }
    for b in (500, 1000, 2000):
        policies[str(b)] = sum(value <= b for value in sizes[1:])
    return {policy: (n, sizes[n]) for policy, n in policies.items()}


def assess(name, enc):
    folder = ROOT / name
    docs, qs, cases, _ = checked_inputs(name, ROOT)
    gold = labels(name, ROOT, docs, qs, cases)
    ref = ImpactIndex(folder, 32, "multilingual", backend="native", scoring="sqlite")
    ref.build(docs)
    ref.open()
    rows = {}
    check = Counter(score_errors=0, id_errors=0, tied_ids=0)

    def line(i):
        return f"[{i} 0-{len(docs[i])}] {docs[i]}\n"

    @lru_cache(None)
    def cost(i):
        return len(enc.encode_ordinary(line(i)))

    headers = [PROMPTS[name].format(question=q) for q in qs] if cases else []
    sizes = [len(enc.encode_ordinary(h)) for h in headers]
    for mode in MODES + CONTROLS:
        counts = Counter()
        policies = {}
        results = load(folder / (mode + "-hits.json"))
        assert digest(results) == load(folder / f"{mode}-0.json")["ranking_sha256"]
        for j, (raw, (relevant, own)) in enumerate(zip(results, gold, strict=True)):
            if mode == "A0":
                audit(raw, ref.rank(qs[j], 11 if name == "arguana" else 10), check)
            hits = [(i, s) for i, s in raw if i != own][:10]
            counts.update(rank_metrics(hits, relevant))
            counts["self_removed"] += any(i == own for i, s in raw)
            counts["missing"] += sum(isinstance(i, str) for i in relevant)
            if cases and mode not in ("A1", "A2", "A3"):
                for policy, (k, tokens) in lengths(hits, sizes[j], cost).items():
                    # Every appended section begins with "[" after a newline.
                    # Check line-based caching against full prompt encodings.
                    if j % 101 == 0:
                        prompt = headers[j] + "".join(line(i) for i, _ in hits[:k])
                        assert len(enc.encode_ordinary(prompt)) == tokens
                    total = policies.setdefault(policy, Counter())
                    total["tokens"] += tokens
                    total["retained"] += any(i == cases[j].target for i, s in hits[:k])
                    total["queries"] += 1
        rows[mode] = {"scores": counts, "packets": policies}
    ref.close()
    return {"reference": check, "quality": rows}


if __name__ == "__main__":
    guard()
    import tiktoken

    for name in NAMES:
        print(name, flush=True)
        dest = ROOT / name / "quality.json"
        if not dest.exists():
            dump(dest, assess(name, tiktoken.get_encoding("o200k_base")))
