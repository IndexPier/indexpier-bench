"""Resident agent adapters and independent citation checks for the golden workspace."""

import json
import sqlite3
import subprocess
import tempfile
from contextlib import ExitStack

from text_analysis import get_analyzer, words

from .common import (
    BASE,
    NEW,
    ROOT,
    Path,
    core,
    digest,
    dump,
    guard,
    now,
    shuffled,
    sys,
)
from .golden import BUDGETS, chunks, fixture, oracle, pins, update

AGENTS = (BASE[:7], NEW[:7], "fts5-rg", "tantivy", "unicode61")


class Resident:
    def __init__(self, engine, folder, db):
        from indexpier import _files

        self.engine, self.folder, self.db = engine, folder, db
        self.stack = ExitStack()
        self.api = _files
        self.refresh(None)

    def refresh(self, paths):
        self.stack.close()
        if paths is None or self.engine == BASE[:7]:
            self.api.sync(self.folder, self.db)
        else:
            self.api.sync_paths(self.folder, self.db, paths)
        self.index = self.stack.enter_context(self.api.reader(self.db))

    def query(self, case, budget):
        from indexpier._context import context

        spec = case["filter_spec"]
        q = case["query"]
        if self.engine == BASE[:7]:
            return context(self.index, self.folder, q, budget)
        for phrase in spec["exact_phrases"]:
            q = q.replace(phrase, '"' + phrase + '"')
        return context(
            self.index,
            self.folder,
            q,
            budget,
            path=spec["path"] or None,
            ext=spec["ext"] or None,
            exclude=" ".join(spec["exclude_terms"]) or None,
        )

    def close(self):
        self.stack.close()


class Control:
    def __init__(self, engine, folder, db):
        self.engine, self.folder = engine, folder
        self.analyzer = get_analyzer("multilingual")
        self.cache = {}
        self.rows = []
        if engine == "tantivy":
            import tantivy as tv

            self.tv = tv
            s = tv.SchemaBuilder()
            s.add_text_field(
                "body", tokenizer_name="whitespace", index_option="position"
            )
            for field in ("path", "ext", "folder"):
                s.add_text_field(field, tokenizer_name="raw")
            s.add_unsigned_field("id", fast=True)
            db.mkdir()
            self.index = tv.Index(s.build(), path=str(db))
            self.index.register_tokenizer(
                "whitespace", tv.TextAnalyzerBuilder(tv.Tokenizer.whitespace()).build()
            )
            self.writer = self.index.writer(num_threads=1)
        else:
            self.conn = sqlite3.connect(db)
            tokenizer = "unicode61" if engine == "unicode61" else "ascii"
            self.conn.execute(
                "CREATE VIRTUAL TABLE docs USING fts5(body,path UNINDEXED,"
                "ext UNINDEXED,tokenize='" + tokenizer + "')"
            )
        self.refresh(None)

    def files(self, phrase=None):
        args = [
            "rg",
            "--no-config",
            "--no-require-git",
            "--threads",
            "1",
            "--ignore-file",
            ".indexpierignore",
            "--glob",
            "!vendor/**",
            "--glob",
            "!generated/**",
        ]
        args += ["-l", "-F", "--", phrase, "."] if phrase else ["--files"]
        result = subprocess.run(
            args, cwd=self.folder, stdout=subprocess.PIPE, text=True, check=False
        )
        if result.returncode not in (0, 1):
            raise RuntimeError("ripgrep failed")
        return {s.removeprefix("./") for s in result.stdout.splitlines()}

    def refresh(self, paths):
        if paths is None or ".gitignore" in paths:
            current = self.files()
            paths = set(self.cache) ^ current
        else:
            current = {p for p in paths if (self.folder / p).is_file()}
        for p in sorted(paths):
            if p in self.cache:
                if self.engine == "tantivy":
                    self.writer.delete_documents_by_term("path", p)
                else:
                    self.conn.execute("DELETE FROM docs WHERE path=?", (p,))
                del self.cache[p]
            if p not in current:
                continue
            self.cache[p] = (self.folder / p).read_text()
            ext = Path(p).suffix
            for _, line, body in chunks(self.cache, [p]):
                i = len(self.rows)
                self.rows.append((p, line, body))
                text = (
                    body
                    if self.engine == "unicode61"
                    else " ".join(self.analyzer.document(body))
                )
                if self.engine == "tantivy":
                    doc = self.tv.Document()
                    doc.add_text("path", p)
                    doc.add_text("folder", p.rsplit("/", 1)[0] + "/")
                    doc.add_text("ext", ext)
                    doc.add_text("body", text)
                    doc.add_unsigned("id", i)
                    self.writer.add_document(doc)
                else:
                    self.conn.execute(
                        "INSERT INTO docs(rowid,body,path,ext) VALUES(?,?,?,?)",
                        (i + 1, text, p, ext),
                    )
        if self.engine == "tantivy":
            self.writer.commit()
            self.index.reload()
            self.searcher = self.index.searcher()
        else:
            self.conn.commit()

    def retrieve(self, q, spec):
        terms = list(
            dict.fromkeys(
                words(q) if self.engine == "unicode61" else self.analyzer.query(q)
            )
        )
        if self.engine != "tantivy":
            expr = " OR ".join(f'"{s}"' for s in terms)
            args = [expr]
            sql = "SELECT rowid FROM docs WHERE docs MATCH ?"
            if spec["ext"]:
                sql += " AND ext=?"
                args.append(spec["ext"])
            if spec["path"]:
                sql += " AND path GLOB ?"
                args.append(spec["path"] + "*")
            for phrase in spec["exact_phrases"]:
                names = sorted(self.files(phrase))
                if not names:
                    return []
                sql += " AND path IN (" + ",".join("?" for _ in names) + ")"
                args.extend(names)
            return [
                i - 1
                for (i,) in self.conn.execute(sql + " ORDER BY rank LIMIT 128", args)
            ]
        tv = self.tv
        Q, O, schema = tv.Query, tv.Occur, self.index.schema
        matches = [(O.Should, Q.term_query(schema, "body", term)) for term in terms]
        parts = [(O.Must, Q.boolean_query(matches))]
        for field, name in [("folder", "path"), ("ext", "ext")]:
            if spec[name]:
                parts.append((O.Must, Q.term_query(schema, field, spec[name])))
        for phrase in spec["exact_phrases"]:
            ts = self.analyzer.document(phrase)
            parts.append(
                (
                    O.Must,
                    Q.phrase_query(schema, "body", ts)
                    if len(ts) > 1
                    else Q.term_query(schema, "body", ts[0]),
                )
            )
        for term in spec["exclude_terms"]:
            parts.append(
                (
                    O.MustNot,
                    Q.term_query(schema, "body", self.analyzer.document(term)[0]),
                )
            )
        hits = self.searcher.search(Q.boolean_query(parts), limit=128, count=False).hits
        return self.searcher.fast_field_values("id", [addr for _, addr in hits])

    def query(self, case, budget):
        from indexpier._context import _serialize
        from indexpier._files import _source

        sources = []
        spec = case["filter_spec"]
        for i in self.retrieve(case["query"], spec):
            p, line, body = self.rows[i]
            if any(t in words(body) for t in spec["exclude_terms"]):
                continue
            if any(t not in body for t in spec["exact_phrases"]):
                continue
            current = _source(self.folder, p)
            if (
                current is None
                or "\n".join(current.splitlines()[line - 1 : line + 31]) != body
            ):
                continue
            item = {
                "path": p,
                "line": line,
                "end_line": line + len(body.split("\n")) - 1,
                "text": body,
            }
            if budget.count(_serialize([*sources, item], 0)) > budget.limit:
                break
            sources.append(item)
        return _serialize(sources, 0)

    def close(self):
        if self.engine == "tantivy":
            self.writer.wait_merging_threads()
        else:
            self.conn.close()


def score(case, data, allowed, files):
    stale = violations = mismatch = 0
    retained = set()
    headings = set()
    unique = set()
    for hit in data:
        p, a, b = hit["path"], hit["line"], hit["end_line"]
        body = hit["text"]
        unique.add(body)
        live = files.get(p, "").splitlines()
        wrong = not (1 <= a <= b <= len(live)) or "\n".join(live[a - 1 : b]) != body
        for h in hit.get("headings", []):
            if (
                not 1 <= h["line"] <= len(live)
                or live[h["line"] - 1].lstrip("# ") != h["text"]
            ):
                wrong = True
        mismatch += wrong
        violations += (p, 1 + 32 * ((a - 1) // 32)) not in allowed
        old = (
            wrong
            or p not in files
            or any(term in body for term in case["forbidden_substrings"])
        )
        stale += old
        if old:
            continue
        for j, span in enumerate(case["required_spans"]):
            if span["path"] != p:
                continue
            s = span["must_contain_substring"]
            if a <= span["line_min"] <= span["line_max"] <= b and s in body:
                retained.add(j)
            if any(
                h["line"] == span["line_min"] and s in h["text"]
                for h in hit.get("headings", [])
            ):
                headings.add(j)
    return {
        "retained": len(retained),
        "required": len(case["required_spans"]),
        "with_heading": len(retained | headings),
        "stale_citations": stale,
        "filter_violations": violations,
        "mismatches": mismatch,
        "duplicates": len(data) - len(unique),
        "sources": len(data),
    }


def run_one(engine, r, workspace):
    core(engine if engine in AGENTS[:2] else NEW)
    from indexpier._context import Budget

    from .golden import visible

    files, cases = fixture()
    folder = workspace / "notes"
    for p, s in files.items():
        dest = folder / p
        dest.parent.mkdir(exist_ok=True, parents=True)
        dest.write_text(s)
    adapter = Resident if engine in AGENTS[:2] else Control
    backend = adapter(engine, folder, workspace / "db")
    budgets = {b: Budget(b) for b in BUDGETS}
    rows = []
    before = pins(files)
    assert all((folder / p).read_text() == s for p, s in files.items())
    out = {}
    for case in cases[:6]:
        backend.query(case, budgets[1000])
    for j in shuffled(range(len(cases)), r):
        case = cases[j]
        changes = case["changes"]
        if changes:
            update(files, case)
            for p, v in changes.items():
                if v is None and len(changes) == 2:
                    (folder / p).rename(folder / list(changes)[1])
                    break
                if v is None:
                    (folder / p).unlink()
                else:
                    (folder / p).write_text(files[p])
            start = now()
            backend.refresh(list(changes))
            edited = backend.query(case, budgets[1000])
            edit_ns = now() - start
            for p in changes:
                assert (
                    (folder / p).read_text() == files[p]
                    if p in files
                    else not (folder / p).exists()
                )
        allowed = oracle(files, case["filter_spec"])
        valid = {p: files[p] for p in visible(files)}
        if changes:
            response = score(case, json.loads(edited)["sources"], allowed, valid)
        depth = None
        if case["id"].startswith("S1") and engine in AGENTS[:2]:
            hits = backend.index.search(case["query"], 40)
            paths = [
                backend.index._db.execute(
                    "SELECT path FROM passages WHERE id=?", (h.document_id,)
                ).fetchone()[0]
                for h in hits
            ]
            depth = paths.index(case["required_spans"][1]["path"]) + 1
            assert 8 <= depth <= 40
        for b in shuffled(BUDGETS, r + j):
            start = now()
            output = backend.query(case, budgets[b])
            elapsed = now() - start
            count = budgets[b].count(output)
            out[case["id"] + "-" + str(b)] = json.loads(output)["sources"]
            metrics = score(case, json.loads(output)["sources"], allowed, valid)
            row = dict(
                id=case["id"],
                budget=b,
                tokens=count,
                ns=elapsed,
                budget_overflows=int(count > b),
                exception_rank=depth,
                **metrics,
            )
            if b == 1000 and changes:
                row.update(
                    edit_ns=edit_ns,
                    edit_success=response["retained"] == response["required"],
                    edit_stale=response["stale_citations"],
                    edit_mismatches=response["mismatches"],
                    edit_filter_violations=response["filter_violations"],
                    edit_budget_overflows=int(budgets[b].count(edited) > b),
                )
            rows.append(row)
    backend.close()
    dump(
        ROOT / f"ai-{engine}-{r}.json",
        {
            "rows": rows,
            "input_sha256": digest(before),
            "ranking_sha256": digest(sorted(out.items())),
        },
    )


if __name__ == "__main__":
    guard()
    if len(sys.argv) == 1:
        for r in range(3):
            for engine in shuffled(AGENTS, r):
                if not (ROOT / f"ai-{engine}-{r}.json").exists():
                    print(engine, r, flush=True)
                    subprocess.run(
                        [sys.executable, "-m", "wave2.agents", engine, str(r)],
                        check=True,
                    )
    else:
        with tempfile.TemporaryDirectory(dir=ROOT) as workspace:
            run_one(sys.argv[1], int(sys.argv[2]), Path(workspace))
