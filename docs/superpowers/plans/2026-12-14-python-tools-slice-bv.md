# Python tools (Poetry, uv, PDM, Pipenv) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline, as slice BU was) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** "Check the change" reads the dependency lists of Poetry, PDM, uv (old form) and Pipenv, and never asks the public registry for a package its own tool points somewhere else.

**Architecture:** all in `conductor/deps.py`. `_PyprojectReader` learns the tool tables and a redirect rule; a new `_PipfileReader` shares the TOML loading; every string goes through `_pyproject_entry` / `_parse_requirement`, so nothing a requirements file would refuse is accepted and no byte of any file reaches the container. `read_python` treats the `Pipfile` as a second secondary source (left out, with a fixed label, when it cannot be read or would make the list worse).

**Tech Stack:** Python 3.13, `tomllib`, pytest. No new library (a differential fuzz uses `poetry-core` in a throwaway folder, never a dependency).

**Spec:** [docs/superpowers/specs/2026-12-14-python-tools-design.md](../specs/2026-12-14-python-tools-design.md)

## Global Constraints

- Refusals and labels are **fixed words**; a package name is shown only after it passed `_NAME_ONLY`; text from a file is never shown (a TOML error shows a line number only).
- The requirements files still decide; a new source beside them is added only when clean and fitting (`_left_out_beside`); a project that installs today installs the same (byte-identical list) unless today's list would have asked the public registry for a redirected name.
- **Line endings (checked):** `deps.py` and `check_copy.py` are pure CRLF: patch them with a Python script that writes CRLF (a multi-line Edit would leave mixed endings; BU's lesson). `tests/test_deps_pyproject.py` and the docs are LF; `tests/test_deps.py` and `tests/test_check_copy.py` are CRLF.
- Venv Python `C:\dev\venvs\aiskills\Scripts\python.exe`; run from `backend/`; project pytest config has `-q` (use `-v` for a summary line). Tests are offline and parallel-safe (`tmp_path` only).
- Commit trailer `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. Work on `main`; **do not push** without the owner's yes.

## Review Focus

1. A Poetry caret/tilde converted to a different range than Poetry means (`^0.2.3`, `^0.0.3`, `^0`, `~1`, `~1.2`): the differential fuzz and a pinned table.
2. A name in `[tool.uv.sources]` that is also in `[project]` dependencies, a wanted group, and a requirements file (the requirements file keeps deciding).
3. A hostile table key or value (`"foo --index-url=http://x"` as a Poetry name, a version with a newline, a `markers` string with an option) must be refused by the shared parser, naming only the entry number.
4. A `[project]` list **and** `[tool.poetry.dependencies]` together (Poetry 2): the Poetry main table is not added, its redirects still apply.
5. A project whose every listed package is left out: refused as "no packages", never installed empty.

---

### Task 1: the redirect rule, uv `dev-dependencies` and `sources`, PDM `dev-dependencies`, extra indexes

**Files:** Modify `backend/skillforge/conductor/deps.py`; Test: append to `backend/tests/test_deps_pyproject.py` (new section "tool tables, slice BV").

**Interfaces:**
- Produces constants: `LEFT_OUT_REDIRECTED = "packages their own tool sends to another place (git, path, workspace or index)"`, `LEFT_OUT_OPTIONAL = "optional packages"`, `LEFT_OUT_SETTINGS = "packages whose table has settings that are not read"`, `LEFT_OUT_INDEX = "an extra package index (not used)"`.
- Produces on `_PyprojectReader`: `redirected: set[str]` (canonical names), a method `_redirect(names)`; the entries removed at the end of `_document` (`_apply_redirects`); `_public_index(url: Any) -> bool` (module function: `https` URL whose host is exactly `pypi.org`; anything else false).
- `NOT_READ_TOOLS` stays `("hatch", "pdm", "poetry", "uv")` in this task (Poetry changes in Task 2).

- [ ] **Step 1: write the failing tests.** `test_a_uv_source_leaves_its_package_out_of_the_install`: `[project] dependencies = ["flask==3.0.0", "apache-airflow>=2"]` and `[tool.uv.sources] apache-airflow = { workspace = true }` gives text `flask==3.0.0\n` and `not_read` contains `LEFT_OUT_REDIRECTED` (and `[tool.uv]`); the name is compared in canonical form (`Apache_Airflow` in the list, `apache.airflow` in sources). `test_a_source_that_names_no_listed_package_says_nothing_extra`. `test_the_requirements_files_keep_deciding_a_redirected_name` (a requirements line `apache-airflow==2.0` stays; the pyproject's entry is not added). `test_a_project_whose_every_package_is_redirected_is_refused_as_having_none`. `test_uv_dev_dependencies_are_read_like_a_group` (`[tool.uv] dev-dependencies = ["pytest>=8"]` is installed, `not_read == ("[tool.uv]",)` as before; a bad entry is refused with `... [tool.uv] dev-dependencies entry 1: ...`). `test_pdm_dev_dependency_groups_are_read_when_wanted` (`[tool.pdm.dev-dependencies] test = ["pytest"] lint = ["ruff"]` installs pytest, says `lint`; `-e .` in a group is refused by the shared parser). `test_an_extra_uv_index_is_said_and_never_used`: non-explicit `[[tool.uv.index]]` or `index-url` adds `LEFT_OUT_INDEX`; `explicit = true` or `url = "https://pypi.org/simple"` adds nothing. Update the one existing test whose labels change (none expected in this task).
- [ ] **Step 2: run them, see them fail** (`pytest tests/test_deps_pyproject.py -v -k "uv or pdm or redirect or index"`): the names are installed / not read.
- [ ] **Step 3: implement** in `_PyprojectReader._document`: read `tool.uv` (`sources` keys -> `_redirect`; `dev-dependencies` -> `_list("... [tool.uv] dev-dependencies", ..., includes=False)`; `index` / `index-url` / `extra-index-url` -> label through `_public_index` and `explicit`), `tool.pdm["dev-dependencies"]` -> `_groups("[tool.pdm.dev-dependencies]", ..., includes=False)`, and at the end drop `redirected` names from `entries` (label when one was dropped). The tool lists count as "a list of packages" for `no_list`. Keep the existing `[tool.<name>]` labels.
- [ ] **Step 4: run the new tests and the whole lockfile-neighbour set** (`tests/test_deps_pyproject.py tests/test_deps.py tests/test_install.py tests/test_check_request.py tests/test_task_checks.py`). Expected: pass.
- [ ] **Step 5: commit** `feat: slice BV: packages a uv source sends elsewhere are left out of the install; uv and PDM dev lists are read`.

### Task 2: Poetry's tables

**Files:** Modify `deps.py`; Test: append to `tests/test_deps_pyproject.py`; update the six existing tests that say Poetry is "not read" (`test_poetrys_own_tables_are_said_not_to_be_read`, `test_poetrys_tables_beside_a_requirements_file_are_listed_as_not_read`, `test_poetrys_tables_beside_a_project_table_are_listed_as_not_read`, `NO_LIST`).

**Interfaces:**
- Produces: `_poetry_limits(spec: str) -> str` (module function, pure): `"^1.2.3"` -> `">=1.2.3,<2.0.0"`; `"^0.2.3"` -> `">=0.2.3,<0.3.0"`; `"^0.0.3"` -> `">=0.0.3,<0.0.4"`; `"^0"` -> `">=0.0.0,<1.0.0"`; `"^0.0"` -> `">=0.0.0,<0.1.0"`; `"^1.2"` -> `">=1.2.0,<2.0.0"`; `"~1.2.3"` -> `">=1.2.3,<1.3.0"`; `"~1.2"` -> `">=1.2.0,<1.3.0"`; `"~1"` -> `">=1.0.0,<2.0.0"`; `"*"` -> `""`; `"1.2.3"` -> `"==1.2.3"`; `"1.2.*"` -> `"==1.2.*"`; `">=1,<2"` / `">= 1, < 2"` as written (canonical clauses); `~=1.2` and `!=1.2.3` as written. Raises `_Bad` (fixed words) for `||`, `===`, a space-separated list, an empty string, `^1.0.0rc1`, `~1.2.3.4`, `latest`.
- Produces: `_PyprojectReader._poetry(tool_poetry: dict, project_lists_deps: bool)`; `NOT_READ_TOOLS` loses `"poetry"`; `no_list` text: `"{rel}: it has no [project] table, no [dependency-groups] table and no Poetry, PDM or uv dependency table, so there is no list of packages to read."`
- A table value reads `version`, `extras` (list of plain names), `markers` (string), `optional` (true leaves the package out: `LEFT_OUT_OPTIONAL`); `git`, `path`, `url`, `source`, `file` -> redirected (the name is added to `redirected`, label added even though nothing was in `entries`); any other key or a list value -> `LEFT_OUT_SETTINGS`. `python = "..."` in `[tool.poetry.dependencies]` is the interpreter, never a package. Groups: `[tool.poetry.group.<name>.dependencies]` for wanted names (other names are said like any group; a group with `optional = true` is left out as `LEFT_OUT_OPTIONAL`), and `[tool.poetry.dev-dependencies]` (the old name of `dev`). `[tool.poetry.dependencies]` is added only when `[project]` lists no `dependencies` (and has none made by build code); otherwise only its redirects apply. `[tool.poetry] name` is the project's own name when there is no `[project] name`. `[[tool.poetry.source]]` entries other than pypi.org or `priority = "explicit"` add `LEFT_OUT_INDEX`.

- [ ] **Step 1: tests.** One parametrized `test_poetry_constraints_become_the_limits_poetry_means` over the table above and one over the refused forms (exact words in the test); `test_a_poetry_project_with_groups_is_read` (the sampled shape: caret, PEP 440 limits, bare version, `dev` and `docs` groups, `python` ignored); `test_poetry_table_values` (version+extras+markers, `optional`, each redirect key, an unknown key, a list value); `test_poetry_main_table_beside_a_project_list_is_not_added_but_its_redirects_apply`; `test_a_poetry_name_that_carries_an_option_is_refused_by_the_shared_parser` (key `foo --index-url=http://x`, a markers string `x ; -e .`, a version with a line break); `test_poetry_beside_requirements_is_left_out_when_it_cannot_be_read`; `test_poetry_with_nothing_but_python_lists_no_packages`.
- [ ] **Step 2: run, see them fail.**
- [ ] **Step 3: implement** `_poetry_limits` (regex `^([\^~])\s*([0-9]{1,9})(?:\.([0-9]{1,9}))?(?:\.([0-9]{1,9}))?\Z`; caret raises the first non-zero given part, or the last given part when all are zero; tilde raises the minor when two or more parts are given, else the major) and `_poetry` as specified; build each requirement as `name[extras]limits ; markers` and hand it to `_pyproject_entry`.
- [ ] **Step 4: run the Task 1 neighbour set again.** Expected: pass.
- [ ] **Step 5: differential fuzz (throwaway, not committed).** In the scratchpad, `pip install --target <scratch>/poetry_core poetry-core packaging`; script: random constraints of every accepted shape and 2,000 random versions each; `poetry.core.constraints.version.parse_constraint(spec).allows(Version)` must equal `packaging.specifiers.SpecifierSet(_poetry_limits(spec)).contains(version, prereleases=True)` (versions with no pre-release parts). Record the counts in the ledger; any disagreement is a bug to fix test-first.
- [ ] **Step 6: commit** `feat: slice BV: the dependency tables of Poetry are read`.

### Task 3: the `Pipfile`

**Files:** Modify `deps.py`, `conductor/check_copy.py` (`_PROJECT_FILES` gains `"pipfile"`); Test: new `backend/tests/test_deps_pipfile.py` (same helpers as `test_deps_pyproject.py`), plus the "no package file" wording in the existing tests.

**Interfaces:**
- Produces: `PIPFILE = "Pipfile"`, `LEFT_OUT_PIPFILE_UNREADABLE = "Pipfile (could not be read)"`, `LEFT_OUT_PIPFILE_NOT_MERGED = "Pipfile (not merged with the requirements files)"`; `_load_toml(root: Path, rel: str) -> tuple[dict | None, list[str]]` (the size, UTF-8, TOML, recursion and big-number handling now shared with `_PyprojectReader.read`, same sentences); `class _PipfileReader` with `rel, entries, problems, not_read, no_list, own = ""` and `read() -> _PipfileReader`; `_left_out_beside(entries, source, labels)` takes the two labels; `read_python` merges `[py, pf]` (a source that is not present is skipped).
- A `Pipfile` value: a string (`*` -> no limits, else PEP 440 limits through `_CLAUSE` pieces: a bare `1.2` is refused) or a table (`version`, `extras`, `markers` read; `index`, `git`, `path`, `file`, `editable`, `ref`, `subdirectory`, `hg`, `svn`, `bzr` -> redirected; any other key -> `LEFT_OUT_SETTINGS`). `[[source]]` entries with a URL that is not pypi.org add `LEFT_OUT_INDEX`. Both `[packages]` and `[dev-packages]` are read. `[requires]`, `[pipenv]` and `Pipfile.lock` are not.
- The refusal "There is no requirements*.txt file or pyproject.toml in the chosen folder." becomes "There is no requirements*.txt file, pyproject.toml or Pipfile in the chosen folder."

- [ ] **Step 1: tests.** The sampled Pipfile (empty `[packages]`, 13 `[dev-packages]`) is read; every value shape; a private `[[source]]`; redirect keys; not UTF-8, too large, not TOML (line number only), over `MAX_REQUIREMENTS`; a `Pipfile` alone; beside requirements (added when clean, left out with each label: unreadable, a pin that disagrees, a hash-pinned requirements file); a pyproject with only tool settings plus a `Pipfile` (the Pipfile decides, no error); both a pyproject list and a Pipfile (merged, conflicting pins refused); `Pipfile` in a folder is named with the folder; the file named `pipfile` (other case) is not read; the extended pin "nothing of the file reaches the container" (a `Pipfile` with a `git` source and an `index` key produces text with neither); `check_copy` finds a folder that holds only a `Pipfile`.
- [ ] **Step 2: run, see them fail.** **Step 3: implement** as specified (refactor `_PyprojectReader.read` onto `_load_toml` without changing one sentence: the existing TOML tests stay green untouched). **Step 4: run the neighbour set plus `tests/test_check_copy.py`.** **Step 5: commit** `feat: slice BV: a Pipfile is read`.

### Task 4: deliberate breaks, differential result, docs

**Files:** Modify `docs/install-packages.md` (the readers section, the "Not read" limit, a "Slice BV" section), `docs/check-the-change.md` if it names the files, `README.md` (limits sentence), `docs/roadmap.md` (row D2: next = nothing audited; BV built), the design doc ("After the review" later); new `docs/python-tools.md` only if the section grows past a page.

- [ ] **Step 1: deliberate breaks** (a harness in the scratchpad, one wrong edit at a time, run only the new test files; target every branch of `_poetry_limits`, each redirect key, the `optional` rule, the project-list-beside-Poetry rule, the `explicit` index rule, canonical-name compare of `sources`, the Pipfile labels, each shared limit). Every survivor is closed with a test or shown equivalent.
- [ ] **Step 2: docs** as listed (what is read, what is left out and said, the measured table, the hole closed, the limits that stay, what was **not** run). Do not call anything fixed that is only narrowed.
- [ ] **Step 3: full backend run** from `backend/`: `python -m pytest -n 6 -p no:cacheprovider -rs` in the background with a Monitor; read the skip reasons (a skip for "WSL did not answer in time" is not a pass: re-run those files alone). No doc edits while it runs.
- [ ] **Step 4: commit the docs**, then one independent review of the whole slice (fresh reviewer, most capable model, with the Review Focus above), fix Critical and Important test-first, log minors, rerun, and commit. **Do not push**; ask the owner.
