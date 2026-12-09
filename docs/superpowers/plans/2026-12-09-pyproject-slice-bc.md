# Slice BC: read `pyproject.toml` for a check's install (record)

Date: 2026-12-09. Design: [2026-12-09-pyproject-design.md](../specs/2026-12-09-pyproject-design.md) (with "What changed from this design"). Doc: [install-packages.md](../../install-packages.md).

## What it is

"Check the change" (slice AU) can install a project's packages first (slice AV). Until now it read only `requirements*.txt` and `package.json` + `package-lock.json`. A Python project that lists its packages in `pyproject.toml` (most new ones do) could not be checked with its packages. Now it can.

- `conductor/deps.py`: a new strict reader, `_PyprojectReader`, and a rewritten `read_python`. It reads `[project] dependencies` and the groups `test`, `tests`, `testing`, `dev` of `[project.optional-dependencies]` and `[dependency-groups]`. **Every string goes through the requirements parser** and the list is **written again**: no byte of the file reaches the install container, and nothing in the file is built or run.
- **The requirements files decide.** A pyproject beside them is added only when it is clean and cannot make the list worse; otherwise it is left out and the page says so with a fixed label. It is a refusal only when it is the only package file.
- **What was not installed is said** (`not_read` on `PythonDeps`, on the install plan, in the result's `info`, in the preview's view and in the page's sentence): other groups, `[tool.hatch|pdm|poetry|uv]`, groups made by build code, the project listing itself by name.
- `conductor/install.py` (the plan, the result and the sentence carry `not_read`), `builder/check_request.py` (the preview's view), `frontend/src/lib/taskCheck.ts` and `types.ts` (the sentence).

## Verification

| What | Result |
|---|---|
| Backend, 6 workers | 6,358 passed / 24 skipped / 0 failed |
| Web | 791 passed, clean typecheck |
| Browser suite | 193 of 193 |
| Linux git 2.47.3 (the last commit, 6 workers) | 6,331 passed / 50 skipped / 1 failed: a timing test of the GitHub link (`test_a_second_click_on_a_link_while_it_is_still_asked_gets_the_same_run`, it expects the first run to still be running when the second click arrives) failed once on a busy worker and passed alone (its file 193 of 193 on Linux, the test 5 of 5 on Windows); not touched by this slice, **fixed later in slice BE** ([record](2026-12-09-flaky-tests-slice-be.md)) |
| Deliberate breaks | 71, all caught (61 reader, 4 installer, 1 preview, 5 page); one first skipped because its anchor was ambiguous, re-anchored and caught |
| Live install (real Docker sandbox, real network) | passed, 19.9 s: a `pyproject.toml` naming a build backend that does not exist installs, so nothing in the file ran |
| Independent review | no injection, crash, hang or page-text problem in the reader; two Important findings (a pyproject beside a working requirements file could make an install worse) and four smaller ones, all fixed test-first |

## Lessons worth keeping

- **A new source must never make an old working input worse.** The first version merged the pyproject into the list always; the review's best finding was that this broke installs that used to work. The fix is a rule, not a patch: a readable requirements install never gets worse because a pyproject sits beside it, and a test now holds that rule for every kind of unusable pyproject.
- **pip's `--require-hashes` is a property of the whole file.** One hashed line makes every unhashed line an error, so merging an unhashed entry into a hash-pinned list is not "adding a package", it is breaking the install.
- **`tomllib` can raise three kinds of error** (`TOMLDecodeError`, `RecursionError`, and a plain `ValueError` for a huge integer), and the last is a cousin of the first, so the order of the `except` clauses matters. A parser's own message can hold text from the file, so only the line number it counted is ever shown.
- **A deliberate break that does not run is not a caught break.** The harness prints `SKIPPED` when its anchor is not found exactly once; read the tally for that word, not only for "survived".
- **The browser suite needs `SKILLFORGE_PYTHON`** (the venv's python) and free ports 3000 and 8000; a bare `python` on this machine has no `fastapi` and the API silently does not start.

## Limits

The reason a pyproject beside requirements was left out is not shown (only the label); which groups are read is fixed; `requires-python` is not read; a Poetry, PDM, Hatch or uv project is told its own tables are not read and nothing more (yarn, pnpm and workspaces for Node are still not read).
