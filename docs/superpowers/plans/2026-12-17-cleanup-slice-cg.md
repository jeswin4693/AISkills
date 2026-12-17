# Slice CG: close the deferred minors of slices CD and CF: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the graph's and the evidence's git reads ignore inherited variables that aim git at another repository, and two weak tests of slice CD become strict.

**Architecture:** one change to product code (`graph/gitenv.py::guarded_env` removes a fixed list of repository-aiming `GIT_*` variables), two changes to tests (an `ast` scanner replaces a word search in the "git only through `run_git`" guard; the include test pins one answer), then docs and the full gates. Each change starts with a test that is shown failing.

**Tech Stack:** Python 3.13, pytest (`-n 6` for the full run), real `git` in throwaway folders through `tests/gitkit.py`, the project's gate runner `scripts/gates.py`.

**Spec:** `docs/superpowers/specs/2026-12-17-cleanup-cg-design.md` (approved by the owner on 2026-12-17).

**Before Task 1:** the checklist commit (`docs/hook-manual-run.md`, its two links, the slice CF gate result) is pushed and `git status` is clean. Run every command from `backend/` with `C:\dev\venvs\aiskills\Scripts\python.exe` (a bare `python` has no pytest). Never add `-q` (the project's `pyproject.toml` already has it).

## Global Constraints

- Local use only, no deployment. No new library. No model call, route, migration or web page change.
- `graph/` has no AI and no `subprocess` call outside `graph/gitenv.py::run_git`.
- Tests are offline, safe side by side (`-n 6`), write only under `tmp_path`, and never read the machine's real git settings (call `isolate_git(monkeypatch, tmp_path)` first in every test that starts git).
- A test that starts a real git skips with the reason `git is not on this machine` through `needs_git` or `pytestmark` (`GIT_SKIP_REASONS` in `tests/gitkit.py` is exactly two strings: do not add a third; `tests/test_real_git_marker.py` pins it). A runtime `pytest.skip(...)` inside a test body is allowed for any other reason.
- Test first: write the test, run it, see it fail for the stated reason, then change the code.
- Do **not** remove every `GIT_*` variable (as `conductor/gitrun.py` does): `GIT_CONFIG_NOSYSTEM` and `GIT_CEILING_DIRECTORIES` must survive.
- Not in this slice: the three slice CF items (kept, only recorded), the `[ ]` file-name rule, any web page change.

## Review Focus

- `GIT_DIR` set with no `GIT_WORK_TREE` (only the first aims git): removed like the rest (Task 1, the end-to-end test sets both; the unit test sets each name alone in turn).
- A repository inside the data folder takes the other branch of `git_env` (an environment copy with the ceiling): the variables go there too (Task 1, parametrised `where`).
- A file in `graph/` or `evidence/` that does not parse: the scanner must fail loudly, never report "no offenders" (Task 2).
- A docstring or comment that merely contains the word `subprocess` or `os.system`: not an offender (Task 2, the "ordinary code" sample).
- A git older than 2.28 or an unreadable `git --version`: the include test skips honestly or fails, never passes by accepting any answer (Task 3).

---

### Task 1: Remove the variables that aim git at another repository

**Files:**
- Modify: `backend/skillforge/graph/gitenv.py`
- Test: `backend/tests/test_git_reads_helper.py` (unit), `backend/tests/test_git_reads_routes.py` (end to end)

**Interfaces:**
- Produces: `AIMING_VARIABLES: tuple[str, ...]` in `gitenv.py`, exactly `("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_PREFIX", "GIT_IMPLICIT_WORK_TREE", "GIT_QUARANTINE_PATH")`. `guarded_env(root: Path | str) -> dict[str, str]` keeps its signature; its result has none of them (names compared with `.upper()`, because Windows ignores case) and still has `GIT_OPTIONAL_LOCKS=0`, `GIT_NO_LAZY_FETCH=1`, the ceiling inside the data folder and every other inherited variable. `os.environ` itself is never changed.

- [ ] **Step 1: Write the unit test** in `test_git_reads_helper.py`, next to `test_the_environment_never_takes_an_optional_lock_and_keeps_the_ceiling`. It spells the ten names itself (a constant `AIMING` in the test file, so the test pins the list and not the code's own constant):

```python
@pytest.mark.parametrize("where", ["outside the data folder", "inside the data folder"])
def test_inherited_variables_that_aim_git_at_another_repository_are_removed(where, tmp_path, monkeypatch):
    data = tmp_path / "data"
    (data / "github" / "x").mkdir(parents=True)
    monkeypatch.setenv("SKILLFORGE_DATA_DIR", str(data))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in AIMING:
        monkeypatch.setenv(name, str(tmp_path / "elsewhere"))
    env = guarded_env(data / "github" / "x" if where.startswith("inside") else tmp_path / "other")
    assert [k for k in env if k.upper() in AIMING] == []
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"  # control: only the aiming ones go, the isolation variable stays
    assert env["GIT_OPTIONAL_LOCKS"] == "0" and env["GIT_NO_LAZY_FETCH"] == "1"
    assert all(os.environ[name] for name in AIMING)  # this process's own environment is not touched
```

- [ ] **Step 2: Write the end-to-end test** in `test_git_reads_routes.py`, `test_an_inherited_git_dir_does_not_aim_the_reads_at_another_repository(tmp_path, monkeypatch)`. Steps in order: `isolate_git`, set `SKILLFORGE_DATA_DIR` to `tmp_path / "data"`; `make_repo(asked, {"a.py": b"x = 1\n"})` and `make_repo(other, {"b.py": b"y = 2\n"})`; make `other` dirty by rewriting `b.py`; read `expected = git(asked, "rev-parse", "--short=12", "HEAD")` **before** the variables are set; then `monkeypatch.setenv("GIT_DIR", str(other / ".git"))` and `GIT_WORK_TREE` to `str(other)`. **Control:** run plain `git -C asked ls-files` with `subprocess.run` and skip with the reason `this git does not take GIT_DIR from the environment here: a pass would prove nothing` unless its output names `b.py`. Assertions, each about `asked`: `sorted(graph_files._git_files(asked) or []) == ["a.py"]`; `git_head(asked) == expected`; `git_dirty(asked) is False`; `history.collect_with_notes(asked, {"a.py"})` gives `commits == 1 and churn["a.py"] == 1`.

- [ ] **Step 3: Run both and see them fail**

Run: `python -m pytest tests/test_git_reads_helper.py::test_inherited_variables_that_aim_git_at_another_repository_are_removed tests/test_git_reads_routes.py::test_an_inherited_git_dir_does_not_aim_the_reads_at_another_repository`
Expected: both FAIL (the unit test lists the ten names still in `env`; the end-to-end one answers for `other`: `b.py`, a dirty tree).

- [ ] **Step 4: Implement** `AIMING_VARIABLES` and the removal in `guarded_env` in `gitenv.py`: build the copy from `git_env(root)` or `os.environ` as today, drop the keys whose `.upper()` is in the tuple, then set the two switches. One comment says why it is a fixed list and not every `GIT_*` (the Global Constraints line above). Update the docstring of `guarded_env`.

- [ ] **Step 5: Run the two tests, then every test file that calls the git read functions directly**

Run: `python -m pytest tests/test_git_reads_helper.py tests/test_git_reads_routes.py tests/test_git_ceiling.py tests/test_graph_caps.py`
Expected: all pass (the full backend run in Task 4 covers the rest).

- [ ] **Step 6: Deliberate breaks, one at a time, each must make a test fail, then restore** (back the file up first and verify by digest after): (a) drop `"GIT_INDEX_FILE"` from the tuple; (b) strip every key that starts with `GIT_`; (c) remove the keys from `os.environ` in place; (d) do the removal before `git_env` runs so the inside-the-data-folder copy is not cleaned (only if your code order allows it). Expected: (a) the unit test, (b) the control line `GIT_CONFIG_NOSYSTEM`, (c) the "environment is not touched" line, (d) the `inside` case.

- [ ] **Step 7: Commit** `fix: the graph's git reads drop inherited variables that aim git at another repository (slice CG, task 1)`.

### Task 2: A guard that can see more than the word `subprocess`

**Files:**
- Modify: `backend/tests/test_git_reads_routes.py` (replace the body of `test_the_graph_and_the_evidence_code_start_git_only_through_run_git`, add the scanner and its tests)

**Interfaces:**
- Produces (in the test module): `starts_programs(source: str) -> list[str]`, each entry `"line N: <what>"`; raises `SyntaxError` for source that does not parse. It flags: an `import` or `from ... import` of `subprocess` or `pty` (also under an alias); `os.system`, `os.popen`, `os.startfile`, any `os.exec*`, `os.spawn*`, `os.posix_spawn*`, reached through any name bound by `import os` or `import os as o`, and the same names imported with `from os import ...`; `asyncio.create_subprocess_exec` and `_shell` (attribute or `from asyncio import`); a bare name `Popen`.

- [ ] **Step 1: Write the scanner's own tests first** (the scanner does not exist yet, so they fail on `NameError`): `test_the_scanner_flags_every_way_to_start_a_program`, parametrised over these sources, each asserting `starts_programs(source) != []`: `import subprocess`; `import subprocess as sp`; `from subprocess import run`; `import pty`; `import os\nos.system("x")`; `import os as o\no.popen("x")`; `import os\nos.execv("a", [])`; `import os\nos.spawnl(0, "a")`; `import os\nos.startfile("a")`; `from os import system`; `import asyncio\nasyncio.create_subprocess_exec("a")`; `from asyncio import create_subprocess_shell`; `from x import Popen\nPopen(["a"])`. And `test_the_scanner_leaves_ordinary_code_alone`: a source with `os.path.join`, `os.environ`, `os.getcwd()`, a call `run_git(root, "status")`, and a docstring and a comment that contain the words `subprocess` and `os.system` gives `[]`. And `test_the_scanner_fails_loudly_on_source_that_does_not_parse`: `pytest.raises(SyntaxError)` on `def (`.

- [ ] **Step 2: Run them, see them fail** (`NameError: starts_programs`). Run: `python -m pytest tests/test_git_reads_routes.py -k scanner`.

- [ ] **Step 3: Implement `starts_programs`** with `ast.parse` and an `ast.NodeVisitor`; collect the names bound to the `os` module from `Import` nodes first, then flag as listed. No regular expression on the text.

- [ ] **Step 4: Rewrite the guard test** to scan every `*.py` under `graph/` and `evidence/` except `gitenv.py` with `starts_programs`, and to assert a **positive control**: `starts_programs` of `graph/gitenv.py`'s own source is not empty (so the scanner is shown to see the real call). Keep the failure message listing `path: [entries]`.

- [ ] **Step 5: Run the file, then break the scanner** (back up, restore, verify by digest): (a) remove `"system"` from the os names; (b) ignore `ImportFrom`; (c) return `[]` always (the positive control must fail); (d) match on text again (`"subprocess" in source`) (the docstring sample must fail). Expected: each caught by the named test.

- [ ] **Step 6: Commit** `test: the guard for git only through run_git scans the code, not the word (slice CG, task 2)`.

### Task 3: The include test pins one answer

**Files:**
- Modify: `backend/tests/test_git_reads_helper.py` (`test_a_filter_set_up_through_an_include_in_the_repository_is_found`, plus `parse_git_version`)

**Interfaces:**
- Produces (in the test module): `parse_git_version(text: str) -> tuple[int, int]`, the first two numbers of `git version 2.53.0.windows.1` (`(2, 53)`); raises `ValueError` when there are none.

- [ ] **Step 1: Write `test_the_git_version_is_read_from_the_first_line`**, parametrised: `"git version 2.53.0.windows.1" -> (2, 53)`, `"git version 2.47.3" -> (2, 47)`, `"git version 2.9.5" -> (2, 9)`; and `pytest.raises(ValueError)` for `"not git"`. Run it: it fails (`NameError`).
- [ ] **Step 2: Implement `parse_git_version`** (one regular expression on the first line).
- [ ] **Step 3: Tighten the include test:** after `isolate_git`, run `git --version` with `subprocess.run`, `pytest.skip(f"this git is {version}: it has no --name-only (2.28), so the question cannot be asked")` when `parse_git_version(...) < (2, 28)`, and assert `filter_state(tmp_path / "r") == HAS_FILTERS`. Remove the comment about `UNKNOWN`.
- [ ] **Step 4: Run it, then the break:** add `"--no-includes"` to the arguments of the `config` call inside `filter_state` (back up, restore, verify). Expected: the include test fails (the answer becomes `NO_FILTERS`). Restore.
- [ ] **Step 5: Run `python -m pytest tests/test_git_reads_helper.py tests/test_real_git_marker.py`** (all pass) **and commit** `test: the include test pins HAS_FILTERS and skips honestly on an old git (slice CG, task 3)`.

### Task 4: Docs, the record, the full gates, the push

**Files:**
- Modify: `docs/guarded-git-reads.md` (the bullet "An inherited `GIT_DIR`, `GIT_WORK_TREE` or `GIT_INDEX_FILE` is passed through": now closed in slice CG, with the ten names; add the three new tests to its test list), `docs/kind-guess.md` (one line under Limits: reviewed again in slice CG, the late note, the budget message and the sentence kept, with the reasons already in the file), `CLAUDE.md` (one clause in the git rule: `run_git` also removes the variables that aim git at another repository), `docs/roadmap.md` (a "Slice CG is built too" sentence after the slice CF one, in the D2 row, edited with a script that asserts its anchor occurs once and works on bytes: the file has mixed line endings), `README.md` only if it says anything about inherited git variables (`findstr /i "GIT_DIR" README.md`).
- Create: `docs/superpowers/specs/2026-12-17-cleanup-cg-design.md` and `docs/superpowers/plans/2026-12-17-cleanup-slice-cg.md` (this plan, with a **Result** section: the tests added, the breaks and which were caught, the gate table, the live-test finding).

- [ ] **Step 1: Make the doc edits** above. `git diff --stat` must show only those files and few changed lines each (a whole-file diff means the line endings were rewritten: undo and redo with bytes).
- [ ] **Step 2: Run the doc guards:** `python -m pytest tests/test_docs_facts.py` (5 pass).
- [ ] **Step 3: Run every gate with the live tests, keeping the real exit code:** from the repository root, `python -u scripts\gates.py --live > <scratch>\gates-cg.log 2>&1` then `echo EXIT CODE $?` appended to the same log (**no `| tee`**: it hides the exit code). Watch it with a Monitor on the `START|END|EXIT CODE|FAILED` lines. Do not edit the repository while it runs. Expected: the final table has no row that is not `passed`, and `EXIT CODE 0`.
- [ ] **Step 4: If a gate fails,** run that test alone first. A failure that disappears alone is recorded as a flake only after a second full run of that gate; a failure that stays is fixed test-first. Nothing is committed on a red gate.
- [ ] **Step 5: Fill in the Result section, commit the docs** (`docs: slice CG result, design and plan`), **ask the owner before pushing**, then `timeout 280 git push origin main` and `git fetch origin` and compare `git rev-parse HEAD origin/main` (a push that times out with 124 may still have arrived: fetch before retrying).

---

**Self-review (done):** every goal of the spec has a task (1 → Task 1, 2 → Task 2, 3 → Task 3, 4 and the docs → Task 4); every name the tasks share is defined once (`AIMING_VARIABLES`, `AIMING` in the test, `starts_programs`, `parse_git_version`); the plan is about twice the length of the spec and holds signatures, test names, assertions and commands, not function bodies.

## Result (2026-12-17)

**Commits:** `f8a39c2` (task 1, the variables), `e6d5c88` (task 2, the guard), `3660636` (task 3, the include test), `e95f220` (design, plan, docs), `385cdf9` (the review's fixes).

**Tests:** 10 new test functions, 30 test cases with the parametrized ones (the variables removed on both branches of `git_env`, a drift test against `git rev-parse --local-env-vars`, an inherited `GIT_DIR` and `GIT_WORK_TREE`, an inherited `GIT_CONFIG`, an inherited `GIT_SHALLOW_FILE` and `GIT_GRAFT_FILE`, 16 scanner samples plus the ordinary-code and does-not-parse cases, the git version reader). Each new behaviour test was shown failing on the old code first, and has a control that skips it if plain git does not follow the variable on that git.

**Deliberate breaks: 23, all caught** (task 1: 5; task 2: 10; task 3: 1; review fixes: 7). Two planned breaks were dropped because no test can see them (skipping an unrelated file; deleting an assertion). Every file was restored and checked by digest after each break.

**Independent review** (fresh reviewer, most capable model): no Critical. Two measured Important findings, both in the plan's own list of ten variables, which was made by hand: `GIT_CONFIG` (a repository's own filter went unseen, so the program it names ran) and `GIT_SHALLOW_FILE` / `GIT_GRAFT_FILE` (history cut to one commit). Fixed test-first (RED to GREEN); the list became git's own 15-name list of repository-local variables minus the two that inject settings, plus two. A test gap (no sample for the `posix_spawn` family) was fixed too. The wording of what the guard sees was widened to say "direct uses by name only".

**Where the work differs from the plan (rulings):**
- Variable names are compared exactly, not with `.upper()`: measured, Python on Windows already presents `Git_Dir` as `GIT_DIR`, and git on Linux ignores a lower-case name, so a case-insensitive compare protects nothing and no test could see it removed.
- The plan said ten names; the review showed that was too few. The design's table was corrected.
- The skip message of the include test claims only what was measured (2.28 and newer), not the plan's wording about `--name-only`.
- Two scanner samples were added beyond the plan (`from x import Popen as P`, `from x import *` with a bare `Popen`), because without them two checks hid behind each other and a break of either survived.
- `GIT_CONFIG_PARAMETERS` and `GIT_CONFIG_COUNT` stay: the design's non-goal (settings from the person's own environment are trusted like their global settings).

**Deferred minors (not changed):** scanner false positives are loud and narrow (an import under `TYPE_CHECKING`, a bare `os.execvp`); the plan's Review Focus says the unit test sets each name alone, it sets them all at once (equivalent here); the end-to-end `GIT_DIR` test sets `GIT_DIR` and `GIT_WORK_TREE` together; the scanner does not see `from os import *` with `system(...)`, `getattr(os, "system")`, `multiprocessing`, `webbrowser` or a git library (written as limits).

**All gates, `gates.py --live`, on commit `385cdf9` (tree clean, 2026-12-17, 14:49 to 15:33, exit 0):**

| Gate | Result |
|---|---|
| web type check | passed, 0:08 |
| web unit tests | passed, 1,083 |
| backend tests | passed, 9,735 (48 skipped), 10:06 |
| browser (Edge) | passed, 216 of 216, 4:14 |
| Linux git | passed, 9,654 (129 skipped), 4:52 |
| live tests | passed, 63, 24:44 |

The live test `test_a_break_in_this_repositorys_backend_is_found_by_the_tests_named_for_the_file`, which failed once in slice CF's first full run, passed in this run (and in slice CH's): its one failure is still unexplained.
