"""Slice CA: guards on the docs, for the kinds of staleness the audit of 2026-12-14 found most (read-only: they open files under the repository and nothing else).

* `docs/database.md` described 5 of the 12 tables and said "Two migrations exist now" when there were 18. A new table with no paragraph in it now fails a test.
* `docs/database.md` named the migrations that rebuild a table from their comments, not their code: the sentence is now compared with the migrations read as syntax.
* `docs/trace-page.md` held a half-filled template (`{N['be_win']}`), printed as it was. No document may hold one.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = sorted([*(ROOT / "docs").rglob("*.md"), ROOT / "README.md", ROOT / "frontend" / "README.md"])  # every document, the specs and plans too

# A number a script was to fill in, in the shapes it was written in: {N['x']}, {N["x"]}, {N['a-b']}, {N['x']:,}. Plain braces in code samples and JSON do not match it.
PLACEHOLDER = re.compile(r"\{[A-Za-z_]\w*\[(['\"])[^'\"\]]+\1\][^{}\n]*\}")
CODE_SPAN = re.compile(r"`[^`\n]*`")  # a placeholder QUOTED in backticks (the audit and these records talk about it) is not an unfilled one


def unfilled(text: str) -> list[str]:
    return [m.group(0) for m in PLACEHOLDER.finditer(CODE_SPAN.sub("", text))]


def test_every_table_has_its_own_paragraph_in_database_md():
    """A paragraph starts with the table's name in backticks (a name mentioned inside another table's paragraph is not a description of it); `users` and `user_models` share one."""
    from skillforge.db import models, user_models, users  # noqa: F401  (importing them puts their tables on the one metadata)
    from skillforge.db.models import Base

    text = (ROOT / "docs" / "database.md").read_text(encoding="utf-8")
    missing = sorted(name for name in Base.metadata.tables if not re.search(rf"^`(?:\w+` and `)?{re.escape(name)}`", text, re.MULTILINE))
    assert not missing, f"docs/database.md has no paragraph for these tables: {missing}"
    assert len(Base.metadata.tables) >= 12  # the guard is looking at the real tables, not at an empty metadata


def test_database_md_names_exactly_the_migrations_that_rebuild_a_table():
    """"only `0003` and `0004` use `batch_alter_table`" is a claim about the code, and the review of slice CA found it wrong once: it named 0006, whose comments only MENTION the call.
    The migrations are read as syntax (a call, not a word), so a comment cannot make it true or false."""
    import ast

    versions = ROOT / "backend" / "skillforge" / "db" / "migrations" / "versions"
    assert versions.is_dir()
    real = sorted(
        path.name[:4]
        for path in versions.glob("*.py")
        if any(isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "batch_alter_table" for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))))
    )
    text = (ROOT / "docs" / "database.md").read_text(encoding="utf-8")
    said = re.search(r"only ((?:`\d{4}`(?:, | and )?)+) use `batch_alter_table`", text)
    assert said, "database.md no longer has the sentence that names the migrations that use batch_alter_table"
    assert sorted(re.findall(r"\d{4}", said.group(1))) == real


def test_database_md_states_no_number_of_migrations():
    """A count of migrations is wrong with the next migration; the folder is the list."""
    text = (ROOT / "docs" / "database.md").read_text(encoding="utf-8")
    assert not re.search(r"\b(one|two|three|four|five|six|seven|eight|nine|ten|\d+) migrations? (exist|exists|are|is|so far|now)\b", text, re.IGNORECASE)


def test_the_placeholder_shape_matches_every_way_it_was_written_and_nothing_else():
    for text in ["{N['be_win']}", '{N["be_win"]}', "{N['a-b']}", "{N['be_win']:,}", "backend {N['be_win']} passed / {N['web']} skipped"]:
        assert unfilled(text), text
    for text in ['{"a": 1}', "{x}", "{items[0]}", "f(x)[0]", "`{N['be_win']}` is quoted, not unfilled"]:
        assert not unfilled(text), text


def test_no_document_holds_an_unfilled_template_placeholder():
    found = {}
    for path in DOCS:  # each file is read once: this folder is synced by OneDrive and a read costs about 30 ms
        hits = unfilled(path.read_text(encoding="utf-8"))
        if hits:
            found[str(path.relative_to(ROOT))] = hits[:3]
    assert not found, f"unfilled placeholders: {found}"
    assert len(DOCS) > 150  # the guard is reading the docs folder and its sub-folders, not a short glob


def test_the_stop_a_job_doc_names_the_routes_and_the_server_sentences():
    """Slice CK (docs/stop-a-job.md): the doc names the three stop routes the API really declares and the three sentences the server writes, WORD FOR WORD. The sentences are read from the code, so
    changing one there without the doc fails here; the roadmap must link to the doc."""
    from skillforge.builder.job_stops import STOPPED_BUILD, STOPPED_RUN, STOPPED_SCAN

    doc = (ROOT / "docs" / "stop-a-job.md").read_text(encoding="utf-8")
    declared = {  # the route as the doc writes it -> the file that declares it and the decorator it uses
        "/api/builds/{id}/stop": ("builds.py", '@r.post("/builds/{sid}/stop")'),
        "/api/suggestions/{id}/stop": ("repos.py", '@r.post("/suggestions/{rid}/stop")'),
        "/api/scans/{id}/stop": ("scans.py", '@r.post("/scans/{rid}/stop")'),
    }
    for route, (file, decorator) in declared.items():
        assert route in doc, f"docs/stop-a-job.md does not name {route}"
        source = (ROOT / "backend" / "skillforge" / "api" / file).read_text(encoding="utf-8")
        assert decorator in source, f"{file} no longer declares {decorator}: the doc names a route that is gone"
    for name, sentence in (("STOPPED_BUILD", STOPPED_BUILD), ("STOPPED_RUN", STOPPED_RUN), ("STOPPED_SCAN", STOPPED_SCAN)):
        assert name in doc, f"docs/stop-a-job.md does not name {name}"
        assert sentence in doc, f"docs/stop-a-job.md does not hold the sentence of {name} word for word"
    assert "stop-a-job.md" in (ROOT / "docs" / "roadmap.md").read_text(encoding="utf-8"), "docs/roadmap.md does not link to docs/stop-a-job.md"


def test_the_web_falls_back_to_the_same_three_sentences_the_server_writes():
    """The page shows the server's own words first and these when they are missing (frontend/src/lib/stopJob.ts): the two copies must not drift apart."""
    from skillforge.builder.job_stops import STOPPED_BUILD, STOPPED_RUN, STOPPED_SCAN

    web = (ROOT / "frontend" / "src" / "lib" / "stopJob.ts").read_text(encoding="utf-8")
    for sentence in (STOPPED_BUILD, STOPPED_RUN, STOPPED_SCAN):
        assert f'"{sentence}"' in web, f"frontend/src/lib/stopJob.ts has no copy of: {sentence}"
