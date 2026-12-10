# Design: a results check for tier 1 (slice BK)

Date: 2026-12-10. Size: a small project (one new mode in the shipped checker, one option of the command, the suite of tier 1, docs). The owner asked for the pending items to be worked on in the agreed order with the approach left to me (2026-12-10); the scope below is **my call**, written down so it can be corrected. The pending item was called "trace for tiers 0 and 1"; looking at what those tiers write showed it is really **one** tier.

## What the two tiers leave behind (read from `conductor/process.py`)

| Tier | Phases | Files the agent writes | Anything that references anything else? |
|---|---|---|---|
| 0 Trivial | plan, change, verify, report | `00-plan.md`, `verify.md` (Check / Expected / Result, free text), `report.md` | No. A trivial change has no ids, no tests list and no design to line up. |
| 1 Small fix | plan, reproduce, fix, test, quick review, report | `00-plan.md`, **`test-results.md`** (one line per test: `path::name: passed`), `review.md`, `report.md` | Yes, one thing: the tests the agent says it ran. |
| 2, 3 | with requirements, design, tasks | the four files of the chain (slice AR) | the whole chain |

## Intent and why

The chain check of slice AR catches an agent that names a test that does not exist, or reports two different results for one test. A tier 1 task has the same weakness on a smaller scale: its `test` phase ends with a list of tests, and an invented or misspelled name is the classic failure. The shipped checker already has every piece (`look_up`, `index_results`, the safe file reading); tier 1 only lacks a mode that starts from the results file instead of from `01-requirements.md`.

## Goals, non-goals, anti-goals

- **Goal:** `python <skill>/scripts/trace_chain.py --results` (and `skillforge trace <folder> --results`) checks that every test listed in `test-results.md` **exists in the project** (its file is inside the repository and its name appears in it) and has **one** reported result; a test reported failed, not run or skipped is named and counted but is not a gap; at least one test must be listed. A tier 1 suite ships the script and its entry skill says when to run it.
- **Non-goals:** tier 0 (nothing to line up: said in words, not faked); the Task Plan page's section 12 for tier 1 (the next slice: it needs a new row shape in the page); naming which listed test is the reproducing one (the reproduce phase writes no file); checking the fix's files against the allowed list (that is the enforcement hook's job, slice AQ).
- **Anti-goals:** a "complete" that reads like "the fix is right" (the last line says what was not checked); a tier 2 or 3 task getting a green answer from the results alone (the mode is chosen by an option the tier 1 skill gives, **never guessed from which files exist**); anything the agent wrote being printed word for word (the same strict-token rule as the chain).

## Constraints

- The script stays one standard-library file, shipped byte for byte, never filled in from a plan, writing nothing and starting nothing. Every bound of the chain (1 MB per file, 2,000 characters per line, 1,000 distinct tests looked up, a cut list says how many it left out, only strict tokens printed, ASCII only) applies unchanged.
- Exit codes keep their meaning: 0 complete, 2 gaps, 3 partial (here: no repository was given, so the names were not looked up), 1 nothing to check or a file cannot be read.
- The chain's output must not change for tiers 2 and 3 (the existing tests are the guard); its JSON gains one key, `mode`.

## Approaches

1. **An explicit `--results` mode in the same shipped script (chosen).** One file, one set of safety rules, the same bytes in every suite; the tier 1 entry skill gives the exact command, so a tier 2 task never gets this mode by accident. Costs: the script grows by about 70 lines, and a person who forgets the option on a tier 1 folder is told "nothing to trace".
2. **Guess the mode from the files (results file present, no requirements file).** No option to forget, but a tier 2 agent that skipped its requirements would get a green answer from its results alone: false reassurance in the dangerous direction. Rejected.
3. **A second script for tier 1.** Cleanest separation, but it copies the reading and looking-up code that was reviewed twice (a second copy to keep safe), or it needs imports that a single-file script cannot have. Rejected.

## Decisions (as taken)

- `process.trace_mode(tier)` decides from the phase table, not from tier numbers: **"chain"** when there is a requirements phase, **"results"** when there is a test phase and no requirements phase, none otherwise (tier 0). The suite ships the script and the entry skill's sentence for the two modes by it; the page's route keeps asking for "chain" until the next slice.
- The results mode returns the checker's usual report with `mode: "results"`, no requirement rows and a list of tests (at most 200 written out, all counted).
- A missing `test-results.md` is "nothing to check yet" (exit 1), not a pass, as a missing `01-requirements.md` is for the chain.
- The `test` phase guide is **not** changed: it already teaches the exact line format (`path::name: passed`); only the entry skill gains a sentence.

## Left to the builder

The wording of the result lines and of the tier 1 sentence in the entry skill, under the rules above.

## As built (decisions taken while writing it, all mine)

- **A name that is not plain is counted and never printed or looked up** ("2 test names are not plain text and were not looked up"). The chain never needed this: it only asks about names its tasks wrote. The results mode prints every test it finds, so each one must be whole and plain. A name with a character that is not ASCII right before it is a piece of a longer word and counts as not plain (a flag on the shared reader, `result_matches`; the chain's own reading is unchanged).
- **`--rules` with `--results` is refused in the script, `--suite` with `--results` in the command**, both in words with exit 1: a list of allowed files given to a check that does not use it would be silently ignored.
- **A hint for a person who forgot the option** (the folder holds `test-results.md` and none of the chain's other files): one line, printed after the text of the chain answer for "nothing to trace", never into `--json`, and it changes no outcome. The chain's answer and its exit code (1) are the same as before.
- **The limit sentence is placed first in the problems**, so that a flood of problems that is cut (200) cannot hide that more than 1,000 tests were not looked up.
- **The page is unchanged.** `trace_view.has_chain` and the page's sentence for tier 1 ("no task files") were written before this mode; fixing them is the next slice (the page needs a different row shape: tests, not requirements).
