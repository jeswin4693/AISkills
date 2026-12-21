# Slice CC: one "run every gate" command: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `python scripts\gates.py` runs every gate (web typecheck, web unit tests, backend tests, browser suite, Linux git, opt-in live tests) one after another and prints one table, one last line and an exit code, where a gate is green only if it ran and its result was read.

**Architecture:** Three small files in `scripts/`. `gates_core.py` is pure (reads each tool's report, decides a gate's state, builds the table, the last line and the exit code). `gates_run.py` starts programs (a child process with a log, a time limit and a whole-tree kill; a free-port check; git's commit and changed-file count; keep-awake). `gates.py` holds the gate table and the command line and wires the two together. Tests live in `backend/tests/` and load the scripts by path.

**Tech Stack:** Python 3.13 standard library only (no new library), pytest, `xml.etree`, `subprocess`, `ctypes` (Windows keep-awake).

**Spec:** [docs/superpowers/specs/2026-12-16-run-every-gate-design.md](../specs/2026-12-16-run-every-gate-design.md) (approved by the owner on 2026-12-16).

## Global Constraints

- Local use only: no CI, no GitHub Actions, no git hook, no commit and no push by the command (spec, non-goals).
- No new library; no change to a product file, to a gate's own command or to an existing test.
- A gate is **passed only if it ran and its result was read**. States: `passed`, `failed`, `not run` (always with a reason), `unclear` (it ran, the count could not be read, or the report and the exit code disagree). Only `passed` is green.
- Exit code: **0** only when every gate of the chosen set ran and passed; **1** when any gate failed; **2** when none failed but a chosen gate did not run or was unclear (a usage error is 2 too). The last line says **"ALL GATES"** only when every gate, the opt-in `live` included, ran and passed and none was partial.
- Runs one gate after another, never in parallel (the backend run uses 6 workers; a timing test can fail on a busy machine).
- Never add `-q` to a pytest command (`backend/pyproject.toml` has it; a second one hides the summary line). Never run the browser suite on a port something else owns; default side ports **3100** (UI) and **8100** (API), built with `NEXT_PUBLIC_API_URL=http://127.0.0.1:8100`.
- Everything the command prints is ASCII (the Windows console is cp1252). Logs and `summary.json` go under the system temp folder, never into the repository.
- Tests are offline, safe side by side (`-n 6`): no fixed port, nothing written outside `tmp_path`, no reliance on another test.
- After the slice: tests pass, README, `docs/roadmap.md`, the audit record and the slice's doc updated, then commit (push only when the owner says so).

## Review Focus

Inputs the spec implies but a happy path would not exercise, most likely first. Each has its test in the task named.

1. **A collection error** (JUnit `tests="0" errors="1"`, pytest exit 2) must be `failed`, not "0 tests, unclear". The failure rule runs before the zero-test rule. (Task 2)
2. **Paths with spaces and a hyphen**: a repository in a synced folder lives in a path like `OneDrive - Company`. Every command is an argument list, never a shell string; the runner test uses a folder with spaces. (Task 3)
3. **A gate that exits 0 but wrote no report, a stale report or a report of the wrong shape** is `unclear`. A fresh folder per run means no old report can be read. (Tasks 1, 2, 4)
4. **A log with bytes that are not UTF-8, or a huge report**: the readers never crash and never read more than the caps (`MAX_REPORT_BYTES`, `TAIL_BYTES`); the answer is `unclear`. (Task 1)
5. **A timeout or Ctrl-C must not leave a grandchild running** (the second walk found a stopped task leaving children). (Task 3)

---

## File structure

| File | Responsibility |
|---|---|
| `scripts/gates_core.py` (new) | Pure decisions: `Counts`, the report readers, `read_capped` and `read_tail` (the only file reads, of a path the caller names), `judge`, `GateResult`, `header_line`, `render_table`, `final_line`, `exit_code_for`, `summary_dict`. Starts nothing. |
| `scripts/gates_run.py` (new) | Programs and the machine: `Outcome`, `run_process`, `kill_tree`, `port_is_free`, `git_state`, `keep_awake`. |
| `scripts/gates.py` (new) | The six gates (`GATES`), `Step`, `Plan`, `plan_for`, `run_gates`, `parse_args`, `main`. The only file with gate-specific commands. |
| `backend/tests/gateskit.py` (new) | `load(name)`: puts `scripts/` on `sys.path` once and imports a script module by name. Samples of real tool output used by the tests. |
| `backend/tests/test_gates_core.py`, `test_gates_run.py`, `test_gates_cli.py` (new) | The tests. |
| `docs/run-every-gate.md` (new) | The slice's doc. Also edit `README.md`, `CLAUDE.md` (one command line), `docs/roadmap.md`, the audit record. |

## The gates (values the plan fixes; Task 4 builds them)

| id | title | steps (argument lists; `PY` = `sys.executable`; `RUN` = this run's folder) | result read from | per-step limit |
|---|---|---|---|---|
| `typecheck` | web typecheck | `npm run typecheck` in `frontend/`, env `NEXT_TELEMETRY_DISABLED=1` | exit code only | 900 s |
| `web` | web unit tests | `npm test -- --reporter=default --reporter=json --outputFile.json=RUN/web.json` in `frontend/` (same env) | vitest JSON | 1,800 s |
| `backend` | backend tests | `PY -m pytest -n 6 --junitxml=RUN/backend.xml` in `backend/`; quick adds `-m "not real_git"` and `partial="real-git tests left out"` | pytest JUnit | 7,200 s |
| `browser` | browser (Edge) | 1. `npm run build` with `NEXT_PUBLIC_API_URL=http://127.0.0.1:8100`; 2. `node e2e/run.mjs` with `E2E_UI_PORT=3100`, `E2E_API_PORT=8100`, `SKILLFORGE_PYTHON=PY` (both in `frontend/`, env also `NEXT_TELEMETRY_DISABLED=1`) | last line of step 2's log | 900 s, 3,600 s |
| `linux` | Linux git | `powershell -NoProfile -File scripts\linux-tests.ps1 -PytestArgs "-n 6"` in the repository root | pytest's last line, plus its first line must name the commit that is `HEAD` | 3,600 s |
| `live` | live tests | `PY -m pytest <every backend/tests/test_*_live.py, sorted> --junitxml=RUN/live.xml` in `backend/`, env `SKILLFORGE_LIVE_NETWORK=1`; **a skip whose reason mentions `SKILLFORGE_LIVE_NETWORK`, `sandbox` or `docker` (any case) makes it `unclear`** | pytest JUnit | 3,600 s |

**Sets.** Default: `typecheck, web, backend, browser, linux`. `--quick`: `typecheck, web, backend` (backend partial). `--only a,b`: exactly those. `--live` adds `live`. A gate outside the set is `not run` with the reason `left out by --quick`, `not in --only` or `you did not ask for --live`, and does not change the exit code.

**Not run (a chosen gate that cannot start).** `npm` or `node` not found; `browser`: port 3100 or 8100 in use ("never run on a port something else owns") or no Edge (neither `C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe` nor the `Program Files` one) while `E2E_BROWSER_CHANNEL` is unset; `linux`: uncommitted changes (it tests the last commit, not the files on disk; the reason names the command to run after committing: `gates.py --only linux`) or `wsl` not found.

**Real tool output the readers must accept** (probed 2026-12-16, kept as samples in `gateskit.py`):

- pytest JUnit: `<testsuites name="pytest tests"><testsuite name="pytest" errors="0" failures="0" skipped="2" tests="27" ...>`; a skip is `<testcase ...><skipped type="pytest.skip" message="needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it">...</skipped></testcase>`. A run of no tests still writes a valid file with `tests="0"`.
- vitest JSON (`--reporter=json`): top-level `numTotalTests`, `numPassedTests`, `numFailedTests`, `numPendingTests`, `numTodoTests`, `numFailedTestSuites`, `success`.
- pytest's last line (also inside the Linux container): `25 passed in 2.08s`, `25 passed, 2 skipped in 59.33s`, `2 failed, 9000 passed, 49 skipped in 200.1s (0:03:20)`, `no tests ran in 2.86s`; with a heading rule it can be wrapped in `=` signs. The Linux script's first line: `Linux tests of commit 65a9a39 on aiskills-linux-tests:d9b1d9c15892a74f : pytest -n 6`.
- The browser suite's last non-empty line: `<N> passed, <M> failed` optionally followed by `: <names>`; exit 1 when `M > 0`.

---

### Task 1: The report readers (`gates_core.py`, part 1)

**Files:**
- Create: `scripts/gates_core.py`, `backend/tests/gateskit.py`, `backend/tests/test_gates_core.py`

**Interfaces:**
- Produces:
  - `MAX_REPORT_BYTES = 50_000_000`, `TAIL_BYTES = 65_536`
  - `@dataclass(frozen=True) class Counts: total: int; failed: int; skipped: int; skip_reasons: tuple[tuple[str, int], ...] = ()` with property `passed -> int` (`max(0, total - failed - skipped)`). `failed` includes errors.
  - `read_junit(text: str) -> Counts | None` (sums every `testsuite`; `failed = failures + errors`; skip reasons are the `message` of each `skipped` child, most common first, at most 5 kept)
  - `read_vitest_json(text: str) -> Counts | None` (`total = numTotalTests`, `failed = numFailedTests + numFailedTestSuites`, `skipped = numPendingTests + numTodoTests`; `None` if the shape is wrong; `success is False` with `failed == 0` is left to `judge`, so it is carried: add field `claims_success: bool | None = None` to `Counts` for this reader only)
  - `read_pytest_summary(log_tail: str) -> Counts | None` (the last non-empty line only; `=` signs and spaces stripped; pairs `N word` joined by `, ` before ` in <seconds>s` and an optional `(H:MM:SS)`; words `passed, failed, skipped, error, errors, xfailed, xpassed, warning, warnings, deselected`; `error(s)` count as failed, `xfailed` as skipped, warnings and deselected ignored; any other word gives `None`; `no tests ran in ...` gives `Counts(0, 0, 0)`)
  - `read_e2e_final_line(log_tail: str) -> Counts | None` (last non-empty line matching `^(\d+) passed, (\d+) failed(: .*)?$`; `total = passed + failed`)
  - `read_linux_commit(log_text: str) -> str | None` (the word after `Linux tests of commit ` on the first non-empty line)
  - `read_capped(path: Path, limit: int = MAX_REPORT_BYTES) -> str | None` (UTF-8 with `errors="replace"`; `None` if the file is missing or larger than `limit`) and `read_tail(path: Path, nbytes: int = TAIL_BYTES) -> str` (the last bytes, decoded the same way, `""` if missing). These two live in `gates_core.py` too because they only read a file the caller names.
- `backend/tests/gateskit.py`: `load(name: str)` returns the module `scripts/<name>.py` (adds `scripts/` to `sys.path` once); constants `JUNIT_OK`, `JUNIT_SKIPS`, `JUNIT_COLLECTION_ERROR`, `VITEST_OK`, `LINUX_LOG_OK` holding the probed samples above (write the collection-error one by hand: `tests="0" errors="1"`).

- [ ] **Step 1: Write the failing tests** in `test_gates_core.py`: `test_junit_counts_tests_failures_errors_and_skips`, `test_junit_groups_skip_reasons_most_common_first`, `test_junit_of_a_collection_error_counts_the_error_as_failed`, `test_junit_that_is_not_xml_or_has_no_testsuite_is_none`, `test_vitest_counts_a_suite_that_did_not_load_as_failed`, `test_vitest_with_the_wrong_shape_is_none`, `test_pytest_summary_reads_every_shape_in_the_plan` (the five lines above, including the `=`-wrapped and `(0:03:20)` ones; assert exact `Counts`), `test_pytest_summary_with_an_unknown_word_or_a_progress_line_is_none`, `test_e2e_final_line_reads_passed_and_failed_and_ignores_the_names`, `test_e2e_without_the_final_line_is_none`, `test_linux_commit_is_read_from_the_first_line`, `test_read_capped_refuses_a_file_over_the_limit_and_survives_bytes_that_are_not_utf8` (Review Focus 4), `test_read_tail_returns_only_the_last_bytes`.
- [ ] **Step 2: Run** `C:\dev\venvs\aiskills\Scripts\python.exe -m pytest backend/tests/test_gates_core.py` from the repository root's `backend/` folder (`cd backend`). Expected: FAIL (`ModuleNotFoundError: gates_core`).
- [ ] **Step 3: Implement** the interface above in `scripts/gates_core.py` (standard library only; `xml.etree.ElementTree` for JUnit; a `ParseError` or any wrong shape returns `None`, never raises).
- [ ] **Step 4: Run** the same command. Expected: all pass.
- [ ] **Step 5: Commit** `feat: the report readers of the gates command (slice CC, 1/4)`.

### Task 2: Judging, the table, the last line and the exit code (`gates_core.py`, part 2)

**Files:** Modify `scripts/gates_core.py`; Test `backend/tests/test_gates_core.py`.

**Interfaces:**
- Consumes: `Counts` (Task 1).
- Produces:
  - `PASSED, FAILED, NOT_RUN, UNCLEAR = "passed", "failed", "not run", "unclear"`
  - `@dataclass(frozen=True) class Verdict: state: str; detail: str`
  - `judge(exit_code: int, counts: Counts | None, *, timed_out: bool = False, expects_counts: bool = True, live: bool = False) -> Verdict`. **Order of rules, first match wins:** (1) `timed_out` -> `failed`, "timed out"; (2) `expects_counts` is False: exit 0 -> `passed`, else `failed`; (3) `counts is None`: exit 0 -> `unclear` ("no readable report"), else `failed` ("exit code N and no readable report"); (4) `counts.failed > 0`: exit 0 -> `unclear` (the report and the exit code disagree), else `failed` ("N failed"); (5) exit != 0 -> `unclear` (disagree: failures 0 but the tool failed); (6) `claims_success is False` -> `unclear`; (7) `counts.total == 0` -> `unclear` ("0 tests ran"); (8) `counts.passed == 0` -> `unclear` ("every test was skipped"); (9) `live` and any skip reason mentioning `SKILLFORGE_LIVE_NETWORK`, `sandbox` or `docker` (case-insensitive) -> `unclear` (name the reason); (10) else `passed`, `detail` = `"9,391 passed, 48 skipped"` (thousands separators, skipped part only when above 0).
  - `@dataclass(frozen=True) class GateResult: id: str; title: str; state: str; detail: str; seconds: float; selected: bool; partial: str = ""; skip_notes: tuple[str, ...] = (); log: str = ""`
  - `header_line(commit: str, changed: int) -> str`: `Gates on commit <commit> (tree clean)` or `(N changed files not committed: the first four gates read the files on disk, Linux git reads only the commit)`.
  - `render_table(results: Sequence[GateResult]) -> str`: one row per gate (title, state in capitals when not `passed`, time `m:ss`, detail, the `partial` text, at most 3 skip notes as indented lines under the row).
  - `final_line(results: Sequence[GateResult], commit: str) -> str`: any `failed` among selected -> starts `FAILED:` and names them; else any selected not `passed` -> starts `NOT GREEN:` and names each with its state; else if every gate in `results` is selected, `passed` and has no `partial` -> `ALL GATES passed on commit <commit>.`; else `Passed what was asked (N of M gates). This is NOT ALL GATES:` followed by what is not run with its reason and any partial; always ends with ` Not part of any mode: npm run e2e:phone (the hosted sign-in at phone size; the hosted version is out of scope).`
  - `exit_code_for(results: Sequence[GateResult]) -> int` (rules in Global Constraints; only `selected` gates count)
  - `summary_dict(results, commit: str, changed: int, exit_code: int, final: str) -> dict` (JSON-ready: every field of each result, plus `commit`, `changed`, `exit_code`, `final_line`)

- [ ] **Step 1: Write the failing tests**: one test per `judge` rule (name each after the rule: `test_a_timeout_is_failed`, `test_exit_zero_with_no_report_is_unclear`, `test_exit_one_with_no_report_is_failed`, `test_failures_with_exit_zero_are_unclear_not_green`, `test_failures_in_the_report_and_a_failing_exit_are_failed`, `test_a_collection_error_is_failed_not_zero_tests` (Review Focus 1: `Counts(0, 1, 0)` and exit 2), `test_zero_tests_is_never_a_pass`, `test_all_skipped_is_never_a_pass`, `test_failing_exit_with_no_failures_in_the_report_is_unclear`, `test_vitest_success_false_with_no_failures_is_unclear`, `test_a_gate_without_counts_passes_on_exit_zero_only`, `test_a_live_skip_that_names_the_switch_or_the_sandbox_is_unclear`, `test_the_same_skip_in_the_backend_gate_is_only_shown`, `test_passed_detail_has_thousands_separators_and_skipped_only_when_above_zero`); `test_exit_code_is_0_only_when_every_selected_gate_passed`, `test_exit_code_1_when_any_selected_gate_failed_even_if_another_is_unclear`, `test_exit_code_2_for_unclear_or_not_run_selected_gates`, `test_a_gate_outside_the_set_does_not_change_the_exit_code`; `test_ALL_GATES_appears_only_when_every_gate_ran_and_passed_with_nothing_partial` (also: a quick run with a partial backend never says it, `live` not selected never says it), `test_the_last_line_names_what_failed_and_what_did_not_run`, `test_the_last_line_always_says_what_is_not_part_of_any_mode`, `test_the_table_uses_only_ascii_and_capitalises_every_state_but_passed`, `test_header_line_says_the_linux_gate_reads_only_the_commit_when_the_tree_is_dirty`, `test_summary_dict_round_trips_through_json`.
- [ ] **Step 2: Run** `python -m pytest tests/test_gates_core.py -k "judge or exit_code or ALL_GATES or last_line or table or header or summary or timeout or zero or skipped or collection"`. Expected: FAIL (names not defined).
- [ ] **Step 3: Implement** the interface above.
- [ ] **Step 4: Run** the whole file. Expected: all pass.
- [ ] **Step 5: Commit** `feat: judging a gate, the table, the last line and the exit code (slice CC, 2/4)`.

### Task 3: Starting programs safely (`gates_run.py`)

**Files:** Create `scripts/gates_run.py`, `backend/tests/test_gates_run.py`.

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Outcome: exit_code: int | None; timed_out: bool; seconds: float` (`exit_code` is `None` only after a timeout)
  - `run_process(argv: Sequence[str], *, cwd: Path, env: Mapping[str, str], log: Path, timeout: float) -> Outcome`: starts `argv` (a list, never `shell=True`), standard output and error both into `log` (created, bytes), waits up to `timeout` seconds, and in a `finally` always ends the whole process tree of the child (so Ctrl-C and a timeout leave nothing). `KeyboardInterrupt` is re-raised after the tree is ended. `env` is merged over `os.environ` by the caller, not here.
  - `kill_tree(pid: int) -> None`: Windows `taskkill /PID <pid> /T /F`; elsewhere start the child with `start_new_session=True` and `os.killpg`. Only the tree of that pid.
  - `port_is_free(port: int, host: str = "127.0.0.1") -> bool` (try to bind; never connect)
  - `git_state(repo: Path) -> tuple[str, int]`: `(git rev-parse --short HEAD, number of lines of git status --porcelain)`; raises `RuntimeError` with a plain sentence if `git` fails.
  - `keep_awake()`: a context manager; on Windows `ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)` on entry and `0x80000000` on exit; a no-op elsewhere.

- [ ] **Step 1: Write the failing tests** (real child processes made from `sys.executable -c ...`, all inside `tmp_path`): `test_the_exit_code_and_both_output_streams_go_to_the_log`, `test_a_folder_with_spaces_and_a_hyphen_works` (Review Focus 2: cwd and log under `tmp_path / "A folder - with spaces"`), `test_a_timeout_ends_the_run_and_says_so` (child sleeps 30 s, `timeout=1`; `timed_out` True, finished in well under 15 s), `test_a_timeout_also_ends_a_grandchild` (Review Focus 5: the child starts a grandchild that would write a marker file after 4 s and then sleeps; after the timeout wait 6 s; the marker must not exist), `test_ctrl_c_ends_the_tree_and_is_raised_again` (patch `Popen.wait` of the child to raise `KeyboardInterrupt`; assert the tree is gone and the exception propagates), `test_the_environment_given_is_the_one_the_child_sees`, `test_port_is_free_is_false_for_a_port_that_something_listens_on_and_true_after_it_closes` (bind port 0, read the number, never a fixed port), `test_git_state_counts_changed_and_untracked_files_in_a_throwaway_repository` (use `gitkit`'s `isolate_git` helper per CLAUDE.md; skip with the standard `git is not on this machine` reason when there is no git so the `real_git` marker applies), `test_git_state_raises_a_plain_sentence_when_the_folder_is_not_a_repository`, `test_keep_awake_is_harmless_and_restores_what_it_set` (patch the Windows call; assert the two flags in order on Windows, a no-op elsewhere).
- [ ] **Step 2: Run** `python -m pytest tests/test_gates_run.py`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** the interface (poll `proc.wait(timeout=...)`; `kill_tree` also waits for the child so the log file closes; swallow only "no such process").
- [ ] **Step 4: Run** the file alone and then `-n 4` (side-by-side safety). Expected: all pass both ways.
- [ ] **Step 5: Commit** `feat: starting programs for the gates safely (slice CC, 3/4)`.

### Task 4: The gates and the command (`gates.py`)

**Files:** Create `scripts/gates.py`, `backend/tests/test_gates_cli.py`.

**Interfaces:**
- Consumes: Tasks 1 to 3.
- Produces:
  - `@dataclass(frozen=True) class Step: name: str; argv: tuple[str, ...]; cwd: Path; env: Mapping[str, str]; timeout: float`
  - `@dataclass(frozen=True) class Plan: steps: tuple[Step, ...]; read: Callable[[Path], Counts | None]` (given the run folder, returns the counts), `expects_counts: bool = True`, `live: bool = False`, `partial: str = ""`, `check: Callable[[Path, str], str | None] | None = None` (given the run folder and `HEAD`'s short commit, returns a reason to call the result `unclear`, used by `linux` to compare the commit it tested)
  - `GATE_IDS = ("typecheck", "web", "backend", "browser", "linux", "live")`, `GATES: dict[str, str]` (id to title)
  - `plan_for(gate_id: str, *, python: str, repo: Path, run_dir: Path, quick: bool, which=shutil.which, port_free=port_is_free, changed: int, edge_present: Callable[[], bool], environ: Mapping[str, str]) -> Plan | str` (a `str` is the reason the gate cannot run; every dependency the test must fake is a parameter)
  - `run_gates(selected: Sequence[str], *, fail_fast: bool, quick: bool, python: str, repo: Path, run_dir: Path, changed: int, commit: str, environ: Mapping[str, str], which=shutil.which, port_free=port_is_free, edge_present=..., runner=run_process, say=print) -> list[GateResult]` (the same dependencies `plan_for` takes, so a test can fake each one): for each gate in `GATE_IDS` order: not in `selected` -> `not run` with the reason from the Sets paragraph; else `plan_for`; a `str` -> `not run`; else run the steps in order (stop at the first step with a non-zero exit; its name is in the detail), `judge` the last step, apply `check`, copy `partial`, and add `skip_notes`. `say` gets one line when a gate starts (`[HH:MM:SS] START <title>: <command>`) and one when it ends (`END   <title>: <state> (<detail>) in m:ss`). `fail_fast`: after a `failed` gate, every later selected gate is `not run` with `stopped after a failure`. A `KeyboardInterrupt` marks the running gate and every later selected gate `not run` with `interrupted` and returns the list.
  - `parse_args(argv: Sequence[str]) -> argparse.Namespace` (`--quick`, `--live`, `--only a,b`, `--fail-fast`; an unknown id in `--only` exits 2 with a sentence naming the ids)
  - `main(argv: Sequence[str] | None = None) -> int`: reads `git_state` (a `RuntimeError` is printed and returns 2), makes the run folder `<system temp>/skillforge-gates/<YYYYmmdd-HHMMSS>-<commit>-<pid>` (fresh every run), prints the header and the path, runs inside `keep_awake()`, prints the table, the last line, the last 15 lines of the log of every `failed` or `unclear` gate, writes `summary.json`, and returns `exit_code_for(...)`.
  - `if __name__ == "__main__": raise SystemExit(main())`

- [ ] **Step 1: Write the failing tests** with a fake runner that returns canned `Outcome`s and writes canned report files, and fake `which` / `port_free`: `test_the_default_set_is_the_five_gates_and_live_needs_the_flag`, `test_quick_runs_three_gates_and_marks_backend_partial_and_leaves_out_the_rest_with_the_reason`, `test_only_runs_exactly_those_gates`, `test_an_unknown_gate_in_only_is_a_usage_error_naming_the_ids`, `test_the_backend_command_has_the_junit_file_n_6_and_never_q` (assert no `-q` in any argv of any gate; `-m "not real_git"` only in quick), `test_the_browser_gate_uses_the_side_ports_builds_for_the_api_address_and_passes_the_python`, `test_the_browser_gate_is_not_run_when_a_side_port_is_in_use`, `test_the_browser_gate_is_not_run_without_edge_unless_a_channel_is_set`, `test_the_linux_gate_is_not_run_on_a_dirty_tree_and_names_the_command_to_use_after_committing`, `test_the_linux_gate_is_unclear_when_it_tested_a_different_commit`, `test_a_failing_build_step_stops_the_browser_gate_and_names_the_step`, `test_fail_fast_stops_after_the_first_failed_gate`, `test_an_interrupt_marks_the_rest_not_run_and_still_returns_the_list`, `test_each_gate_prints_a_start_line_and_an_end_line`, `test_a_gate_that_exits_zero_but_wrote_no_report_is_unclear` (Review Focus 3), `test_the_live_gate_lists_every_live_test_file_and_sets_the_switch`, `test_main_writes_summary_json_and_returns_the_exit_code`, `test_the_run_folder_is_new_every_run` (two runs in the same second differ).
- [ ] **Step 2: Run** `python -m pytest tests/test_gates_cli.py`. Expected: FAIL.
- [ ] **Step 3: Implement** the interface; the gate table above is the source of every argument list, environment value and limit.
- [ ] **Step 4: Run** `python -m pytest tests/test_gates_core.py tests/test_gates_run.py tests/test_gates_cli.py -n 4`. Expected: all pass.
- [ ] **Step 5: Smoke run for real, cheap gates only:** from the repository root, `C:\dev\venvs\aiskills\Scripts\python.exe scripts\gates.py --only typecheck,web`. Expected: both `passed`, exit code 0 (`echo $LASTEXITCODE`), a run folder with two logs, `web.json` and `summary.json`.
- [ ] **Step 6: Commit** `feat: the gates and the command (slice CC, 4/4)`.

### Task 5: Prove it on this repository, write it up, commit

**Files:** Create `docs/run-every-gate.md`; modify `README.md` (next to the test commands, one short block), `CLAUDE.md` (one line in Commands: `python ..\scripts\gates.py [--quick|--live|--only a,b|--fail-fast]   # every gate in one run, one table, exit 0 only if all ran and passed (docs/run-every-gate.md)`), `docs/roadmap.md` (the D2 row: CC built, what is next), `docs/superpowers/plans/2026-12-14-limits-audit.md` (row 9 status), this plan (append "Result"). Follow the repo's rule that documents pass `tests/test_docs_facts.py` (no unfilled template placeholder shapes, no count of migrations).

**Real runs** (each logged in the Result section with its numbers; watch every long run with a Monitor, say first what it starts and on which ports):
- [ ] **Step 1: Quick run, clean tree:** `scripts\gates.py --quick`. Expected: three `passed`, `browser`/`linux`/`live` `not run` with reasons, the last line says it is NOT ALL GATES, exit 0.
- [ ] **Step 2: Make each kind of gate red on purpose, one at a time, restore each with `git checkout -- <file>` or by deleting the new file, and check `git status` is clean before the next:** (a) a type error in a new `frontend/src/lib/gateprobe.ts` (`const x: number = "a";`) with `--only typecheck`; (b) a failing test in a new `frontend/src/lib/gateprobe.test.ts` with `--only web`; (c) a failing test in a new `backend/tests/test_gateprobe.py` with `--only backend` (the `-k` filter is not needed); (d) change `"The API is not running"` to `"XThe API is not running"` in `frontend/src/components/ui.tsx` with `--only browser`. Expected each time: `failed`, the log tail printed, exit code **1**, the right row red in `summary.json`.
- [ ] **Step 3: The not-run cases for real:** with a dirty tree `--only linux` is `not run` (exit 2); with a Python listener on port 3100 `--only browser` is `not run` and the listener is untouched (exit 2). Stop only the listener you started, by its process id.
- [ ] **Step 4: Write the doc and the other edits, run `python -m pytest tests/test_docs_facts.py`, commit** (`docs: slice CC ...`), so the tree is clean.
- [ ] **Step 5: The full run on the clean, committed tree with the live tests:** `scripts\gates.py --live` in the background with a Monitor (about 25 to 30 minutes). Expected: six `passed`, the last line `ALL GATES passed on commit <hash>.`, exit 0. If a gate is red or unclear for a reason that is not this slice's (a flaky timing test, a skipped live test), run that gate alone and record both outcomes; do not weaken a rule to make it green.
- [ ] **Step 6: Deliberate breaks** of `gates_core.py`, `gates_run.py` and `gates.py`, one at a time, each run against its test file and restored by `git checkout`: the 10 `judge` rules (swap the order of rule 4 and 7; drop rule 5; drop rule 8; drop rule 9), `exit_code_for` (treat `unclear` as 0; ignore `failed` on an unselected gate wrongly; return 1 for not run), `final_line` ("ALL GATES" when `partial` is set; when live is not selected), `render_table` (a non-ASCII character), `read_junit` (ignore `errors`), `read_vitest_json` (ignore suites that did not load), `read_pytest_summary` (accept an unknown word), `read_e2e_final_line` (drop `failed`), `run_process` (no `kill_tree` in the `finally`; `shell=True`), `plan_for` (a `-q`, a missing `--junitxml`, the browser on 3000/8000, the linux gate on a dirty tree), `run_gates` (a gate left out of `--only` still run). Expected: every break fails at least one test. A break that survives is a gap: write the test first, then re-run the break. Record the counts.
- [ ] **Step 7: Result and memory.** Append the numbers to this plan's Result section, update the audit and roadmap rows with them, commit, ask the owner before any push, and write the memory entry for slice CC (what was built, the numbers, the lessons).

## Self-review (done when this plan was written)

- **Spec coverage:** goals 1 to 5 are Tasks 4, 2, 2, 2 and 1 to 3; every non-goal is a Global Constraint; "what is left to the builder" (report shapes, limits, folder name, live switch) is fixed in the tables above from probes; "how it is checked" is Task 5 steps 1 to 6.
- **Types:** `Counts`, `Verdict`, `GateResult`, `Outcome`, `Step` and `Plan` are defined once and used with the same names in later tasks.
- **Proportion:** the plan is a few times the spec's length because it fixes interfaces and tests; no function body is written out.

## Result

Built 2026-12-16 as five tasks, all on `main`: the design (`65a9a39`), this plan (`9fe5995`), the readers and rules (`7df1356`, `a361878`), the process runner (`cd2e872`), the gates and the command (`e768645`, with a flush fix `9b32500`), a stronger test of the skip-reason order (`ae09532`) and the docs (`3193ef1`).

**Tests added:** 127 (76 in `test_gates_core.py`, 12 in `test_gates_run.py`, 39 in `test_gates_cli.py`), all offline and safe to run side by side.

**The command, run for real (2026-12-16):**

| Run | Result |
|---|---|
| `--only typecheck,web` (commit `cd2e872`) | both passed; web counted 1,077 tests; exit 0 |
| `--quick` (commit `9b32500`, clean tree) | typecheck, web (1,077) and backend (9,223 passed, 36 skipped, 7:14) passed; the other three said "not run" with the reason; the last line said "NOT ALL GATES"; exit 0 |
| a deliberate type error | the type check was FAILED (tsc exit code 2) and its last lines were printed; exit 1 |
| three deliberate failures (a changed UI sentence and a probe test) | web FAILED (3 failed: 1 probe and 2 existing tests that also check the sentence), backend FAILED (1 failed, 9,517 passed, 48 skipped, 10:17), browser FAILED (1 failed, 215 passed, 5:06); exit 1; every probe removed, the tree clean, nothing left listening on 3100 or 8100 |
| a dirty tree with `--only linux` | NOT RUN with the commit-first message; exit 2 |
| my own listener on port 3100 with `--only browser` | NOT RUN, "port 3100 is in use"; nothing was started on it; exit 2 |
| **`--live`, the final run, commit `3193ef1`, clean tree** | **ALL GATES passed, exit 0, 46 minutes:** type check passed (0:17), web 1,077 passed (0:24), backend 9,517 passed / 48 skipped (10:58), browser 216 passed (4:11), Linux git 9,437 passed / 128 skipped (5:53), live 63 passed (24:38) |

The Linux run skipped 128 tests against 48 on Windows. The table does not show why (that gate's log gives only pytest's last line), and I did not look into it.

**Deliberate breaks:** 47 one-line breaks in `gates_core.py`, `gates_run.py` and `gates.py` (the `judge` rules, the readers, the exit codes, the last line, the "not run" reasons, the process runner) were each run against the tests and restored. 46 were caught the first time. **One survived:** the JUnit reader's skip reasons were not sorted by count, because in my sample the most common reason also came first alphabetically. I made the test use a common reason that sorts last and two single reasons in the wrong order, added a break for "equal counts not alphabetical", and now **47 of 47 are caught**.

**What the work showed:**
- Python holds output back when it goes to a file or a pipe, so a 20-minute run could not be followed by a Monitor until it ended. `say_now` prints every line with `flush=True`; the test for it failed first.
- Playwright's `getByText` is a substring match, so a probe that only added a letter to a sentence was not a break.
- The quick run took 7:14 for the backend alone (10:58 inside the full run), where `CLAUDE.md` says about 3½ minutes for `-n 6 -m "not real_git"`. That line is not changed here.
- A test that passes the first time proves nothing until a deliberate break shows it can fail.
- My Monitor for the final run used `cut` as its last pipe stage, which does not flush per line, so it delivered no event for 30 minutes; the run was not affected and I read its log directly. Its `tail -f` pipeline also kept running after the Monitor said it had expired, and I stopped those processes by their ids.

**Not built, on purpose:** CI and a git hook (local use only); anything that commits or pushes; `npm run e2e:phone` in any mode. **Not proven:** the POSIX branch of the process-tree kill and of the keep-awake call was written and unit-tested with fakes but never run on Linux or macOS.

**Review:** no independent reviewer was used (no product code changed; it is a developer script). I read all three scripts again while and after the final run (self-review) and found nothing to fix. The final run was made on `3193ef1`; the commits after it change only documents and two "about N minutes" sentences in `gates.py`, so they are not part of that run.
