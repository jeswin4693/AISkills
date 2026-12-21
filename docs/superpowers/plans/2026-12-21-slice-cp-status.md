# Slice CP: status on 2026-12-21 (19:30): what is built and what is held

Slice CP is the "Important" list of the closing evaluation of the project ("production ready for local use", no Blocker found). Four helpers built it on `main` at the same time, each on its own files. **Part of it is pushed now; the rest is held for a free hour.** This page is the one place that says which is which.

**How it was checked before this push:** every helper wrote its test first, saw it fail, and then broke its own work on purpose to see the tests catch it. The whole backend suite ran once on the combined work (result in the last section). **Not done on this push:** an independent review, and the one full `python scripts\gates.py --live` run (about 50 minutes; the last one, on `2ab1cfe`, took 51:39).

## Built (in this push)

| Part | What a person gets | Where |
|---|---|---|
| Server lock | A second `serve` on the same data folder is refused, even on another port, in plain words (it used to mark the first server's running jobs failed and delete its working copies). The lock is the operating system's own, so a crash leaves nothing to clean up. | `serverlock.py`, `cli.py`, [database.md](../../database.md) |
| Sandbox sweep | At `serve` start, a leftover sandbox container (exact names only, older than 10 minutes) is killed. It runs in a background thread and does nothing without a Linux engine. | `sandbox/docker.py`, [sandbox-wsl.md](../../sandbox-wsl.md) |
| Copy before an upgrade | Before a database upgrade the server saves a consistent copy (`skillforge.db.before-<revision>-<time>.bak`, the newest 3 are kept); if it cannot, nothing is upgraded. | `db/database.py`, [database.md](../../database.md) |
| Model bad day | Retry stays when the main model was only busy and the backup answered 400; the person sees one plain sentence per kind of error (no provider text, no organization id or billing link); an expired Gemini key is "check the key"; "Test my models" says one tiny question proves little. | `providers/`, `ai/`, `builder/`, [ai-engine.md](../../ai-engine.md), [settings.md](../../settings.md) |
| Honest gates | A skip reason nobody listed turns a gate `unclear` instead of `passed` (`scripts/gates_skips.py`); every skip reason is now read (the old table hid 12 of 51); a missing grammar pack fails with a plain message and a grammar that could not be downloaded says so (`unclear`); 7 fragile timing assertions have wider margins. | `scripts/`, `backend/tests/`, [run-every-gate.md](../../run-every-gate.md) |
| Docs | A fresh-machine README and update guide, the 104,000-character roadmap line split into 44 paragraphs (0 words lost), `api.md` names all 108 routes (guarded), the README layout tree is true (guarded), the button is "Build this as a skill", and a new [developer guide](../../developer-guide.md). | `README.md`, `docs/` |

## Held: not done yet

**A. The whole slice**
1. An independent review of the combined change (a fresh reviewer, as for every earlier slice).
2. ONE full `python scripts\gates.py --live` run on the final commit, then its numbers here and in the README and the roadmap.
3. The Linux gate prints no skip reasons (its 130 skips are not checked against the allow-list): add `-rs` to `scripts/linux-tests.ps1` (it appends its own `-rfE` last, and the last `-r` wins) and learn the reasons from one Linux run.

**B. A line on the Settings page.** "One tiny question passing does not prove a real-size job will" is printed by `models --test` but not yet by the Settings page (`frontend/src/app/settings/page.tsx` around lines 168-171, and `MyModel.tsx`). When it is added, change the sentence "The Settings page does not print that line yet." in `docs/settings.md` and the last paragraph of the new section in `docs/ai-engine.md`; a guard test (`test_the_doc_is_right_that_the_settings_page_does_not_print_the_note_yet`) fails the moment the page gets the line, to force that edit.

**C. Documents**
- In [ui.md](../../ui.md) and [try-it-yourself.md](../../try-it-yourself.md) bold must mean only text on the screen (now it is also used for emphasis). The guard `test_every_name_in_bold_in_the_page_guides` is marked strict `xfail` (expected to fail) until then; it fails on purpose the day the guides are fixed, so the marker must be removed.
- A full per-page rewrite of ui.md, a fuller walk-through of the newer pages in try-it-yourself.md, its Part 1 expected-output lines (for example "hotspots lists cli.py as the riskiest file") not checked against the code, and `docs/environment-notes.md` not checked.
- The roadmap still holds three old phrases that point at the wrong place: "details in the next column", "see the next column" and "(see the end of this row)" (the status lives in the D2 section now).
- A git version mismatch: [linux-tests.md](../../linux-tests.md) says the no-lazy-fetch guarantee needs git 2.45, while `graph/gitenv.py` and [guarded-git-reads.md](../../guarded-git-reads.md) say 2.44. Not checked which is right.

**D. Checks not finished**
- Not broken on purpose: CP-3's Node-version, missing-tool, ports and update-steps guards; CP-4's widened tests in `test_person_limits.py`, two in `test_review_ad_ae.py` and the grandchild one in `test_gates_run.py`; CP-1's "lock taken after `Builder.default`" break.
- The widened timing tests were not run under heavy CPU load (one stall of 4.86 s showed up in 1 of 12 runs with 16 busy loops on 14 cores).
- The Linux branch of the lock (`fcntl`) was not run, only the Windows one (`msvcrt`); the Linux gate will run it.

**E. Items of the evaluation not started**
A sixth short walk with one real Agent Builder run (never done with a real model); about 20 messages that still show Python type names; a log file; `--version`; refusing "install into a folder" on a network path; port 3000 trust; pruning the `graphs\` cache (28 MB); the Ctrl+C hang; the symlink read in `conductor/rules.py`; the grammar download on first use; the half-broken API docs page. Two small things CP-2 saw: the hint for a missing or bad backup model says `LLM_MODEL` (it should say `LLM_FALLBACKS`), and the provider's own reason is no longer shown or logged, so only "HTTP 400" is left to look at.

## Things to know when the full gate run is done
- The backend gate says `unclear` and names the reason when a test skips with a wording that is not in `scripts/gates_skips.py`: add the line there, or reword the skip. A grammar that could not be downloaded also gives `unclear` on purpose (the language tests did not run).
- `docs/run-every-gate.md` should say how long a full `--live` run takes (51:39 on 2026-12-21).
