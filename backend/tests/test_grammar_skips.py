"""Slice CP: what a test does when a tree-sitter grammar it needs is not on this computer (backend/tests/grammarkit.py).

Grammars other than Python, JavaScript and TypeScript are downloaded on first use. On a fresh computer with no internet that download fails, and about 18 language tests used to skip with
three different bare sentences, so a gate could say "passed" while the graph's languages were never tested. Now:

- a grammar that could not be DOWNLOADED is still a skip (the suite can run offline), but with one explicit reason that says what is missing and the one command that fixes it, and that reason
  is NOT on the gates tool's list of known skips, so the gate says "unclear" and names it;
- the grammar PACK itself is a package this project lists in requirements.txt, so a missing pack is a broken install: the test FAILS in plain words instead of skipping.
"""

from __future__ import annotations

import re
from pathlib import Path

import grammarkit
import pytest

from skillforge.graph import languages

TESTS = Path(__file__).resolve().parent


def test_a_grammar_that_could_not_be_loaded_skips_with_an_explicit_reason_that_names_the_grammar_and_the_fix(monkeypatch):
    monkeypatch.setattr(languages, "get_parser", lambda name: (None, "could not get the grammar (URLError: no network)"))
    with pytest.raises(pytest.skip.Exception) as caught:
        grammarkit.need("java")
    reason = str(caught.value)
    assert "java" in reason and "could not get the grammar (URLError: no network)" in reason
    assert "languages --download-all" in reason and "internet" in reason
    assert reason == grammarkit.explain("java", "could not get the grammar (URLError: no network)")


def test_every_grammar_in_the_list_is_asked_for_and_the_first_missing_one_is_named(monkeypatch):
    asked = []

    def fake(name):
        asked.append(name)
        return (None, "offline") if name == "swift" else (object(), None)

    monkeypatch.setattr(languages, "get_parser", fake)
    with pytest.raises(pytest.skip.Exception) as caught:
        grammarkit.need("lua", "swift", "go")
    assert asked == ["lua", "swift"] and "swift" in str(caught.value)


def test_a_grammar_that_loads_is_no_skip(monkeypatch):
    monkeypatch.setattr(languages, "get_parser", lambda name: (object(), None))
    assert grammarkit.need("java", "go") is None


def test_a_missing_grammar_pack_is_a_failure_in_plain_words_not_a_skip(monkeypatch):
    monkeypatch.setattr(languages, "_pack", lambda: None)
    with pytest.raises(BaseException) as caught:  # BaseException, so that a Skipped cannot slip through: the assert below demands a Failed
        grammarkit.require_pack()
    assert caught.type is pytest.fail.Exception, caught.type
    text = str(caught.value)
    assert "tree-sitter-language-pack" in text and "requirements.txt" in text and "pip install" in text
    with pytest.raises(BaseException) as again:  # `need` checks the pack first: a missing pack must never look like a missing grammar
        grammarkit.need("java")
    assert again.type is pytest.fail.Exception, again.type


def test_with_the_pack_installed_require_pack_returns_it():
    assert grammarkit.require_pack() is languages._pack()


def test_no_test_skips_for_a_grammar_in_its_own_words():
    # A test that skips with its own sentence about a grammar would hide behind a wording nobody listed; every such skip goes through grammarkit.
    offenders = []
    for path in sorted(TESTS.glob("test_*.py")):
        if path.name == Path(__file__).name:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if re.search(r"pytest\.skip\(.*grammar|skipif\(.*grammar", line):
                offenders.append(f"{path.name}:{number}")
    assert offenders == []
