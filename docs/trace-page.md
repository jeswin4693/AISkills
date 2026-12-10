# "Do the task files line up?" on the Task Plan page (slice BF; a small fix's results since slice BL)

The command `skillforge trace` ([traceability.md](traceability.md), slice AR) checks whether the four files an agent writes for an approved plan **refer to each other correctly**. Until now it was only a command and a script. This slice puts the **same checker** on the Task Plan page as section **12**, for an approved plan, so a person who works from the web page can see the answer. Design: [superpowers/specs/2026-12-09-trace-page-design.md](superpowers/specs/2026-12-09-trace-page-design.md).

**It never says the work is right.** The page says whether the *references* line up (a requirement has a design, a task, a test found in the project and a reported result). Its headline is chosen by code from the checker's outcome code, and the checker's own "Not checked: ..." sentence is always on screen.

## In plain words

| Question | Answer |
|---|---|
| What is it? | A section on the Task Plan page (and a route behind it, `POST /api/plans/{id}/trace`) that reads the four files an agent wrote in your project (`01-requirements.md`, `02-design.md`, `03-tasks.md`, `test-results.md`) and lists each requirement with what it points at. |
| Why is it needed? | An agent can leave a requirement with no task, or a task with no test, or name a test that does not exist. On the page you can see that in a second, the same way the command shows it, without opening a terminal. |
| How does it work inside? | You give the project folder. The server takes everything else from the **approved plan**: the task folder is named after the plan's fingerprint (`task-` and 8 hex digits, the same name as the suite), and the list of allowed files is read from the suite's own `rules.md`. It then calls the checker **unchanged** (`trace_chain.check`, `as_json`), so the page and the command cannot disagree. |
| Where is this used? | ERP example: "change request R1 is met by this change to the posting code (design), done in task T1, and proved by this named test, which the agent reports ran" is the chain an auditor asks for. The page shows that the chain is *there*, not that it is *true*. |
| A tiny example | `R2` has a design and a task, but its task names a test that is not in the project. The page shows `R2` first, marked **Gap**, with the checker's sentence on what is missing, and the headline says "The chain has gaps: 1 of 2 requirements has a gap." |

## What a person sees

For an **approved** plan, under the run sections (after 11), **12. Do the task files line up?**

- the sentence "Reads only: no model is asked, nothing is sent anywhere, and nothing is written, run or changed." and "This checks that the files point at each other, not that the work is right: ...";
- a box for the **project folder** (filled from the folder the plan form had), and the button **Check the task files**. The button is off, with the reason said in a live region, until there is a folder that is not a link;
- the result: a badge (Complete / Partial / Gaps / Not started / Unreadable) and one headline; the project's **name** (never its path) and where it read (`.skillforge/tasks/task-xxxxxxxx/`); the requirements, **gaps first** (up to 200, and how many are left out is said), each with its counts, its own problems and its tests (found or not, and what a result line reported); the problems of the chain as a whole; the tests a result line reported failed or not run (up to 30, the rest counted); **what did not run**; the test counts; and the checker's "Not checked" sentence;
- a **complete** chain in which a test was reported failed or not run has an **amber** badge and says how many in its headline;
- a requirement with more than 50 tests lists the first 50, says in its own line how many are not listed (every test is still checked and counted: the number of tests on the line is the true number);
- when the box holds another folder than the one checked, a note says the result is for the folder checked before;
- for a plan of **tier 0** the section says so ("This plan's tier has no requirements phase and no test phase, so its suite has nothing to trace.") and offers no form; for a plan of **tier 1** (a small fix) it checks the one file such a task writes, `test-results.md`: see [A small fix](#a-small-fix-the-results-check-on-the-page-slice-bl) below. (Until slice BL the section said a tier 1 plan had "no task files", which stopped being exact when slice BK gave it `skillforge trace --results` ([trace-results.md](trace-results.md)).)

## The headline, by outcome code

| Outcome | Headline |
|---|---|
| `complete` | "The chain is complete: every requirement has a design, a task, a test found in the project and a reported result." When a result line reported a test **failed or not run**, one more sentence follows ("But N tests were reported failed or not run: see below.") and the badge is **amber, not green**: the checker counts a failed test as *reported*, not as a gap, so the word "complete" is true, but a green badge alone would hide the failure (found by the independent review) |
| `partial` | "No gap in the checks that ran, but N checks did not run: see below." (**never** "complete") |
| `gaps` | "The chain has gaps: N of M requirements have a gap." |
| `not_started` | "There is nothing to trace: no task files were found in that folder. Either the agent has not written them yet, or this is not the folder it worked in." (a wrong folder cannot be told from "not written yet", so both reasons are said) |
| `unreadable` | "A task file could not be read, so nothing could be traced." |
| anything else | "The check gave an answer this page does not know, so it says nothing about the chain." (the answer is never echoed, and never green) |

A test holds every headline against the words *safe, correct, right, works, tested, verified, proven, done, finished, good*.

## The route

`POST /api/plans/{id}/trace` with `{"folder": "<absolute path>"}` (a POST because the CORS policy allows only GET, POST and DELETE, and a path does not belong in a URL). In `conductor/trace_view.py` and `api/plan.py`.

| Answer | When |
|---|---|
| 200 | the checker's JSON (`outcome`, `rows`, `problems`, `counts`, `notes`, `attention`, `not_checked`) plus `suite` (the task folder's name), `project` (the folder's **name**) and `checked` (whether the allowed list and the repository were given to the checker); every answer also has the checker's `mode`, and a small fix's has `tests` and `tests_left_out` in place of requirement rows (below) |
| 400, in words | a tier with neither a requirements phase nor a test phase (tier 0); a record that no longer matches the plan; a folder that is empty, relative, a network path in **any mix of slashes** (judged as text, before anything is asked of the system, because asking about `/\\host\share` makes Windows contact the host), a path in the `\\?\` or `\\.\` form (its own words: write the folder the usual way), a GitHub link (nothing is downloaded), not there or not a folder (a path **in quotes**, as Windows' "Copy as path" gives it, has one pair of quotes removed first); a task folder that is a link or junction leading out of the project |
| 409 | the plan is not approved |
| 403 | the hosted version (a folder on the server is not the person's folder; the words say to use the local app or the command line) |
| 404 | an id that is not there, or is another person's |
| 422 | an empty or over-long folder text, or a field the route does not know |

It asks **no model**, writes **nothing**, stores **nothing**, runs nothing, and needs no migration and no new library. The person's path is **never in an answer** (a test dumps the whole JSON and looks for the path as JSON writes it, with Windows' doubled backslashes). A task folder that does not exist yet is not an error: it is the outcome `not_started`.

## A small fix: the results check on the page (slice BL)

Slice BK gave a tier 1 task (a small fix) its own check, `trace_chain.py --results` and `skillforge trace <folder> --results` ([trace-results.md](trace-results.md)), because such a task writes only `test-results.md`. This slice puts that check on the **same section 12**, so a person who works from the web page sees it too. Design: [superpowers/specs/2026-12-10-trace-results-page-design.md](superpowers/specs/2026-12-10-trace-results-page-design.md); record: [superpowers/plans/2026-12-10-trace-results-page-slice-bl.md](superpowers/plans/2026-12-10-trace-results-page-slice-bl.md).

| Question | Answer |
|---|---|
| What is it? | The same section and the same route, `POST /api/plans/{id}/trace`, for an approved plan of **tier 1**: it reads `test-results.md` in the task folder and lists each test the file names, whether it **exists in the project**, and what the result line says. |
| Why is it needed? | The page still told a person that a tier 1 plan had "no task files", which was no longer true after slice BK, and offered nothing. |
| How does it work inside? | `process.trace_mode(tier)` (slice BK) is the one rule: a requirements phase means the chain, only a test phase means the results check, neither means nothing. `trace_project` calls `trace_chain.check_results(task, project)` and `as_json` **unchanged**, so the page and `skillforge trace --results` cannot disagree. The page asks the same question and **draws what the answer's own `mode` says**, so the two cannot disagree about what was checked either. |
| Where is this used? | ERP example: "the posting fix names `tests/test_posting.py::test_credit_note_rounding` and says it passed": the page shows that the test is really in the project and has one result, and says in words that it cannot tell whether that is the right test, whether it failed before the fix, or whether it was really run. |
| A tiny example | The agent lists `test_gone`, which is not in the file. The page puts it first as "not found in the project", names the problem and says "The results have gaps: see the problems below." |

**The mode is typed by the plan's tier, never guessed.** A tier 2 plan whose folder holds only `test-results.md` is still "nothing to trace" (a test holds it), and the command's hint about `--results` is for a person at a terminal, so it is never put into the page's answer.

### What the page says for a small fix

- The heading is **12. Do the test results line up?**, the box is **Project folder that holds the test results**, the button **Check the test results**, and it says it reads one file, `test-results.md`, and that it is the same check as the command `skillforge trace --results`. The scope sentence is its own: "This checks that the tests the file lists exist and have one result each, not that the fix is right: it cannot tell whether they are the right tests, whether they failed before the fix, or whether a reported result was really run." (The chain's sentence is about designs and requirements, which a small fix does not write.)
- The answer has no requirement rows. It draws **the tests the file lists, problems first** (a test not found in the project, or one with two different results), at most 200 with the rest counted ("N more tests are not listed."), then the problems, the tests reported failed or not run, **what did not run**, the counts and the checker's own "Not checked" sentence.
- **What did not run** does not list "the allowed files were not given": this check compares no file with the allowed list (its own last line says so), so the answer's `checked` has only `repository`. A missing `repository` flag is still a check that did not run.
- Counts have no "no result" bucket: every listed test has a result line. What `unreported` holds in this mode is a test with two different results, and it is said as ", conflicting N" only when there is one.

| Outcome | Headline |
|---|---|
| `complete` | "The results check is complete: at least one test is listed, each listed test is found in the project and has one reported result." With a test reported failed or not run, one more sentence ("But N tests were reported failed or not run: see below.") and an **amber** badge, as in the chain |
| `partial` | "No gap in the checks that ran, but N checks did not run: see below." (never "complete") |
| `gaps` | "The results have gaps: see the problems below." |
| `not_started` | "There is nothing to check: no test-results.md was found in that folder. Either the agent has not written it yet, or this is not the folder it worked in." |
| `unreadable` | "The file of test results could not be read, so nothing could be checked." |
| anything else | "The check gave an answer this page does not know, so it says nothing about the results." |

Only the word `results` makes an answer the results check: an answer with no `mode` (a server older than this slice) or any other word is drawn as a chain. A test holds every results headline against the words *safe, correct, right, works, tested, verified, proven, done, fixed, good*.

### The route for a small fix

| Answer | When |
|---|---|
| 200 | `mode: "results"`, `outcome`, `rows: []`, `tests` (`ref`, `found`, `status`), `tests_left_out`, `problems`, `counts`, `notes`, `attention`, `not_checked`, plus `suite`, `project` and `checked: {"repository": true}` |
| 400, in words | tier 0: "This plan's tier has no requirements phase and no test phase, so its suite has nothing to trace." (it used to say "no task files", which was not exact for tier 1); the same refusals for the record, the folder and a task folder that leads out of the project as for the chain |

Nothing else changed: no model, nothing written or stored, no migration, no new library, off in the hosted version, and the person's path is never in an answer.

### Limits of the page's results check

- Everything in [trace-results.md](trace-results.md): references, not truth; "found" is a name that appears in its file; a strict `path::name: passed` line format.
- It asks about one folder at a time and keeps nothing.
- The folder given is also the repository the listed tests are looked up in.
- **Tests (slice BL):** backend 6,568 passed / 28 skipped / 0 failed on Windows (10 new: the service, the route, and the rule that the mode is never guessed), Linux git 6,538 passed / 58 skipped / 0 failed, web 947 (43 new: the rules, the component with only the server's answer replaced, and the page's own wiring from a plan's phases) and a clean typecheck, browser 210 of 210 in real Edge (6 new steps: a small fix is planned with no model and approved, nothing to check before the file is written, a complete result, a test that is not in the project and a failed test, phone width, and the plan deleted again). **44 deliberate breaks, all caught, none survived** (9 backend, 35 web) and one more in the real browser (the route gave a small fix the chain's check, and of the 210 steps 207 passed and exactly the three that show the results section failed). No independent review.

## Limits (said plainly)

- **References, not truth**, exactly as in [traceability.md](traceability.md): "found" means a name that appears in a file, and "passed" is the agent's word.
- One folder at a time, one button press: no live watching, nothing saved, no history of earlier checks.
- **The work is bounded** (the files are an agent's): at most **1,000 named tests** are looked up for one task folder, at most **200 files** are read from one task or one design, 50 tests are written out for a row and 20 problems a row and 200 a report are kept. Every cut says how many were left out, and a test that was not looked up is never called found. See "The review" below.
- It needs the files in the strict format the phase guides teach; another shape gets a gap whose message says what to write.
- Tier 0 has nothing to check; tier 1's results check is on the page since slice BL (below). Off in the hosted version.
- The folder you give is the repository the named tests are looked up in. If the task files are in a project other than the plan's, the tests will be "not found" and the allowed list will not fit.

## Tests

- **Backend:** 6,422 passed / 24 skipped / 0 failed on Windows (6,373 before: **49 new**, `test_trace_view.py` 26 cases for the service and `test_trace_api.py` 23 for the route, parametrized tests counted per case), and 6,394 passed / 52 skipped / 0 failed on Linux git 2.47.3 (6,345 before: the same 49, none skipped). The 6 Linux warnings are a deprecation inside the installed FastAPI package, not this code. The tests build the four files exactly as the guides teach them, ask the service and the route, and also check that **the page and the command say the same thing** (the service's answer equals `trace_chain.as_json` for the same folder, allowed list and repository).
- **Web:** 859 passed (803 before: **56 new**: 36 for the rules in `lib/taskTrace.test.ts` and 20 for `PlanTrace.test.tsx`, drawn in jsdom with only the server's answer replaced) and a clean typecheck.
- **Browser:** **199 of 199** in real Edge (194 before: **5 new steps**) against the real server and the real checker: before an agent has written anything (nothing to trace, nothing created), a complete chain written as the guides teach, a task with no test (a gap, put first), a folder typed after a check and a folder the server refuses, and phone width with no sideways scroll. The steps write the four files and a test file into the project folder and remove them again in a `finally`, and the older steps that follow check the folder as it was.
- **Deliberate breaks:** **81**. Backend 21: 19 caught first time, 2 weak tests of mine strengthened (a folder pasted with spaces round it, and the hosted refusal's own words: the test only looked for the word "hosted", which both messages hold), then all caught. Frontend 60 (35 in the rules, 25 in the component): 57 caught first time; 2 weak tests strengthened (a row that mixes a found test with one not looked up; a list of the chain's problems that another list's text had been hiding); 1 was **dead code** (a second "already busy" check behind a button that is already off while busy) and was deleted.
- **A break in the real browser:** the page's API client was made to ask `/tracer` instead of `/trace`. The component tests cannot notice that (they replace the server's answer); the browser suite gave **194 passed, 5 failed**, and the five failures are exactly the five new steps. The file was restored, checked against its commit, and the page rebuilt.
- **After the independent review:** backend {N['be_win']} passed / 1 failed / {N['be_win_skip']} skipped on Windows ({N['be_new']} new, {N['be_before']} before: `test_trace_hardening.py` 19, more cases in `test_trace_view.py` and `test_repository_review.py`; the one failure is `test_github_link.py::test_simultaneous_requests_for_a_fresh_copy_share_one_download`, a timing test of the GitHub link that failed under 6 workers, passed alone 3 of 3 and passed on Linux in the same round; a late-starting thread may legitimately start a second download, so the test depends on how fast threads start: it was not touched by the review fixes and was made deterministic afterwards, in [slice BG](superpowers/plans/2026-12-09-flaky-test-slice-bg.md)), Linux git {N['be_linux']} passed / {N['be_linux_skip']} skipped / 0 failed, web {N['web']} passed ({N['web_new']} new) and a clean typecheck, browser {N['browser']} in real Edge (no new step: one sentence it pins changed). **62 deliberate breaks, all caught in the end**: backend 42 (38 first time; the 4 survivors were weak tests of mine: a name written twice in a design, twice in a task's files, twice in a task's tests, and the command's hint printed inside `--json`), page 20 (19 first time; the survivor drew an empty paragraph under every row).
- **Real agent, walk 2:** a real Claude Code agent wrote the four files from the suite's skills alone (46 turns, 108 s) and the command, the API and the page gave the same answer ([the record](superpowers/plans/2026-12-09-trace-review-fixes.md)).
- **Not verified:** a screen reader; any browser but Edge; a GitHub-link project (refused in words, by design); file symlinks on Windows (no privilege here: the Linux run and a test with a pretend `realpath` cover them).

## The review

One independent review of this slice, by a fresh reviewer who ran its own attacks (record: [superpowers/plans/2026-12-09-trace-review-fixes.md](superpowers/plans/2026-12-09-trace-review-fixes.md)). **No Critical** finding, **4 Important** (one of them Critical by this project's precedent) and 8 Minor; all fixed test-first except two that are theoretical or harmless:

- **A 14 KB hostile task file made the checker work for 8 seconds and answer 17 MB** (lists searched once per item, so the work grew with the square of the input). Names are now remembered in sets, and the work and the answer are bounded (above).
- **A Windows project path of 209 to 259 characters gave a false "nothing to trace yet"** (the system said "no such file" and the checker believed it). Every disk call now uses the extended-length form, and an error is never read as "missing".
- **A network path typed with mixed slashes passed the guard** and Windows then contacted the host. The text is judged first, in one helper (`conductor/typed_paths.py`) that the Repository page's folder check now shares.
- **A green "Complete" badge beside failed tests** (above).
- Minor: a pasted path in quotes; `\\?\C:\...` called a network path; a command-line hint shown on the page; "never shown back" beside the folder's name; a file symlink inside the task folder that led out of the project (now not read, and named as a problem); lists cut without saying how many; an error placing the task folder that could surface as a 500.
