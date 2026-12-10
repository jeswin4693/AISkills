"""Slice BO, task 4: which folders are offered jest and vitest (`conductor/check_copy.py`, docs/js-test-runners.md).

`node --test` finds `*.test.js|mjs|cjs` files and scripts in a folder called `test`. jest and vitest have their own names: `*.test.*` and `*.spec.*` for JavaScript and TypeScript, and (jest) any
script in a folder called `__tests__`. This only reads NAMES; whether the project lists the runner is decided later from its own package files (`builder/check_request.py`).
"""

from __future__ import annotations

import pytest
from test_check_copy import NODE, offers, put

from skillforge.conductor import check_copy
from skillforge.conductor.check_copy import is_js_runner_test, is_test_path, offered_tests

JEST, VITEST = "node-jest", "node-vitest"


# ---- the names --------------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    ["a.test.js", "a.spec.js", "a.test.jsx", "a.spec.jsx", "a.test.ts", "a.spec.ts", "a.test.tsx", "a.spec.tsx", "a.test.mjs", "a.test.cjs", "a.spec.mts", "a.test.cts", "a.b.test.ts", "Button.spec.tsx"],
)
def test_the_names_jest_and_vitest_find_are_recognised(name):
    assert is_js_runner_test(name, False) is True


@pytest.mark.parametrize(
    "name",
    ["a.js", "a.ts", "test.js", "spec.ts", "a.test.json", "a.test.d.ts", "a.test.py", "a.test", "a.tests.js", "a.testing.ts", "a.test.js.map", "a.test.js.snap", "a.test.css", "atest.js", "a-test.js", "a_test.js"],
)
def test_names_that_only_look_a_little_like_it_are_not(name):
    assert is_js_runner_test(name, False) is False


@pytest.mark.parametrize("name", ["helper.js", "util.ts", "case.tsx", "x.mjs", "y.cjs", "z.mts", "w.cts", "v.jsx"])
def test_any_script_in_a_folder_called___tests___is_a_jest_test(name):
    assert is_js_runner_test(name, True) is True


@pytest.mark.parametrize("name", ["notes.md", "data.json", "image.png", "a.js.snap", "a.d.ts.map"])
def test_a_file_that_is_not_a_script_in_that_folder_is_not(name):
    assert is_js_runner_test(name, True) is False


def test_the_names_are_matched_in_the_case_they_are_written():
    # jest's own patterns are case-sensitive; a name in another case is not one of its tests
    assert is_js_runner_test("a.TEST.js", False) is False and is_js_runner_test("a.Spec.ts", False) is False


def test_a_path_that_names_such_a_file_is_a_test_path_for_the_loop_check_too():
    assert is_test_path("src/a.spec.ts") and is_test_path("web/src/Button.test.tsx") and is_test_path("src/__tests__/helper.js")
    assert not is_test_path("src/a.ts") and not is_test_path("src/tests_helper.ts") and not is_test_path("src/__tests__.md")


def test_the_older_test_paths_are_still_test_paths():
    assert is_test_path("tests/test_a.py") and is_test_path("a.test.js") and is_test_path("test/basic.js") and not is_test_path("src/app.py")


# ---- the offers --------------------------------------------------------------------------------------------------------------------------------


def test_a_folder_of_spec_files_is_offered_jest_and_vitest_and_not_node_test(tmp_path):
    put(tmp_path, "package.json", "{}")
    put(tmp_path, "src/button.spec.tsx")
    assert offers(tmp_path) == [("", JEST), ("", VITEST)]


def test_a_test_js_file_is_offered_all_three_node_commands_in_order_of_name(tmp_path):
    put(tmp_path, "a.test.js")
    assert offers(tmp_path) == [("", JEST), ("", NODE), ("", VITEST)]  # sorted by folder, then command


def test_a_folder_of_tests___tests___is_offered_jest_and_vitest(tmp_path):
    put(tmp_path, "src/__tests__/a.js")
    assert offers(tmp_path) == [("", JEST), ("", VITEST)]


def test_a_sub_folder_with_its_own_package_file_is_offered_with_its_own_folder(tmp_path):
    put(tmp_path, "web/package.json", "{}")
    put(tmp_path, "web/src/a.test.ts")
    assert offers(tmp_path) == [("", JEST), ("", VITEST), ("web", JEST), ("web", VITEST)]  # the root's tree holds the tests too


def test_dependency_folders_are_not_looked_into_for_these_names_either(tmp_path):
    put(tmp_path, "node_modules/pkg/a.spec.js")
    put(tmp_path, "node_modules/pkg/__tests__/b.js")
    put(tmp_path, "node_modules/pkg/package.json", "{}")
    assert offers(tmp_path) == []


def test_a_python_project_is_not_offered_the_node_runners(tmp_path):
    put(tmp_path, "tests/test_a.py")
    assert all(not command.startswith("node") for _, command in offers(tmp_path))


def test_a_folder_that_is_not_a_place_to_start_in_is_not_offered_them(tmp_path):
    put(tmp_path, "a b/package.json", "{}")  # a space: the sandbox does not accept it as a folder to start in
    put(tmp_path, "a b/x.spec.ts")
    assert [o for o in offers(tmp_path) if o[0] == "a b"] == []


def test_offering_these_reads_names_only_and_changes_nothing(tmp_path):
    put(tmp_path, "src/a.spec.ts")
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file()}
    offered_tests(tmp_path)
    assert before == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file()}


def test_the_cut_is_wide_enough_for_a_monorepo_of_typescript_packages(tmp_path):
    for n in range(9):
        put(tmp_path, f"packages/p{n}/package.json", "{}")  # a folder with a project file, two levels down: inside the depth that is offered
        put(tmp_path, f"packages/p{n}/src/a.spec.ts")
    folders = {folder for folder, _ in offers(tmp_path)}
    assert {f"packages/p{n}" for n in range(9)} <= folders  # the project itself and the nine packages are ten folders of two offers: exactly twenty


def test_the_cap_is_twenty():
    assert check_copy.OFFERS_MAX == 20


def test_a_folder_offered_for_both_a_python_and_a_node_project_gets_every_command_once(tmp_path):
    put(tmp_path, "package.json", "{}")
    put(tmp_path, "requirements.txt", "pytest\n")
    put(tmp_path, "a.spec.ts")
    put(tmp_path, "test_a.py")
    assert offers(tmp_path) == [("", JEST), ("", VITEST), ("", "python-pytest"), ("", "python-unittest")]  # by command name: `node-...` sorts before `python-...`


def test_a_search_that_hits_its_bound_still_offers_what_it_found(tmp_path, monkeypatch):
    put(tmp_path, "a.spec.ts")
    put(tmp_path, "deeper/b.spec.ts")
    monkeypatch.setattr(check_copy, "SEARCH_MAX", 0)
    assert offers(tmp_path) == [("", JEST), ("", VITEST)]  # the bound is checked after a folder's names are read: the first folder is judged whole, and the search stops there
