"""Slice CA: guards on the docs, for the kinds of staleness the audit of 2026-12-14 found most (read-only: they open files under the repository and nothing else).

* `docs/database.md` described 5 of the 12 tables and said "Two migrations exist now" when there were 18. A new table with no paragraph in it now fails a test.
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
