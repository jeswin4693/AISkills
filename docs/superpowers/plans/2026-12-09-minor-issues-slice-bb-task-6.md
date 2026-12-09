# Slice BB, task 6: what to do about the open smaller issues, F4 and F5 (2026-12-09)

Task 6 of the local-first phase (slice BB) is the **decision** task: the first walk (task 4) left two findings (F4, F5), and the reviews of slices AU, AV, AW, AX and AO left **24 smaller (Minor) issues** open (task 3 fixed 16 of 40). For each one this record says: fixed now, parked until the page has a way to test it, or accepted as a limit, and why.

**The owner's instruction for this task (2026-12-09): go on with development and put testing on hold.** That was read as: task 5 (a safety net for page components) is **not done**, and the long full runs (the whole backend suite, the web suite, the browser suite, the Linux git run) are **not run** until the hold is lifted. **The owner lifted the hold later the same day and the full suites were run: see "What was run".** Each fix still got its own small test **written first and watched failing** (the project's rule), and each fix was broken on purpose to prove its test can fail. See "What was run" for exactly what that means.

## Fixed now (3)

| | Issue | Fix | Commit |
|---|---|---|---|
| F4 | `suggest` told the model (and a person reading `--facts-only`) that the biggest functions of a repository were **"large"** whatever their size, so a 3-line function was "large" in a tiny repository | A function needs **`MIN_LARGE_LINES` = 40** lines to be called large (my choice of number, a judgment, named and commented in `suggest/facts.py`); the filter runs **before** the cut to the top few, so the top few are chosen among functions that qualify | `3c6f0f3` |
| F5 | An automation idea from Suggest was sometimes **refused by the skill builder as "a tool, not a skill"**, because the prompt defined an automation as "a script, check or hook that runs without an agent" and the model worded the requirement as a program | The Suggest prompt and the schema description the model reads now ask for the requirement **as a skill, never as a program**, for both idea categories (the Repository page's button already says "Build this as a skill"); the automation definition no longer says "runs without an agent" | `67704aa` |
| AX Minor 4 | Two refusal sentences did not say which file ("That path is outside the project folder", "That path could not be checked"), and one pointed a person at `<allowed_files>`, a tag of the model's own prompt | Both name the file (it is already a plain, cleaned path there); the unlisted-file sentence uses plain words; what the operating system said is still never shown | `c105b35` |

## Parked with task 5 (5): all five fixed in task 5 (the fifth only half)

> **Update, the same day:** slice BB task 5 built the way to test a hook or a component, and these five were then fixed test-first: see [the task 5 record](2026-12-09-component-tests-slice-bb-task-5.md). The fifth (the output box's cut mark) was only half fixed then: the page said when the start of the output was cut, but not that the sandbox kept only the first 200,000 bytes. **Slice BD finished it** (see [its record](2026-12-09-sandbox-cut-slice-bd.md)).

These are all **page** code: React hooks and components. The page has **no way to test a hook or a component** (no testing library, no `renderHook`; only plain functions in `frontend/src/lib/*.ts` have unit tests, and everything else is covered by the browser suite). Under the project's rule "no production code without a failing test first", a one-line change to a hook cannot be made honestly today. **Task 5 (the page's test safety net) is what unblocks them**, so they wait for it:

| Slice | Issue | Why it matters, and the likely fix |
|---|---|---|
| AW | A new read of another folder clears the other choices but keeps the **output confirmation** ticked (`useRunChecks.read()`) | A consent should not outlive what it was about; one line, `setConfirmOutput(false)`, like the three choices it already clears |
| AW | The "folder has changed, read it again" note and the reason Start is disabled are plain paragraphs, **not announced to a screen reader** | `role="status"` (or `aria-live`) on two paragraphs; first candidate if accessibility matters |
| AO | The **Plan again** button does not check that a model is set up | The server refuses before anything is sent, so nothing is lost; the page could say so first |
| AX | A **failed re-read of the preview** is silent when an older preview is already shown | The page should say the preview may be out of date |
| AU | The check's output box has **no "cut" mark** of its own | The text is clipped to 4,000 characters; the page could say so. **Done later:** slice BB task 5 said the 4,000-character cut and slice BD said the sandbox's own 200,000-byte cut |

## Accepted as limits (18), and why

None loses data or tells a person something false about their folder. For a program that runs only on the owner's own computer, each is either unreachable without an attacker who already has the computer, reachable only in a window of milliseconds, a **documented** limit, or a deliberate design choice. Each stays written in its slice's doc.

| Slice | Issue | Decision and reason |
|---|---|---|
| AU | A link swapped in during the copy | Needs someone with write access to the project during the copy: they already own the folder |
| AU | A **refused job leaves a "working" row until restart** | **Investigated:** `Jobs.submit` refuses only after the pool is shut down, that is, while the server is closing, and the next start fails every working row. The same save-a-row-then-submit pattern is at about **13 call sites** (evals, scans, builder sessions, suggestions, runs, checks), so fixing one would be inconsistent and fixing all is a refactor out of proportion to a window that exists only at shutdown |
| AU | A container left after a killed server | A documented limit that needs the server killed in the middle of a check (not looked into further in this task) |
| AU | Compile checks always use Python 3.13 and Node 22 | A documented limit ([check-the-change.md](../../check-the-change.md)) |
| AU | Test commands are offered from the project's folder, not the copy | Offered from the folder the copy is made from, so the same project files; a documented limit |
| AU | No live test of a hanging test, an output flood, or CRLF with a hostile `.gitattributes` | A test gap, not a defect found: it would need a long real-container run to show anything (not tried in this task) |
| AV | Consent is not tied to the exact package list | The strict readers refuse anything but a plain registry list; the page says what is sent |
| AV | A prune can race an entry just used | An entry used in the last 15 minutes is never pruned; needs a change inside milliseconds |
| AV | No lock between two server processes | One server per data folder is how the product runs locally |
| AV | A mount source is checked once | Needs the mount source changed during one check |
| AW | A second Start with different check choices returns the run that is going | Visible on the page, not a bypass; the run shows its own choices |
| AW | The package confirmation is stored once | The strict readers still apply at every check; the list is shown |
| AX | A Windows case rename (`App.py` / `app.py`) | Only when the plan's list differs in case from the disk |
| AX | Folders are made before each is judged for a link | A link swapped in during milliseconds between the plan and the write |
| AX | `POST .../apply` answers 201 for a failed apply | The status is in the body, and the page reads it; changing the code is a **contract change** for any other client |
| AX | A later `replace_text` on an emptied file is refused as "did not keep the text" | Concerns the run, not Apply; the model is told in words |
| AO | A model question that starts with `# ` can render as a heading in the Markdown | The Markdown is a record to read; the fix means cleaning model text in about ten places |
| AO | Only the first 20 answers of a very long chain are used | A design cap, said in the doc |

**Count:** 24 open before this task = 1 fixed (AX Minor 4) + 5 parked + 18 accepted. **F4 and F5** were findings of the walk, not of a review; both are fixed.

## What was run (said plainly)

| Check | Result |
|---|---|
| F4: `test_suggest.py`, `test_no_model_message.py`, `test_cli_github.py` | **73 passed** (3 new tests; all 3 failed first on the old code) |
| F5: `test_suggest.py`, `test_repository_review.py`, `test_repository_api.py` | **65 passed** (1 new test; failed first) |
| AX Minor 4: `test_runner_actions.py`, `test_runner_loop.py`, `test_runner_checks.py` | **192 passed** (2 new tests; both failed first) |
| The other ten backend test files that reach Suggest (found by a search for every test that imports or calls it: erase, GitHub link, accounts, skill requirements and build, model wiring, quality report, evidence) | **434 passed** (`-n 6`, 53 s). So **all 15 files that reach the Suggest change and all 3 that reach the runner change were run: 18 files, none failed** |
| Fact ids | A search found only `"F1"` (the overview fact, which never shifts) and `"F999"` hard-coded in tests, so removing `large_function` facts cannot shift an id a test relies on |
| Deliberate breaks | **10, all caught**: F4 2 (the `>=` turned into `>`, the filter removed), F5 3 (the phrase weakened in the prompt, the old definition brought back, the phrase weakened in the schema), AX 5 (each file name dropped, the tag put back, a policy flag flipped, the operating system's text shown) |
| **Full suites, run afterwards** (the hold was lifted the same day; commit `b9b2b77`, tree clean before and after) | **Backend, Windows, `-n 6`: 6,201 passed, 0 failed, 41 skipped** (8 min 51 s). **Backend, Linux git 2.47.3: 6,193 passed, 0 failed, 49 skipped** (3 min 51 s). **Web: typecheck clean, 752 passed (30 files), production build OK. Browser suite (real Edge): 193 passed, 0 failed.** The total of tests collected is 6,242 (6,210 before), 32 more: the new tests of tasks 4 and 6 |
| The 41 skips | **19 more than the 22 of the last full Windows run.** Right after the run `sandbox-status` first said "WSL did not answer in time" and a minute later "AVAILABLE", so the likely cause is the sandbox check timing out while 6 workers ran (the live sandbox tests skip without a Linux Docker). **This is an inference: the run did not print skip reasons.** To make sure those tests ran, the 5 files that depend on the sandbox were re-run alone with Docker up: **104 passed, 3 skipped** (the 3 are opt-in: they need `SKILLFORGE_LIVE_NETWORK=1`); then `test_install_live.py` with the network on: **9 passed, 0 skipped** |
| Not run | The hosted phone-size check (`npm run e2e:phone`, needs a different build and is outside the local-use scope), `frontend/e2e/live.mjs` (a real model; not part of `npm run e2e`), and a real-model run of F5 |
| **Not done** | A **real model run** of F5. The test pins the wording in both places a model reads it; **only a real run shows whether a model obeys it**, and one run would be one sample of a model that varies |

## Honest limits

- **F4's 40 lines is a judgment**, not a measurement. It is a named constant, so it is one line to change; a function of 39 lines is simply not called large.
- **F5's test pins words.** It stops the old, program-shaped definition from coming back; it cannot prove a model writes a skill-shaped requirement.
- The AX wording change touches a sentence the **model reads as feedback**; no test pinned the old words (searched in the backend, the page and the browser suite), and the model's own instructions still say where its allowed files are.

## Lessons

1. **An untested layer blocks its own fixes.** Five of the 24 are one-line page changes that cannot be made test-first until the page has a way to test a hook. A gap in tests is also a gap in what can be repaired; that is the real reason task 5 matters.
2. **Check how many places share a pattern before fixing one.** "A refused job leaves a working row" looked like a single bug in one file; the same two lines are at about 13 call sites, and the real trigger is only server shutdown. The honest decision was to accept it and write that down, not to patch one site.
3. **A test that errors is not a test that fails.** The F4 tests imported a constant that did not exist, so on the old code they would have errored, not failed. Adding only the constant (no behaviour) first gave a real red result showing the exact bug sentence: `one_below ... is large: 39 lines`.
4. **`pytest -q` twice hides the summary line** (this project's config already adds one `-q`): a break harness that greps `passed|failed` printed nothing for a passing run. Read the line, or drop the extra `-q`.
