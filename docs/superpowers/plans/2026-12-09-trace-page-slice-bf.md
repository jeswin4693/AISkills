# Slice BF: the requirement-to-test chain on the Task Plan page (record)

Date: 2026-12-09. Design: [../specs/2026-12-09-trace-page-design.md](../specs/2026-12-09-trace-page-design.md). What it is and how it behaves: [../../trace-page.md](../../trace-page.md). It builds on slice AR ([../../traceability.md](../../traceability.md)): the checker is **unchanged**.

## What was built, in order

1. **The route** (backend, test-first). `conductor/trace_view.py` (`trace_project`, `TraceRefused`, `has_chain`) and `POST /api/plans/{id}/trace` in `api/plan.py`. The task folder's name and the allowed files come from the approved plan through the suite's own functions; the person gives only the project folder. 49 tests (`test_trace_view.py` 26 cases, `test_trace_api.py` 23).
2. **21 deliberate breaks of the backend**: 19 caught first time, 2 survived and were strengthened.
3. **The rules** (`frontend/src/lib/taskTrace.ts`, 36 tests): the headline by outcome code, the badge, why the button is off, gaps first, the cut lists, what did not run, the stale-folder note, the shape of the task folder's name, `hasChain`.
4. **The component** (`PlanTrace.tsx`, 20 tests in jsdom, only the server's answer replaced), mounted in `PlanPage.tsx` after the run sections as section 12.
5. **60 deliberate breaks of the page** (35 in the rules, 25 in the component): 57 caught first time, 2 survivors strengthened, 1 dead line deleted.
6. **Five browser steps** in `frontend/e2e/run.mjs`, with a real task folder named from the plan's fingerprint (nothing to trace, complete, a gap, a stale folder and a server refusal, phone width). The files are removed in a `finally`.
7. **Full runs and one break in the real browser**, then the docs.

## Final numbers

| What | Result |
|---|---|
| Backend, Windows, 6 workers | 6,422 passed / 24 skipped / 0 failed (7 min 15 s); 6,373 before, so 49 new |
| Backend, Linux git 2.47.3 | 6,394 passed / 52 skipped / 0 failed (2 min 56 s); 6,345 before, the same 49 |
| Web | 859 passed (803 before, 56 new), typecheck clean |
| Browser | 199 of 199 (194 before, 5 new) |
| Deliberate breaks | 81 (76 caught first time, 4 weak tests strengthened, 1 dead line deleted) |
| Break in the real browser | the API client asked `/tracer`: 194 passed, 5 failed, exactly the five new steps |

## What the breaks found (and what I did)

| Survivor | Why it survived | Fix |
|---|---|---|
| V15: the folder text is not trimmed | my folder tests used `"   "` and `"relative"`, which are refused either way | a test with a folder pasted with spaces and a line break round it, and a link pasted that way |
| P6: the hosted refusal uses the plan's words | the test looked for the word "hosted", which both messages hold | the test compares the whole sentence and checks it does not say a model is used |
| T13: a test not looked up counts as found | I only tested the case where every test of a row was not looked up | a row that mixes a found test with one not looked up |
| C23: the chain's own problems are not listed | the hostile-text test put the same string in several places, so another list hid this one | a test with a text only that list holds |
| C1: no "already busy" check | the button is already off while busy, so no test can tell the difference | **deleted** (dead code that cannot be tested is a liability), with a comment saying why |

## Lessons worth keeping

- **A break harness that reads a tool's output on Windows must say `encoding="utf-8", errors="replace"`.** vitest prints `✓` and `×`; Python's default decoder died in its reader thread, which could have made a failing run block and be counted as "caught (timeout)". I noticed the traceback in the first events, stopped the run and started again.
- **Killing a harness while a break is applied leaves the break in the file.** It happened once (one rule break left in `taskTrace.ts`). The harness takes a `.good` copy before its first break and the check afterwards is `cmp` against it, so the leftover was found at once, shown as a one-line difference, and restored. After an intended edit the `.good` copy must be deleted so the harness takes a new one.
- **`-q` twice hides pytest's summary line.** The project's config already adds one, so a second `-q` made my grep find nothing and the monitor ended with exit 1 and no events. A run that prints nothing is not a pass: I re-ran it without the extra `-q` and kept the whole output in a file.
- **`getAllByRole("listitem")` counts nested lists too.** A requirement's gaps and tests are lists inside the requirements list, so the test reads only the list's own children.
- **A test of the component cannot see the page and the server drift apart**, because it replaces the server's answer. The break in the real browser (a wrong address) is what shows the browser steps guard that.
- **The Linux run must run alone.** It did here, and passed with the same skips as before.

## Not done

No independent review (the slice adds a page and one read-only route over a checker that was reviewed in slice AR). No real Claude Code agent was run to write the four files for this page. The phone-size check is the page's own width test inside the browser suite, not a real phone.
