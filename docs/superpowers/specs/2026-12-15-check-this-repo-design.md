# Slice CB: "Check the change" can check this repository itself (design)

Date: 2026-12-15. Audit item 6 ([the audit](../plans/2026-12-14-limits-audit.md)); "start slice CB" (owner, 2026-12-15), then "Do as of your own" (the owner left the design to me).

## Why

The product can check a change to someone else's project. It could not check a change to **itself**, the one repository the owner works on every day. The audit named four reasons. This slice
measured each one in the real sandbox before building anything.

## What the check found that the audit did not say

- **Two of the four reasons were wrong for this repository.** The audit said `dev-requirements.txt` and `src` layouts are not read. This repository has neither: `backend/` is a flat layout
  with `requirements.txt` and `requirements-dev.txt`, and `conductor/deps.py` already reads **every top-level** `requirements*.txt`. Nothing to build.
- **vitest 5 is not "refused because it crashes"; it only needs its report written somewhere else.** Measured with the frontend's own vitest 5.1.1 in the sandbox: the old command crashes
  (`ENOENT: mkdir '/skill/frontend/.vitest/json'`, no report), but `--outputFile=/tmp/...` works (one test file: exit 0 in 9 s, 58 tests, a 23,041-byte report) and leaves the project folder
  untouched. One command form is true for every vitest version, so the window moves instead of splitting in two.
- **The whole frontend suite does NOT fit the box, and no limit I could choose fixes it.** 50 test files, 1,016 tests: three whole-suite runs hit the 120 s cap with no output, and a run given
  420 s still timed out with 12 dots printed. A single `jsdom` component file (`PlanCheck.test.tsx`) fails to start: `Failed to start forks worker ... Timeout waiting for worker to respond`
  after 67 s, **with 512 MB, 1 GB and 2 GB alike**, so it is not memory. The cause is not known (the box has 1 CPU, 16 MB tmpfs and 64 processes). The logic tests (`src/lib/*.test.ts`, plain
  Node) run fine.
- **A report of 1,016 tests is about 400 KB** (about 400 bytes a test), so the old cap (200,000 bytes read, 300,000 kept by the runner) would cut it. It is raised, but it is not the
  binding limit, because the suite never finishes.
- **The backend suite takes 6½ minutes on 6 workers and 17 minutes on one**, far above 120 s. Raising the time is not the answer either: the product waits on a person's check, and a
  half-hour check is not a check someone runs.

So "check this repo" cannot mean "run its whole suite in the sandbox". It can mean **run the tests that belong to the files the change touches**, which is also what a person does by hand.

## Goals

1. A person can ask for **only the tests named for the changed files**, for pytest, jest and vitest, and see exactly which test files that means before starting.
2. vitest 5 (the frontend's own) runs, with a report that is read and compared the way every other runner's is.
3. A project's own change to `backend/skillforge/<mod>.py` gets a real before and after on `backend/tests/test_<mod>*.py`, and a deliberate break in it is found (proved in the real sandbox, recorded).
4. Every limit that stays is said in words where the person sees it: what ran, what was left out and why, and that **name matching does not mean the tests cover the change**.

## Non-goals and anti-goals

- **No claim of coverage.** Selection is by file **name** only (no file is opened). "Named for" is the honest phrase; nothing says "covers", "tests this", or "safe".
- **No fix for jsdom component tests.** They cannot start a worker in the box; the cause is unknown; they stay a documented limit. Not built: a longer timeout, a bigger box, a way around it.
- **No graph-based selection** (the function-level call graph could pick tests by what calls what). It would make a stronger claim than a name, and a wrong "covers" is worse than a plain "named for".
- **The model's own check loop is unchanged** (`builder/loop_checker.py` keeps "all tests"): scope is a choice a person makes on the page.
- **Nothing is installed when nothing would run.** An install sends package names to a registry; a check that names no test file runs no test and starts no install.

## Approaches considered

- **A. Raise the limits** (time, memory, report size) until the whole suite fits. Measured: not possible for the frontend (jsdom cannot start; the 420 s run did not finish), and the backend needs
  6 to 17 minutes. Rejected.
- **B. Select tests by the changed files' names, ask for it on the page, run only those.** Chosen (my call). It matches what a person does, fits the box (the logic file ran in 9 s), keeps
  the verdict rule (a test that fails after and not before counts), and cannot overclaim, because it is only names.
- **C. Select by the call graph.** Stronger-looking, but it claims coverage the graph can only guess at (a `guess` link never counts, by the project's own rule), and it needs the graph built
  for the target. Rejected for now; B can be improved by C later without changing the request shape.
- **D. Make scope the default.** Rejected: a person who asked for "the tests" and got a few would be misled. The default stays "all", and the choice is on the page.

## Design (my calls on how it is made)

- **Request:** `scope: "all" | "changed"` rides in the request record (`TaskCheck.result["request"]`, no migration). **Shape rule:** `scope` appears in records, API views, reports and
  `report.tests` **only when it is "changed"**; a missing `scope` means "all", so every existing record and test keeps its exact shape.
- **Selection** (`conductor/check_copy.py::select_tests`, code, names only, nothing opened): pytest: a changed `mod.py` selects `test_<stem>.py`, `test_<stem>_*.py` and `<stem>_test.py`
  (so `test_checksum.py` is **not** for `checks.py`); jest and vitest: `<stem>.test|spec.<ext>` anywhere in the folder; a changed test file selects itself (or is `new` when the change makes it);
  `__init__`, `__main__`, docs, json and css select nothing. A name outside `[A-Za-z0-9_][A-Za-z0-9_.-]*` per part is counted `unplain` and **never passed on** as an argument. At most 200 files
  (`cut` counts the rest). `outside` counts changed files outside the folder; `unnamed` lists changed code files with no test named for them.
- **Run:** before the change the named files that exist; after it those plus the ones the change makes. Nothing named: the tests row says "could not run" with a sentence, **no install, no run**.
  Only new test files named: "nothing to compare with". A partial run adds one line to "what did not run" **and to the headline**, so a pass on a part is never read as a pass on the whole.
- **vitest:** one command for every version, `sh -c` with the report written to `/tmp/skillforge-vitest.json` (`--outputFile`), then `cat`-ed, keeping vitest's own exit code and passing the file
  names as `"$@"`. The window is 3.1 up to 5.x; 6 and later are refused as untried. Output caps: `TEST_LIMITS.max_output_bytes` 900,000 (kept under the sandbox's 1,000,000), report read up to 900,000.
- **Page:** a "Which of these tests" choice appears only for an offer that has a selection; the preview shows how many test files ("1 of 3 test files"); choosing "only the tests named" shows
  the names and the sentence "The match is by file name only, so nothing here says the tests chosen cover the change." Another command clears the choice. Afterwards the check lists the
  test files that ran.

## What is left to the builder

- The exact words of each sentence (plain, true, no claim beyond names).
- Which of the real-sandbox runs are kept as tests (live tests, skipped without `SKILLFORGE_LIVE_NETWORK=1`) and which only as a record.
