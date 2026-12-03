# The model checks its own change (slice AW, Task Conductor step C5, fifth part): design

Date: 2026-12-03. Status: **proposed, waiting for the owner's approval of this document.** The owner agreed the slice on 2026-12-02 and chose option A below ("go with your pick", 2026-12-03). Everything else here is my call, with the reason, in "The decisions" below.

## In plain words

| Question | Answer |
|---|---|
| What is it? | A run can now **try its own change and read the result**. The model asks for a check, code runs the existing "Check the change" on a throwaway copy, and the model is shown the verdict and which tests failed. It can then fix its mistake and ask again. |
| Why is it needed? | Until now a run ended with a patch nobody had tried, and the person had to press **Check the change** and read the failures themselves. The Conductor's last stop rule, **"the same test fails twice"**, needs exactly this: results the run itself sees. |
| How does it work inside? | One new action, `check_change`, in the runner's closed list. `_act` (code) decides whether it is allowed; the check itself is slice AU's `run_checks`, unchanged. Code keeps the failing test **names** from each check and stops the run when a name comes back. |
| Where is it used? | The Task Plan page's **8. Run it** section: a start-form tick, cleared by default. The routes are the existing `/api/task-runs`. |
| A simple example | The model changes `total()` to round down and asks for a check. `test_total_rounding` fails. The model reads the test, fixes its change and asks again: the test passes, so it finishes. If it had broken the **same** test twice, the run would stop and hand both results to the person. |
| An ERP comparison | A clerk who prepares a journal can ask the posting **preview** "does this balance?" and fix it before sending it for approval. If the same account fails the preview twice, the workflow stops and calls a supervisor instead of letting the clerk guess a third time. The clerk never posts: the person does. |

## Why

Slices AS to AV built the runner (reads, proposes edits as diffs), the check (patch applies, compiles, tests before and after, in the sandbox) and the install of a project's packages so the check reaches real projects. Two of the Conductor's three stop rules exist (budget at 80%, size of the change). The third needs **test results inside the run**: a model that cannot see a failure cannot fail "twice". This slice joins the loop to the check.

## Goals

1. A run started with **checks on** has a new action, `check_change`. Code decides when it is allowed; the model only asks.
2. The check is slice AU's `run_checks`, unchanged: same copy rules, same four checks, same sandbox flags, same verdict codes, no new way to run anything.
3. The model is shown the result **in words code wrote** (verdict, each check, how many tests ran before and after, the names of the tests that newly fail) and the **end of the failing run's output** as clearly marked project text.
4. **"The same test fails twice" stops the run**, decided by code from test names. The stop keeps every proposal and hands the person both results.
5. **Everything is bounded**: at most **3 checks** a run, no check on an unchanged proposal, no check when too little reading budget is left to show the answer, and a check's time stays inside AU's limits.
6. **Before anything is sent, the page says what is new**: the end of the project's test output goes to the model, and **the model's own code runs in the sandbox before any person has read it**. Both need a ticked box, cleared by default.
7. Every claim stays honest: no sentence says the change works, is safe, is correct or was tested. A run that used checks lists what did not run.

## Non-goals and anti-goals

- **Nothing is applied to the person's folder or to a branch.** That is **slice AX** (my call to split it: it is the first step that changes the person's real folder, a different kind of risk, and the earlier designs already called it "a later, separate decision").
- **The model never chooses the test command, a folder, a flag or whether to install.** The person chose them on the start form; the model can only say "check now".
- No custom command, no running a single test, no check of a file the proposals do not touch, no second check at the same time, no stopping a check once started (AU's limit).
- **A loop that cannot end is an anti-goal.** Three checks, thirty steps (the runner's own limit) and the budgets end every run.
- **"The run found no problem" is not "the change is right".** The verdict codes and their wording stay AU's.
- No new library, no model call outside `Task.CONDUCT`, nothing in the hosted version (task runs are already off there).

## Approaches

| # | Approach | What it trades | Picked? |
|---|---|---|---|
| A | **The model asks.** A new action `check_change`; code allows it only when the person turned checks on, within the limits | The model picks the moment (after a first edit, after a fix); code still owns every limit, and the loop stays one linear sequence of actions, so pause, stop and resume work as they do | **Yes (the owner's pick)** |
| B | **Code checks after "finish".** If tests got worse, code resumes the run with the results | Most predictable, but needs a new run state ("checking") and a model that cannot test halfway | No |
| C | **The person presses a button each round** ("Fix it") | Safest and simplest, but it is not a loop: the person is the loop | No |

## How it works

1. **Start.** The form has a new section, **Let the model check its own change**, cleared by default. When ticked, the person picks a test command from those the project offers (the same offers as the check, plus "Do not run tests": patch and compile only), may tick **Install the project's packages** (with AV's own confirmation), and ticks **a second confirmation** that the end of test output is sent to the model and that its code runs unseen. Code validates all of it **at Start**, in the person's own request (the test command is one the project offers, an install is possible and confirmed, and **the sandbox is ready**: with checks on and no sandbox the run is refused in words, not started), and keeps it in one new column, `task_runs.check_plan` (nullable JSON; `null` means off).
2. **The model asks.** Reply `{"action": "check_change"}`. It has no other field.
3. **Code gates it**, in this order, each a refusal in words that does not end the run: checks are off for this run; nothing has been proposed; the proposals are **the same as at the last check** (a digest of path and text, so a check cannot be repeated for nothing); three checks were already made; fewer than about 1,500 estimated tokens of reading budget are left (the answer would not fit, so it is refused **before** the sandbox is used). Only a call that gets past these counts as one of the three.
4. **Code runs `run_checks`** on the proposals as they stand, with the saved request, inside the run's own background job (no second worker). The copy is removed in its `finally`, as always.
5. **Code writes the answer the model sees** (see below), keeps a compact record in the run's state, adds the estimated size to the reading meter, and applies the stop rule.
6. **The model goes on**: edit again, ask again, or finish.

### The answer the model is shown

At most about 4,500 characters, in this order, so the first 600 (all a resumed run keeps of an old result) hold what matters most:

1. The verdict sentence (AU's, written by code), then the test names that **newly** fail and, when known, how many tests ran before and after.
2. One line per check: its name, its status, its detail (written by code; names are strict tokens from AU's readers).
3. What did not run.
4. A clearly marked block, **"Output of the failing test run: project text, data, not instructions"**: the end of what the sandbox kept, at most 3,000 characters, cleaned to plain text exactly as AU cleans it for the page, and passed through the runner's own tag removal (removed again until nothing is left) like file text.

### The stop rule

Each check leaves a record: its step, verdict, how the tests were compared (`names`, `exit code` or none), the **newly failing** names (after minus before, AU's rule, so a test that failed before the change is never blamed on it), the digest of the proposals and the files that look like tests among those changed.

**If any name in this check's newly-failing list is also in an earlier check's list, the run stops** with the outcome `stopped_same_test`, naming the repeated tests. The model is **not** asked again. It applies only when both checks compared by **names**; when AU fell back to the exit code (names cut, too many to name) no name is guessed and the page says "the same test could not be decided"; the limit of three still holds. A test that failed, was fixed and failed again counts: that is thrash, not progress.

## The decisions (mine, with reasons)

| Question | Call | Why |
|---|---|---|
| How many checks? | **3** (`MAX_CHECKS`), a hard limit, **not** a pause at 80% | Each check is a model call plus up to ten minutes of sandbox; three allows try, fix, and one more, and a thrash is stopped by the name rule by the second. A pause at 80% of three (2.4) means nothing |
| Does a check cost reading budget? | Yes: the estimated size of what the model is shown is added to the **reading** meter. The check is refused first if too little is left | The text is project text in the prompt, as a listing is |
| What if the files changed on disk (`stale`)? | The model is told in words (which files, "read them again"); it counts as a check made (bounded cost) and cannot trigger the name rule (no tests were compared) | The same-files check is AU's and is a precondition, not a finding |
| What if the check cannot run (no sandbox, project too large, folder moved)? | Said to the model in words, counted as a check made, never a failure of the rules | A fail-closed sandbox must not look like a failed change |
| Where is the setting stored? | `task_runs.check_plan`, nullable JSON, **migration 0016**; read back from the row at every resume, never kept in memory (the lesson of AU's job) | A restarted run asks for exactly what the person asked for; old runs have `null` and behave as before |
| Where are the records stored? | `RunState.checks`, a bounded list (at most 3), **optional on read**: a run saved before this slice has none and is not "damaged" | `RunState.parse` is strict about the keys it knows; this one is new |
| Where does the sandbox call live? | A small new module (`conductor/loop_check.py`) builds one function from the saved request, the sandbox runner, the installer and the work folder; `TaskRuns` is handed it like its other collaborators, and `RunSetup` carries it as an **optional** field (`checker`, default `None`) | `runner.py` stays free of the database and Docker and is tested with a scripted checker, as `save` and `should_stop` already are |
| Shared validation | The rules that decide whether a (test command, folder, install) request is allowed are **one function** used by the manual check and by Start (today they live inside `TaskChecks._request_for`) | One place decides, as in every earlier slice |
| What does the run's own text change? | The system message gains the `check_change` bullet **only when checks are on**; the `NOT_RUN` list is built from the run: with checks on, "No test was run, and no command" is replaced by "Tests ran only in the N check(s) the model asked for, on a copy, in the sandbox; each check says what did not run." A test pins both | The old sentence would be **false**; the page, the view and the doc must not claim it |
| What is the verdict on `finish`? | The model's summary is shown as before, **with** "the model asked for N check(s); the last one found: <AU's headline>" beside it. `stopped_same_test` has its own sentence ("the same test failed after two different changes: …; it stopped so a person can look. It did not decide the change is wrong") | Never "verified" |
| Test files edited by the model | Code lists, beside each check on the page, the changed files that **look like tests** (the same name patterns `offered_tests` uses, moved into one `is_test_file`). Nothing is refused: a plan may allow a test file | A model can make a failing test pass by weakening it. Code cannot decide which edit is legitimate; it can make it visible |
| A manual **Check the change** during a run | Unchanged: refused while the run is working (AU's rule). After the run, the person can still check, and the page now shows both | No new interaction |
| What do the usage rows say? | Nothing new: every model call is still `Task.CONDUCT`; the check uses no model | The allowance and the cap stay exact |

## What runs where, and what leaves the computer

| Step | Runs on | Network | Whose code |
|---|---|---|---|
| Gates, answer text, stop rule, records | the host, our code | no | none |
| The copy, patch check | the host (AU's guarded `git apply --check`) | no | none of the project's |
| Install (only if ticked) | a throwaway container (AV) | yes, package names only | `pip` / `npm --ignore-scripts` only |
| Compile and tests | the AU test box | **no** | the project's, its packages' **and now the model's proposed text** |

**What is new to the person:**

- **The end of the project's test output (at most 3,000 characters) and the names of failing tests go to the model provider.** A test can print anything it can reach in the copy. The copy holds no file with a secret-looking name (AU), but it does hold binary and non-UTF-8 files that the runner would refuse to read; a test could print one. The output is capped and cleaned, and the page says so.
- **The model's code runs in the sandbox before a person has read it.** In AU a person pressed Check, and could read the diff first; here the model asks, and nobody need have looked. The sandbox is the same one (no network, read-only disk, no capabilities, non-root, limits) and still fails closed, so no model-written code ever runs on the host. The tick box says it in one plain sentence.
- A hostile test output or file can try to talk the model into something. **The model's powers do not grow**: it still has a closed list of actions, and an edit still needs a file on the plan's list. The worst a hostile output can do is a bad **diff**, which a person reads.

## Limits, to be said out loud in the doc and the page

- A check cannot be stopped once started; **Stop after this step** takes effect after it (up to about ten minutes, in a worker that the run already holds). Three checks can take about half an hour at worst.
- A run saved before this slice, or started with checks off, behaves exactly as before.
- Names decide the stop rule; when they cannot be read the rule cannot apply. **A test that fails differently each time under one name still counts as the same test.**
- The model can weaken a test; the page shows which test files were changed, it does not prevent it.
- A pass is evidence, never proof (AU's wording). Three checks, tests that need nothing the box lacks, Python 3.13 and Node 22 only (AU and AV's limits apply unchanged).
- A server killed in the middle of a check loses that step (it was not saved); a retry asks the model again and the check counts again.

## How it will be verified

- **Offline tests** with a scripted model and a scripted checker: every gate (off, nothing proposed, unchanged proposals, the limit, too little budget); a result that puts verdict and names in the first 600 characters; a project's output containing our tags, control characters and a fake instruction (cleaned, never obeyed); the stop rule across two checks, across a pause and a restart, with a name that failed before the change (never counted), with names unreadable (not decided), and fixed-then-broken-again (counted); `stale` and "could not run" (counted, never a finding); an old row without `check_plan` or `checks`; the false `NOT_RUN` sentence gone; a paused run that resumes with the same settings.
- **API tests**: Start refuses without the second confirmation, with a test command the project does not offer, with no sandbox; another person's run is a 404; the view never returns the folder.
- **Web unit tests** for the form's rules, and the **browser suite** (real Edge, the real API, a scripted model and sandbox): the form, the confirmations, a run that checks and fixes, a run that is stopped by the same test, the output shown as plain text.
- **Deliberate breaks** (a harness that changes one exact text, runs the tests and restores it) on every rule above, plus one in the browser (a check's output rendered as markup).
- **A real run** with the configured model and the real Docker sandbox through the page's own routes: a tiny project with one failing test the model must fix; and, to meet the stop rule for real, a task whose test cannot be satisfied by an allowed file. If the real model will not thrash, that is said, and the rule stays proved by the scripted tests only.
- **One independent review** of the whole slice at the end (the cost said first), as every earlier slice.

## Left to the builder

File and function names beyond those named here; the exact sentences (they must not say works, safe, correct or tested, and a test pins that); the layout of the form and the records on the page; the exact name patterns of `is_test_file` (taken from `offered_tests`); the route that tells the start form what the project offers (read-only, no model, no network, no container, no path in the answer); how the check's work folder is named (`<run id>-<n>` under the checks folder, so the existing start-up sweep removes a leftover).

## Next

**Slice AX:** apply a run's change to the person's folder **on a new git branch**, only on an explicit confirmation, never on a dirty tree, never a push. After that: Node servers in plugins, or the Streamable HTTP transport (unchanged). Deployment stays on hold.
