# The requirement-to-test chain (slice AR, Task Conductor step C4): design

Date: 2026-12-01. Status: the owner said "work with the pending tasks" (after "start the next phase; if a question comes up, proceed"), so the choice of C4 and every call below are mine, recorded as such.

## Why

C2 gave an agent one skill per phase, and the phase guides already say: number the requirements `R1, R2, ...`, give each criteria `R1.1, ...`, say in the design how each is met, split the work into tasks `T1, ...` that each name a requirement, a file and a test, and write test results. Nothing checks that those references **line up**. The Polaris comparison ([task-conductor.md](../../task-conductor.md)) named the fault: *a flow that names a step that is missing is the kind of fault C4 should catch by code.* A requirement with no task, a task with no test, a test named but never reported: all easy for an agent to leave behind, and easy for code to find.

## Goals

1. A **fixed, deterministic script** reads the files of a task folder and says, for each requirement, whether its **chain is complete**: criterion, design section naming files, a task, a named test that exists, a reported result.
2. It names **gaps in plain words** (a requirement with no task; a task naming a requirement that does not exist; a design naming a file the plan does not allow; a test that is not in the repository; a test with no reported result).
3. It ships **inside the suite** (tiers with a requirements phase), so the agent and the person run the same file; and the backend has a command `skillforge trace` that runs the same code.
4. Everything it prints is a **plain token** (an id, a plain file name, a count) or a fixed sentence, because an agent is told to trust what a script prints and the files it reads were written by that agent.

## Non-goals and anti-goals

- **It never says the work is right.** "Chain complete" means the references line up. It does not check that a design really meets a requirement, that a test really tests its criterion, that the code does what the design says, or that a "passed" was really run (running tests is the runner, C5). The output says so every time, and "complete" is never the word "correct", "done" or "safe".
- No model is asked anything. No new library. It writes nothing and starts nothing.
- Not a hook (it is run on demand), not a page in this slice, and not for tiers 0 and 1 (they have no requirements phase).

## The decisions (mine, with reasons)

| Question | Call | Why |
|---|---|---|
| Where does the logic live? | One stdlib-only file, `suite_assets/trace_chain.py`, copied into the suite as `skills/<task>/scripts/trace_chain.py` and imported by the backend | One definition: what the agent runs is what the tests run (the token-plan script works the same way) |
| What does it parse? | A strict, small format that the **guides now state in words**: `## R1: title` and `R1.1: criterion`; `### R1` under "Changes per requirement" with files in backticks; `## T1: title` with `Requirement: R1`, `File: path`, `Test: path::name`; `path::name: passed\|failed\|not run` lines in the results | The formats are ours, so a parser can be exact; a free-text reading would need a model, and models answer, code judges |
| Why not a Markdown library? | Headings and `key: value` lines are all it needs | "No new library without clear value" |
| What does "traced" need? | A criterion; a design section for it naming at least one file (and every named file allowed); at least one task serving it; every task with a test; every named test **found** (the file exists in the repository, and the name appears in it); every test **reported** | Each is something code can look up |
| Failed and not-run tests | They are **counted and listed**, not gaps: the chain is about references. The header line says "references only" and shows the counts | A "complete" that hid a failed test would mislead |
| Outcome codes | `complete`, `gaps`, `not_started` (no requirements file), `unreadable` (a file that cannot be read: too big, not UTF-8). Exit 0, 2, 1, 1 | A check is passed only if it ran; "nothing to trace" is not a pass |
| Reading limits | Each file at most 1 MB; bounded regular expressions on single lines; no recursion | An agent wrote these files: they are untrusted input |
| Print rule | Only strict tokens (`R\d{1,3}`, `R\d.\d`, `T\d{1,3}`, plain paths and plain test names); anything else is "(a name that is not plain text)" | The same rule as the token-plan script |
| Id clash | The rule ledger's ids are also `R1, R2...` (in `rules.md`); the trace reads only the four chain files and never `rules.md` for ids, and says so | Renaming either would change every suite and the plan's own format |

## Approaches considered

- **A. A shared fixed script with a strict format the guides teach (chosen).** Deterministic, offline, the same file for the agent and the person.
- **B. Ask a model whether the chain holds.** Rejected: it breaks the rule that code judges, and a model can be talked into "yes".
- **C. A hook that refuses to finish unless the chain is complete.** Rejected for now: a Stop hook would force the agent past a legitimate "stop and ask the person" point (the suite's own stop triggers).

## What is built

`suite_assets/trace_chain.py`; the suite ships it for tiers with a requirements phase, and its guides and entry skill teach the format and say to run it; `skillforge trace <task folder> [--suite FOLDER] [--repo FOLDER] [--json]`; `docs/traceability.md`.

## How it is checked

Offline tests of every rule and every refusal; a test that builds the four files exactly as the guides describe and finds them complete (so the guides and the parser cannot drift apart); hostile files (huge, non-UTF-8, thousands of headings, control characters, look-alike ids); deliberate breaks; **a real Claude Code session** told to write the four files from the guides alone, then run the script; one independent review.
