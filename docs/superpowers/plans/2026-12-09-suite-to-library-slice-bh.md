# Slice BH: keep an approved plan's suite in the plugin library (record, 2026-12-09)

What was built is in [suite-to-library.md](../../suite-to-library.md); the design is [2026-12-09-suite-to-library-design.md](../specs/2026-12-09-suite-to-library-design.md). This is the evidence.

## What was built

- **Route:** `POST /api/plans/{id}/suite/save` in `api/plan.py` (a strict body `{"hooks": boolean}`, `_off`, `_suite_of`, a shared `_failed_checks`, then `import_source` into the plugin library with a fixed note). The zip route now uses the same `_failed_checks`, so the two cannot list different failures.
- **Page:** a **Save to the plugin library** button in section 7 (`PlanSuite.tsx`), the rules for its words in `lib/suite.ts` (`SAVE_TEXT`, `saveBlocked`, `savedMessage`), the client `api.saveSuite` and a type `SuiteSaveResult`.
- **No** migration, **no** new library, **no** model, **no** program started, nothing written in the person's project.

## Tests

| Layer | New | Total after |
|---|---|---|
| Backend (`test_suite_save.py`) | 23 | **6,484 passed / 26 skipped** (the one failure of the earlier run is [slice BI](2026-12-09-flaky-test-slice-bi.md)) |
| Web logic (`suite.test.ts`, `saveSuite.test.ts`) | 11 + 6 | 904 in all |
| Web components (`PlanSuite.test.tsx`, the first test file of this component) | 17 | |
| Browser (`e2e/run.mjs`) | 5 steps | **204 of 204** |

The backend tests were written first and watched fail with a 404 (the route did not exist). The web tests were watched fail first too (11 logic tests: the functions did not exist; 13 component tests: no such button).

## Deliberate breaks

- **Backend: 17 of 17 caught the first time** (hosted check dropped or moved after reading the plan, the hook choice ignored, a failed check not refusing, the version marked `upload`, no note, a different note, `bool` instead of a strict boolean, extra fields accepted, the skill library written instead of the plugin library, a refused import answered 200, the answer not naming the suite or always saying "no hook", the refusal losing each check's detail, one file left out of what is kept, a not-run check also refusing, the zip route no longer refusing). The first attempt to run them found every anchor **twice**: a messy shell command of mine had applied the same edit a second time on top of my own edit (see "What went wrong" below).
- **Page: 33 of 33 caught in the end, 30 the first time.** The 3 first-time survivors were all in `api.saveSuite` (wrong address, a 422 library refusal thrown away, the hook choice not sent): the component tests replace the whole method, so nothing tested it. Writing its tests (`saveSuite.test.ts`) found **a real defect**: a 422 that was FastAPI's own validation error (`{detail: [...]}`) was returned as if it were a library report and would have been drawn as "Saved 'undefined'". The client now returns a 422 only when the body is a report (it has `refused`), as `saveCases` already did; two more breaks of that guard were caught. One more survivor was my own anchor going stale (a skipped break is not a caught one) and was fixed and re-run.
- **One break in the real browser, caught by exactly the step that guards it.** The page's save call was changed to send `false` instead of the built suite's hook choice, the page rebuilt and the whole browser suite run: **203 passed, 1 failed**, and the one failure was *the same plan kept with the hook is version 2* (the other 203, including the zip steps, did not care). The script restored the file by itself (checked byte for byte with `cmp`, `git status` clean) and the page was built again from the clean source.

## The browser suite, three runs

1. **2 failures, both mine.** A locator matched the same refusal sentence twice (the zip's earlier refusal was still on screen), and because that step threw before it removed its `**/suite/save` stand-in, the next step's save still got the stand-in's answer. The step now reads only its own alert and removes the stand-in in a `finally`.
2. **4 failures, 1 mine and 3 from sleep.** The step that compares versions assumed the library lists the **oldest first**; `GET /api/library/{name}` lists the **newest first** (`reversed(found)`), so v1 and v2 were swapped (fixed: a version is found by its number). The other failures were two 30-second timeouts and `net::ERR_NETWORK_IO_SUSPENDED` in the console. The Windows System log shows **Modern Standby from 18:19:46 to 18:45:38**, in the middle of the run (it took 32 minutes against 3½). Root cause: the computer slept, not the product.
3. **204 of 204 in 3½ minutes**, with the computer kept awake for the run (a hidden process that holds `SetThreadExecutionState(ES_SYSTEM_REQUIRED)` and ends by itself; nothing permanent was changed).

## Other checks

- **Full backend run on the final tree (Windows, `-n 6`): 6,484 passed / 26 skipped / 0 failed in 7 min 10 s** (6,461 before the slice, 23 new). An earlier full run of the same slice had 1 failure, a clock-dependent GitHub-link test, which is slice BI.
- **Linux git 2.47.3 (`scripts/linux-tests.ps1`, at commit `f3443af`): 6,455 passed / 55 skipped / 0 failed.** The 232 real-git tests are not touched by this slice; the run is the check that the new route and tests have no Windows-only shape.
- `npm run e2e:phone` was not run: it drives the hosted sign-in screen, and the Task Plan page is off in the hosted version, so the slice cannot change it.
- **No independent review.** The slice is one route that hands the zip's own bytes to the library's own checked import, and one button; the review slices BF and AZ found their worst problems in code that read or wrote the person's files, which this does not. The real defect it did have (a validation 422 read as a report) was found by the breaks.

## What went wrong on the way (so it is not repeated)

- A shell command of mine combined two `python -` heredocs with `||`. The first `python` was a bare Git-Bash `python`, which opened an interactive console and failed; the fallback then ran the same edit script on a file I had already edited with the Edit tool. Every piece of the route was in the file twice, and killing the break harness half way left one break in place. The file was restored from git and the five edits made again once; the harness now confirms with `cmp` that each file is byte for byte what it was. Use the venv's Python by its full path and make one edit by one method.
- A full backend run found a fourth clock-dependent test, fixed in [slice BI](2026-12-09-flaky-test-slice-bi.md).

## Limits

As in [suite-to-library.md](../../suite-to-library.md): a saved suite has passed the suite's and the library's checks, which is not a statement that it is safe; no history beyond the library's versions; only the owner's plugin library, locally.
