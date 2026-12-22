"""Slice CQ, task 1: one failed network read of the grammar list no longer makes every grammar look missing for as long as the server runs.

Before: `_manifest()` was cached for ever (`lru_cache`) and each language's failed download was kept for ever (`_failures`), so one blip made `get_parser("go")` say "the grammar pack has no
grammar named 'go'" (untrue) until the process was restarted. Now a failed read is asked again after `MANIFEST_RETRY_S` (60 s), a good one is kept for good, and the reason for an unreadable list
is its own. All offline: a stand-in for `tree_sitter_language_pack` and a clock the test moves.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from skillforge.graph import languages


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


try:  # the real pack's own error: it is an `Error(Exception)`, never an OSError (slice CQ review I4: a stand-in that raised OSError hid that the sentence said "something unexpected happened")
    from tree_sitter_language_pack import DownloadError as PackError
except ImportError:  # the pack is not installed: the same shape, an Exception that is not an OSError
    class PackError(Exception):  # type: ignore[no-redef]
        pass


class Pack:
    """A stand-in for tree_sitter_language_pack: the first `manifest_failures` reads of the list fail, and the first `grammar_failures` downloads of a grammar (with the pack's own error class)."""

    def __init__(self, names=("go", "java"), manifest_failures: int = 0, grammar_failures: int = 0, grammar_error: type[Exception] = PackError) -> None:
        self.names, self.manifest_failures, self.grammar_failures = list(names), manifest_failures, grammar_failures
        self.grammar_error = grammar_error
        self.manifest_reads = 0
        self.grammar_calls = 0

    def manifest_languages(self):
        self.manifest_reads += 1
        if self.manifest_reads <= self.manifest_failures:
            raise OSError("the network is down")
        return self.names

    def downloaded_languages(self):
        return []

    def get_parser(self, name):
        self.grammar_calls += 1
        if self.grammar_calls <= self.grammar_failures:
            raise self.grammar_error("the download failed")
        return object()


@pytest.fixture
def world(monkeypatch):
    """The module's memories emptied, a clock the test moves, and `world.pack(...)` to choose the stand-in pack."""
    clock = Clock()
    monkeypatch.delenv("SKILLFORGE_OFFLINE", raising=False)
    monkeypatch.setattr(languages, "_parsers", {})
    monkeypatch.setattr(languages, "_failures", {})
    monkeypatch.setattr(languages, "_manifest_read", None, raising=False)
    monkeypatch.setattr(languages, "_clock", clock, raising=False)

    def pack(**kw) -> Pack:
        made = Pack(**kw)
        monkeypatch.setattr(languages, "_pack", lambda: made)
        return made

    yield SimpleNamespace(clock=clock, pack=pack)


def test_a_failed_read_of_the_list_says_so_and_is_asked_again_after_a_minute(world):
    pack = world.pack(manifest_failures=1)
    assert languages.get_parser("go") == (None, languages.MANIFEST_UNREADABLE)
    assert "has no grammar named" not in languages.MANIFEST_UNREADABLE and pack.manifest_reads == 1
    world.clock.now += languages.MANIFEST_RETRY_S - 1  # 59 s: still inside the minute, and it does not ask again at every call
    assert languages.get_parser("go") == (None, languages.MANIFEST_UNREADABLE) and pack.manifest_reads == 1
    world.clock.now += 2  # 61 s
    parser, why = languages.get_parser("go")
    assert parser is not None and why is None and pack.manifest_reads == 2


def test_a_good_read_of_the_list_is_kept_for_good(world):
    pack = world.pack()
    assert languages._manifest() == frozenset({"go", "java"})
    world.clock.now += 86400
    assert languages._manifest() == frozenset({"go", "java"}) and pack.manifest_reads == 1


def test_a_name_the_readable_list_does_not_have_is_said_plainly(world):
    world.pack()
    assert languages.get_parser("nope") == (None, "the grammar pack has no grammar named 'nope'")


def test_a_failed_download_is_tried_again_after_a_minute(world):
    pack = world.pack(grammar_failures=1)
    parser, why = languages.get_parser("go")
    assert parser is None and why.startswith("could not get the grammar")
    world.clock.now += languages.MANIFEST_RETRY_S - 1
    assert languages.get_parser("go")[0] is None and pack.grammar_calls == 1
    world.clock.now += 2
    assert languages.get_parser("go")[0] is not None and pack.grammar_calls == 2


def test_the_languages_command_says_the_list_could_not_be_read_and_not_that_there_is_no_such_grammar(world):
    world.pack(manifest_failures=1)
    status = languages.grammar_status("go")
    assert "could not be read just now" in status and "no such grammar" not in status


def test_a_language_first_asked_in_the_middle_of_the_minute_is_not_kept_longer_than_the_list_is(world):
    """The reason "the list could not be read" belongs to the list, not to a language: a language first asked at 30 s must work at 61 s, when the list is read again."""
    pack = world.pack(manifest_failures=1)
    assert languages.get_parser("go") == (None, languages.MANIFEST_UNREADABLE)
    world.clock.now += 30
    assert languages.get_parser("java") == (None, languages.MANIFEST_UNREADABLE)
    world.clock.now += 31  # 61 s after the first read, 31 s after "java" was asked
    assert languages.get_parser("java")[0] is not None and languages.get_parser("go")[0] is not None and pack.manifest_reads == 2


def test_a_failed_download_says_what_to_do_whatever_the_error_class_is(world):
    """Slice CQ review (I4): the real pack raises its own `Error` classes, which no phrase of `what_failed` knows, so the reason was "something unexpected happened" with no next step."""
    for error in (PackError, OSError):
        world.pack(grammar_failures=1, grammar_error=error)
        languages._failures.clear()
        parser, why = languages.get_parser("go")
        assert parser is None and why.startswith("could not get the grammar")
        assert "check the network" in why and "tried again in a minute" in why and "unexpected" not in why
        languages._parsers.clear()
