"""Slice BS, task 5: `read_node` reads a project whose workspace list uses `**` and `!` (`conductor/deps.py`, `conductor/workspaces.py`, docs/workspace-globs.md).

The three fixtures are REAL: written by npm 10.9.9 (`package-lock.json`), Yarn 1.22.22 (`yarn.lock`) and pnpm 9.15.9 (`pnpm-lock.yaml`) for the same project. Its packages are `packages/a`, `packages/b` and
`packages/nested/c` (one folder deeper than `*` reaches), and a fourth, `packages/skip`, that the list leaves out where the tool can say so: npm and pnpm are given `["packages/**", "!packages/skip"]` and
their lockfiles do not hold it (the real tools agree with each other, so what this program reads is what they did). Yarn 1 IGNORES an entry that starts with `!`, so its project says `["packages/**"]` and has no
`skip` folder at all; a Yarn list with a `!` is refused in words, and so is a bare `**` (Yarn counts the project's own folder for it).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from skillforge.conductor.deps import read_node
from tests.test_deps_workspaces import edit_json, edit_lock, refusal
from tests.test_deps_workspaces_managers import project

FIXTURES = Path(__file__).parent / "fixtures" / "lockfiles"
NPM, YARN, PNPM = FIXTURES / "npm-workspaces-globs", FIXTURES / "yarn1-workspaces-globs", FIXTURES / "pnpm9-workspaces-globs"
MANAGERS = [("npm", NPM, "package-lock.json"), ("yarn", YARN, "yarn.lock"), ("pnpm", PNPM, "pnpm-lock.yaml")]
FOLDERS = ["packages/a", "packages/b", "packages/nested/c"]


def lock_keys(root: Path) -> dict[str, Any]:
    """The lockfile npm is given, as `packages`."""
    return json.loads(read_node(root, "").lock)["packages"]


@pytest.mark.parametrize("manager, fixture, lock", MANAGERS)
def test_a_project_that_lists_its_workspaces_with_a_double_star_is_read_the_way_its_own_tool_read_it(tmp_path: Path, manager: str, fixture: Path, lock: str):
    project(tmp_path, fixture)
    found = read_node(tmp_path, "")
    assert [w.path for w in found.workspaces] == FOLDERS  # `nested/c` is below the reach of a single `*`; `skip` is left out by the list where the tool can say so
    assert found.manager == manager and found.packages == 4
    assert found.files[-1] == lock


def test_the_two_tools_that_can_leave_a_folder_out_left_it_out_and_so_does_this_program(tmp_path: Path):
    """The fixtures are the evidence: the real npm and the real pnpm were given the same list and neither lockfile holds the package only `packages/skip` asks for."""
    for fixture in (NPM, PNPM):
        assert json.loads((fixture / "packages" / "skip" / "package.json").read_text(encoding="utf-8"))["dependencies"] == {"is-number": "7.0.0"}  # what only the left-out folder asks for
    npm = json.loads((NPM / "package-lock.json").read_text(encoding="utf-8"))["packages"]
    assert "packages/skip" not in npm and npm["node_modules/is-number"]["version"] == "6.0.0"  # the one `is-number` there is, is `is-odd`'s
    pnpm = (PNPM / "pnpm-lock.yaml").read_text(encoding="utf-8")
    assert "packages/skip" not in pnpm and "is-number@7.0.0" not in pnpm and "is-number@6.0.0" in pnpm


@pytest.mark.parametrize("manager, fixture, lock", [m for m in MANAGERS if m[0] != "npm"])
def test_the_tree_laid_out_from_the_lockfile_is_the_tree_npm_wrote_for_the_same_project(tmp_path: Path, manager: str, fixture: Path, lock: str):
    real_root, ours_root = tmp_path / "npm", tmp_path / "ours"
    project(real_root, NPM)
    project(ours_root, fixture)
    real, ours = lock_keys(real_root), lock_keys(ours_root)
    assert sorted(ours) == sorted(real)
    for key, entry in real.items():
        if key.startswith("node_modules/") and not entry.get("link") or "/node_modules/" in key:
            assert {k: ours[key].get(k) for k in ("version", "integrity")} == {k: entry.get(k) for k in ("version", "integrity")}, key
            assert ours[key]["resolved"] == entry["resolved"], key


@pytest.mark.parametrize(
    "manager, fixture, expected",
    [("npm", NPM, ["packages/**", "!packages/skip"]), ("yarn", YARN, ["packages/**"]), ("pnpm", PNPM, ["packages/**", "!packages/skip"])],
)
def test_npm_is_given_the_list_exactly_as_the_project_wrote_it_in_both_files_it_compares(tmp_path: Path, manager: str, fixture: Path, expected: list[str]):
    project(tmp_path, fixture)
    found = read_node(tmp_path, "")
    assert json.loads(found.package_json)["workspaces"] == expected
    assert json.loads(found.lock)["packages"][""]["workspaces"] == expected  # npm compares the two lists, so they are written the same way


@pytest.mark.parametrize("manager, fixture, lock", [m for m in MANAGERS if m[0] != "yarn"])
def test_a_folder_the_list_leaves_out_is_never_read(tmp_path: Path, manager: str, fixture: Path, lock: str):
    project(tmp_path, fixture)
    (tmp_path / "packages" / "skip" / "package.json").write_text("this is not json", encoding="utf-8")
    assert [w.path for w in read_node(tmp_path, "").workspaces] == FOLDERS


@pytest.mark.parametrize("manager, fixture, lock", MANAGERS)
def test_every_folder_of_the_project_gets_the_same_install(tmp_path: Path, manager: str, fixture: Path, lock: str):
    project(tmp_path, fixture)
    root, deep = read_node(tmp_path, ""), read_node(tmp_path, "packages/nested/c")  # a package two folders down is picked like any other
    assert (root.package_json, root.lock, root.workspaces, root.base, root.files) == (deep.package_json, deep.lock, deep.workspaces, deep.base, deep.files)


# ---- a list the lockfile does not agree with is refused ---------------------------------------------------------------------------------------


def test_a_pnpm_list_that_no_longer_leaves_the_folder_out_is_refused_because_its_lockfile_has_no_project_for_it(tmp_path: Path):
    target = project(tmp_path, PNPM)
    (target / "pnpm-workspace.yaml").write_text('packages:\n  - "packages/**"\n', encoding="utf-8")
    assert refusal(tmp_path) == "'pnpm-lock.yaml' has projects that are not the workspace packages of this project (it must have one for each of them and no other). Run pnpm install again to repair it."


def test_a_pnpm_lockfile_with_a_project_for_the_folder_the_list_leaves_out_is_refused(tmp_path: Path):
    target = project(tmp_path, PNPM)
    path = target / "pnpm-lock.yaml"
    text = path.read_text(encoding="utf-8")
    assert text.count("\npackages:\n") == 1
    path.write_text(text.replace("\npackages:\n", "\n  packages/skip:\n    dependencies:\n      is-number:\n        specifier: 7.0.0\n        version: 7.0.0\n\npackages:\n"), encoding="utf-8")
    assert refusal(tmp_path) == "'pnpm-lock.yaml' has projects that are not the workspace packages of this project (it must have one for each of them and no other). Run pnpm install again to repair it."


def test_an_npm_list_that_no_longer_leaves_the_folder_out_is_refused_by_both_of_its_lockfile_checks(tmp_path: Path):
    target = project(tmp_path, NPM)
    edit_json(target / "package.json", lambda p: p.update(workspaces=["packages/**"]))
    said = refusal(tmp_path)
    assert "'package-lock.json' does not list the same workspaces as 'package.json'; run npm install again so the two agree." in said
    assert "'package-lock.json' has no entry (or no link) for the workspace folder 'packages/skip'; run npm install again so it does." in said


def test_an_npm_lockfile_with_an_entry_for_the_folder_the_list_leaves_out_is_refused(tmp_path: Path):
    target = project(tmp_path, NPM)
    edit_lock(target, lambda lock: lock["packages"].update({"packages/skip": {"name": "skipped", "version": "1.0.0"}}))
    assert refusal(tmp_path)  # it is not a place a package is installed and not a workspace of this project


# ---- what Yarn 1 does differently is refused in words ---------------------------------------------------------------------------------------------


def test_a_yarn_list_with_an_entry_that_starts_with_a_bang_is_refused_because_yarn_ignores_it(tmp_path: Path):
    target = project(tmp_path, YARN)
    edit_json(target / "package.json", lambda p: p.update(workspaces=["packages/**", "!packages/b"]))
    assert refusal(tmp_path) == (
        "Entry 2 of 'workspaces' starts with '!'. Yarn 1 does not apply such an entry (it ignores it), so the folders it names would still be workspace packages "
        "and the list would not mean what it says; the project is not read."
    )


def test_a_yarn_list_of_a_bare_double_star_is_refused_because_yarn_counts_the_projects_own_folder(tmp_path: Path):
    target = project(tmp_path, YARN)
    edit_json(target / "package.json", lambda p: p.update(workspaces=["**"]))
    assert refusal(tmp_path) == "Entry 1 of 'workspaces' is '**' alone. Yarn 1 counts the project's own folder as a workspace package for it, which is not read here."


def test_yarns_object_form_of_the_list_may_hold_a_double_star(tmp_path: Path):
    target = project(tmp_path, YARN)
    edit_json(target / "package.json", lambda p: p.update(workspaces={"packages": ["packages/**"]}))
    assert [w.path for w in read_node(tmp_path, "").workspaces] == FOLDERS
    assert json.loads(read_node(tmp_path, "").package_json)["workspaces"] == ["packages/**"]


def test_an_npm_project_may_use_a_bang_and_a_bare_double_star_is_not_refused_for_it_by_the_yarn_rules(tmp_path: Path):
    """The Yarn rules belong to Yarn: the same list in an npm project is read by the npm rules, and the real npm lockfile in the fixture agrees with it."""
    project(tmp_path, NPM)
    assert [w.path for w in read_node(tmp_path, "").workspaces] == FOLDERS


# ---- what npm and pnpm do not agree on is refused in words ------------------------------------------------------------------------------------


def test_a_pnpm_list_with_an_inclusion_after_an_exclusion_is_refused(tmp_path: Path):
    target = project(tmp_path, PNPM)
    (target / "pnpm-workspace.yaml").write_text('packages:\n  - "!packages/skip"\n  - "packages/**"\n', encoding="utf-8")
    assert refusal(tmp_path) == (
        "Entry 2 of 'packages' in 'pnpm-workspace.yaml' comes after an entry that starts with '!'. npm and pnpm do not agree on what that means, so every '!' entry has to be the last ones."
    )


def test_a_pnpm_list_that_matches_no_folder_with_a_package_is_refused(tmp_path: Path):
    target = project(tmp_path, PNPM)
    (target / "pnpm-workspace.yaml").write_text('packages:\n  - "zzz/**"\n', encoding="utf-8")
    assert refusal(tmp_path) == "'packages' in 'pnpm-workspace.yaml' matches no folder that holds a package.json."


@pytest.mark.parametrize("manager, fixture, lock", [m for m in MANAGERS if m[0] != "npm"])
def test_a_workspace_package_below_another_that_a_double_star_reaches_is_refused_for_yarn_and_pnpm(tmp_path: Path, manager: str, fixture: Path, lock: str):
    target = project(tmp_path, fixture)
    (target / "packages" / "nested" / "package.json").write_text('{"name":"nested","version":"1.0.0"}', encoding="utf-8")
    assert refusal(tmp_path).startswith("A workspace package is inside the folder of another workspace package.")


def test_a_project_without_a_double_star_reads_exactly_as_it_did_before_this_slice(tmp_path: Path):
    """A guard for the old shape: the slice BR fixtures, which list `packages/*`, are still read to the same workspaces."""
    for name in ("npm-workspaces", "yarn1-workspaces", "pnpm9-workspaces"):
        root = tmp_path / name
        project(root, FIXTURES / name)
        assert [w.path for w in read_node(root, "").workspaces] == ["packages/a", "packages/b", "packages/c"]


def test_the_refusals_never_repeat_a_line_of_the_projects_files(tmp_path: Path):
    target = project(tmp_path, PNPM)
    (target / "pnpm-workspace.yaml").write_text('packages:\n  - "packages/**"\n  - "!packages/SECRETFOLDER9K/{a,b}"\n', encoding="utf-8")
    assert not re.search("SECRETFOLDER9K", refusal(tmp_path))


# ---- what the golden differential found (docs/workspace-globs.md): a `**` alone, and an exclusion npm reads as text ---------------------------------------


def test_a_pnpm_list_with_a_double_star_alone_is_read_as_every_folder_below_the_project_and_npm_is_given_that_form(tmp_path: Path):
    """pnpm never counts the project's own folder, so `**` alone and `*/**` are the same list for it; the container's npm is given the second, which it reads the same way (the golden file shows it)."""
    target = project(tmp_path, PNPM)
    (target / "pnpm-workspace.yaml").write_text('packages:\n  - "**"\n  - "!packages/skip"\n', encoding="utf-8")
    found = read_node(tmp_path, "")
    assert [w.path for w in found.workspaces] == FOLDERS
    assert json.loads(found.package_json)["workspaces"] == ["*/**", "!packages/skip"]
    assert json.loads(found.lock)["packages"][""]["workspaces"] == ["*/**", "!packages/skip"]


def test_an_npm_list_with_a_double_star_alone_is_refused_because_npm_lists_the_projects_own_folder_for_some_of_them(tmp_path: Path):
    target = project(tmp_path, NPM)
    edit_json(target / "package.json", lambda p: p.update(workspaces=["**", "!packages/skip"]))
    assert refusal(tmp_path) == (
        "Entry 1 of 'workspaces' is '**' alone. npm counts the project's own folder as a workspace package for it, which is not read here. "
        "(pnpm does not; write '*/**' for every folder below the project's own.)"
    )


@pytest.mark.parametrize("manager, fixture, lock", [m for m in MANAGERS if m[0] != "yarn"])
def test_a_list_with_an_exclusion_that_npm_reads_as_the_text_of_an_entry_is_refused_for_npm_and_pnpm_projects(tmp_path: Path, manager: str, fixture: Path, lock: str):
    target = project(tmp_path, fixture)
    if manager == "npm":
        edit_json(target / "package.json", lambda p: p.update(workspaces=["packages/**", "!packages/*"]))
    else:
        (target / "pnpm-workspace.yaml").write_text('packages:\n  - "packages/**"\n  - "!packages/*"\n', encoding="utf-8")
    said = refusal(tmp_path)
    assert "Entry 2" in said and "matches the text of entry 1" in said and "npm then drops entry 1 altogether" in said


@pytest.mark.parametrize("manager, fixture, lock", [m for m in MANAGERS if m[0] != "yarn"])
def test_an_exclusion_that_names_node_modules_is_read_and_takes_out_nothing(tmp_path: Path, manager: str, fixture: Path, lock: str):
    target = project(tmp_path, fixture)
    if manager == "npm":
        edit_json(target / "package.json", lambda p: p.update(workspaces=["packages/**", "!packages/skip", "!**/node_modules/**"]))
        # the real npm lockfile says the list it was made for, and the list is no longer that one: the two lists must agree, so the lockfile is refused, not the list
        assert "same workspaces" in refusal(tmp_path)
    else:
        (target / "pnpm-workspace.yaml").write_text('packages:\n  - "packages/**"\n  - "!packages/skip"\n  - "!**/node_modules/**"\n', encoding="utf-8")
        assert [w.path for w in read_node(tmp_path, "").workspaces] == FOLDERS
