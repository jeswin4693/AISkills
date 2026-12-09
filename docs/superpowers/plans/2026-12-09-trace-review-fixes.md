# Slice BF, independent review and walk 2: the record (2026-12-09)

Slice BF put the requirement-to-test chain check on the Task Plan page ([trace-page.md](../../trace-page.md)). It was built with **no independent review**. This record covers three things done afterwards, on the same day: a second end-to-end walk, one independent review of slice BF, and the fixes.

## 1. Walk 2: a fresh clone of `main`, the real model, the real sandbox, real git, real Edge

Set up as the README says (a fresh clone, `.env` with the Gemini key, its own data folder, ports 8100 and 3100). Everything below was done through the page's own routes.

| Step | Result |
|---|---|
| Plan, answers, approval, suite | Plan in 4 s, tier 2. Suite `task-a17b5ee5` has 17 files and all its own checks passed. |
| **A real Claude Code agent writes the four task files** (the item slice BF left unverified) | 46 turns, 108 s, about 4 cents. It wrote requirements, design, tasks and test results from the suite's skills alone. Its copies of the plan files were byte-identical to the originals. The 14 tests it wrote all passed when run again. |
| Trace check on those files | The command, the API and the page agree: "chain complete", 5 requirements, 9 tests reported passed, 0 console errors on the page. Renaming one test made the result `gaps` and named the missing test. |
| A real run with self-checks | 48 s, 8 steps, 2 checks. The first check installed the one package from `pyproject.toml`, wheels only (slice BC, live). Tests: 6 before, 9 after. |
| Apply, branch (real git), Undo | One commit on a new branch; `HEAD` stayed on `main`; after Undo the files were as before. |
| "Who calls what" | Correct. |
| All 11 pages | Loaded with 0 page errors, 0 console errors, 0 failed requests. |
| A task plan for a public GitHub link (`jonschlinkert/is-odd`, no model) | Answered 200 with the repository named `owner/repo`; a repository that holds only a README was refused in words. |

Two observations, neither a defect in the product:

- **The model wrote junk once.** Gemini added `if __name__ == "__main羽根" or True: pass` to a test file. Every check said "no problem found", because none of them can see that. The verdict says "evidence, not proof" and the diff shows the line to the person.
- **The suite's "copy these files" step needs permission** in a headless run. The agent could not run `cp` and typed the files out instead; the copies were identical. A model typing a plan file is the kind of thing that could drift: a wording tweak in the suite's guidance is a possible later item.

Not walked: the Agent Builder, the Plugin composer, MCP reading, and the Testing Lab or Quality pages with a button pressed. The walk's servers were stopped, its clone (which held a copy of `.env`) and data were deleted, and nothing was left in the person's Claude Code settings or plugin folders.

## 2. The independent review (a fresh reviewer, who ran its own attacks)

Reviewed `a1767dd..32463c0`. Confirmed good: the order of the checks (hosted refusal, then the plan's gates, then the disk), the checker called unchanged, plain-ASCII output under 300 random hostile file sets, wording that holds, and 36 odd typed paths that never gave a 500 or showed a path. **No Critical** finding, and one Important item that this project's own precedent would call Critical (a hostile input that froze a worker, like slice AG's 78-second scan).

| # | Finding | Rating | Fixed |
|---|---|---|---|
| 1 | A 14 KB hostile task file made the checker work 8 s and answer 17 MB (lists searched once per item: the work grew with the SQUARE of the input); 40,000 design file names took 10 s | Important (Critical by precedent) | yes, test-first |
| 2 | On Windows without long paths, a project path of 209 to 259 characters gave a false "nothing to trace yet" (the system said "no such file" and the checker believed it) | Important | yes |
| 3 | A network path typed with mixed slashes (`/\host\share`) passed the guard, and `resolve` then contacted the host (a leak of the person's credentials if the host is real) | Important | yes, also in `builder/repository.py` which held a copy |
| 4 | A green "Complete" badge beside tests reported failed or not run | Important | yes |
| 5 | A pasted path in quotes was refused with no hint | Minor | yes, one pair of matching quotes is removed |
| 6 | `\\?\C:\...` was refused as "Network paths are not read" | Minor | yes, its own words |
| 7 | The command-line hint "(run this from the project folder, or give --folder)" was shown on the page, and the headline could not tell a wrong folder from "not written yet" | Minor | yes, the hint is printed by the command only, never into `--json`, and the headline says both reasons |
| 8 | "never shown back" beside "Folder checked: <name>" | Minor | yes |
| 9 | A file symlink inside the task folder, pointing outside the project, was followed by the read | Minor | yes, a file that leads out of the task folder is not read and is named as a problem |
| 10 | Lists cut without saying how many were left out (20 problems a row, 200 a report; tests a row not cut at all) | Minor | yes, every cut says how many; tests are limited per task folder (1,000) and shown per row (50) |
| 11 | `realpath` outside the guarded block could surface as a 500 | Minor | yes, "could not be examined", with the system's text never repeated |
| 12 | The window between the link check and the read; a 422 before a 403 when hosted | Minor | no: the first is theoretical, the second harmless |

## 3. How the fixes work (and why)

- **Bounded work.** Names are remembered in sets, never searched for in lists. At most **1,000 named tests** are looked up for one task folder, at most **200 files** are read from one task or one design, 50 tests are written out for a row, and 20 problems a row and 200 a report are kept. Every cut says how many were left out, and a test that was not looked up is never called found.
- **Long paths.** Every disk-touching call in the checker goes through `long_path()` (the extended-length `\\?\` form on Windows, with the `\\?\UNC\` form for shares). `realpath` stays on plain paths.
- **Typed paths.** One helper module, `conductor/typed_paths.py`, judges a typed folder as TEXT before any call that could touch the network: `is_network_path`, `is_device_path`, `unquoted`. It is used by the page's route and by the Repository page's folder check, so the two cannot differ.
- **The page.** A complete chain with a test reported failed or not run is **amber**, and its headline says how many. The not-started headline gives both reasons. A row whose test list is cut says so, and the count of its tests is the true count.

## 4. Evidence

| Suite | Result |
|---|---|
| Backend, Windows, 6 workers | **6,460 passed / 1 failed / 26 skipped** (6,487 tests: 41 new, 6,446 before). The one failure is `test_github_link.py::test_simultaneous_requests_for_a_fresh_copy_share_one_download`, not touched by this work: it failed under load, **passed alone 3 of 3**, and passed on Linux in the same round. It starts six threads at once and expects two downloads in all; a thread that starts late, after the first download finished, may legitimately start a second, so the test depends on how fast threads start (the same class slice BE fixed for another test). **Not fixed in this round; made deterministic afterwards in [slice BG](2026-12-09-flaky-test-slice-bg.md).** |
| Backend, Linux git 2.47.3 | **6,432 passed / 55 skipped / 0 failed** (6,394 / 52 before) |
| Web | **870 passed** (859 before: 11 new) and a clean typecheck |
| Browser, real Edge | **199 of 199** (no new step; the one that pinned the old "nothing to trace yet" sentence was updated). My first attempt failed to start at all because I had not set `SKILLFORGE_PYTHON` (the suite used a bare `python` with no backend); a mistake of mine, not a product problem. |
| Deliberate breaks | **62, all caught in the end.** Backend 42 (C1 to C31 in the checker, V1 to V11 in the view and the folder check): 38 caught first time and **4 survivors, all weak tests of mine**: a design file named twice, a task's file named twice and a task's test named twice (nothing looked at the lists those two build), and the command's hint printed inside `--json` (nothing ran the command with `--json` on an empty folder). New tests for each, then the four were re-run and caught. Page 20 (F1 to F20): 19 caught first time and **1 survivor**: the note under a requirement's tests was drawn as an empty paragraph for every requirement, which no test could see; the test now asserts there is no paragraph at all. |

Things worth knowing about the method:

- A break run reads the files it breaks, so **I did not read the source during the run for facts**. I did once, by accident, and saw `"tests_left_out": 0` in the answer builder: that was break C12 in place, not the real code.
- The link-out tests need a file symlink, which Windows only allows with a privilege this machine lacks: two tests skip here. They are covered by a test that pretends `realpath` answers a path outside the folder, and they run on Linux.
- The long-path test builds a folder of 237 and 280 characters; it skips when Windows has `LongPathsEnabled` on, and it skips on Linux, where the 259-character limit does not exist.

## 5. Not done, and why

- The window between the link check and the read (a file swapped for a link after the check): theoretical for a local, single-person tool, and the result is one found-or-not bit.
- A 422 for a bad body before the hosted 403: harmless, the route is off when hosted.
- The command `skillforge trace` prints no "run this from the project folder" hint: the person gives the task folder there, and the command already refuses a folder that is not there.
- The second timing test of the GitHub link (above): done afterwards, slice BG.
- A wording tweak in the suite's "copy these files" step (walk 2, second observation).
