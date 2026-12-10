# Slice BL: the Task Plan page checks a small fix's test results (record)

Date: 2026-12-10. Design: [specs/2026-12-10-trace-results-page-design.md](../specs/2026-12-10-trace-results-page-design.md). Doc: [trace-page.md](../../trace-page.md).

## What was built

- **Service** (`conductor/trace_view.py`): `has_chain` is gone; `process.trace_mode(tier)` (slice BK) chooses. Chain: unchanged. Results: `trace_chain.check_results(task, project)` and `as_json`, with `checked: {"repository": true}` (no allowed-files key, because this check compares no file with the allowed list). Neither (tier 0): refused in "This plan's tier has no requirements phase and no test phase, so its suite has nothing to trace." The route (`api/plan.py`) is the same route with a new docstring.
- **Page** (`lib/taskTrace.ts`, `components/plan/PlanTrace.tsx`, `PlanPage.tsx`, `lib/types.ts`): `traceMode(phases)` replaces `hasChain`; `modeText`, `scopeText`, `orderTests`, `moreListedTestsNote` and a results branch of `headline`, `countsLine`, `notRunLines` and `whereItReads` are new; `PlanTrace` takes `mode` (`chain` by default, `null` for tier 0) and draws what the **answer's** `mode` says.

## Tests

- **Written first, run, and seen to fail for the right reason:** 12 of the 24 backend tests (the other 12 guard what must not change: the mode is never guessed, the chain's answer, the leads-out guard) and 39 of the first batch of web tests failed because the feature was missing (a tier 1 plan was refused; the section drew the chain).
- **Final runs:** backend **6,568 passed / 28 skipped / 0 failed** on Windows with `-n 6` (10 new tests on top of the 6,558 before), Linux git **6,538 passed / 58 skipped / 0 failed**, web **947** (43 new) and a clean typecheck, browser **210 of 210** in real Edge (6 new steps). The first browser run of the new steps failed three of them because the suite name only exists once the suite is built; the folder name is now worked out from the approval's fingerprint, which is on the page from the moment of approval.

## Deliberate breaks

**44 deliberate breaks on the code, every one caught, none survived** (9 backend, 35 web, so no test had to be strengthened; the web breaks were run again once after my harness crashed on reading the output as text, which is not a test result), each undone and the files checked byte for byte afterwards.

- **Backend (9):** a small fix gets the chain's check; a trivial change is not refused; the mode is guessed from what the folder holds; the results answer claims the allowed list was given; the project is not given to the results check; the tier 0 words say task files; the leads-out guard is skipped; the answer has no suite name; the results answer is not told apart from a chain.
- **Web (35), the rules and the component:** a plan with both phases or with neither gets the results check; a phase whose name only starts with test counts; the headline forgets a failed test or calls a partial result complete; two different results read as one; a conflicting count is always said or never; the counts keep a no-result bucket; a test not looked up or one with two results is not put first; the left-out count is one too many or is not said; the allowed files are listed as not run, or the chain's four files are named, for the results check; the heading, command, scope sentence, counts, place read, problems and button are the chain's; the scope sentence says the fix is right; what is drawn follows the section and not the answer; the notes ignore the answer's mode; the page always offers the chain or never offers the results check; a trivial change is offered the form; every answer without the word chain is read as a results answer.
- **One break in the real browser:** `trace_view.py` made to give every plan the chain's check (break B1). Of the 210 steps, 207 passed and exactly three failed: nothing to check before the file is written, the complete result, and the gap beside the failed test. The three steps that do not depend on which check ran (planning and approving a small fix, phone width, deleting the plan) rightly stayed green, and the file was restored byte for byte.

## Found while doing it

- A guard test of mine, "the scope sentence claims nothing", was wrong: a scope sentence says "not that the work is right" on purpose. The claim-word list is held against headlines, buttons and labels, not against the scope sentences.
- The old browser steps for the chain still pass unchanged: the chain's words, label and button did not change.
- A browser step for a small fix needs a second plan: it is made at the end of the Task Plan steps with no model (a plan with no model has no question to answer), with "A bug fix" as the kind so the tier is not left to the heuristic, and it is deleted again.

## Not done / limits

- No independent review (a new branch of existing, reviewed code and one page section).
- The page does not show the command's hint "this folder holds only test-results.md" (the page already knows the tier).
- A real agent was not run again: slice BK's real run and the e2e's written file stand for it.
