"""Slice CA: two small guards on the docs, for the kinds of staleness the audit of 2026-12-14 found most (read-only: they open files under the repository and nothing else).

* `docs/database.md` described 5 of the 12 tables and said "Two migrations exist now" when there were 18. A new table with no paragraph in it now fails a test.
* `docs/trace-page.md` held a half-filled template (`{N['be_win']}`), printed as it was. No document may hold one.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = sorted([*(ROOT / "docs").glob("*.md"), ROOT / "README.md"])


def test_every_table_is_described_in_database_md():
    from skillforge.db import models, user_models, users  # noqa: F401  (importing them puts their tables on the one metadata)
    from skillforge.db.models import Base

    text = (ROOT / "docs" / "database.md").read_text(encoding="utf-8")
    missing = sorted(name for name in Base.metadata.tables if f"`{name}`" not in text)
    assert not missing, f"docs/database.md has no paragraph for these tables: {missing}"
    assert len(Base.metadata.tables) >= 12  # the guard is looking at the real tables, not at an empty metadata


def test_database_md_states_no_number_of_migrations():
    """A count of migrations is wrong with the next migration; the folder is the list."""
    text = (ROOT / "docs" / "database.md").read_text(encoding="utf-8")
    assert not re.search(r"\b(one|two|three|four|five|six|seven|eight|nine|ten|\d+) migrations? (exist|exists|are|is|so far|now)\b", text, re.IGNORECASE)


def test_no_document_holds_an_unfilled_template_placeholder():
    """`{N['be_win']}` (a number a script was to fill in) is the shape; plain braces in code samples and JSON do not match it."""
    shape = re.compile(r"\{[A-Za-z_]\w*\['\w+'\]\}")
    found = {path.name: shape.findall(path.read_text(encoding="utf-8"))[:3] for path in DOCS if shape.search(path.read_text(encoding="utf-8"))}
    assert not found, f"unfilled placeholders: {found}"
    assert len(DOCS) > 40  # the guard is reading the docs folder, not an empty glob
