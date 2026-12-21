"""Expand reviewed cases into an isolated fixture. No product imports or search labels in inputs."""

import json
import re
from hashlib import sha256
from pathlib import Path
from random import Random

from .common import SEED, load

GOLD = Path("wave2/golden.json")
BUDGETS = (500, 1000, 2000)


def design():
    files = {
        ".gitignore": "generated/\nvendor/\n",
        ".indexpierignore": "drafts/secret.md\n",
    }
    queries = []

    def add(
        group,
        q,
        spans,
        *,
        path="",
        ext="",
        exclude="",
        phrase="",
        changes=None,
        forbidden=None,
    ):
        queries.append(
            {
                "id": group
                + "-"
                + str(1 + sum(row["id"].startswith(group) for row in queries)),
                "query": q,
                "required_spans": [
                    {
                        "path": p,
                        "line_min": k,
                        "line_max": k,
                        "must_contain_substring": s,
                    }
                    for p, k, s in spans
                ],
                "forbidden_substrings": forbidden or [],
                "changes": changes or {},
                "filter_spec": {
                    "path": path,
                    "ext": ext,
                    "exclude_terms": [exclude] if exclude else [],
                    "exact_phrases": [phrase] if phrase else [],
                },
            }
        )

    for i, policy in enumerate(
        [
            "export quota",
            "archive lock",
            "backup window",
            "receipt expiry",
            "session timeout",
            "review period",
            "retention policy",
            "token rotation",
            "retry delay",
            "cache lifetime",
            "upload cap",
            "restore deadline",
        ]
    ):
        key = f"policy{i}"
        query = f"{key} {policy}"
        clause = f"{query} is {12 + i} hours by default."
        base = f"archive/{key}-00.md"
        for j in range(8 + i % 5):
            folder = "archive" if j % 2 == 0 else "templates"
            files[f"{folder}/{key}-{j:02d}.md"] = clause
        exception = f"docs/en/{key}.md"
        files[exception] = (
            f"Exception for {key} {policy} on air-gapped sites. "
            f"Allow up to {72 + i} hours after the operator signs the log."
        )
        add("S1", query, [(base, 1, clause), (exception, 1, f"{72 + i} hours")])
    for i, topic in enumerate(
        [
            "승인",
            "점검",
            "예약",
            "알림",
            "예산",
            "restoring",
            "replay",
            "retry",
            "backoff",
            "audit",
        ]
    ):
        q = f"control{i} {topic}"
        target = f"docs/ko/{i}.md" if i < 5 else f"src/control{i}.py"
        files[target] = f"# {q} current contract rev{i} enabled"
        files[f"archive/control{i}.txt"] = (q + " ") * 4 + "RETIRED"
        for p in ["generated/notes.md", "vendor/refs.md", "drafts/secret.md"]:
            files[p] = files.get(p, "") + (q + " ") * 6 + "IGNORED\n"
        add(
            "S2",
            q,
            [(target, 1, f"rev{i}")],
            path="docs/ko/" if i < 5 else "",
            ext=".py" if i >= 5 else "",
            forbidden=["IGNORED"],
        )
    for i, phrase in enumerate(
        [
            "zero-downtime rollback",
            "ERR_STALE_REVISION",
            "sync_paths",
            "파일 잠금",
            "retry budget",
            "캐시 flush",
            "read only",
            "health check",
            "schema version",
            "safe mode",
        ]
    ):
        key = f"module{i}"
        code = f"src/{key}.py"
        note = f"docs/en/{key}.md"
        files[code] = f"# {key} {phrase}\nLIMIT = {11 + i}"
        files[note] = f"{key} supports {phrase} on primary nodes."
        files[f"archive/{key}.md"] = f"{key} {phrase} legacy"
        files[f"templates/{key}.txt"] = (
            f"{key} {phrase.replace(' ', ' manual ').replace('_', 'X')}"
        )
        add(
            "S3",
            key + " " + phrase,
            [(code, 2, f"LIMIT = {11 + i}"), (note, 1, "primary nodes")],
            phrase=phrase,
            exclude="legacy",
        )
    for i, (lang, q, body) in enumerate(
        [
            (
                "ko",
                "장애가 발생하면 어떻게 복구하나요",
                "장애 복구 담당자는 백업본을 복원한다.",
            ),
            ("ko", "배포를 중단할 조건", "배포 중단 기준은 오류율 2퍼센트다."),
            ("ko", "승인자가 없는 경우", "승인자 부재 시 대리인을 지정한다."),
            ("en", "rotating signing keys", "Rotate the signing key in the console."),
            (
                "en",
                "what happens when uploads failed",
                "A failed upload restarts at the last checkpoint.",
            ),
            (
                "en",
                "how are accounts suspended",
                "Suspend an account after three notices.",
            ),
            ("zh", "怎样恢复备份文件", "恢复备份文件时先确认日期。"),
            ("zh", "如何设置访问权限", "访问权限由管理员分配。"),
            ("zh", "缓存过期时间", "默认缓存过期时间为五分钟。"),
            (
                "ja",
                "障害時の切り戻し手順",
                "障害時の切り戻しは管理画面から開始します。",
            ),
            ("ja", "接続失敗の再試行", "接続失敗の場合は再試行を三回行う。"),
            (
                "ko",
                "queue가 멈추면 worker 재시작",
                "worker 재시작 전에 queue 상태를 확인한다.",
            ),
        ]
    ):
        p = f"docs/{lang}/faq{i}.md"
        files[p] = body
        add("S4", q, [(p, 1, body)])
    for i, title in enumerate(
        [
            "롤백 예외 조건",
            "접속 시간 제한",
            "자동 복구",
            "동기화 주기",
            "장애 알림",
            "Backup vault",
            "Transfer approval",
            "Cluster drain",
            "Access audit",
            "Session renewal",
        ]
    ):
        path = f"docs/ko/section{i}.md" if i < 5 else f"docs/en/section{i}.md"
        files[path] = (
            "# Runbook\n## "
            + title
            + "\n"
            + ("Reference procedures.\n" * 30)
            + f"Ticket R{i} requires {18 + i} credits."
        )
        add("S5", f"R{i} credits", [(path, 2, title), (path, 33, f"{18 + i} credits")])
    for i in range(10):
        q = f"recovery{i} expiry"
        old, new = f"docs/en/v{i}.md", f"docs/en/final{i}.md"
        before, after = f"{q} OLD{i}", f"{q} active {200 + i}"
        files[old] = before
        if i % 5 == 0:
            change = {old: after}
            target = old
        elif i % 5 == 1:
            files[old] = after
            change = {old: None, new: after}
            target = new
        elif i % 5 in (2, 3):
            files[new] = after
            change = {old: None} if i % 5 == 2 else {".gitignore": old}
            target = new
        else:
            change = {
                old: after,
                **{f"src/store{i}-{j}.yaml": f"epoch: {j}" for j in range(4)},
            }
            target = old
        add("S6", q, [(target, 1, after)], changes=change, forbidden=[f"OLD{i}"])
    GOLD.write_text(
        json.dumps({"files": files, "queries": queries}, ensure_ascii=False, indent=2)
        + "\n"
    )


def fixture():
    spec = load(GOLD)
    rng = Random(SEED)
    files = spec["files"]
    background = [
        "deployment sync client report retry",
        "정책서 알림 설정 복구 안내",
        "手順 接続設定と監査",
        "访问日志管理说明",
        "cache_size recovery upload worker",
    ]
    for i in range(1202 - len(files)):
        j = i % 5
        p = (
            "docs/" + ("en", "ko", "ja", "zh")[j] + f"/noise{i}.md"
            if j < 4
            else f"src/noise{i}." + ("py", "cpp", "ts", "sql", "yaml")[i // 5 % 5]
        )
        files[p] = "\n".join(
            f"{background[j]} {rng.randrange(9999)}" for _ in range(32 * 10)
        )
    return files, spec["queries"]


def pins(files):
    return {p: sha256(s.encode()).hexdigest() for p, s in sorted(files.items())}


def visible(files):
    ignores = (files[".gitignore"] + "\n" + files[".indexpierignore"]).splitlines()
    return {
        p
        for p in files
        if not p.startswith(".")
        and not any(
            p == r or (r.endswith("/") and p.startswith(r)) for r in ignores if r
        )
    }


def chunks(files, paths):
    for p in sorted(paths):
        lines = files[p].splitlines()
        for i in range(0, len(lines), 32):
            yield p, i + 1, "\n".join(lines[i : i + 32])


def oracle(files, spec):
    return {
        (p, i)
        for p, i, body in chunks(files, visible(files))
        if p.startswith(spec["path"])
        and p.endswith(spec["ext"])
        and all(
            term not in re.findall(r"[^\W_]+", body.casefold())
            for term in spec["exclude_terms"]
        )
        and all(phrase in body for phrase in spec["exact_phrases"])
    }


def update(files, case):
    changes = case["changes"]
    for p, s in changes.items():
        if p == ".gitignore":
            files[p] += s + "\n"
        elif s is None:
            files.pop(p)
        else:
            files[p] = s
