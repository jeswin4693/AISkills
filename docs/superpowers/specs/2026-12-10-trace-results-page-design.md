# Design: the Task Plan page checks a small fix's test results (slice BL)

Date: 2026-12-10. Size: a small change (one service branch, one route answer, one page section). The owner handed the order of the pending items to me; this is the one agreed after slice BK.

## Why

Slice BF put the requirement-to-test chain on the Task Plan page (section 12). Slice BK gave a **tier 1** task (a small fix) its own check, `trace_chain.py --results` and `skillforge trace --results`, because such a task writes only `test-results.md`. The page still says a tier 1 plan has "no task files" and offers nothing. That sentence is not true any more, and a person who works from the web page cannot see the check that the command gives.

## Goals

- Section 12 of an approved **tier 1** plan checks `test-results.md` through the **same** function the command uses (`trace_chain.check_results`), so the page and `skillforge trace --results` cannot disagree.
- The mode is **typed by the plan's tier, never guessed**: `process.trace_mode(tier)` is the one rule (a requirements phase: the chain; only a test phase: the results; neither: nothing). The server and the page use the same rule, and the server is the gate.
- Every sentence on the page is still chosen by code from the outcome code; it never says the fix is right, correct, safe, tested or done; the checker's "Not checked" sentence is always shown; what an agent wrote is plain text.

## Non-goals and anti-goals

- No new check, no model, no file written, no migration, no new library, nothing stored. Reads only.
- **Not a guess**: a tier 2 plan whose folder holds only `test-results.md` is still "nothing to trace" (the command's hint is not shown on the page: the page already knows the tier).
- Tier 0 still has nothing to check; it is told so, in words that are true.
- Not a pass for a fix because tests are listed: the page says what the check cannot tell (that the tests are the right ones, that they failed before the fix, that only the allowed files changed, that a `passed` was really run).

## Approaches

1. **One route, two modes chosen by the tier (picked).** `POST /api/plans/{id}/trace` keeps its address and body; the service calls `check` or `check_results` by `process.trace_mode`, and the answer carries the checker's own `mode`. The page asks one question and draws what it is given.
2. A second route for the results. More surface, and two places that must agree on the tier rule. Rejected.
3. Let the person choose the mode on the page. That is the guess the slice BK design refused. Rejected.

## The parts

**Service (`conductor/trace_view.py`).** `has_chain` is replaced by `process.trace_mode`. Mode `chain`: as before. Mode `results`: `check_results(task, project)` and `as_json`; the answer adds `suite` and `project` as before and `checked: {"repository": true}` (no allowed-files key: this check does not compare files with the allowed list, and the checker says so in its own last line, so the page must not list it under "what did not run"). Mode `None`: refused in words that are true for tier 0 ("no requirements phase and no test phase, so it has nothing to trace").

**Route.** Unchanged; its docstring and the refused case change.

**Page.** `traceMode(phases)` replaces `hasChain`. The section's heading, button, intro and "where it reads" follow the mode; a result is drawn by the answer's own `mode` (an answer without one is a chain, as from an older server). The results answer has no requirement rows, so it draws a **list of the tests the file lists** (gaps first: not found, or conflicting results), the problems, the tests reported failed or not run, what did not run, counts without a "no result" bucket (every listed test has a result line; the one left-over case is a test with two different results) and the checker's sentence.

## What is left to the builder

Exact sentences for the headline by outcome (`complete`, `partial`, `gaps`, `not_started`, `unreadable`, unknown): written in the code and held by a test against the words *safe, correct, right, works, tested, verified, proven, done, fixed, good*.

## Calls I made (the owner can overrule)

- `checked` has no `allowed_files` key in results mode (rather than `false`): `false` would print a "did not run" line that is not true.
- The same limits as the command: 200 tests listed, the rest counted and said.
- The page does not show the command's hint "this folder holds only test-results.md".
