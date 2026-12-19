"""Post-hoc check for repeated question and passage text across article IDs."""

import argparse
import json
from pathlib import Path

from passage_rank import examples
from research_check import check, load


def verify(folder):
    data = load("reserved")
    seed = data["seed"]
    _, selected = examples(folder, "train", seed)
    all_docs, dev = examples(folder, "dev", seed)
    docs, cases = examples(folder, "reserved", seed)
    check(docs == all_docs and [q.article for q in cases] == data["article"], "wrong input order")
    prior = [*selected, *dev]
    used_text = {docs[q.target] for q in prior}
    used_questions = {q.question for q in prior}
    topics = {q.article for q in selected}
    remaining = {q.article for q in cases}
    shared = sum(q.question in used_questions for q in cases)
    check(not topics.intersection(remaining) and not shared, "selection overlap")
    duplicates = set()
    unique = []
    for i, case in enumerate(cases):
        if docs[case.target] in used_text or case.question in duplicates:
            continue
        duplicates.add(case.question)
        unique.append(i)
    result = {}
    for row in data["runs"]:
        n = sum(row["retained"][i] for i in unique)
        tokens = sum(row["input_tokens"][i] for i in unique)
        result[row["policy"]] = dict(hits=n, coverage=n/len(unique), total_tokens=tokens,
                                     mean_tokens=tokens/len(unique))
    return dict(seed=seed, selected_articles=len(topics), reserved_articles=len(remaining),
                shared_articles=len(topics.intersection(remaining)), shared_questions=shared,
                shared_context_questions=sum(docs[q.target] in used_text for q in cases),
                repeated_questions=len(cases)-len({q.question for q in cases}),
                original=len(cases), strict_subset=len(unique), results=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(verify(parser.parse_args().folder), indent=2))
