"""Questions the code already answered (slice CE, audit item 7, W2).

The model asks questions and labels each with a kind (`models.GapAsked.kind`). Some kinds are questions the repository graph can answer: where a named
thing is, and where a new test goes. Code, never the model, judges whether the graph answers one: only with exactly one candidate, and only for a question the
model labelled. A settled question is not dropped: it is listed with the fact that answered it (`models.Settled`), so a person sees what was set aside and why.
"""

from __future__ import annotations

import re
from collections.abc import Collection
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


def tidy(text: str) -> str:
    """A question as a plan made again compares it to carry an answer over: spaces tidied and capitals ignored. The same rule as `approval._tidy` (a test keeps the two equal):
    approval imports plan and plan imports this module, so it cannot be shared by import."""
    return " ".join(text.split()).casefold()


def _name(text: str) -> str:
    """A name as it can be compared: no backticks or quotes around it, no trailing pair of brackets, no capitals, one space between words."""
    t = " ".join(text.split()).strip("`'\" ")
    if t.endswith("()"):
        t = t[:-2]
    return t.strip("`'\" ").lower()


# A question the model labelled is judged only if its own words ask WHERE: a label can be wrong ("which framework" labelled as "where does the test go"), and this
# check can only ever keep a question, never settle one more. A person's question that uses none of these words is simply kept, as before this slice.
_LOCATION = re.compile(r"\b(?:files?|where|folders?|directory|directories|paths?|modules?|suites?|located|defined|placed?)\b")


def _asks_where(question: str) -> bool:
    return _LOCATION.search(question.lower()) is not None


def _spelled(question: str) -> str:
    """The question as its words can be searched for a name: one space between words, no backticks or quotes, no pair of brackets after a name, no capitals."""
    return " ".join(question.split()).replace("()", "").translate(str.maketrans("", "", "`'\"")).lower()


def _where_is(g: Gap, mentions: list[Mention]) -> str | None:
    """The fact that answers a "where is this named thing" question, or None. Exactly one resolved, unambiguous mention must match the written name: an ambiguous
    mention is never used (a question that asks WHICH of several places stays), and two different things with the same written name settle nothing."""
    wanted = _name(g.about)
    if not wanted or wanted not in _spelled(g.question):  # the question must be about the name the model says it is about
        return None
    found = {(m.kind, m.target): m for m in mentions if not m.ambiguous and m.target and _name(m.text) == wanted}
    if len(found) != 1:
        return None
    (m,) = found.values()
    return f"`{m.text}` is in `{m.file}`" + (f" (line {m.line})" if m.line else "")


def _where_the_test_goes(test_files: list[str], reach: list[Reach]) -> str | None:
    """The fact that answers "which file does the new test go in", or None: the project has one file that holds tests, or all the tests tied to the named code by
    proven links (only files that hold tests) are in one file. `tests_tied` is what `query.impact` calls resolved test dependents: a test that imports the FILE of a function
    counts, it need not call the function, so the sentence says "reaches", never "calls". Zero or several candidates settle nothing."""
    if len(test_files) == 1:
        return f"The repository has one file that holds tests: `{test_files[0]}`"
    holding = set(test_files)
    per_target = [{t for t in r.tests_tied if t in holding} for r in reach]
    if not all(per_target):  # a named target with no proven test says nothing about where ITS test goes (no target at all gives an empty union, so it is kept below)
        return None
    tied = set().union(*per_target)
    if len(tied) != 1:
        return None
    (only,) = tied
    names = " and ".join(f"`{r.target}`" for r in reach)
    return f"Every test that reaches {names} by a proven link (an import of its file, or a call) is in `{only}`"


def settle_gaps(
    gaps: list[Gap], mentions: list[Mention], reach: list[Reach], test_files: list[str], answered: Collection[str] = frozenset(),
) -> tuple[list[Gap], list[Settled]]:
    """(the questions that stay, the questions the graph answered with the fact that answered each). Only a question the model asked (`source == "model"`) and
    labelled with a kind the graph can judge is looked at; anything else, a wrong label, no match or more than one stays exactly as it was. Order is kept.
    `answered` is the earlier questions (`tidy`) a person already answered on a plan this one is made again from: such a question is never settled, so the answer is carried
    over and the code's fact never sits beside a person's own opposite answer."""
    kept: list[Gap] = []
    settled: list[Settled] = []
    for g in gaps:
        fact = None
        if g.source == "model" and tidy(g.question) not in answered and _asks_where(g.question):
            if g.kind == "where_is_code":
                fact = _where_is(g, mentions)
            elif g.kind == "where_does_the_test_go":
                fact = _where_the_test_goes(test_files, reach)
        if fact is None:
            kept.append(g)
        else:
            settled.append(Settled(question=g.question, kind=g.kind, answer=fact, blocking=g.blocking))
    return kept, settled
