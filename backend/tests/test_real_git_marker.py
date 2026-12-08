"""Slice BA, task 9: the `real_git` marker, so a quick loop can leave out the tests that start real git (`python -m pytest -m "not real_git"`), and the full run before a commit still runs everything.

Every test that starts a real git already says so, in one of a few ways, by skipping itself when git is missing (`needs_git`, a module-level `pytestmark`, a `skipif` on one test). A hook in
`conftest.py` turns that sign into the marker, so none of those files changed and a new test written the usual way is marked for free. The default run is unchanged: it runs every test.
docs/superpowers/specs/2026-12-08-real-git-marker-design.md
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
from gitkit import GIT_SKIP_REASONS, mark_real_git

BACKEND = Path(__file__).resolve().parents[1]


class Item:
    """The two things the rule uses of a pytest test item: its markers, and a way to add one."""

    def __init__(self, *marks) -> None:
        self._marks = [m.mark for m in marks]
        self.added: list[str] = []

    def iter_markers(self, name=None):
        return [m for m in self._marks if name is None or m.name == name]

    def add_marker(self, marker) -> None:
        self.added.append(marker.name)


def skips(reason: str, condition: bool = False):
    return pytest.mark.skipif(condition, reason=reason)


@pytest.mark.parametrize("reason", GIT_SKIP_REASONS)
@pytest.mark.parametrize("condition", [False, True], ids=["git is here", "git is missing"])
def test_a_test_that_skips_itself_when_git_is_missing_is_marked(reason, condition):
    item = Item(skips(reason, condition))
    assert mark_real_git([item]) == 1
    assert item.added == ["real_git"]


def test_the_two_reasons_are_the_ones_the_suite_uses():
    assert set(GIT_SKIP_REASONS) == {"git is not on this machine", "git is not installed"}


@pytest.mark.parametrize(
    "marks",
    [
        (),
        (pytest.mark.parametrize("x", [1]),),
        (skips("Windows has no execute bit"),),
        (skips("GIT_NO_LAZY_FETCH needs git 2.45 or newer"),),
        (skips("node is not installed here"),),
        (pytest.mark.skip(reason="git is not on this machine"),),
    ],
    ids=["no marks", "only a parametrize", "another reason", "a git version reason", "node", "a plain skip is not a skipif"],
)
def test_a_test_that_does_not_say_it_needs_git_is_not_marked(marks):
    item = Item(*marks)
    assert mark_real_git([item]) == 0
    assert item.added == []


def test_a_skipif_with_no_reason_is_left_alone_and_does_not_crash():
    item = Item(pytest.mark.skipif(False))
    assert mark_real_git([item]) == 0 and item.added == []


def test_every_item_is_looked_at_and_only_the_git_ones_are_counted():
    items = [Item(skips("git is not on this machine")), Item(), Item(skips("git is not installed")), Item(skips("node is not installed here"))]
    assert mark_real_git(items) == 2
    assert [bool(i.added) for i in items] == [True, False, True, False]


# ---- the real collection (pytest runs of its own, collecting only, over two small probe files: three runs, once, because each costs a second of start-up) -------------------------------


FORMS, WHOLE = "tests/probes/real_git_forms.py", "tests/probes/real_git_whole_module.py"


def collected(*args: str) -> list[str]:
    """The ids of the tests a real pytest run would pick (it collects, nothing runs). `addopts` already holds one `-q`, which is what prints one id per line. `--strict-markers` makes an unregistered
    marker an error, so a missing registration in pyproject.toml fails here instead of being a quiet warning."""
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-p", "no:cacheprovider", "--strict-markers", *args], cwd=BACKEND, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return [line.strip().split("::", 1)[1] for line in done.stdout.splitlines() if "::" in line]


@pytest.fixture(scope="module")
def groups() -> dict[str, list[str]]:
    return {"all": collected(FORMS, WHOLE), "real": collected("-m", "real_git", FORMS, WHOLE), "quick": collected("-m", "not real_git", FORMS, WHOLE)}


def test_the_marker_is_registered_so_a_misspelling_is_an_error_and_not_silence(groups):
    assert groups["real"]  # `--strict-markers` was on for all three runs: an unregistered `real_git` would have failed the collection


def test_every_way_of_saying_it_needs_git_is_marked(groups):
    assert set(groups["real"]) == {
        "test_declared_with_a_decorator",
        "test_declared_with_the_other_wording",
        "test_declared_and_git_is_missing",
        "test_declared_and_parametrized[1]",
        "test_declared_and_parametrized[2]",
        "TestOneGroup::test_marked_by_its_class",
        "test_first",
        "test_second",
    }


def test_a_test_that_needs_no_git_or_another_tool_is_left_for_the_quick_loop(groups):
    assert set(groups["quick"]) == {"test_needs_no_git", "test_needs_another_tool"}


def test_every_test_is_in_exactly_one_of_the_two_groups_and_a_plain_run_still_has_all_of_them(groups):
    assert sorted(groups["real"] + groups["quick"]) == sorted(groups["all"]) and not set(groups["real"]) & set(groups["quick"])
    assert len(groups["all"]) == 10


# ---- no wording about git escapes the rule ---------------------------------------------------------------------------------------------------------


def test_every_skip_reason_in_the_suite_that_talks_about_git_is_one_the_marker_knows():
    # A new wording ("git isn't available") would leave a real-git test unmarked, silently: the quick loop would run it. This reads the suite's own files, so such a wording fails here.
    other_gates = {"GIT_NO_LAZY_FETCH needs git 2.45 or newer"}  # a version gate on a test that also says it needs git
    seen: set[str] = set()
    for path in sorted(Path(__file__).parent.glob("test_*.py")):
        text = path.read_text(encoding="utf-8", errors="replace")
        for found in re.finditer(r"skipif\(.*?reason\s*=\s*([\"'])(.*?)\1", text, re.S):
            reason = found.group(2)
            if re.search(r"\bgit\b", reason, re.I):
                seen.add(reason)
    assert seen, "the scan found nothing: the pattern no longer matches how the suite writes a skip"
    assert seen - other_gates <= set(GIT_SKIP_REASONS), seen - other_gates - set(GIT_SKIP_REASONS)
