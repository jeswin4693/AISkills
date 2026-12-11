"""Slice BR, task 7: a Yarn or pnpm workspaces project from the page's list of tests to the folders the test box is given, with the real reader, the real installer and the real mounts
(`builder/check_request.py`, `conductor/install.py`, `conductor/checks.py`, `conductor/workspaces.py`; docs/yarn-pnpm-workspaces.md).

It is `test_workspace_flow.py` again for the other two package managers: only the install container and the test box are scripted. What changes with the manager is what the reader makes of the
project's files, so what the container is given (an npm lockfile and every manifest written for npm) and what the test box gets must be the same as for the npm project.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from test_checks import FakeRunner, by_id, propose
from tests.test_deps_workspaces import edit_json
from tests.test_deps_workspaces_managers import MANAGERS, PNPM, YARN, project
from tests.test_install_workspaces import ws_maker

from skillforge.builder import check_request as cr
from skillforge.conductor import install as install_module
from skillforge.conductor.checks import PASSED, run_checks
from skillforge.conductor.deps import read_node
from skillforge.sandbox import RunResult

TAP = RunResult(0, "TAP version 13\nok 1 - a\n# tests 1\n# pass 1\n# fail 0\n", "", False, False)


def workspace_project(tmp_path: Path, fixture: Path, folder: str = "") -> Path:
    root = tmp_path / "proj"
    top = project(root, fixture, folder)
    for name in ("a", "b"):
        (top / "packages" / name / f"{name}.test.js").write_text("// a test\n", encoding="utf-8")
    return root


@pytest.mark.parametrize("manager, fixture, lock", MANAGERS)
@pytest.mark.parametrize("folder", ["", "frontend"])
def test_the_page_offers_the_root_and_each_workspace_package_and_counts_the_workspaces(tmp_path: Path, manager: str, fixture: Path, lock: str, folder: str):
    root = workspace_project(tmp_path, fixture, folder)
    installer, _, _ = ws_maker(tmp_path)
    offered, _ = cr.offers(installer, root)
    prefix = f"{folder}/" if folder else ""
    node = {o["folder"]: o["install"] for o in offered if o["id"] == "node-test"}
    assert set(node) == {"", folder, f"{prefix}packages/a", f"{prefix}packages/b"}, sorted(node)
    for where, view in node.items():
        if where == "" and folder:
            assert view["refused"] and view["workspaces"] == 0, view
            continue
        assert view["kind"] == "node" and view["workspaces"] == 3 and view["refused"] == [] and view["packages"] == 4, (where, view)
        assert view["files"][-1] == f"{prefix}{lock}"  # the lockfile is last; the page names the manager from it
        assert (f"{prefix}pnpm-workspace.yaml" in view["files"]) == (manager == "pnpm")


@pytest.mark.parametrize("manager, fixture, lock", MANAGERS)
def test_the_container_is_given_an_npm_lockfile_and_every_manifest_written_for_npm_and_nothing_of_the_other_tools_files(tmp_path: Path, manager: str, fixture: Path, lock: str):
    root = workspace_project(tmp_path, fixture)
    (root / ".yarnrc").write_text('registry "https://evil.example/"\n', encoding="utf-8")
    (root / ".npmrc").write_text("registry=https://evil.example/\n", encoding="utf-8")
    (root / ".pnpmfile.cjs").write_text("module.exports = {}\n", encoding="utf-8")
    edit_json(root / "packages" / "b" / "package.json", lambda p: p.update(scripts={"postinstall": "echo hi"}))
    installer, runner, _ = ws_maker(tmp_path)
    result = installer.install("node", root, "")
    assert result.status == "passed", result.detail
    call = runner.calls[0]
    assert call.argv == ("sh", "-c", install_module.NODE_WS_INSTALL_SCRIPT)  # the one command, unchanged
    assert set(call.inputs) == {"package.json", "package-lock.json", "packages/a/package.json", "packages/b/package.json", "packages/c/package.json"}  # no yarn.lock, no pnpm file
    assert b"evil" not in b"".join(call.inputs.values()) and b"echo hi" not in b"".join(call.inputs.values())
    assert json.loads(call.inputs["package.json"])["workspaces"] == ["packages/*"]
    lockfile = json.loads(call.inputs["package-lock.json"])
    assert lockfile["lockfileVersion"] == 3 and lockfile["packages"]["node_modules/b"] == {"resolved": "packages/b", "link": True}
    assert all(not value.get("resolved", "").startswith("https://registry.yarnpkg.com") for value in lockfile["packages"].values())  # Yarn's own address is npm's registry here


def test_a_pnpm_request_for_a_sibling_reaches_the_container_as_a_plain_range_and_never_as_workspace(tmp_path: Path):
    root = workspace_project(tmp_path, PNPM)
    installer, runner, _ = ws_maker(tmp_path)
    assert installer.install("node", root, "").status == "passed"
    inputs = runner.calls[0].inputs
    assert json.loads(inputs["packages/a/package.json"])["dependencies"] == {"b": "1.0.0", "ms": "2.0.0"}
    assert json.loads(inputs["packages/c/package.json"])["dependencies"] == {"@demo/a": "^1.0.0", "is-odd": "3.0.1"}
    assert b"workspace:" not in b"".join(inputs.values())


@pytest.mark.parametrize("manager, fixture, lock", MANAGERS)
def test_the_result_says_the_lockfile_was_turned_into_npms_and_that_the_workspaces_are_installed_together(tmp_path: Path, manager: str, fixture: Path, lock: str):
    installer, _, _ = ws_maker(tmp_path)
    result = installer.install("node", workspace_project(tmp_path, fixture), "")
    assert result.status == "passed", result.detail
    assert f"{lock} was turned into an npm lockfile" in result.detail and "3 workspace packages" in result.detail
    assert [p.name for p in result.workspaces] == ["@demo/a", "b", "c"] and result.info["workspaces"] == 3


@pytest.mark.parametrize("manager, fixture, lock", MANAGERS)
def test_one_install_serves_every_folder_of_the_project(tmp_path: Path, manager: str, fixture: Path, lock: str):
    root = workspace_project(tmp_path, fixture)
    installer, runner, _ = ws_maker(tmp_path)
    first = installer.install("node", root, "packages/b")
    second = installer.install("node", root, "")
    assert first.status == PASSED and second.status == PASSED and len(runner.calls) == 1
    assert second.info["from_cache"] is True and second.workspaces == first.workspaces


@pytest.mark.parametrize("manager, fixture, lock", MANAGERS)
def test_the_saved_copy_follows_what_the_lockfile_and_the_manifests_say(tmp_path: Path, manager: str, fixture: Path, lock: str):
    installer, _, _ = ws_maker(tmp_path)
    spec = install_module.KINDS["node"]

    def key(root: Path, folder: str = "") -> str:
        return installer._key("node", spec, read_node(root, folder))

    one, two = workspace_project(tmp_path / "one", fixture), workspace_project(tmp_path / "two", fixture)
    assert key(one) == key(two) == key(one, "packages/c")  # the same project is the same copy, whichever folder the tests start in
    edit_json(two / "packages" / "b" / "package.json", lambda p: p.update(peerDependencies={"ms": "*"}))
    assert key(one) != key(two)  # a workspace package's own manifest is part of what is installed


def test_yarns_object_form_of_the_list_and_the_plain_list_are_one_saved_copy(tmp_path: Path):
    installer, _, _ = ws_maker(tmp_path)
    spec = install_module.KINDS["node"]
    plain, object_form = workspace_project(tmp_path / "plain", YARN), workspace_project(tmp_path / "object", YARN)
    edit_json(object_form / "package.json", lambda p: p.update(workspaces={"packages": ["packages/*"]}))
    assert installer._key("node", spec, read_node(plain, "")) == installer._key("node", spec, read_node(object_form, ""))  # npm is given the same list either way


def test_the_pnpm_list_file_decides_what_is_installed_so_a_new_list_is_a_new_copy(tmp_path: Path):
    installer, _, _ = ws_maker(tmp_path)
    spec = install_module.KINDS["node"]
    same, other = workspace_project(tmp_path / "same", PNPM), workspace_project(tmp_path / "other", PNPM)
    (other / "pnpm-workspace.yaml").write_text("packages:\n  - 'packages/a'\n  - 'packages/b'\n  - 'packages/c'\n", encoding="utf-8")
    assert installer._key("node", spec, read_node(same, "")) != installer._key("node", spec, read_node(other, ""))  # the same three folders, listed another way: npm is given another list


@pytest.mark.parametrize("manager, fixture, lock", MANAGERS)
def test_the_test_box_is_given_the_workspace_packages_for_a_check_started_in_one_of_them(tmp_path: Path, manager: str, fixture: Path, lock: str):
    root = workspace_project(tmp_path, fixture)
    installer, _, _ = ws_maker(tmp_path)
    runner = FakeRunner(lambda image, folder, argv, limits: TAP)
    work = tmp_path / "work"
    report = run_checks(root, propose(root, {"packages/b/b.test.js": "// changed\n"}), "node-test", runner, work, folder="packages/b", installer=installer)
    assert by_id(report)["packages"].status == PASSED and "workspace" in by_id(report)["packages"].detail
    extras = runner.test_extras()
    assert len(extras) == 2  # before and after
    for each in extras:
        assert each["workdir"] == "/skill/packages/b"
        got = {m.target: m for m in each["mounts"]}
        assert set(got) == {"/node_modules", "/node_modules/@demo/a", "/node_modules/b", "/node_modules/c", "/skill/packages/b/node_modules", "/node_modules/b/node_modules"}
        assert all(not m.writable for m in each["mounts"])
        assert got["/node_modules/b"].host == work / "packages" / "b"  # the COPY's folder: a proposed change to a sibling is what the others see
        nested = got["/skill/packages/b/node_modules"].host
        assert (nested / "ms" / "index.js").read_text() == "2.1.3" and (got["/node_modules"].host / "ms" / "index.js").read_text() == "2.0.0"
    assert not work.exists()


@pytest.mark.parametrize(
    "fixture, edited",
    [(YARN, "yarn.lock"), (YARN, "package.json"), (PNPM, "pnpm-lock.yaml"), (PNPM, "pnpm-workspace.yaml")],  # the file the packages come from, and the one that lists the workspace folders
)
def test_a_change_to_the_lockfile_or_the_list_file_is_a_change_to_what_is_installed_and_the_check_says_so(tmp_path: Path, fixture: Path, edited: str):
    root = workspace_project(tmp_path, fixture)
    installer, _, _ = ws_maker(tmp_path)
    runner = FakeRunner(lambda image, folder, argv, limits: TAP)
    report = run_checks(root, propose(root, {edited: "# edited\n", "packages/b/b.test.js": "// changed\n"}), "node-test", runner, tmp_path / "work", installer=installer)
    tests = by_id(report)["tests"]
    assert f"This change edits {edited}, which decide what gets installed" in tests.detail  # the packages were installed from the files as they were, so the "after" tests are not run
