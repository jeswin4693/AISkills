"""Slice BO, task 3: which test runners a Node project lists (`conductor/deps.py::read_node(...).runners`, `install.py::InstallPlan.node_runners`, docs/js-test-runners.md).

jest and vitest are offered as test commands only where they are among the project's OWN packages, as pytest is (the check never adds a package the project did not list). "Among the packages" is
decided from the two files the reader already checks: the runner must be a top-level `dependencies` or `devDependencies` entry of `package.json` AND the lockfile must hold an entry of that
name that really is that package, with an exact version. Nothing here changes the bytes that are installed or the cache key.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_checks import FakeRunner
from test_deps import lockfile, node_project, package

from skillforge.conductor.deps import read_node
from skillforge.conductor.install import PackageInstaller
from skillforge.conductor.install_cache import InstallCache


def manifest(**lists: dict) -> str:
    return json.dumps({"name": "app", "version": "1.0.0", **lists})


def with_runners(tmp_path: Path, pkg: str, packages: dict | None = None) -> Path:
    node_project(tmp_path, lockfile(packages or {}), pkg)
    return tmp_path


def test_a_project_with_no_runner_has_none(tmp_path: Path):
    node_project(tmp_path, lockfile())
    assert read_node(tmp_path, "").runners == ()


@pytest.mark.parametrize("field", ["devDependencies", "dependencies"])
def test_a_runner_in_dev_dependencies_or_dependencies_that_the_lockfile_holds_is_a_runner(tmp_path: Path, field: str):
    with_runners(tmp_path, manifest(**{field: {"jest": "^29.7.0"}}), {"node_modules/jest": package("jest", "29.7.0")})
    assert read_node(tmp_path, "").runners == (("jest", "29.7.0"),)


def test_both_runners_are_listed_by_name_with_the_versions_the_lockfile_holds(tmp_path: Path):
    with_runners(
        tmp_path, manifest(devDependencies={"vitest": "^3.0.0", "jest": "^29.7.0"}),
        {"node_modules/jest": package("jest", "29.7.0"), "node_modules/vitest": package("vitest", "3.2.7")},
    )
    assert read_node(tmp_path, "").runners == (("jest", "29.7.0"), ("vitest", "3.2.7"))  # sorted by name: the same for the same project


def test_a_runner_that_only_another_package_pulls_in_is_not_the_projects_own(tmp_path: Path):
    with_runners(tmp_path, manifest(devDependencies={"some-tool": "^1.0.0"}), {"node_modules/some-tool": package("some-tool"), "node_modules/jest": package("jest", "29.7.0")})
    assert read_node(tmp_path, "").runners == ()  # the lockfile holds jest, but the project did not ask for it: the check never adds a package the project did not list


@pytest.mark.parametrize("field", ["optionalDependencies", "peerDependencies"])
def test_a_runner_in_optional_or_peer_dependencies_does_not_count(tmp_path: Path, field: str):
    with_runners(tmp_path, manifest(**{field: {"jest": "^29.7.0"}}), {"node_modules/jest": package("jest", "29.7.0")})
    assert read_node(tmp_path, "").runners == ()


def test_a_runner_the_project_lists_but_the_lockfile_does_not_hold_is_not_a_runner(tmp_path: Path):
    with_runners(tmp_path, manifest(devDependencies={"jest": "^29.7.0"}))
    assert read_node(tmp_path, "").runners == ()  # nothing would be installed under that name


def test_a_package_called_jest_that_is_another_package_under_an_alias_is_not_jest(tmp_path: Path):
    other = {**package("other", "1.0.0"), "name": "@scope/other"}  # not `package(..., name=...)`: `name` is its first parameter
    with_runners(tmp_path, manifest(devDependencies={"jest": "npm:@scope/other@^1.0.0"}), {"node_modules/jest": other})
    assert read_node(tmp_path, "").runners == ()


def test_a_lockfile_entry_that_names_itself_jest_is_still_jest(tmp_path: Path):
    named = {**package("jest", "29.7.0"), "name": "jest"}
    with_runners(tmp_path, manifest(devDependencies={"jest": "^29.7.0"}), {"node_modules/jest": named})
    assert read_node(tmp_path, "").runners == (("jest", "29.7.0"),)


@pytest.mark.parametrize("version", ["", "latest", "^29.7.0", "29.7", "29.7.0 ", "29.7.0\n", "workspace:*", "file:../jest", "29.x", "v29.7.0", "29.7.0-" + "a" * 60])
def test_a_version_that_is_not_an_exact_one_is_not_trusted(tmp_path: Path, version: str):
    entry = {**package("jest", "29.7.0"), "version": version}  # only the version field varies: the address stays a good one, or the whole lockfile would be refused first
    with_runners(tmp_path, manifest(devDependencies={"jest": "^29.7.0"}), {"node_modules/jest": entry})
    assert read_node(tmp_path, "").runners == ()


@pytest.mark.parametrize("version", ["29.7.0", "30.0.0-alpha.6", "3.2.7", "1.2.3-beta.1+build.5", "0.34.6"])
def test_exact_versions_in_every_form_npm_writes_are_kept(tmp_path: Path, version: str):
    entry = {**package("jest", "29.7.0"), "version": version}
    with_runners(tmp_path, manifest(devDependencies={"jest": "^29.7.0"}), {"node_modules/jest": entry})
    assert read_node(tmp_path, "").runners == (("jest", version),)


def test_an_entry_with_no_version_or_a_version_that_is_not_text_is_not_a_runner(tmp_path: Path):
    entry = package("jest")
    del entry["version"]
    with_runners(tmp_path, manifest(devDependencies={"jest": "^29.7.0"}), {"node_modules/jest": entry})
    assert read_node(tmp_path, "").runners == ()
    with_runners(tmp_path, manifest(devDependencies={"jest": "^29.7.0"}), {"node_modules/jest": {**package("jest", "29.7.0"), "version": 29}})
    assert read_node(tmp_path, "").runners == ()


def test_a_nested_copy_of_a_runner_is_not_the_projects_runner(tmp_path: Path):
    with_runners(tmp_path, manifest(devDependencies={"jest": "^29.7.0"}), {"node_modules/other/node_modules/jest": package("jest", "29.7.0")})
    assert read_node(tmp_path, "").runners == ()  # only `node_modules/jest` is what `/node_modules/jest/bin/jest.js` runs


def test_runners_in_a_sub_folder_are_read_from_that_folders_files(tmp_path: Path):
    node_project(tmp_path, lockfile({"node_modules/vitest": package("vitest", "3.2.7")}), manifest(devDependencies={"vitest": "^3.0.0"}), folder="web")
    assert read_node(tmp_path, "web").runners == (("vitest", "3.2.7"),)


def test_runners_do_not_change_what_is_installed(tmp_path: Path):
    # the bytes npm is given, and so the cache key, follow what is installed and nothing else: the same lockfile gives the same bytes whether the project asks for the runner or not
    packages = {"node_modules/jest": package("jest", "29.7.0")}
    with_runners(tmp_path / "a", manifest(devDependencies={"jest": "^29.7.0"}), packages)
    with_runners(tmp_path / "b", manifest(devDependencies={"jest": "^29.7.0"}), packages)
    one, two = read_node(tmp_path / "a", ""), read_node(tmp_path / "b", "")
    assert (one.package_json, one.lock) == (two.package_json, two.lock)
    assert b"runners" not in one.package_json + one.lock


# ---- the plan the page's preview and the offers read ----------------------------------------------------------------------------------------


def plan_of(tmp_path: Path, pkg: str, packages: dict):
    root = tmp_path / "proj"
    node_project(root, lockfile(packages), pkg)
    return PackageInstaller(InstallCache(tmp_path / "installs"), FakeRunner()).plan("node", root, "")


def test_the_plan_of_a_node_project_carries_its_runners(tmp_path: Path):
    got = plan_of(tmp_path, manifest(devDependencies={"jest": "^29.7.0"}), {"node_modules/jest": package("jest", "29.7.0")})
    assert got.node_runners == (("jest", "29.7.0"),) and got.refused == ()


def test_the_plan_of_a_list_that_was_refused_has_no_runners(tmp_path: Path):
    root = tmp_path / "proj"
    node_project(root, None, manifest(devDependencies={"jest": "^29.7.0"}))  # no lockfile
    got = PackageInstaller(InstallCache(tmp_path / "installs"), FakeRunner()).plan("node", root, "")
    assert got.refused and got.node_runners == ()


def test_the_plan_of_a_python_project_has_no_node_runners(tmp_path: Path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "requirements.txt").write_text("pytest==9.2.0\n", encoding="utf-8")
    got = PackageInstaller(InstallCache(tmp_path / "installs"), FakeRunner()).plan("python", root, "")
    assert got.node_runners == () and got.has_pytest is True
