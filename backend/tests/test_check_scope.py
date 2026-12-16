"""Slice CB (docs/check-this-repo.md): "Only the tests named for the changed files".

`select_tests` is code, and it reads NAMES only: a changed `checks.py` selects `test_checks.py` and `test_checks_live.py`, a changed `taskCheck.ts` selects `taskCheck.test.ts`, and a changed
test file selects itself. It never opens a file, never asks a model and never claims a test "covers" a change: the page says how many test files ran out of how many.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from test_runner_actions import link_to

from skillforge.conductor.check_copy import SCOPED_COMMANDS, SELECT_CHARS, SELECT_MAX, Selection, select_tests


def put(root: Path, *names: str) -> None:
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x = 1\n", encoding="utf-8")


# ---- Python (pytest) ---------------------------------------------------------------------------------------------------------------------------


def test_a_changed_module_selects_the_test_files_named_for_it(tmp_path):
    put(tmp_path, "skillforge/checks.py", "tests/test_checks.py", "tests/test_checks_live.py", "tests/test_check_copy.py", "tests/test_checksum.py", "tests/test_other.py")
    got = select_tests("python-pytest", tmp_path, "", ["skillforge/checks.py"])
    assert got.files == ("tests/test_checks.py", "tests/test_checks_live.py")  # `_` ends a name: test_checksum is a different thing
    assert got.total == 5 and got.new == () and got.outside == 0 and got.cut == 0 and got.unplain == 0


def test_a_module_with_a_test_named_the_other_way_round_is_found(tmp_path):
    put(tmp_path, "pkg/parser.py", "pkg/parser_test.py", "pkg/lexer_test.py")
    assert select_tests("python-pytest", tmp_path, "", ["pkg/parser.py"]).files == ("pkg/parser_test.py",)


def test_a_changed_test_file_selects_itself_and_one_that_does_not_exist_yet_is_new(tmp_path):
    put(tmp_path, "tests/test_a.py", "tests/test_b.py")
    got = select_tests("python-pytest", tmp_path, "", ["tests/test_a.py", "tests/test_c.py"])
    assert got.files == ("tests/test_a.py",)
    assert got.new == ("tests/test_c.py",)  # the change makes it: it can only run after the change


def test_a_change_that_is_not_python_or_has_no_name_to_go_by_selects_nothing(tmp_path):
    put(tmp_path, "pkg/__init__.py", "tests/test___init__.py", "README.md", "tests/test_readme.py", "config.json", "tests/test_config.py")
    got = select_tests("python-pytest", tmp_path, "", ["pkg/__init__.py", "README.md", "config.json"])
    assert got.files == () and got.new == ()  # an `__init__` is named for nothing; a document or a data file is not code a test is named after


def test_the_search_is_by_name_in_any_folder_and_the_result_is_sorted(tmp_path):
    put(tmp_path, "a/mod.py", "z/tests/test_mod.py", "b/tests/test_mod_more.py", "m/mod_test.py")
    got = select_tests("python-pytest", tmp_path, "", ["a/mod.py"])
    assert got.files == ("b/tests/test_mod_more.py", "m/mod_test.py", "z/tests/test_mod.py")


def test_total_counts_every_test_file_of_the_runners_own_kind_in_the_folder(tmp_path):
    put(tmp_path, "tests/test_a.py", "tests/b_test.py", "tests/helper.py", "web/a.test.ts", "src/mod.py")
    assert select_tests("python-pytest", tmp_path, "", ["src/mod.py"]).total == 2  # the TypeScript test is not a pytest test


# ---- a folder ----------------------------------------------------------------------------------------------------------------------------------


def test_tests_start_in_a_folder_so_paths_are_relative_to_it_and_a_change_outside_it_is_counted_not_guessed_at(tmp_path):
    put(tmp_path, "backend/skillforge/checks.py", "backend/tests/test_checks.py", "frontend/src/checks.py", "frontend/tests/test_checks.py")
    got = select_tests("python-pytest", tmp_path, "backend", ["backend/skillforge/checks.py", "frontend/src/checks.py"])
    assert got.files == ("tests/test_checks.py",)  # relative to `backend`, which is where pytest is started
    assert got.outside == 1 and got.total == 1  # the other folder's tests are not this folder's


# ---- JavaScript and TypeScript (vitest, jest) --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("command", ["node-vitest", "node-jest"])
def test_a_changed_script_selects_its_test_and_spec_files(tmp_path, command):
    put(
        tmp_path, "src/lib/taskCheck.ts", "src/lib/taskCheck.test.ts", "src/__tests__/taskCheck.spec.tsx", "src/lib/taskCheckX.test.ts", "src/lib/other.test.ts",
        "src/components/PlanCheck.tsx", "src/components/PlanCheck.test.tsx",
    )
    got = select_tests(command, tmp_path, "", ["src/lib/taskCheck.ts", "src/components/PlanCheck.tsx"])
    assert got.files == ("src/__tests__/taskCheck.spec.tsx", "src/components/PlanCheck.test.tsx", "src/lib/taskCheck.test.ts")
    assert got.total == 5


def test_a_changed_javascript_test_file_selects_itself(tmp_path):
    put(tmp_path, "src/a.test.mjs", "src/b.test.mjs")
    assert select_tests("node-vitest", tmp_path, "", ["src/a.test.mjs", "src/c.test.mjs"]).files == ("src/a.test.mjs",)
    assert select_tests("node-vitest", tmp_path, "", ["src/a.test.mjs", "src/c.test.mjs"]).new == ("src/c.test.mjs",)


def test_a_file_with_a_style_or_data_extension_selects_nothing(tmp_path):
    put(tmp_path, "src/app.css", "src/app.test.ts", "data.json", "data.test.ts")
    assert select_tests("node-vitest", tmp_path, "", ["src/app.css", "data.json"]).files == ()


# ---- what is never passed on ---------------------------------------------------------------------------------------------------------------


def test_a_name_the_command_line_could_misread_is_not_selected_and_is_counted(tmp_path):
    put(tmp_path, "src/mod.py", "tests/test_mod.py", "tests/test_mod_x-y.py", "tests/test_mod_a b.py", "tests/test_mod_[1].py")
    got = select_tests("python-pytest", tmp_path, "", ["src/mod.py"])
    assert got.files == ("tests/test_mod.py", "tests/test_mod_x-y.py")  # a dash inside a name is a plain name
    assert got.unplain == 2  # a space and a bracket: names the check cannot pass on as they are


def test_a_name_that_starts_with_a_dash_is_never_passed_on_as_a_file(tmp_path):
    put(tmp_path, "-r/test_mod.py", "src/mod.py")
    got = select_tests("python-pytest", tmp_path, "", ["src/mod.py"])
    assert got.files == () and got.unplain == 1  # `-r/...` would be read as an option


def test_the_selection_is_cut_at_the_limit_and_says_how_many_were_left_out(tmp_path):
    names = [f"tests/test_mod_{n:03d}.py" for n in range(SELECT_MAX + 7)]
    put(tmp_path, "src/mod.py", *names)
    got = select_tests("python-pytest", tmp_path, "", ["src/mod.py"])
    assert len(got.files) == SELECT_MAX and got.cut == 7
    assert got.files == tuple(sorted(names)[:SELECT_MAX])  # the first by name, so the same every time


def test_a_changed_code_file_that_no_test_is_named_for_is_listed_so_nobody_reads_the_selection_as_everything(tmp_path):
    put(tmp_path, "src/mod.py", "src/lonely.py", "tests/test_mod.py")
    got = select_tests("python-pytest", tmp_path, "", ["src/mod.py", "src/lonely.py"])
    assert got.files == ("tests/test_mod.py",) and got.unnamed == ("src/lonely.py",)


def test_a_file_that_is_not_code_or_is_a_test_is_never_listed_as_unnamed(tmp_path):
    put(tmp_path, "README.md", "data.json", "src/mod.py", "tests/test_mod.py")
    got = select_tests("python-pytest", tmp_path, "", ["README.md", "data.json", "src/__init__.py", "tests/test_new.py", "tests/test_mod.py"])
    assert got.unnamed == ()


def test_dependency_folders_are_not_searched(tmp_path):
    put(tmp_path, "src/mod.py", "node_modules/pkg/test_mod.py", "tests/test_mod.py")
    assert select_tests("python-pytest", tmp_path, "", ["src/mod.py"]).files == ("tests/test_mod.py",)


def test_a_linked_folder_is_not_looked_into(tmp_path):
    """A folder link (a junction on Windows, which `os.walk` would walk into) can lead anywhere on the disk: the copy never follows one, and neither may a selection, or a test file from outside the
    project would be counted and named."""
    outside, root = tmp_path / "outside", tmp_path / "proj"
    put(outside, "test_mod.py")
    put(root, "src/mod.py", "tests/test_mod.py")
    if not link_to(outside, root / "tests" / "jn"):
        pytest.skip("this machine cannot make a folder link or junction")
    got = select_tests("python-pytest", root, "", ["src/mod.py"])
    assert got.files == ("tests/test_mod.py",) and got.total == 1  # nothing from `outside`, not even in the count of all the test files


def test_only_the_commands_that_take_files_have_a_selection():
    assert SCOPED_COMMANDS == frozenset({"python-pytest", "node-vitest", "node-jest"})
    for command in ("python-unittest", "node-test", "none", "nonsense"):
        with pytest.raises(ValueError):
            select_tests(command, Path("."), "", [])


def test_a_selection_is_a_plain_value_and_reading_changes_nothing(tmp_path):
    put(tmp_path, "src/mod.py", "tests/test_mod.py")
    before = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*"))
    got = select_tests("python-pytest", tmp_path, "", ["src/mod.py"])
    assert isinstance(got, Selection) and got == select_tests("python-pytest", tmp_path, "", ["src/mod.py"])
    assert sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*")) == before


# ---- vitest reads a name as part of a longer path (the independent review of slice CB) ---------------------------------------------------------


def test_vitest_also_runs_a_file_whose_path_contains_a_name_and_the_selection_counts_it(tmp_path):
    """Measured with the real vitest (`vitest list --filesOnly Check.test.ts` lists `taskCheck.test.ts` and `PlanCheck.test.tsx`): a file name is a filter on the path, not a path. So a
    name that is part of another test file's path pulls that file in, and "1 of 52 test files ran" would be false unless the selection says it."""
    put(tmp_path, "foo.js", "foo.test.js", "sub/foo.test.js", "my-foo.test.js", "other.test.js")
    got = select_tests("node-vitest", tmp_path, "", ["foo.js"])
    assert got.files == ("foo.test.js", "sub/foo.test.js")  # named for foo.js, wherever they are
    assert got.pulled == 1  # my-foo.test.js: its path contains "foo.test.js"


def test_a_changed_test_file_is_taken_for_a_part_of_the_name_of_its_twin_with_another_ending(tmp_path):
    put(tmp_path, "src/a.test.ts", "src/a.test.tsx", "src/b.test.ts")
    got = select_tests("node-vitest", tmp_path, "", ["src/a.test.ts"])
    assert got.files == ("src/a.test.ts",) and got.pulled == 1  # a.test.tsx contains a.test.ts


def test_a_test_file_the_change_makes_can_pull_one_in_too(tmp_path):
    put(tmp_path, "src/a.test.tsx")
    got = select_tests("node-vitest", tmp_path, "", ["src/a.test.ts"])  # the change makes a.test.ts: after it, vitest also runs a.test.tsx
    assert got.files == () and got.new == ("src/a.test.ts",) and got.pulled == 1


def test_a_full_path_that_no_other_path_contains_pulls_nothing_in(tmp_path):
    put(tmp_path, "src/lib/taskCheck.ts", "src/lib/taskCheck.test.ts", "src/components/PlanCheck.test.tsx")
    got = select_tests("node-vitest", tmp_path, "", ["src/lib/taskCheck.ts"])
    assert got.files == ("src/lib/taskCheck.test.ts",) and got.pulled == 0  # the real case on this repository: 1 of 52, and exactly 1 ran


@pytest.mark.parametrize("command", ["node-jest", "python-pytest"])
def test_jest_and_pytest_are_given_whole_paths_so_they_never_pull_another_file_in(tmp_path, command):
    put(tmp_path, "src/a.test.ts", "src/a.test.tsx", "test_a.py", "x/test_a.py", "my_test_a.py")
    changed = ["src/a.test.ts"] if command == "node-jest" else ["test_a.py"]
    assert select_tests(command, tmp_path, "", changed).pulled == 0


# ---- the names passed on are bounded by their length too -------------------------------------------------------------------------------------


def test_the_names_passed_on_are_cut_by_their_total_length_as_well_as_their_number(tmp_path):
    """A command line has a length limit (32,767 characters on Windows, where the box is started through `wsl.exe`): 150 long names are under the count limit but not the length limit. The
    failure would have been a refusal for the wrong reason ("could not be started"), so the cut is made here and said."""
    names = [f"tests/test_mod_{'x' * 80}_{n:03d}.py" for n in range(150)]
    put(tmp_path, "src/mod.py", *names)
    got = select_tests("python-pytest", tmp_path, "", ["src/mod.py"])
    assert sum(len(name) + 1 for name in got.files) <= SELECT_CHARS
    assert 0 < len(got.files) < 150 and got.cut == 150 - len(got.files)
    assert got.files == tuple(sorted(names)[: len(got.files)])  # the first by name, so the same every time


def test_the_names_of_new_test_files_are_bounded_too(tmp_path):
    put(tmp_path, "src/mod.py")
    made = [f"tests/test_mod_{'y' * 80}_{n:03d}.py" for n in range(150)]
    got = select_tests("python-pytest", tmp_path, "", ["src/mod.py", *made])
    assert sum(len(name) + 1 for name in got.new) <= SELECT_CHARS and got.cut == 150 - len(got.new) > 0


def test_the_files_that_exist_and_the_ones_the_change_makes_share_one_count_limit(tmp_path):
    """The run after the change is given both lists, so together they stay under the limit: the new files get only what the existing ones left (found by a deliberate break of the budget)."""
    put(tmp_path, "src/mod.py", *[f"tests/test_mod_{n:03d}.py" for n in range(SELECT_MAX - 3)])
    made = [f"tests/test_mod_new_{n:03d}.py" for n in range(10)]
    got = select_tests("python-pytest", tmp_path, "", ["src/mod.py", *made])
    assert (len(got.files), len(got.new)) == (SELECT_MAX - 3, 3)
    assert got.cut == 7


def test_the_files_that_exist_and_the_ones_the_change_makes_share_one_length_limit(tmp_path):
    each = len("tests/test_mod_") + 80 + len("_000.py") + 1  # a name and the space after it
    count = SELECT_CHARS * 9 // 10 // each  # the existing files use nine tenths of the characters
    put(tmp_path, "src/mod.py", *[f"tests/test_mod_{'x' * 80}_{n:03d}.py" for n in range(count)])
    made = [f"tests/test_mod_{'y' * 80}_{n:03d}.py" for n in range(40)]
    got = select_tests("python-pytest", tmp_path, "", ["src/mod.py", *made])
    assert len(got.files) == count and 0 < len(got.new) < 40
    assert sum(len(name) + 1 for name in (*got.files, *got.new)) <= SELECT_CHARS
    assert got.cut == 40 - len(got.new)


def test_a_new_test_file_with_a_name_that_is_not_passed_on_is_counted_as_that(tmp_path):
    """Otherwise the report would say "no test file is named" when one is, and its name was the problem."""
    put(tmp_path, "src/mod.py")
    got = select_tests("python-pytest", tmp_path, "", ["src/mod.py", "tests/test_mod new.py"])
    assert got.new == () and got.unplain == 1


def test_a_dot_in_a_name_is_only_a_dot_when_counting_the_files_vitest_pulls_in(tmp_path):
    """vitest keeps a file whose path CONTAINS a name, as plain text: `a.test.ts` is not a pattern that `a-test-ts.test.ts` matches."""
    put(tmp_path, "src/lib/a.ts", "src/lib/a.test.ts", "src/lib/a-test-ts.test.ts")
    got = select_tests("node-vitest", tmp_path, "", ["src/lib/a.ts"])
    assert got.files == ("src/lib/a.test.ts",) and got.pulled == 0
