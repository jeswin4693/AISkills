# Slice CP close-out Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close slice CP honestly: an independent review, the held items of the owner's list fixed test-first, then ONE full `gates.py --live` run on the final commit, with real numbers in the docs.

**Architecture:** A fresh reviewer reads the pushed CP commit (`e2a5ffb`) while the small tasks are built on top of it; everything the review finds joins the same batch (Task 8), so the one full run tests the final commit. Each fix is test first, then broken on purpose to prove its test catches the break.

**Tech Stack:** Python 3 + pytest (backend, `scripts/`), Next.js + vitest (frontend), PowerShell (`scripts/linux-tests.ps1`), Docker in WSL (the Linux gate).

**Spec:** [docs/superpowers/specs/2026-12-22-slice-cp-close-out-design.md](../specs/2026-12-22-slice-cp-close-out-design.md). Status page being closed: [2026-12-21-slice-cp-status.md](2026-12-21-slice-cp-status.md).

## Global Constraints

- Run Python as `C:\dev\venvs\aiskills\Scripts\python.exe` (bare `python` has no pytest). Backend tests run from `backend\`: `C:\dev\venvs\aiskills\Scripts\python.exe -m pytest <file>::<test> -p no:cacheprovider` (`pyproject.toml` already has `-q`: never add another).
- Tests are offline (`MockProvider`, no real `.env`, no hosted model). A test never listens on a fixed port, never writes outside `tmp_path`, never needs another test to have run first.
- A person never sees provider text, an organization id or a billing link; no key is ever printed, logged or documented.
- A check is "passed" only if it ran; a skip reason joins `scripts/gates_skips.py` only after the skipping test was read and the reason is a fact about the machine, the OS or an opt-in switch (never a missing program, package or image).
- Owner's rule: after any failure, fix everything pending first, then ONE complete gate run. No full run after a single change.
- Commit by path (`git add -- <paths>` then `git commit -m ... -- <paths>`), end every message with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. Push only in Task 9, after the full run passed.
- Many docs have mixed line endings: edit them with a small script file written in the scratchpad (never a bare `python -`), then check `git diff --stat` shows only the lines meant.
- The full run is about 52 minutes: keep the PC awake (Modern Standby froze earlier runs) and watch it with a Monitor.

## Review Focus

Inputs and conditions the spec implies but no single task's happy path covers, most likely first:

1. A Linux log whose `SKIPPED` lines do not add up to the summary's skipped count (a skip line lost, or an xfail miscounted): the gate must say `unclear`, never `passed` (Task 1).
2. A skip reason that holds a colon, a path or more than 200 characters: it is kept whole up to 200 characters, as the junit reader does (Task 1).
3. A provider error that quotes the API key or a billing link: the web check never carries it; `models --test` carries it with every key removed (Task 5).
4. A backup model with a wrong name while the main model is only busy: the message names `LLM_FALLBACKS`, and Retry stays (Task 4).
5. A person with their own model (no backups exist for them): their hint still says "Settings, My model", never `LLM_FALLBACKS` (Task 4).

---

### Task 0: Independent review of the pushed slice

**Files:**
- Create: `docs/superpowers/plans/2026-12-22-cp-review.md` (the findings and my verdict on each)

**Interfaces:**
- Produces: a list of findings, each with `fix now | not a bug (reason) | later`; every "fix now" becomes a step of Task 8.

- [ ] **Step 1: Make a read-only copy of the reviewed commit.** `git worktree add --detach "<scratchpad>\cp-review" e2a5ffb`. The reviewers read this copy, so the edits of Tasks 1 to 7 cannot change what they read.
- [ ] **Step 2: Start two fresh reviewers in one message, in the background.** Each gets: the copy's path, `CLAUDE.md`'s rules, the commit range `a082439..e2a5ffb`, and the table "Built (in this push)" of the status page. They do NOT get what I think is right, the deliberate breaks, or the held list.
  - Reviewer A, `pr-review-toolkit:code-reviewer`: the runtime code (`serverlock.py`, `sandbox/docker.py`, `db/database.py`, `providers/`, `ai/service.py`, `cli.py`), against the rules of `CLAUDE.md` (fail-closed sandbox, no key in output, locks not held while checking limits). Ask for bugs, races, and a rule broken.
  - Reviewer B, `general-purpose`: `scripts/gates*.py`, the new `test_docs_cp_*.py` and `test_*_skips*.py` files, and the docs the change rewrote (`README.md` fresh-machine part, `docs/developer-guide.md`, `docs/api.md`). Ask: is any sentence in a doc untrue of the code, and can any new guard test pass while the thing it guards is broken?
- [ ] **Step 3: Check every finding in the code before believing it** (earlier audits had wrong claims). Write each into `2026-12-22-cp-review.md` with the evidence and the verdict.
- [ ] **Step 4: Remove the copy** (`git worktree remove --force "<scratchpad>\cp-review"`) and confirm `git worktree list` shows one line. Commit the findings file by path.

### Task 1: The Linux gate reads and judges its skip reasons (A3, part 1)

**Files:**
- Modify: `scripts/linux-tests.ps1` (line 56: `-rfE` becomes `-rfEs`; update the header comment that explains why)
- Modify: `scripts/gates_core.py` (new reader), `scripts/gates.py` (the `linux` plan, line ~123)
- Test: `backend/tests/test_gates_core.py`, `backend/tests/test_gates_run.py` (use `gateskit`)
- Modify: `docs/run-every-gate.md`, `docs/linux-tests.md` (the Linux gate now judges skip reasons)

**Interfaces:**
- Produces in `scripts/gates_core.py`:
  - `UNLISTED_SKIPS: str = "(the log's skip reasons do not add up to the skipped count)"` (never a known reason, so `judge` says `unclear`).
  - `read_linux_counts(log_text: str) -> Counts | None`: `None` when the last line is not a pytest summary (as `read_pytest_summary`). Otherwise the summary's counts plus `skip_reasons`, read from the lines `SKIPPED [N] <path>[:<line>]: <reason>` (reason cut to `MAX_REASON_CHARS`, most common first). Rule: the N's must add up to `skipped` minus `xfailed` of the summary line (an xfail has no `SKIPPED` line); if they do not, append `(UNLISTED_SKIPS, <difference>)`.
- Consumes: `read_pytest_summary`, `read_capped`, `Counts`, `MAX_REASON_CHARS`.

- [ ] **Step 1: Write the failing tests** in `test_gates_core.py`, each with a small log text (a `SKIPPED` block, then a last line such as `4 skipped, 10 passed in 5.00s`):
  - `test_linux_skip_lines_give_each_reason_its_count`: two lines `SKIPPED [3] tests/a.py:10: reason one` and `SKIPPED [1] tests/b.py:7: reason two` give `skip_reasons == (("reason one", 3), ("reason two", 1))`.
  - `test_skip_lines_that_do_not_add_up_make_the_gate_unclear`: summary says 5 skipped, lines add up to 4: `UNLISTED_SKIPS` is in the reasons and `judge(0, counts).state == "unclear"`.
  - `test_xfailed_tests_have_no_skip_line_and_are_not_missed`: `2 skipped, 2 xfailed, 10 passed`, lines add up to 2: no `UNLISTED_SKIPS`.
  - `test_a_reason_with_a_colon_and_a_path_is_kept_whole_and_a_long_one_is_cut_at_200`.
  - `test_a_line_without_a_line_number_is_read` (`SKIPPED [1] tests/a.py: why`).
  - `test_a_stranger_reason_makes_the_linux_gate_unclear_and_a_known_one_passes` (one `exact` reason from `gates_skips.KNOWN_SKIPS` gives `passed`).
  - In `test_gates_run.py`: `test_the_linux_plan_reads_skip_reasons_from_its_log` (build the `linux` plan with `gateskit`, write a fake log, assert `plan.read()` has the reasons) and `test_the_linux_script_asks_pytest_for_skip_reasons` (the text of `scripts/linux-tests.ps1` holds `-rfEs`).
- [ ] **Step 2: Run them; expect FAIL** (`read_linux_counts` and `UNLISTED_SKIPS` do not exist; the script has `-rfE`).
- [ ] **Step 3: Implement** `read_linux_counts` (one regex per line, `re.MULTILINE`, a quantifier-safe pattern: the file is up to 50 MB); switch the `linux` plan's `read=` in `gates.py` to `lambda: core.read_linux_counts(core.read_capped(log) or "")`; change the script's `-rfE` to `-rfEs`.
- [ ] **Step 4: Run the tests; expect PASS.** Also `test_gates_skip_allowlist.py` and `test_docs_cp_gates.py` (they read these files).
- [ ] **Step 5: Break on purpose, one at a time, each must fail a test, then restore with `git checkout -- <file>`:** (a) delete the `- xfailed` subtraction; (b) never append `UNLISTED_SKIPS`; (c) put `-rfE` back in the script; (d) read only the last 20 lines of the log.
- [ ] **Step 6: Update the two docs, then commit** (`scripts/`, the two tests, the two docs) as "gates: the Linux gate reads and judges its skip reasons".

### Task 2: Learn the Linux skip reasons; prove the `fcntl` lock ran (A3, part 2; D)

**Files:**
- Modify: `scripts/gates_skips.py` (new entries only), possibly a test's skip wording
- Test: `backend/tests/test_gates_skip_allowlist.py` (checks every entry's `sample`)
- Modify: `docs/run-every-gate.md` (the Linux skip count and reasons)

**Interfaces:**
- Consumes: Task 1 committed (the Linux script tests the LAST COMMIT; a dirty tree is not tested).

- [ ] **Step 1: Check Docker in WSL is up** (`python -m skillforge sandbox-status` from `backend\`, expect AVAILABLE). Run `powershell -File scripts\linux-tests.ps1` in the background with its output in a file in the scratchpad; watch it with a Monitor (about 6 minutes). It must end with a pytest summary line.
- [ ] **Step 2: List the reasons** (`SKIPPED` lines of that log, grouped). For each distinct reason, find the skipping test (`Grep` the reason's first words in `backend/tests`) and read it. Sort into: a fact about the OS or an opt-in switch (add an entry), or a missing program/package/image (do NOT add: fix the cause or say it in the report).
- [ ] **Step 3: Add one `exact(...)` or `KnownSkip(...)` line per accepted reason**, each with its why and a `sample`. Run `test_gates_skip_allowlist.py`; expect PASS.
- [ ] **Step 4: Prove the lock's Linux branch ran:** commit Step 3, then `powershell -File scripts\linux-tests.ps1 -PytestArgs "tests/test_server_lock.py -v"`. Expect every test `PASSED` and `0 skipped` (this runs the `fcntl` code of `serverlock.py`, not the Windows `msvcrt` one). If it skips or fails, that is a finding for Task 8, not a pass.
- [ ] **Step 5: Confirm the gate itself:** `C:\dev\venvs\aiskills\Scripts\python.exe scripts\gates.py --only linux` (clean tree, committed). Expect the Linux row `passed`, with the skip count of Step 1.
- [ ] **Step 6: Commit** `scripts/gates_skips.py` and the doc by path.

### Task 3: The Settings page prints the "one tiny question" note (B)

**Files:**
- Modify: `frontend/src/lib/settings.ts` (new export), `frontend/src/app/settings/page.tsx` (lines 168-171), `frontend/e2e/run.mjs` (the step at line ~2865)
- Test: `frontend/src/lib/settings.test.ts`, `backend/tests/test_docs_cp_models.py`
- Modify: `docs/settings.md`, `docs/ai-engine.md` (the last paragraph of the section on models' bad day), `docs/ui.md` if it lists the Settings page's text

**Interfaces:**
- Produces: `export const TEST_NOTE: string` in `settings.ts`, word for word `skillforge.ai.doctor.TEST_NOTE`: "One tiny question passing does not prove a real-size job will: long requests and many calls in a row can still hit a rate limit or a size limit."

- [ ] **Step 1: Replace the waiting guard with its opposite, test first.** In `test_docs_cp_models.py` delete `test_the_doc_is_right_that_the_settings_page_does_not_print_the_note_yet` and add `test_the_settings_page_prints_the_note_models_test_prints`: `doctor.TEST_NOTE` is a substring of `frontend/src/lib/settings.ts`; `"does not print that line yet"` is in neither `docs/settings.md` nor `docs/ai-engine.md`; and `settings.md` says the Settings page prints it. Add `settings.test.ts`: `expect(TEST_NOTE).toBe("One tiny question passing does not prove a real-size job will: long requests and many calls in a row can still hit a rate limit or a size limit.")`.
- [ ] **Step 2: Run both; expect FAIL** (`npm test -- src/lib/settings.test.ts` from `frontend\`; the pytest file from `backend\`).
- [ ] **Step 3: Implement.** Export `TEST_NOTE` from `settings.ts`; print it in the `<p className="mt-2 text-xs text-muted">` block of `page.tsx`, always visible (not only after a test), on its own line after the existing hint. In `run.mjs`, the step "'Test my models' tests what is saved..." first waits for `page.getByText(<the note>)` before it clicks. Edit the two docs (replace the sentence "The Settings page does not print that line yet." and the matching last paragraph in `ai-engine.md`).
- [ ] **Step 4: Run both; expect PASS.** Also `npm run typecheck`. The browser step itself runs only in the final gate run (Task 9): say so in the report.
- [ ] **Step 5: Break on purpose:** (a) change one word of `TEST_NOTE` in `settings.ts` (the guard must fail); (b) delete the `<p>` use from `page.tsx` (the browser gate must fail: check this in Task 9's run, and say it was not seen before then if the run is green).
- [ ] **Step 6: Commit** by path.

### Task 4: A bad backup model says `LLM_FALLBACKS`, not `LLM_MODEL` (E, small 1)

**Files:**
- Modify: `backend/skillforge/ai/service.py` (in `_run`, line ~269, before `self._say(...)`)
- Test: `backend/tests/test_model_bad_day.py` (reuse its fake providers and `plain_sentence` helpers)
- Modify: `docs/ai-engine.md` (the sentence about the hint, if any)

**Interfaces:**
- Produces: `def _hint_for(profile: Profile, message: str) -> str` in `service.py`: when `profile.tier == "fallback"`, replaces `Check LLM_MODEL in .env` with `Check LLM_FALLBACKS in .env`; otherwise returns `message` unchanged. Applied to the provider's message before `self._say` (the rewording for a person).

- [ ] **Step 1: Write the failing tests** (`test_model_bad_day.py`):
  - `test_a_backup_model_that_is_not_available_names_llm_fallbacks`: main model raises an `overloaded` error, the backup raises the `model_missing` sentence; the final error text holds `Check LLM_FALLBACKS in .env.` and not `Check LLM_MODEL`; its `busy_before` is still True (Retry stays).
  - `test_a_backup_model_that_answers_400_names_llm_fallbacks` (`bad_request`, same two assertions).
  - `test_the_main_model_still_names_llm_model` (control: the default model's own `model_missing` says `LLM_MODEL`).
  - `test_a_person_with_their_own_model_never_sees_llm_fallbacks`: an `AIService` with `reword=model_access._for_a_person` and no backups: the message says "Settings, My model" and holds no `LLM_FALLBACKS`.
- [ ] **Step 2: Run; expect the first two FAIL.**
- [ ] **Step 3: Implement `_hint_for` and call it.** One line of approach: a plain `str.replace` on the exact words `plain_sentence` writes; both sentences end with `Check LLM_MODEL in .env.`
- [ ] **Step 4: Run `test_model_bad_day.py`, `test_providers.py`, `test_person_fixes.py`; expect PASS.**
- [ ] **Step 5: Break on purpose:** apply `_hint_for` to every profile (the control must fail); drop the call (the first two must fail).
- [ ] **Step 6: Commit** by path.

### Task 5: `models --test` shows the provider's own reason to its owner (E, small 2)

**Files:**
- Modify: `backend/skillforge/providers/_errors.py`, `backend/skillforge/ai/doctor.py`, `backend/skillforge/cli.py` (`_run_models`, `_render_models`)
- Test: `backend/tests/test_ai_doctor.py`, `backend/tests/test_model_bad_day.py`, `backend/tests/test_docs_cp_models.py`
- Modify: `docs/ai-engine.md` ("Limits" paragraph, line ~192), `docs/settings.md`

**Interfaces:**
- Produces: `def provider_reason(error: BaseException, limit: int = 300) -> str` in `_errors.py`: the provider's own words behind a `ProviderError`, read from the exception it was raised inside (`error.__cause__ or error.__context__`: its `message`, or `str()` when it has none), as one line cut to `limit`; `""` when there is none. No adapter changes: the adapters raise inside their `except` blocks, so the chain is already there.
- Produces: `check_models(provider, *, owner_terminal: bool = False) -> list[dict]`. Default (False): rows exactly as today (the web app and `model_access.py` keep calling it so). True: a failed row also has `"provider_reason"` (through `redact(..., secrets)`).
- `cli._run_models` passes `owner_terminal=True`; `_render_models` prints `    the provider said: <reason>` under a FAILED row that has one; `--json` carries the key.

- [ ] **Step 1: Write the failing tests.** In `test_ai_doctor.py`:
  - `test_the_default_check_never_carries_the_providers_words` (provider raises with a message holding the key and `https://billing.example/pay` and an organization id: no row value, serialised, contains any of them; no `provider_reason` key).
  - `test_the_owner_check_carries_the_reason_with_every_key_removed` (same error with `owner_terminal=True`: `provider_reason` holds the reason's words and not the key; at most 300 characters).
  - `test_a_reason_is_empty_when_there_is_no_provider_error_behind_it`.
  In `test_model_bad_day.py` (use the real `OpenAICompatibleProvider` with a fake client, as its other tests do): `test_the_reason_is_read_from_a_real_adapters_error_chain`.
  In `test_docs_cp_models.py`: update `test_the_two_docs_say_where_the_providers_own_words_went` to also require that `docs/ai-engine.md` says `models --test` on your own terminal prints it, and still holds "never shown" and "is not logged".
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement** `provider_reason`, the new parameter, the CLI print. Rewrite the "Limits" sentence so it stays true: the reason is still not stored or logged and never shown to a person or to the web app; only `models --test` on the owner's own terminal prints it, keys removed, cut to 300 characters.
- [ ] **Step 4: Run `test_ai_doctor.py`, `test_model_bad_day.py`, `test_docs_cp_models.py` and `test_no_model_message.py` (these call `_render_models` or `check_models`); expect PASS.** Then the web side, which must be unchanged: `test_me_model_api.py` and `test_model_access.py` (the routes that return `check_models(...)` rows to a page).
- [ ] **Step 5: Break on purpose:** make the default call carry the reason (the first test must fail); skip `redact` (the second must fail); make `_run_models` pass `False` (a CLI test must fail: if no existing test runs `_run_models` on a failed row, add `test_models_test_prints_the_providers_reason_on_the_owners_terminal` to `test_ai_doctor.py` first).
- [ ] **Step 6: Commit** by path.

### Task 6: The documents (C)

**Files:**
- Modify: `docs/ui.md`, `docs/try-it-yourself.md`, `docs/roadmap.md` (lines 74 and 83), `backend/skillforge/graph/gitenv.py` (docstring line 102), `docs/guarded-git-reads.md` (lines 45 and 72), `docs/roadmap.md` (line 149)
- Test: `backend/tests/test_docs_cp_repair.py`

**6a. Bold means only text on the screen**

- [ ] **Step 1: See the list.** `pytest tests/test_docs_cp_repair.py -k bold --runxfail` prints the names the guard cannot find (51 in `ui.md`, 14 in `try-it-yourself.md` on 2026-12-22).
- [ ] **Step 2: For each name decide:** (i) it is meant as screen text but written differently from the page (for example "Re-check this skill"): fix the document to the page's exact words (look the page up in `frontend/src`); (ii) it is emphasis or a label that is not on a page (for example "Built:", "Honest wording."): remove the bold (plain words or italics). Never add words to `frontend/src` to satisfy a document.
- [ ] **Step 3: Run the guard with `--runxfail` until it PASSES for both files,** then delete the `_NOT_YET` marker and its two `marks=` (strict `xfail` would now fail). Run the whole file; expect PASS.
- [ ] **Step 4: Break on purpose:** put one invented name in bold in each guide; the guard must fail for that file. Restore.

**6b. The three roadmap phrases**

- [ ] **Step 1: Failing test:** `test_the_roadmap_does_not_point_at_a_column_or_a_row_end_that_is_not_there`: none of "next column", "end of this row" in `docs/roadmap.md`, and the heading it should point to (`D2. Product: the status, slice by slice`) exists.
- [ ] **Step 2: Run; expect FAIL. Fix** the three places to name the section "D2. Product: the status, slice by slice" (line 74: both phrases; line 83: "(see the end of this row)"). Run; expect PASS.

**6c. One git version for `GIT_NO_LAZY_FETCH` (2.45)**

- [ ] **Step 1: Failing test:** `test_no_file_says_the_no_lazy_fetch_switch_needs_git_2_44`: none of `gitenv.py`, `commit.py`, `README.md`, `docs/guarded-git-reads.md`, `docs/linux-tests.md`, `docs/roadmap.md` holds `2.44`, and each of the first five that mentions `GIT_NO_LAZY_FETCH` or "never fetch" holds `2.45`.
- [ ] **Step 2: Run; expect FAIL. Change the four `2.44` to `2.45`** (`gitenv.py:102`, `guarded-git-reads.md:45` and `:72`, `roadmap.md:149`). `safe.bareRepository` 2.38 and the filter question 2.28 stay. Run; expect PASS.
- [ ] **Step 3: Break on purpose:** put `2.44` back in `gitenv.py`; the test must fail.
- [ ] **Step 4: Commit** each of 6a, 6b, 6c by path.

### Task 7: Checks not finished (D)

**Files:**
- Test (read, then break production code or a doc, then restore): `backend/tests/test_docs_cp_repair.py` (tests at lines 220, 230, 259, 270), `test_person_limits.py` (`test_one_persons_slow_disk_walk_never_makes_another_person_wait`), `test_review_ad_ae.py` (the two tests CP-4 widened), `test_gates_run.py` (`test_a_timeout_also_ends_a_grandchild`), `test_server_lock.py` (`test_the_lock_comes_before_the_folder_handle_and_the_database`)
- Create (scratchpad, not committed): a script that starts 16 busy loops and kills them at the end.

**Interfaces:** none. This task changes no product code; it only commits a test if a break survives.

- [ ] **Step 1: Start from a clean tree** (`git status --short` empty), everything of Tasks 1 to 6 committed. Restore each break with `git checkout -- <file>` and confirm the tree is clean again before the next.
- [ ] **Step 2: Breaks that must each fail a named test:**
  - README Node versions: change one version in `README.md` (test at line 220).
  - README missing-tool sentence: reword one (line 230).
  - README ports: change a port (line 259).
  - README update steps: remove a command name (line 270).
  - `test_person_limits.py`: make the other person's start wait for the first's disk walk (hold the lock in the walk) and confirm the test fails in about 15 s.
  - `test_review_ad_ae.py`: (i) set `REGEX_TIMEOUT` to 60 (first test must fail); (ii) run the pattern in-process (second test must fail).
  - `test_gates_run.py`: kill only the child, not the process group (the grandchild test must fail).
  - `test_server_lock.py`: take the lock after `Builder.default` (or after the database is opened) in `cli.py` (the ordering test must fail).
- [ ] **Step 3: A survivor is a test gap, not a pass.** Fix the test (a new assertion), run it red, then green, commit it by path.
- [ ] **Step 4: Heavy load.** Start 16 busy loops on this machine, run the four widened timing tests 12 times (`-p no:cacheprovider`, one worker), stop the loops. Report the exact result (how many of 12 passed, the longest gap seen). If any fails, widen it only if the failure is a stall, not a real hold, and say so.
- [ ] **Step 5: Clean-up:** the loops are stopped by process id (only the ones this step started), `git status --short` is empty.

### Task 8: Fix what the review found

**Files:** decided by Task 0's findings file.

- [ ] **Step 1:** For each "fix now" finding: a failing test (named after the behaviour, with the exact input from the finding), run it red, fix, run it green, break the fix on purpose, restore. One commit per finding or per small group, by path.
- [ ] **Step 2:** For each "not a bug": the reason stays in the findings file with the code line that proves it. For each "later": one line in the roadmap's honest "not started" list.
- [ ] **Step 3:** Run the whole backend suite once, `python -m pytest -n 6` from `backend\` (about 11 minutes), plus `npm test` and `npm run typecheck` from `frontend\`. Expect all passed. This is a check before Task 9, not the full gate run.

### Task 9: The one full run, the numbers, the push

**Files:**
- Modify: `README.md`, `docs/roadmap.md`, `docs/superpowers/plans/2026-12-21-slice-cp-status.md`, `docs/run-every-gate.md`, `docs/environment-notes.md` if it holds a count or a time
- Test: `backend/tests/test_docs_facts.py` guards the numbers (the earlier ones are pinned there)

**Interfaces:**
- Consumes: every earlier task committed; `git status --short` empty.

- [ ] **Step 1: Make the fresh clone.** `git clone "<this repository's path>" C:\dev\cp-final` (the committed state; nothing is pushed yet). Link its `node_modules` and `.next` with `scripts\frontend-node-modules.ps1` as `frontend/README.md` says, copy the git-ignored `.env` (never print it). If the clone cannot run for a reason of this machine and not of the code, say so and run in the working tree instead; the report must say which one was run.
- [ ] **Step 2: Keep the PC awake and start the run in the background:** `C:\dev\venvs\aiskills\Scripts\python.exe scripts\gates.py --live` from the clone, output to a file in the scratchpad. Watch with a Monitor on its `START` and `PASSED`/`FAILED` lines; do not poll.
- [ ] **Step 3: Read the table.** Every row `passed`, exit code 0, or the run does not count. A row that is `unclear` or `failed`: read the reason, fix everything pending (Task 8 style), commit, and start again from Step 1 (the owner's rule: one complete run on the final commit).
- [ ] **Step 4: Write the real numbers** (per gate, the time, the commit) into `README.md`, the roadmap, the CP status page ("what is built" and "what is held" both updated: the held items are now done or listed as not started), and `docs/run-every-gate.md` ("a full `--live` run takes about N minutes"). Keep the rest of the "E" list as an honest "not started".
- [ ] **Step 5: Run the doc guards** (`test_docs_*.py` from `backend\`); expect PASS. Commit the numbers (by path). The commit after the run changes only documents; say that in its message.
- [ ] **Step 6: Push** (`git push origin main`, with `timeout 150` and `GIT_TERMINAL_PROMPT=0`; exit 124 may still have delivered), then `git fetch origin` and compare `git rev-parse HEAD origin/main`. Delete `C:\dev\cp-final` only when the owner has seen the result.
- [ ] **Step 7: Update the memory** (the slice CP entry: closed, the numbers, what is left of E), then report: what was built, what the review found, the run's table, what was NOT checked.
