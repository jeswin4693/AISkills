# Slice BB task 3: the smaller issues of earlier reviews: the record

Task 3 of the local-first phase (slice BB). The independent reviews of slices AN, AO, AU, AV, AW and AX each left a list of **Minor** issues (small, none loses data or says something false about a person's folder). This task took the ones worth fixing, **test-first** (every new test was run on the old code and failed first), and then broke each fix on purpose (a **deliberate break** = change the fix a little, run its tests, and expect them to fail; a break that survives means a weak test). The user-facing doc of each slice now strikes through what was fixed and says what is still open.

## What was fixed (16 of 40)

| Slice | Issue | Fix | Commit |
|---|---|---|---|
| AU | A test run that exits 0 and prints nothing of the runner's own was shown as "passed" (for example a project that ends the process at import) | Before the change it is "could not run"; after the change it is a **failed** check; a cut-off output is not treated this way, so a chatty project that really passed stays a pass | f91b1f9 |
| AU | A proposed file the copy had left out (second name on disk, too big, unreadable) was said to have "changed since the run read it" | The headline is true for every cause; the detail lists the files in two groups, "not in the copy" and "not as the run read them" | f91b1f9 |
| AU | A comment in `builder/erase.py` said a person "has none" of something it has | Comment corrected | a704005 |
| AW | The stop verdict said "after two different changes", untrue for A, B, A | "in two of the checks", and the model's own instructions say the same | f91b1f9 |
| AW | `make_checker` showed the text of any bare `ValueError` | Known refusals keep their words; any other `ValueError` is a fixed sentence and its text goes to the log only | f91b1f9 |
| AW | The count line omitted "No more can be asked for" when asks that could not be made used up the limit | The page looks at the larger of `made` and `used` (different numbers on purpose) | f91b1f9 |
| AW | `describe()` did not clean the failing output itself | It uses slice AU's `clean_output` | f91b1f9 |
| AW | At Start, "no sandbox" was said before the consent check | Consent first, as the docstring said | f91b1f9 |
| AW | The stop verdict printed empty brackets for a damaged saved state | Brackets left out when there is nothing to show | f91b1f9 |
| AX | The "latest apply" was the newest by time, not the live one | The preview looks for the live apply first | a704005 |
| AX | The preview's "nothing was applied" sentence stayed after the folder was written | Qualified once the folder holds the change (live or kept) | a704005 |
| AX | After Keep of an interrupted apply, the page hid the Apply form for good | `applyFormShown`: the form is drawn whenever the server says another apply is possible | a704005 |
| AX | Comments in `types.ts` said an error is never a path | Comments say what is true | a704005 |
| AN | The page counted characters the server removes, and said "not saved" about an answer that was already saved | The page removes the same characters (code-point ranges, so no invisible character sits in the file); a backend test compares the page's ranges with the server's own `clean()` for every code point up to U+3000, so the copy cannot drift | c805394 |
| AO | A link to a different GitHub repository was downloaded before it was refused | The link is read (no download) and compared with the plan's repository first; a folder is still compared after it is found | 1cf88f5 |
| AO | A name found only in an answer was listed under "Code your request names" | For a plan made again the heading says "Code your request and answers name", in the Markdown and on the page, with the same words | 1cf88f5 |

**Deliberate breaks: 73** (30 for the AU and AW fixes, 13 for AX, 13 for AN, 17 for AO). Every one was caught in the end; **2 were equivalent changes** (a different way to write the same behaviour), and a few first-time survivors were weak tests of mine that I strengthened (for example one oracle test over every code point for the AN fix, and an "only control characters" case for AW).

## What was left open (24), and why

None of these loses data or tells a person something false; each is written in its slice's doc.

| Slice | Left | Why |
|---|---|---|
| AU (7) | The output box has no "cut" mark of its own (**fixed later**: slice BB task 5 and slice BD); a link swapped in during the copy; a refused job leaves a "working" row until restart; a container left after a killed server; compile checks always use Python 3.13 and Node 22; test commands are offered from the project's folder, not the copy; no live test of a hanging test, an output flood or CRLF with a hostile `.gitattributes` | Documented limits, or they need a rare race, an attacker with write access, or a long real-container run to show |
| AV (4) | Consent not tied to the exact list; a prune can race an entry just used; no lock between two server processes; a mount source checked once | The reviewer's "plausible", not reproduced; only reachable with two servers or a change inside a few milliseconds |
| AW (4) | A second Start with different choices returns the running run; the package confirmation is stored once; another folder keeps the output confirmation ticked; two notes are not announced to a screen reader | Visible on the page and not a bypass; the screen-reader one is the first candidate if accessibility matters |
| AX (6) | A Windows case rename; folders made before each is judged for a link; two refusal sentences do not name their file; a failed re-read of the preview is silent; `POST .../apply` answers 201 for a failed apply; a later `replace_text` on an emptied file | Each needs a clock step, a link swapped in milliseconds, or a different client to matter; the 201 is a contract another client may read |
| AO (3) | A model question that starts with `# ` can render as a heading in the Markdown; the button does not check a model is set up; only the first 20 answers of a very long chain are used | The Markdown is a record to read and the fix means cleaning model text in about ten places; the server refuses before anything is sent; a design cap |

My earlier guess of "about 30 still open" was rough. Counted in the docs of these slices: **24 open**.

## Checked (final state of the tree, 2026-12-08)

| Gate | Result |
|---|---|
| Backend, Windows (`python -m pytest -n 6`) | **6,188 passed, 22 skipped, 0 failed** (6:56). It was 6,163 before this task: 25 new tests |
| Backend, Linux git 2.47.3 (`scripts\linux-tests.ps1`, the last code commit) | **6,161 passed, 49 skipped, 0 failed** (3:00); the 6 warnings are a deprecation notice from a library, not our code |
| Page unit tests and typecheck | **752 passed (30 files)**, typecheck clean, production build OK |
| Browser suite (real Edge, real API, scripted model, side ports 3100/8100) | **192 of 192**. The first run was **191 of 192** |

**The one browser failure was a stale expectation of mine.** Part 1 changed the stop sentence on the server; the browser step still looked for the old words. No backend or page-logic test knew about it. It is fixed (the step and every live place that repeated the sentence: README, CLAUDE.md, roadmap, conductor doc, check-loop doc).

## Honest limits

- Three small changes to page components are covered only through the browser suite passing, not by a test that exercises the new behaviour: `PlanView.tsx` calls `namedHeading` (nothing renders that line with a plan made again), `PlanApply.tsx` uses `applyFormShown` (the "form after Keep" case is covered by a unit test of the function, not by a click), and `RunChecks.tsx` passes `checks.used` (same). This is the gap the next tasks should close.
- The wording of the stale-check headline and the stop verdict is checked on the server and, for the stop verdict, in the browser; the dated design and plan files of slices AU and AW keep the first wording as history.

## Lessons

1. **A wording change is a change to a contract.** Another layer may assert on the exact sentence. Search the whole tree (including `frontend/e2e`), not only the folder you edited.
2. **Count before you write a number in a commit message.** I wrote 13 breaks for a commit that had 17; found while writing this record and corrected before anything was pushed.
3. **PowerShell's `*>>` redirect writes UTF-16 or a byte-order mark and CRLF**, which a plain `tail | grep` monitor cannot read. A monitor on such a log must strip them first (`tr -d '\000\r'`).
