"""Questions the code already answered (slice CE, audit item 7, W2).

The model asks questions and labels each with a kind (`models.GapAsked.kind`). Some kinds are questions the repository graph can answer: where a named
thing is, and where a new test goes. Code, never the model, judges whether the graph answers one: only with exactly one candidate, and only for a question the
model labelled. A settled question is not dropped: it is listed with the fact that answered it (`models.Settled`), so a person sees what was set aside and why.
"""

from __future__ import annotations

from pathlib import PurePosixPath

# Folders of test scaffolding: files in them are used by tests, they are not where a new test goes. `graph.files.is_test_path` counts everything in a `tests/`
# folder and is left as it is (test counts, risk and coverage depend on it), so this rule is narrower and lives here.
SCAFFOLD_DIRS = frozenset({"fixtures", "mocks", "__mocks__", "testing"})
SCAFFOLD_FILES = frozenset({"conftest.py", "__init__.py"})


def holds_tests(path: str, is_test: bool) -> bool:
    """Whether a file the graph calls a test file is one a new test could be added to: not `conftest.py`, not `__init__.py`, not a file in a folder of fixtures or mocks.
    More candidates only ever keeps a question, so a doubtful file is on the safe side."""
    if not is_test:
        return False
    p = PurePosixPath(path.lower())
    return p.name not in SCAFFOLD_FILES and not any(part in SCAFFOLD_DIRS for part in p.parts[:-1])


def files_holding_tests(g) -> list[str]:
    """The paths of the graph's files that hold tests, sorted."""
    return sorted(path for path, rec in g.files.items() if holds_tests(path, rec.is_test))
