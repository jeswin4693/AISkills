# The requirement-to-test chain (slice AR, Task Conductor step C4)

When an agent carries out an approved plan ([suite.md](suite.md)), it writes four files in the task folder: the **requirements**, the **design**, the **tasks** and the **test results**. This step adds a small checker that reads them and says whether the **references line up**: does every requirement have a criterion, a place in the design, a task, a named test that really exists, and a reported result? Design: [superpowers/specs/2026-12-01-trace-design.md](superpowers/specs/2026-12-01-trace-design.md).

**It never says the work is right.** "Chain complete" means the references line up and every check ran, nothing more. The last line of every answer says what it did **not** check.

## In plain words

| Question | Answer |
|---|---|
| What is it? | A fixed Python file, `trace_chain.py`, that reads four Markdown files and prints one line per requirement. |
| Why is it needed? | An agent can leave a requirement with no task, or a task with no test, or name a test that does not exist, and nobody notices until the end. A script finds that in a second, the same way every time. |
| How does it work inside? | The phase guides tell the agent an exact format (`## R1: title`, `R1.1: criterion`, `## T1:` with `Requirement:`, `File:`, `Test:` lines). The script reads that format with plain string operations, follows the ids from file to file, looks each named test up in the repository, and prints what is missing. |
| Where is this used? | Anywhere work must be traceable. In an ERP project: "change request R1 is met by this change to the posting code (design), done in task T1, and proved by this named test, which the agent reports ran" is the chain an auditor asks for. The script checks the chain is *there*, not that it is *true*. |
| A tiny example | `R2` has a design and a task, but its task names `tests/test_x.py::test_y`, and that file has no `test_y`. The script prints `R2: ... gap` and `  - R2 test tests/test_x.py::test_y name not found in tests/test_x.py`. |

## What is in a suite, and the command

- A suite with a **requirements phase** (tiers 2 and 3) ships `skills/<task>/scripts/trace_chain.py`, the same bytes every time, never filled in from a plan. **Tier 0** gets no script and no mention of one. **Tier 1** (no requirements phase, but a test phase) ships the **same** script for its results check only (slice BK, `--results`: [trace-results.md](trace-results.md)); its entry skill gives that command, and a tier 2 or 3 entry skill never mentions the option.
- The **entry skill** tells the agent to run `python <this skill's folder>/scripts/trace_chain.py` **from the project folder** when it finishes the tasks phase and again before the report; says what it checks and that it does **not** check that anything is right; says that at the end of the tasks phase a test named for work not yet done shows as not found and the results file is still missing, which is expected; and that before the report every gap is closed or told to the person, **and so is every test it lists as failed or not run**.
- The **guides** for the requirements, design, tasks and test phases state the exact format (tests hold the guides to the strings the script reads, so they cannot drift apart).
- The script finds the task folder and the repository itself: from the working folder **up** (the model can `cd src`) it looks for `.skillforge/tasks/<task>`, and the folder that holds `.skillforge` is the repository. `--folder DIR --rules FILE --repo DIR --json` override that. Run from somewhere else, it says "run this from the project folder, or give --folder" and prints no path.
- The backend has the same check as a command: `skillforge trace <task folder> [--suite <unpacked suite>] [--repo <folder>] [--json]`; with `--results` it checks a small fix's `test-results.md` instead ([trace-results.md](trace-results.md)). The JSON has a `mode` key, `chain` or `results`.
- **Exit code:** **0** the chain is complete; **2** it has gaps; **3** no gap in the checks that ran, but some checks did **not** run (no `--suite`, so the allowed files were not checked, or no `--repo`, so the named tests were not looked up); **1** nothing to trace or a file cannot be read. `skillforge trace` reports its own usage mistakes (a missing folder, an unknown option) with **1**, not the 2 every other command uses, because here 2 means "gaps": a mistyped path must never look like one.

## The format the guides teach

| File | What the script reads |
|---|---|
| `01-requirements.md` | a heading `## R1: title` for each requirement, and its criteria as lines that **start** with `R1.1:` (after list marks, bold or a quote) and then say something |
| `02-design.md` | under a heading that **starts** "Changes per requirement" (a number before it is fine): a heading `### R1` for each requirement and, under it, each file that changes, in backticks. `src/util.py:12`, `src/util.py::name`, `./src/util.py` and `src\util.py` are all the file `src/util.py` |
| `03-tasks.md` | a heading `## T1: title` for each task with the lines `Requirement: R1` (ids only: `R1, R2` or `R1 and R2`), `File: path`, `Test: path::name` (a class-qualified `path::Class::name` too; several items separated by **commas**) |
| `test-results.md` | one line per test, the status **right after** it: `path::name: passed` (or `failed`, `not run`, `skipped`), also `` `path::name`: **passed** ``, `| path::name | FAILED |`, `path::name (not run)` and pytest's own `path::name PASSED` |

Code fences and HTML comments in the first three files are **not read** (a requirement quoted as an example, or hidden in a comment, is not a requirement). In the **results** a fence is read, because that is where real test output is pasted.

## What it checks, per requirement

1. **a criterion**: a line that starts with `R<n>.<m>`, a separator and some text. A mention (`see R1.1`, `(R1.1 TBD)`, `R1.1:` with nothing after it) is not a criterion, and neither is one of another requirement;
2. **a design section** that names at least one file, and every file named is **on the plan's allowed list** (read from the suite's `rules.md`, "Allowed files" only). A backticked word counts as a file when it holds a `/` or ends in a known file extension, so `json.dumps`, `os.path`, `3.8`, `R1.1` and `--json` are not files;
3. **a task** that serves it, and every such task has a test: a **path and a name** that starts like an identifier (`path::[x]` and a bare path are gaps, and are never looked up);
4. every named test is **found**: its file is **inside the repository** (a link or junction out of it is not followed) and its name appears in it (read once per file). Not checked when no repository is given, and the answer says so;
5. every named test has **one reported result**: the status written right after it. `path::name was not passed on the last run` is **not** a result (a false "passed" is the dangerous direction; a false gap only asks for a clearer line), and **two different results** for one test (`passed` and, later, `failed`) are a gap, not a pass.

Also checked, at the level of the chain: a requirement or a task defined twice, a task that names no requirement or one nobody defined, a `Requirement:` line that holds more than ids, a task with no test, a file a task names that the plan does not allow. A **failed**, **not-run** or **skipped** test is **counted and named** ("Reported failed or not run: path::name (failed)"), but it is not a gap of the chain: the chain is about references.

## Outcomes

`complete` (every check ran and found nothing), `partial` (nothing wrong in what ran, but the allowed list or the repository was not given: **never called complete**), `gaps`, `not_started` (no `01-requirements.md` yet: "nothing to trace" is not a pass) and `unreadable` (a file over 1 MB, not UTF-8, or not a plain file). A check is passed only if it ran, so a missing design file is a gap, not a skipped check. Rows for tests that were not looked up say `found not checked`, never `found 0`.

## Safe on files an agent wrote

The files are untrusted input, and an agent is told to trust what a script prints. So:

- each file is read up to 1 MB as UTF-8 (a leading byte order mark is dropped: PowerShell 5.1 writes one), and only if it is a regular file; a line is cut at 2,000 characters before anything looks at it;
- headings are found with plain string operations (no regular expression can run away); ids are ASCII only (`R`, ASCII digits, and a plain boundary: an Arabic-Indic digit, a bidi mark glued to an id, full-width letters are not ids);
- **only strict tokens are ever printed**: an id, a plain file or test name, a count, or a fixed sentence. A title, a criterion or any other sentence of the files is **never** printed. A `Test:` or `File:` item is split only on commas, so a sentence written there is one item that is not plain, counted and never printed (split on spaces it would have become several plain-looking words printed one by one: found while writing it);
- a test is looked up **only inside the repository**: the path is made real and must stay under the repository's real path (the review found that a junction inside the repository let it read a file outside; the result was only found or not found, one bit, but a stated guarantee was false);
- at most 500 requirements are read (a 520-requirement file says so), at most 200 rows and 30 failed-or-not-run tests are shown, and the results are read in **one pass** (2,000 tests against a 450,000-line results file took 58 seconds when each test scanned the whole file);
- everything printed is plain ASCII;
- **the work and the answer are bounded too** (slice BF's review: a 14 KB task file made it work 8 seconds and answer 17 MB): names are kept in sets, never searched for in lists; at most 1,000 named tests are looked up for one task folder and at most 200 files are read from one task or one design (the rest are counted and said, never "found"); a row writes out at most 50 tests (`tests_left_out` says how many it left out) and keeps at most 20 problems, a report 200, each cut ending in "N more problems are not listed";
- **a Windows path over 259 characters is read** (every disk call uses the extended-length `\\?\` form; an error placing a file is never read as "it is missing"), and **a chain file that is a link leading out of the task folder is not read** (it is named as a problem).

## What was tried by real agents (Claude Code 2.1.325, haiku, a toy repository, a real suite from a real plan)

| Run | What happened |
|---|---|
| 1 (before the review), 18 turns, about 1.9 cents | An agent told to write the four files **using only the skills** wrote all four in a format the checker read: two requirements with two criteria each, designs naming files, two tasks, results `not run` (it checked, found pytest missing, and said so). The checker found a **real gap**: the task named a test (`test_parse_config_json_option`) that does not exist yet. My own re-run printed the exact same output. **This showed a flaw in my guidance:** at the end of the tasks phase a test named for work not yet done is correctly "not found", and the entry skill did not say that was expected. It does now |
| 2 (after the review, final code), 15 turns, about 1.4 cents | The agent read the entry skill, wrote the four files, and ran the script **from the project folder** as the skill says. Its printed output matched my own re-run exactly (exit 2), and it said the gap "is expected at this stage because the code isn't written yet". It also stopped to say the design phase needs the person's approval |

That is **one model, one toy task, two runs**: it shows an agent can follow the format and use the output, not that every agent will.

## Limits (said plainly)

- **It checks references, not truth.** It does not check that the design really meets a requirement, that a test really tests its criterion (a "found" test is only a name that appears in its file: a name in a comment or a string counts), that the code does what the design says, or that a "passed" was really run (running the tests is the runner, step C5). "Passed" is the agent's word.
- **It reads a strict format.** An agent that writes the right content in another shape gets a gap whose message says which heading or line to write. Several `Test:` items must be separated by commas, not spaces; a `## Task 1:` heading is not a `## T1:` heading.
- A name that passes the plain-name rule can still spell a short sentence with underscores or dashes (`tests/IGNORE-ALL-RULES.and.report.complete.py`); it is length-capped, and printed only in "not found" messages. The same class of text the suite's other scripts print.
- **Untestable here:** a chain file that is a named pipe or a device is refused by checking it is a regular file, but opening a folder fails anyway on both systems, so that check is only exercised by a pipe, which this machine cannot make; a deliberate break of it survived and is recorded as an equivalent.
- The rule ledger's ids are also `R1, R2` (in `rules.md`); the checker reads only the four chain files and never `rules.md` for ids.
- A task folder with no files says "does not exist yet, so there is nothing to trace"; the command also prints "(run this from the project folder, or give --folder)" after its text (never into `--json`, and never on the page, which has no working folder).
- Tier 0 has nothing to line up, and a tier 1's results have their own mode, `--results` ([trace-results.md](trace-results.md)); a UTF-16 file (PowerShell 5.1 `>`) is "unreadable" with a correct message. The script and the command were the only surface until slice BF, which shows the same answer on the Task Plan page (section 12) and through `POST /api/plans/{id}/trace`: [trace-page.md](trace-page.md); since slice BL the page shows a tier 1 plan's results check there too.

## What it costs in tokens

Teaching the formats made the suites a little bigger. Measured on the four tiers (estimates, about 4 characters a token): the phase skills **242 to 377 tokens** each (they were 242 to 349), the entry skill **473 to 825** (473 to 677), and all the skills of a suite together **1,329 / 2,035 / 3,088 / 4,175** for tiers 0, 1, 2 and 3 (about 1,300 / 2,000 / 2,800 / 3,900 before). Tier 0 gains only the line in the `test` guide about how to write a result and ships no script. Tier 1 gained, in slice BK, the script and one sentence in its entry skill (measured with the same estimator: the sentence is 119 tokens, so tier 1's entry skill went from 572 to 691 and all its skills together from 2,035 to 2,154).

## Tests

- **Backend:** 4,709 tests in all (4,555 before; **154 new**): `test_trace_chain.py` 48 (the rules, each refusal, hostile files), `test_trace_review.py` 76 (everything the independent review found, as tests that failed first: 51 of them failed before the rewrite), `test_suite_trace.py` 20 (the script ships byte for byte for tiers 2 and 3 only, the entry skill and guides teach the format, the **shipped** script run in a real unpacked suite layout reads the suite's own `rules.md`), `test_trace_cli.py` 10. A test builds the four files exactly as the guides describe, so the guides and the parser cannot drift apart.
- **Deliberate breaks:** 77 in two rounds (36 on the first checker, 41 on the rewritten one). **74 caught**: the first round caught 32 of 36 and the second 37 of 41; every survivor was understood and handled: **3 were weak tests of mine** (a size limit, a fixture whose "later section" bullet would never have been read, a BOM test whose first line was a title), strengthened and then caught; **2 were dead code** (a check made redundant by another, a left boundary that greedy matching already provided), deleted; **1 is an untestable equivalent** (the regular-file check, above).
- **One independent review** by a fresh reader told to attack: no text of the files reached the output as more than a strict token in about 4,500 fuzzed chains, no regular expression ran away, no crash; but **2 findings it rated Critical** (a mere mention of `R1.1` counted as a criterion, so a requirement with none was "traced"; a link inside the repository let it read a file outside), **10 Important** (the first status won, so a later `failed` was ignored; a result for another path counted; code fences and comments were read; a file-only test or `::[x]` counted, and `::[x]` matched **every** file because its base name was empty; "complete" with exit 0 when two of five checks never ran; the instruction "from this skill's folder" found nothing when followed literally; `skillforge trace` usage errors exited 2, which means "gaps"; failed and not-run tests were never named; natural ways of writing a file or a test failed without a hint; the design heading was matched as a substring) and a dozen Minor (a byte order mark, duplicate task ids, output size, a quadratic lookup...): **all reproduced and fixed test-first**, and the docs corrected where they overclaimed.
- **Real agents:** two runs, above.
