# The Runner on real code (slice AT) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline: the owner chose inline execution; a fresh reviewer runs once at the end). Steps use checkbox (`- [ ]`) syntax.

**Goal:** Make the read-only runner work on real code: edits as small changes (any file size), stopping a run that is working, and a size-of-the-change meter.

**Architecture:** Pure logic first (`actions.py`: the replacement; `runner.py`: the action, `should_stop`, the third meter), driven by the scripted model of slice AS. Then the row (migration 0014: `stop_requested`, `max_changed_lines`), the service, the page, the browser steps, docs, breaks, the full suites, a real run on a file over 60,000 characters, one review.

**Tech Stack:** unchanged. **No new library.**

**Spec:** [docs/superpowers/specs/2026-12-01-runner-at-design.md](../specs/2026-12-01-runner-at-design.md). Slice AS's spec and doc ([runner.md](../../runner.md)) describe what this builds on.

## Global Constraints

- **Nothing is applied and no test is run.** Every test that runs a loop snapshots the folder before and after.
- Every field of `Action` stays **required** (strict schemas); every helper that builds an action gets `old_text`.
- **Never type `\uXXXX` escapes with the Edit tool** (it writes the real invisible character). Write such text with the Write tool or a Python script, and scan with the scratchpad's `find_invisible.py` before each commit.
- Tests are offline; commands from `backend/` with `C:\dev\venvs\aiskills\Scripts\python.exe -m pytest -q`. Create a log file **before** starting a monitor on it. Commit before any deliberate-break run.
- Limits (spec): a file's proposed text at most **400,000** characters, **1,500,000** across a run's proposals; `old_text` at most **20,000**, a replacement at most **60,000**; size defaults **40 / 150 / 600 / 1,500** changed lines by tier.

## Review Focus

1. **A replacement that matches in the wrong place**: `old_text` that is a substring of a longer line, that spans a CRLF, that appears once in the file but also in the earlier proposal's added text. (Task 1)
2. **A stop that arrives at the wrong moment**: during a model call, while pausing, after finishing, twice, from another person. (Task 2)
3. **A size meter that can be dodged**: replace an earlier proposal with a bigger one, many small proposals, a proposal that deletes everything. (Task 3)
4. **A row that grows without bound**: many large proposals; a damaged `text` in a saved proposal. (Task 1)
5. **An older row** (made by slice AS, with no `text`, no `max_changed_lines`, no `stop_requested`) still readable and resumable. (Tasks 1 to 3)

---

### Task 1: Edits as small changes

**Files:** Modify `backend/skillforge/conductor/actions.py`, `backend/skillforge/conductor/runner.py`, `backend/skillforge/builder/task_runs.py` (the view drops `text`), `frontend/e2e/mock_server.py` (the fake model's actions get `old_text`). Test: `backend/tests/test_runner_actions.py`, `test_runner_loop.py`, `test_task_runs.py` (helpers get `old_text`).

**Interfaces:** `Action.old_text: str`; `Action.action` gains `"replace_text"`. `replace_in(root: Path, rel: str, current: str | None, old: str, new: str) -> Proposal` (`current` is the proposed text so far for that file or None; refuses an empty or too long `old`, none or several matches, a result over 400,000 characters). `Proposal.text: str` (the full proposed text; `as_dict` includes it; `patch_text` ignores it). `RunState.parse` keeps `text` (missing means `""`). The runner's `_act` handles `replace_text`; `SYSTEM` documents it. `run_view` leaves `text` out of the proposals it returns.

- [ ] Write the failing tests: a replacement makes the right diff (one line changed in a big file); the match must be exact and **once** (none and two matches are refused in words with the count, a policy-free failure); two replacements on one file chain; an old proposal (no `text`) is refused for chaining in words; CRLF and BOM files keep their endings; a file over 60,000 characters can be edited by replacement and `propose_edit` of it says to use `replace_text`; caps (`old_text`, replacement, 400,000, 1,500,000); the folder is unchanged; the view never returns `text`; `git apply` accepts a patch made by two replacements. Run them: they fail.
- [ ] Implement as in the interfaces (one shared builder for the diff; `make_proposal` keeps its behaviour). Update the helpers and the browser suite's fake model. Run the four runner test files: pass.
- [ ] Scan for invisible characters; commit `feat(runner): edits as small changes (slice AT, task 1)`.

### Task 2: Stop a run that is working

**Files:** Create `backend/skillforge/db/migrations/versions/0014_task_run_stop_and_size.py` (columns `stop_requested` Boolean default false, `max_changed_lines` Integer default 0). Modify `db/models.py`, `db/database.py` (`recover_interrupted` clears the flag), `conductor/runner.py`, `builder/task_runs.py`, `frontend/src/lib/types.ts`, `taskRun.ts`, `RunView.tsx`, `tests/test_builder.py` only if the table list changes (it does not).

**Interfaces:** `run_until_pause(..., should_stop: Callable[[], bool] | None = None)`: checked at the top of each step and after the model answers, before acting; ends `Ending("stopped", "stopped_by_person")`. `TaskRuns.stop(rid, rev, user)`: a `paused` run is stopped as before; a `working` run gets `stop_requested = True` and the view says `stopping: true`; any other status is a `WrongState`. A pause that settles while the flag is set becomes `stopped_by_person`. `retry` clears the flag.

- [ ] Write the failing tests: a stop is seen before the next step and after a model call (no action runs); a stop during a pause wins; a stop after the run finished changes nothing; the flag is cleared by a restart and a retry; another person's stop is "no such run"; `delete` of a working run says to stop it first; the migration upgrades an older database and `compare_metadata` matches. Run: fail.
- [ ] Implement. The page shows **Stop** while the run is working and "Stopping after this step…" while the flag is set; a unit test for the helper that decides it.
- [ ] Commit `feat(runner): stop a run that is working (slice AT, task 2)`.

### Task 3: The size of the change

**Files:** Modify `conductor/runner.py`, `builder/task_runs.py`, `frontend/src/lib/types.ts`, `taskRun.ts`, `RunView.tsx`, `PlanRun.tsx`.

**Interfaces:** `CHANGE_LINES = {0: 40, 1: 150, 2: 600, 3: 1500}` and `change_cap(tier, stored) -> int` (stored 0 means the tier's default); `RunSetup.max_changed_lines: int = 1_000_000`; `meters()` gains `"change": {"used", "cap", "percent"}`; `_before` pauses at 80% (`acked` may hold `"change"`) and stops at 100%; a proposal that would pass the limit is refused in words (`policy=False`) with the numbers; the preview and the view carry the cap.

- [ ] Write the failing tests: the pause at 80% once, the refusal over the limit (the run goes on and a smaller proposal works), a replaced proposal counts once, exactly at the limit stops, an older row (0) uses the tier's default, the preview shows it. Run: fail.
- [ ] Implement; the page shows the third bar and one sentence. Commit `feat(runner): the size of the change is a budget (slice AT, task 3)`.

### Task 4: Proof, docs, review

- [ ] Browser steps: a stop while working ends "You stopped the run" with what was proposed kept; an edit by replacement shows a one-line diff. Deliberate breaks, one per new guard (the exactly-once rule, chaining, the stop checks before and after the call, a pause beaten by a stop, the flag cleared on restart, the size refusal, the 80% pause, the tier default). Fix survivors with tests.
- [ ] **A real run on `cli.py`** (over 60,000 characters, which AS could only read) with the configured model, read-only; record steps, tokens, whether `git apply --check` accepts the patch, and that the repository is unchanged.
- [ ] Full backend, web and browser suites; docs (`runner.md`, the Conductor and roadmap rows, README, CLAUDE.md, memory); **one independent review** (cost said first); fix every Critical and Important finding test-first; commit and push; fetch to confirm.
