"""Questions the code already answered (slice CE, audit item 7, W2).

The model asks questions and labels each with a kind (`models.GapAsked.kind`). Some kinds are questions the repository graph can answer: where a named
thing is, and where a new test goes. Code, never the model, judges whether the graph answers one: only with exactly one candidate, and only for a question the
model labelled. A settled question is not dropped: it is listed with the fact that answered it (`models.Settled`), so a person sees what was set aside and why.
"""

from __future__ import annotations

from pathlib import PurePosixPath

from .models import Gap, Mention, Reach, Settled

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


def _name(text: str) -> str:
    """A name as it can be compared: no backticks or quotes around it, no trailing pair of brackets, no capitals, one space between words."""
    t = " ".join(text.split()).strip("`'\" ")
    if t.endswith("()"):
        t = t[:-2]
    return t.strip("`'\" ").lower()


def _where_is(g: Gap, mentions: list[Mention]) -> str | None:
    """The fact that answers a "where is this named thing" question, or None. Exactly one resolved, unambiguous mention must match the written name: an ambiguous
    mention is never used (a question that asks WHICH of several places stays), and two different things with the same written name settle nothing."""
    wanted = _name(g.about)
    if not wanted:
        return None
    found = {(m.kind, m.target): m for m in mentions if not m.ambiguous and m.target and _name(m.text) == wanted}
    if len(found) != 1:
        return None
    (m,) = found.values()
    return f"`{m.text}` is in `{m.file}`" + (f" (line {m.line})" if m.line else "")


def _where_the_test_goes(test_files: list[str], reach: list[Reach]) -> str | None:
    """The fact that answers "which file does the new test go in", or None: the project has one file that holds tests, or all the tests tied to the named code by
    proven links (only files that hold tests) are in one file. Zero or several candidates settle nothing."""
    if len(test_files) == 1:
        return f"The repository has one file that holds tests: `{test_files[0]}`"
    holding = set(test_files)
    tied = {t for r in reach for t in r.tests_tied if t in holding}
    if len(tied) != 1:
        return None
    (only,) = tied
    names = [f"`{r.target}`" for r in reach if only in r.tests_tied]
    return f"The tests that call {' and '.join(names)} by a proven link are all in `{only}`"


def settle_gaps(gaps: list[Gap], mentions: list[Mention], reach: list[Reach], test_files: list[str]) -> tuple[list[Gap], list[Settled]]:
    """(the questions that stay, the questions the graph answered with the fact that answered each). Only a question the model asked (`source == "model"`) and
    labelled with a kind the graph can judge is looked at; anything else, a wrong label, no match or more than one stays exactly as it was. Order is kept."""
    kept: list[Gap] = []
    settled: list[Settled] = []
    for g in gaps:
        fact = None
        if g.source == "model":
            if g.kind == "where_is_code":
                fact = _where_is(g, mentions)
            elif g.kind == "where_does_the_test_go":
                fact = _where_the_test_goes(test_files, reach)
        if fact is None:
            kept.append(g)
        else:
            settled.append(Settled(question=g.question, kind=g.kind, answer=fact))
    return kept, settled
