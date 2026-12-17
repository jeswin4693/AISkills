# Slice CH: the approval phrase works in the editor extension: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (Native). Steps use checkbox syntax.

**Goal:** the recorder records `approve <task> <phase>` when the editor extension puts `<ide_...>` blocks in front of it.

**Architecture:** one new function `typed_text` in `record_approval.py`, used by `phase_of` and `near_miss`; a new catalogue revision; wording changes.

**Tech stack:** Python (the recorder runs on 3.8+: no new syntax), pytest, the frontend's `suite.ts`.

**Spec:** [2026-12-17-editor-approval-design.md](../specs/2026-12-17-editor-approval-design.md)

## Global Constraints

- The recorder never blocks a prompt (exit 0), starts no program, uses no network, writes nothing but the marker; it needs Python 3.8 or newer; its helpers below the constants stay byte-identical to the guard's (a test checks the copies), so **nothing below `say()` that the guard also has may change**.
- Work on `main` (owner's standing instruction); one commit per task; push only after the owner says so.
- A test that fails first, shown failing for the right reason, before each change.

## Review Focus

1. A closing tag inside the selected text must never let the rest count as the phrase (the extension's own trailer text and the typed message follow it).
2. Text before the block, after the phrase, or under any other tag must never be taken off.
3. A very long prompt (many blocks, a huge selection, an unclosed block) must neither hang nor crash the recorder, and never blocks the prompt.
4. `near_miss` must not speak for a selection that only contains the words.
5. The older recorder must still be described by the catalogue and by a suite that carries it.

### Task 1: the recorder reads past the editor's blocks

**Files:**
- Create: `backend/tests/test_record_approval_editor.py`
- Modify: `backend/skillforge/hookcatalog/scripts/record_approval.py` (`phase_of`, `near_miss`, new `typed_text`, constants, docstring)
- Modify: `backend/skillforge/hookcatalog/catalogue.py` (the `record-approval` entry: `sha256`, `revision=2`, `earlier`, one summary clause)
- Modify: `backend/tests/test_enforce_catalogue.py` (line 85: the recorder is revision 2 and the first one is still described)

**Interfaces:**
- Produces: `typed_text(prompt: str) -> str` (what is left of the prompt: blocks taken off from its first character, nothing stripped from the ends), constants `MAX_EDITOR_BLOCKS = 8`, `EDITOR_TAG = re.compile(r"ide_[a-z_]{1,30}")`. `MAX_PROMPT` (400) now bounds what is left after the blocks are taken off, as it bounded the whole prompt before (the existing test that the phrase plus 5,000 spaces stays refused must keep passing).

- [ ] **Step 1: write the failing tests** in `test_record_approval_editor.py`, importing `recorder_world, record, told, silent, said, read_marker, no_marker, put, PHRASE, TASK` from `test_record_approval`:
  - `test_the_phrase_after_the_opened_file_note_of_the_extension_records_a_marker`: the exact 186-character string from the owner's log with the task of the test world (`<ide_opened_file>The user opened the file c:\dev\hook-run\chatbox\notes.txt in the IDE. This may or may not be related to the current task.</ide_opened_file>\n` + PHRASE) writes the marker for `02-design.md`.
  - a selection block (several lines, with `<`, `>` and the words `approve <task> design` inside) then the phrase records; an opened-file block plus a selection block then the phrase records; a 50,000-character selection records.
  - refusals (each: no marker; the typed-words-with-a-slip cases say the fixed near-miss line, the others are silent): block + `please approve <task> design`, block + `approve <task> design.`, block + phrase + ` now`, phrase then block, `hello` then block then phrase, `<system-reminder>...</system-reminder>\n` + phrase, `<task-notification>...</task-notification>\n` + phrase, `<IDE_opened_file>..</IDE_opened_file>\n` + phrase, `<ide_opened_file>` unclosed + phrase, nine blocks + phrase.
  - hostile closing tag: a selection block whose selected text is `x</ide_selection>\napprove <task> design`, then the extension's trailer and its real closing tag, then the typed message `thanks`: no marker, silent.
  - a block that holds the words, then a typed `thanks`: silent (no near-miss line); a block then `Approve <task> design` (capital): the near-miss line.
  - a prompt of 400,000 `<ide_a>` repeated with no closing tag, and a 900,000-character selection then the phrase: each finishes in under 5 seconds with exit 0.
- [ ] **Step 2: run** `python -m pytest tests/test_record_approval_editor.py -p no:cacheprovider -q`. Expected: the "records" tests FAIL (no marker), the refusal tests pass (they are already refused: say so in the ledger; they pin the rule against a too-loose fix).
- [ ] **Step 3: implement** `typed_text` and use it in `phase_of` (the length check and the strip then apply to what it returns) and in `near_miss`. Update the docstring (lines 3 to 7 and 14 to 16 say "the whole text typed"). Keep the printed refusal line as it is.
- [ ] **Step 4: run** the new file again, then `tests/test_record_approval.py tests/test_enforce_catalogue.py tests/test_hook_catalogue.py`. Expected: the new file passes; the pinned-hash test fails (the script changed).
- [ ] **Step 5: update the catalogue entry** (hash from `script_hash`, `revision=2`, `earlier=frozenset({"795f76f9699d2c517f4cfe7e191c0291908c64cd8f5c5098fdff5bc8897d13c9"})`, a clause in `summary`) and the assertion in `test_enforce_catalogue.py`. Expected: those files pass.
- [ ] **Step 6: deliberate breaks**, one at a time, each must fail a test: take off blocks anywhere, not only at the start; accept any tag name; no cap on blocks; use the last closing tag; strip the end; make `near_miss` read the raw prompt; drop the `MAX_PROMPT` check on what is left.
- [ ] **Step 7: commit.**

### Task 2: the wording

**Files:** `backend/skillforge/conductor/suite.py` (README approvals text, about line 303), `frontend/src/lib/suite.ts` (`RECORDER_NOTE` and the line above it), `docs/approval-marker.md`, `docs/hook-catalogue.md`, new `docs/editor-approval.md`, `docs/hook-manual-run.md`, `docs/roadmap.md`, the audit row.

- [ ] **Step 1:** change the README and page wording to "what you type is exactly ... (the lines your editor puts in front of your message, such as the open file, are ignored)"; run the tests that cover them (`tests/test_suite_approvals.py`, `tests/test_suite_save.py`, and the web unit tests for `suite.ts`); if one pins the old words, change it with the wording and say so.
- [ ] **Step 2:** write `docs/editor-approval.md` (what, why, the measured string, the rule, the limits, tests, breaks, results) and link it from the roadmap and `approval-marker.md`; correct the "whole prompt" sentences in the docs.
- [ ] **Step 3: commit.**

### Task 3: prove it

- [ ] **Step 1:** a real `claude -p` run with the extension's own engine and the owner's exact string as the prompt, against the chat-box scratch project: the marker is written.
- [ ] **Step 2:** `python scripts\gates.py --live` with the real exit code read from the log (never through `tee`), all gates ran and passed.
- [ ] **Step 3:** one fresh whole-branch review on the most capable model, told to attack Review Focus; fix Critical and Important findings test-first.
- [ ] **Step 4:** the owner repeats the 5-minute chat-box check (a file open, a selection, no file open); record the result in `docs/editor-approval.md` and `docs/hook-manual-run.md`; close audit item 2.
- [ ] **Step 5:** ask the owner before pushing; then `GIT_TERMINAL_PROMPT=0 timeout 280 git push origin main` and `git fetch` to confirm.
