# The results check for a small fix (slice BK, Task Conductor step C4, second part)

A **small fix** (tier 1) has no requirements, no design and no task list. It writes one file that can be checked against anything: **`test-results.md`**, the list of tests the agent says it ran. This slice adds a second mode to the checker of [slice AR](traceability.md): `--results`. It asks only: is at least one test listed, does each listed test **exist in the project**, and does each have **one** result? Design: [superpowers/specs/2026-12-10-trace-tier1-design.md](superpowers/specs/2026-12-10-trace-tier1-design.md).

**It never says the fix is right.** "Results check complete" means the names line up and every check ran, nothing more. The last line of every answer says what it did **not** check.

## In plain words

| Question | Answer |
|---|---|
| What is it? | The same fixed Python file, `trace_chain.py`, with an option `--results`. It reads **one** Markdown file and prints one line per test. |
| Why is it needed? | An agent that "ran the tests" can write the name of a test that does not exist, or a misspelled one, or say `passed` for a test and `failed` for the same test two lines later. Nobody sees it until the end. A script sees it in a second, the same way every time. |
| How does it work inside? | It reads `test-results.md` (the `path::name: passed` lines the `test` phase guide already teaches), looks each named test up in the repository (the file must be **inside** it and the name must appear in it) and counts the results. A test reported `failed` or `not run` is **named**, not called a gap. |
| Where is this used? | Any small, risky fix. In an ERP project: "fix the rounding of the credit note total; I ran `tests/test_credit_note.py::test_total_rounds`" is a claim. The script checks that this test **exists** and has **one** result. It does not check that it tests the rounding. |
| A tiny example | `test-results.md` says `tests/test_util.py::test_made_up: passed`, but that file has no `test_made_up`. The script prints `tests/test_util.py::test_made_up: not found, passed` and `  - test tests/test_util.py::test_made_up name not found in tests/test_util.py`, and exits 2. |

## Why a flag, and never a guess

The option is typed (`--results`). The checker **never** decides "this folder only has results, so it must be a small fix". A feature task (tier 2) whose agent skipped its requirements would then get a green answer from its results alone: false comfort in the dangerous direction. So:

- `trace_chain.py` **without** the option on a folder that holds only `test-results.md` says "nothing to trace" and exits 1, as before. It adds one **hint** line for a person: "this folder holds only test-results.md ...: run this again with --results". The hint changes nothing and is never printed into `--json`.
- A **tier 1 suite's entry skill** gives the exact command (`... trace_chain.py --results`). A **tier 2 or 3** entry skill never mentions the option.
- The suite decides what to ship from the **phases** of its tier, not from the tier number: `process.trace_mode(tier)` is `"chain"` (there is a requirements phase), `"results"` (there is a test phase and no requirements phase) or none (tier 0).

## What is in a suite, and the commands

- A suite for **tiers 1, 2 and 3** ships `skills/<task>/scripts/trace_chain.py`, the same bytes every time. **Tier 0** (change, verify, report) has no list of tests and ships nothing.
- The **tier 1 entry skill** has one more sentence: when you finish the test phase, and again before the report, run `python <this skill's folder>/scripts/trace_chain.py --results` from the project folder. It checks that `test-results.md` lists at least one test and that each listed test exists in the project and has one result, **not that anything is right**; a test it lists as failed or not run is named, and the agent tells the person about each one. The `test` phase guide is unchanged: it already teaches the line format.
- The command: `skillforge trace <task folder> --results [--repo <folder>] [--json]`. `--suite` is **refused in words** (exit 1) with `--results`: the results check does not compare files with the allowed list, and a list given to it would be silently ignored. In the shipped script `--rules` is refused the same way.
- The script still finds the task folder and the repository itself (from the working folder **up**, as in slice AR). `--folder DIR --repo DIR --json` override that.

## What the answer looks like

```
trace (results): task-ab12cd34
tests/test_util.py::test_total_price_rounds_to_two_decimals: found, passed
tests/test_util.py::test_count_items_adds_quantities: found, passed
Result: results check complete (references only; tests reported: passed 2, failed 0, not run 0)
Not checked: that the listed tests are the right ones for the problem, that they failed before the fix, that the fix changes only the allowed files, that the code does what the plan says, that a reported 'passed' was really run.
```

That is the real output of the shipped script on the folder a real agent wrote (see "What was tried"). Each test line says **found** / **not found** / **found not checked** (no repository was given) and its result: `passed`, `failed`, `not run`, `skipped` or `conflicting results`.

## What it checks

1. **at least one test is listed.** A results file with a nice story and no `path::name: status` line is a gap ("no test is listed in test-results.md"), because "all green, trust me" is not a result;
2. every listed test is **found**: its file is **inside the repository** (a link or junction out of it is not followed) and its name appears in it. Not checked when no repository is given, and the answer says so (outcome `partial`, never `complete`);
3. every listed test has **one result**. Two different results for one test (`passed` and, later, `failed`) are a gap, not a pass. The same result twice is one test;
4. **a name that is not plain** (a path with `..`, an absolute path, a piece cut out of a longer word, a character that is not ASCII right before it) is **counted and never looked up and never printed**: "2 test names are not plain text and were not looked up".

A **failed**, **not-run** or **skipped** test is counted and named ("Reported failed or not run: path::name (failed)"), but it is **not** a gap: the check is about references, and an honest `failed` is exactly what an agent should write. At most 1,000 distinct tests are looked up (what is over is counted and said); the answer lists at most 200 tests (the JSON says `tests_left_out`), 30 failed or not-run tests and 200 problems, each cut saying how many it left out, **with the limit sentence always first** so a flood of problems cannot hide it.

## Outcomes and exit codes

| Outcome | Exit | Meaning |
|---|---|---|
| `complete` | 0 | every check ran and found nothing |
| `partial` | 3 | nothing wrong in what ran, but no repository was given, so the names were not looked up |
| `gaps` | 2 | a gap in the list above |
| `not_started` | 1 | no `test-results.md` yet: "nothing to check" is not a pass |
| `unreadable` | 1 | the file is over 1 MB, not UTF-8, not a plain file, or a link that leads out of the task folder |

`skillforge trace` reports its own usage mistakes (a missing folder, an unknown option, `--suite` with `--results`) with **1**, not 2, because here 2 means "gaps" (as in slice AR).

## Safe on files an agent wrote

The same rules as the chain ([traceability.md](traceability.md)): one file read up to 1 MB as UTF-8, only if it is a regular file, a line cut at 2,000 characters first, **only strict tokens printed** (a plain test name, a count or a fixed sentence: never a sentence of the file), everything printed is ASCII, every disk call uses the long-path form on Windows, a test is looked up only inside the repository. New in this mode:

- **it prints every test it finds**, so a name must be whole: a piece cut out of the middle of a longer word (`caf` + an accented letter + `tests/x.py::t`) is not the test it looks like and is counted as "not plain". (The chain only asks about the tests its tasks name, so it never printed such a piece and is unchanged.)
- code fences **are** read (that is where real pytest output is pasted); HTML comments are not.

## What was tried by a real agent (Claude Code 2.1.325, haiku, a toy project, a real tier 1 suite made by the product's own builder)

| Run | What happened |
|---|---|
| 1, 15 turns, about 1.3 cents | An agent told only "set up the task folder and carry out the test phase, then the report phase, using ONLY what the plugin's skills tell you" copied the plan files, ran `python -m pytest -v tests/` (2 passed), wrote `test-results.md` with **a fence around the command, a prose "Result" line and the two `path::name: passed` lines**, ran `trace_chain.py --results` **after the test phase and again before the report**, and wrote `report.md` saying what the check does **not** confirm. I re-ran the shipped script on the file it wrote, and then `skillforge trace --results`: both printed the output above, exit 0. Without the option the same folder said "nothing to trace" and gave the hint |

That is **one model, one toy task, one run**: it shows an agent can follow the line format and use the answer, not that every agent will. The tests did not need a second run to find a gap here (the agent's list was true); the gap cases are proved by the tests.

## Limits (said plainly)

- **It checks references, not truth.** It does not check that the listed tests are the right ones for the problem, that they **failed before the fix** (the reproduce phase writes no file, so nothing says which test is the reproducing one), that the fix changes only the allowed files (that is the enforcement hook's job, [enforcement.md](enforcement.md)), or that a `passed` was really run (running the tests is the runner's job, [runner.md](runner.md)). "Passed" is the agent's word.
- **A "found" test is a name that appears in its file** (a name in a comment or a string counts), as in the chain.
- **It reads a strict format.** `FAILED tests/x.py::test_a - assert ...` (pytest's short summary, the status **before** the name) is not a result line; the guide teaches `path::name: failed`.
- **Tier 0 is not covered:** its `verify.md` is free text (Check / Expected / Result) that names no test, so there is nothing to line up, and the checker says nothing rather than faking something.
- **The Task Plan page shows it since slice BL.** Section 12 and `POST /api/plans/{id}/trace` answer for a tier 1 plan with this check (a list of the tests the file names instead of requirement rows): [trace-page.md](trace-page.md). Until then the page said a tier 1 plan had "no task files".
- **Two tests need a symbolic link** (a results file that is a link out of the task folder, and a test file that is a link out of the repository): this development account cannot make one, so they are skipped here and run in the Linux pass ([linux-tests.md](linux-tests.md)). The folder-junction test runs here.
- A **piece glued to a non-ASCII character** is "not plain" in this mode; in the chain mode the same text has always been read as the fragment, because the chain never prints it. Not changed.

## What it costs in tokens

The tier 1 entry skill gained one sentence of **119 tokens** (the product's own estimate, about 4 characters a token): the entry skill went from **572 to 691** tokens and all the skills of a tier 1 suite together from **2,035 to 2,154**. The script itself costs no tokens: it is run, not read into the model's context, and the model reads only its answer, a few lines. Tiers 0, 2 and 3 are unchanged.

## Tests

- **Backend:** `test_trace_results.py` has **41 tests** (39 run here; 2 are skipped because this Windows account cannot make a symbolic link, and they run in the Linux pass): the checker (a complete check, no repository, a missing, unreadable or empty file, tests not found by file and by name (and one reached through a folder link that leads out of the repository), conflicting results, failed and not-run tests named and not gaps, fenced output, paths written with `\` or `./`, names that are not plain, a piece cut out of a longer word, the limit of 1,000 tests and a flood of problems that is cut, hostile text that must never be printed), what it says (the text, each outcome's own `Result:` line, the JSON, a long list cut), the script's own command line (exit codes, `--json`, `--rules` refused, the hint), the command (`--results`, `--suite` refused, no repository gives exit 3, no results file gives 1), the choice of mode from the phases, and the suite (tier 1 ships the script byte for byte and tier 0 does not; the entry skill's sentence; the script run **in a real unpacked tier 1 suite**). One existing test changed: `test_suite_trace.py` no longer says tier 1 has no script. The last full run on Windows, before the folder-link test was added: **6,557 passed / 28 skipped / 0 failed** (6,520 / 26 before); that test file alone afterwards: 39 passed / 2 skipped. The Linux pass (real Linux git 2.47.3, the committed tree) ran all of them: **6,531 passed / 55 skipped / 0 failed** (6,491 / 55 before), including the two symbolic-link tests.
- **The tests failed first.** Before any code was written the new file ran: 33 of its tests failed, all because the feature was missing (`check_results`, `process.trace_mode`, `Report.mode` and `--results` did not exist), none for a typo.
- **Deliberate breaks: 56**, one change each in the real code (the checker's reading, limits, gaps, wording, JSON, command line; the mode choice; the suite; the command). **53 were caught the first time.** Two survived and were **weak tests of mine**: "nothing to check" was also written in the list of problems, so a test that looked for it anywhere passed when the `Result:` line said something else (each outcome's own line is now asserted); and nothing checked that the script prints the hint (now asserted, and kept out of the JSON). One break's anchor matched two places (the chain words the same problem the same way) and did not run, and was re-anchored. All 56 are caught in the end. One guard is **not** broken here: a results file that is a symbolic link out of the task folder (its test needs a symbolic link, so it runs in the Linux pass only). A test file reached through a **folder link** that leads out of the repository is broken and caught (a junction needs no privilege on Windows).
- **Cleaned while doing it:** two guards that could never matter (in results mode, "not started" already means the file is missing, so a "this is only a results folder" test there is always false) were deleted, as the break harness showed they could not be told apart.
- **A real agent:** one run, above. **No independent review** (a new mode over code that was reviewed twice; the Linux pass and the real agent are the extra looks).
