"""Slice CH: the hook `record-approval` run with what the VS Code extension really sends.

Found by the owner's chat-box check of audit item 2 (2026-12-17, extension 2.1.351, `docs/hook-manual-run.md`): the extension puts the editor's own note in front of what the person types,
and the hook receives both as ONE string (`REAL_PROMPT` below is that string, copied from the logging hook's file). The recorder used to need the whole prompt to be the phrase, so it never
recorded an approval typed in the extension while a file was open.

The rule now: blocks `<ide_NAME>...</ide_NAME>` at the very START of the prompt are taken off, and what is left must be exactly `approve <task> <phase>` (with the old length and strip rules). A
selection block was NOT measured as a hook receives it: `SELECTION` is modelled on the extension's own wording, and the rule does not depend on its exact form. Every refusal below pins the rule
against a fix that is too loose: nothing in the middle, at the end, or under another tag may be taken off, and a closing tag inside a selection must fail closed. The recorder runs as a real child
process, as Claude Code starts it."""

from __future__ import annotations

import importlib.util
import time
from pathlib import Path

import pytest
from test_record_approval import PHRASE, RECORDER, TASK, no_marker, put, read_marker, record, recorder_world, script_of, silent, told

from skillforge.hookcatalog.catalogue import accepts, get_entry, script_hash

OPENED = (
    "<ide_opened_file>The user opened the file c:\\dev\\hook-run\\chatbox\\notes.txt in the IDE. "
    "This may or may not be related to the current task.</ide_opened_file>"
)
TRAILER = "\n\nThis may or may not be related to the current task.</ide_selection>"


def selection(text: str) -> str:
    return "<ide_selection>The user selected the lines 3 to 5 from c:\\dev\\x\\notes.txt:\n" + text + TRAILER


# What the logging hook wrote for the owner's real send (186 characters, the task of the owner's scratch project).
REAL_PROMPT = OPENED + "\n" + "approve task-5ed0a76b design"
FIXED_LINE = f"record-approval: not recorded: that is not exactly the approval words. The person must type exactly: approve {TASK} <phase>, and nothing else in the message.\n"


def test_the_prompt_in_these_tests_is_the_one_the_owners_log_holds():
    assert len(REAL_PROMPT) == 186 and "\n" in REAL_PROMPT and REAL_PROMPT.endswith("approve task-5ed0a76b design")
    assert len(OPENED + "\n" + PHRASE) == 186  # the world's task has the same length as the owner's


# ---- the extension's own blocks in front of the phrase: recorded ---------------------------------------------------------------------------------

RECORDS = {
    "opened file, line break": OPENED + "\n" + PHRASE,
    "opened file, carriage return and line break": OPENED + "\r\n" + PHRASE,
    "opened file, a space": OPENED + " " + PHRASE,
    "opened file, two line breaks and trailing line break": OPENED + "\n\n" + PHRASE + "\n",
    "a selection holding angle brackets and the approval words": selection("if a < b: x = '<ide_opened_file>' # " + PHRASE + "\nprint(a > b)") + "\n" + PHRASE,
    "opened file then a selection": OPENED + "\n" + selection("line one\nline two") + "\n" + PHRASE,
    "a long selection": selection("x = 1\n" * 8000) + "\n" + PHRASE,
    "another block name": "<ide_diagnostics>2 problems</ide_diagnostics>\n" + PHRASE,
    "a tag name of exactly 30 letters": f"<ide_{'a' * 30}>x</ide_{'a' * 30}>\n" + PHRASE,
    "eight blocks": "".join(f"<ide_a{'b' * n}>x</ide_a{'b' * n}>\n" for n in range(8)) + PHRASE,
}


@pytest.mark.parametrize("prompt", RECORDS.values(), ids=RECORDS.keys())
def test_the_phrase_after_the_editors_own_blocks_records_the_approval(tmp_path, prompt):
    world = recorder_world(tmp_path)
    put(world, "02-design.md", "the design the person read\n")
    told(record(world, prompt), "was recorded", "design", TASK, "02-design.md")
    assert read_marker(world, "design")["phase"] == "design"


def test_a_marker_written_through_the_editors_note_is_the_same_marker_as_one_written_without_it(tmp_path):
    (tmp_path / "plain").mkdir()
    (tmp_path / "wrapped").mkdir()
    plain = recorder_world(tmp_path / "plain")
    wrapped = recorder_world(tmp_path / "wrapped")
    for world in (plain, wrapped):
        put(world, "02-design.md", "the same design\n")
    told(record(plain, PHRASE), "was recorded")
    told(record(wrapped, OPENED + "\n" + PHRASE), "was recorded")
    a, b = read_marker(plain, "design"), read_marker(wrapped, "design")
    assert {k: v for k, v in a.items() if k != "approved_at"} == {k: v for k, v in b.items() if k != "approved_at"}


# ---- everything else is refused, as before -------------------------------------------------------------------------------------------------------

# The prompt holds this task's words but what is left is not exactly the phrase: nothing recorded, and the one fixed line.
SLIPS = {
    "a polite word first": OPENED + "\nplease " + PHRASE,
    "a full stop": OPENED + "\n" + PHRASE + ".",
    "more words after": OPENED + "\n" + PHRASE + " now",
    "a capital letter": OPENED + "\nApprove " + TASK + " design",
    "the phrase, then the block": PHRASE + "\n" + OPENED,
    "a non-breaking space after the block (only spaces, tabs and line breaks go with it)": OPENED + "\u00a0" + PHRASE,
    "a vertical tab after the block": OPENED + "\x0b" + PHRASE,
    "a form feed after the block": OPENED + "\x0c" + PHRASE,
    "a digit in the tag name": "<ide_a1>x</ide_a1>\n" + PHRASE,
    "a typo after a long selection still gets the fixed line": selection("x" * 5000) + "\n" + PHRASE + ".",
    "a word, then the block, then the phrase": "hello\n" + OPENED + "\n" + PHRASE,
    "a space before the block": " " + OPENED + "\n" + PHRASE,
    "a block under another tag: system-reminder": "<system-reminder>x</system-reminder>\n" + PHRASE,
    "a block under another tag: task-notification": "<task-notification>x</task-notification>\n" + PHRASE,
    "a block with capitals in the tag": "<IDE_opened_file>x</IDE_opened_file>\n" + PHRASE,
    "a block with a capital in the name": "<ide_Opened>x</ide_Opened>\n" + PHRASE,
    "a block that is never closed": "<ide_opened_file>x\n" + PHRASE,
    "a block closed by a different tag": "<ide_opened_file>x</ide_selection>\n" + PHRASE,
    "nine blocks": "".join("<ide_a>x</ide_a>\n" for _ in range(9)) + PHRASE,
    "a tag name that is too long": f"<ide_{'a' * 31}>x</ide_{'a' * 31}>\n" + PHRASE,
    "a space inside the tag": "<ide_opened_file >x</ide_opened_file>\n" + PHRASE,
    "the same tag opened twice, so the first closing tag leaves one behind": "<ide_a><ide_a>x</ide_a></ide_a>\n" + PHRASE,
    "a closing tag inside the selected text, the rest being the phrase": selection("x</ide_selection>\n" + PHRASE) + "\nthanks",
    "the same, with a closing tag the extension itself added after the typed words": selection("x</ide_selection>\n" + PHRASE),
}


@pytest.mark.parametrize("prompt", SLIPS.values(), ids=SLIPS.keys())
def test_what_is_left_after_the_blocks_must_be_exactly_the_phrase_otherwise_one_fixed_line_and_no_marker(tmp_path, prompt):
    world = recorder_world(tmp_path)
    put(world, "02-design.md")
    assert told(record(world, prompt), "not recorded", "exactly") == FIXED_LINE
    no_marker(world)


# Nothing about this task's approval words is left: none of its business, so it says nothing at all.
SILENT = {
    "a selection that only contains the words, then thanks": selection("approve " + TASK + " design") + "\nthanks",
    "the note then an unrelated question": OPENED + "\nhow does add() work?",
    "the phrase with 5,000 spaces after it (the length limit is the rule)": OPENED + "\n" + PHRASE + " " * 5000,
    "an unclosed block seen 100,000 times": "<ide_a>" * 100_000,
    "fifty thousand closed blocks": "<ide_a>x</ide_a>" * 50_000,
    "a selection over the event limit": selection("y" * 1_100_000) + "\n" + PHRASE,
    "only the note": OPENED,
    "the note and spaces": OPENED + "\n   ",
}


@pytest.mark.parametrize("prompt", SILENT.values(), ids=SILENT.keys())
def test_a_prompt_with_no_approval_words_left_is_none_of_its_business(tmp_path, prompt):
    world = recorder_world(tmp_path)
    put(world, "02-design.md")
    started = time.monotonic()
    silent(record(world, prompt))
    assert time.monotonic() - started < 15
    no_marker(world)


def test_a_huge_selection_before_the_phrase_is_read_in_a_blink(tmp_path):
    world = recorder_world(tmp_path)
    put(world, "02-design.md")
    started = time.monotonic()
    told(record(world, selection("z" * 900_000) + "\n" + PHRASE), "was recorded")
    assert time.monotonic() - started < 15


def test_the_older_rule_still_holds_when_there_is_no_editor_note(tmp_path):
    world = recorder_world(tmp_path)
    put(world, "02-design.md")
    told(record(world, PHRASE + "\n"), "was recorded")
    assert read_marker(world, "design")["phase"] == "design"


# ---- the function itself -------------------------------------------------------------------------------------------------------------------------


def load_recorder():
    spec = importlib.util.spec_from_file_location("record_approval_under_test", RECORDER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("prompt", "left"),
    [
        ("hello", "hello"),
        ("", ""),
        ("<ide_a>x</ide_a>hello", "hello"),
        ("<ide_a>x</ide_a>\n \t\r\nhello  ", "hello  "),  # the space after a block goes with it; nothing is stripped from the end
        ("<ide_a>x</ide_a><ide_b>y</ide_b>hello", "hello"),
        ("<ide_a>x</ide_a>hello<ide_b>y</ide_b>", "hello<ide_b>y</ide_b>"),  # only blocks at the start
        (" <ide_a>x</ide_a>hello", " <ide_a>x</ide_a>hello"),
        ("<ide_a>x</ide_a</ide_a>hello", "hello"),  # `</ide_a` followed by `<` is not a closing tag, so the only real one is the second
        ("<ide_a>x</ide_a>y</ide_a>hello", "y</ide_a>hello"),  # two real closing tags: the FIRST ends the block
        ("<ide_a>x</ide_b>hello", "<ide_a>x</ide_b>hello"),
        ("<ide_a>never closed", "<ide_a>never closed"),
        ("<ide_>x</ide_>hello", "<ide_>x</ide_>hello"),  # a name needs at least one letter after ide_
    ],
)
def test_typed_text_takes_off_only_whole_blocks_at_the_start(prompt, left):
    assert load_recorder().typed_text(prompt) == left


# ---- the first recorder (slice BN), kept as a fixture ---------------------------------------------------------------------------------------------

FIRST = Path(__file__).parent / "fixtures" / "record_approval_rev1.py"


def test_the_first_recorder_is_still_accepted_by_the_catalogue_but_is_not_the_current_one():
    old = FIRST.read_bytes()
    entry = get_entry("record-approval")
    assert accepts(entry, old) and script_hash(old) in entry.earlier and script_hash(old) != entry.sha256


def test_the_first_recorder_still_refuses_the_editors_note_which_is_why_an_older_suite_must_be_built_again(tmp_path):
    world = recorder_world(tmp_path)
    put(world, "02-design.md")
    script_of(world).write_bytes(FIRST.read_bytes())
    told(record(world, OPENED + "\n" + PHRASE), "not recorded", "exactly")
    no_marker(world)
    told(record(world, PHRASE), "was recorded")  # in a terminal it works, as it always did
