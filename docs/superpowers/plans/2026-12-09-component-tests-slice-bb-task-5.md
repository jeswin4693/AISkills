# Slice BB, task 5: a safety net for the page's components (2026-12-09)

**Status: built.** The owner asked for it on 2026-12-09 ("Start with task 5 and then start to develop on pending phases").

## The problem

The web pages are React components. Until now the project could test only **plain functions** in `frontend/src/lib` (the rules: what a button may do, what a sentence says). Nothing could test that a **page actually uses** those rules. The real-browser suite (`npm run e2e`) does, but it is slow, and it cannot be pointed at one small thing.

That left two kinds of hole:

- Three changed lines of slice BB task 3 (`namedHeading` in `PlanView`, `applyFormShown` in `PlanApply`, `checks.used` in `RunChecksList`) had **no test that the page prints what the function returns**.
- Five smaller issues from earlier reviews were **parked** because fixing them needed a hook or component test.

## What was built

### The tooling (one decision)

| Option | What it would do | Why not / why |
|---|---|---|
| **A. Testing Library + jsdom (chosen)** | Draws a component in a simulated browser document, clicks it, reads what a person would read | Needed: a hook keeps state, so only something that really runs React and can click will test it |
| B. Render to static HTML only (no new library) | Draws once, cannot click | Cannot test a hook or any change after a click |

Three **development-only** libraries, pinned to exact versions, installed with `--ignore-scripts`: `@testing-library/react` 16.3.3, `@testing-library/dom` 10.4.2, `jsdom` 29.1.1. They are in `devDependencies`, so they are not in the product. (jsdom 30 and 31 need Node 24.15 or newer; this machine has 24.13.1.)

### How the tests are split

`vitest.config.mts` has two **projects**, told apart by the file's ending:

- `*.test.ts` runs in plain Node with **no `document`** (a guard test checks that, so a rule test can never quietly depend on a page).
- `*.test.tsx` runs in jsdom with Testing Library. A setup file (`src/test/dom-setup.ts`) removes what each test drew, because Vitest's globals are off and Testing Library cannot register that itself.

Shared sample data (a plan, a run, a preview, a kept check...) is in `src/test/fixtures.ts`, built to the same shapes the logic tests already use. A component test replaces **only what the server would answer** (`vi.spyOn(api, "...")`) and draws the real component with its real hook and rules.

### The three gaps of task 3, now covered

| Line | Test |
|---|---|
| `PlanView` prints `namedHeading(plan)` | a plan made again says "Code your request **and answers** name"; an ordinary plan says "Code your request names" |
| `PlanApply` uses `applyFormShown(preview)` | the Apply form is drawn for a change never applied, hidden while a change can still be taken back, drawn again after Keep when the server allows another apply, and hidden after Keep when it does not |
| `RunChecksList` prints `checks.used` | with 2 checks made and 3 used the heading says "(3 of 3)" and the count line says "No more can be asked for"; nothing is drawn for a run started without checks |

### The five parked fixes, each test-first (watched red, then green)

| # | Issue (where it was listed) | What changed |
|---|---|---|
| 1 | A new read kept the output confirmation ticked (AW) | `useRunChecks.read()` clears it too. First test of a React **hook** in the project |
| 2 | The "folder has changed" note and Start's reason were not announced to a screen reader (AW) | Each sits in a `role="status"` region that is **always on the page**; the words come and go inside it |
| 3 | The Plan again button did not check a model is set up (AO) | `replanBlocked(..., modelMissing)`: off, with the reason, when the page read the model's status and none is set up and *Don't use a model* is not ticked. A status that could not be read leaves the server to decide |
| 4 | A failed re-read of the apply preview was silent (AX) | An alert "The change could not be read again" with the server's words, saying what is shown may be out of date; it goes when a later read works |
| 5 | The tool's output box had no "cut" mark (AU) | **Half fixed**, see below |

**Fix 5 is partial, on purpose.** The server keeps only the last 4,000 characters of a tool's output and puts "..." in front. The page now says so in words, and recognises only that **exact shape** ("..." plus exactly the limit the preview states): a project's own leading dots are never taken for a cut, and an unknown limit says nothing. What was **not** fixed here: the sandbox itself keeps only the first 200,000 bytes of a run. The server knew that per test run (`truncated`), but the check item did not carry it, so the page could not say it. **Finished by slice BD** (2026-12-09, [the record](2026-12-09-sandbox-cut-slice-bd.md)): each check item now carries `output_cut` and the page says it; see [check-the-change.md](../../check-the-change.md).

## Proof the tests can fail (deliberate breaks)

Each break changes **one thing in the real source** so the page is wrong; the matching test file must then go red. Every source file is copied first and restored byte for byte afterwards.

| Breaks | What | Result |
|---|---|---|
| B1, B2 | the setup file's cleanup removed; the logic project given a document | both caught |
| B3 to B9 | the three task-3 gaps (heading, used/made, the empty list, the Apply form always, never, or only when nothing was applied) | 7 of 7 caught |
| B10 to B21 | the five fixes (confirmation kept, no live region, a missing model blocks wrongly or is never passed on, a failed read hidden or never cleared, any dots called a cut, any length called a cut, the limit never passed) | 12 of 12 caught |

**21 of 21 caught.** (A first run of the harness crashed on Windows text decoding before it recorded a verdict; it restored the file and was run again after the fix.)

## What the checks found

- **The strict typecheck found a real mistake in one of my new tests** (a plan field typed as a plain `string` where the literal `"none"` was needed). It is fixed; test files are type-checked like everything else.
- **The real-browser suite found a step that still expected the old behaviour.** After a new read of the offers it expected Start to be enabled "with the output confirmation alone", which was true only because fix 1's bug left the box ticked. The step now asserts that a new read clears the confirmation, that Start waits, and that ticking it again lets Start go. The failure is also proof that the step is sensitive to exactly this behaviour in a real browser.

## Numbers

- Web unit tests: **789 passed** (752 before, 37 new, 40 files), typecheck clean, production build compiles.
- Browser suite (real Edge, real API, scripted model): **193 of 193**. The first run gave 192 and one failure, the step described above; after its update the second run gave 193 of 193. I did **not** run a separate deliberate break in the browser for fix 1: the unit break B10 catches it, and the browser step's failure under the new behaviour shows the step is sensitive to it.
- No backend file changed, so the backend suites were **not** re-run for this task.

## Limits, said out loud

- **jsdom is not a real browser.** It has no layout, no scrolling and no styles, so "the page never scrolls sideways" and anything about looks stay with `npm run e2e`. A test that needs `scrollIntoView` gives itself one (the `PlanPage` test does).
- **Few components are covered.** This task covers the places the open issues pointed at (seven components in `components/plan/` and one hook). Most components still have only the browser suite. The tooling is now there for each to get tests when it is changed.
- **Nothing fails if the "components" project is removed from the config**: the tests would just stop being collected. A reviewer of the config should look for it.
- ~~**Fix 5 is half done** (above).~~ Finished by slice BD (the server's own cut is now said too).
