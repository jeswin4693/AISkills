"""Slice BQ, task 5: an npm workspaces project from the page's list of tests to the folders the test box is given, with the real reader, the real installer and the real mounts (`builder/check_request.py`,
`conductor/install.py`, `conductor/checks.py`, `conductor/workspaces.py`; docs/npm-workspaces.md).

Only two things are scripted: the install container (it makes the folders npm and our copier would make) and the test box (it records what it was given). The project is the real lockfile that
npm 10.9 wrote for three packages, one of which needs a different version of `ms` than the others.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from test_checks import FakeRunner, by_id, propose
from tests.test_deps_workspaces import ws_project
from tests.test_install_workspaces import ws_maker

from skillforge.builder import check_request as cr
from skillforge.conductor.checks import PASSED, run_checks
from skillforge.sandbox import RunResult

TAP = RunResult(0, "TAP version 13\nok 1 - a\n# tests 1\n# pass 1\n# fail 0\n", "", False, False)


def workspace_project(tmp_path: Path, folder: str = "") -> Path:
    root = tmp_path / "proj"
    top = ws_project(root, folder)
    for name in ("a", "b"):
        (top / "packages" / name / f"{name}.test.js").write_text("// a test\n", encoding="utf-8")
    return root


@pytest.mark.parametrize("folder", ["", "frontend"])
def test_the_page_offers_the_root_and_each_workspace_package_and_counts_the_workspaces(tmp_path: Path, folder: str):
    root = workspace_project(tmp_path, folder)
    installer, _, _ = ws_maker(tmp_path)
    offered, not_offered = cr.offers(installer, root)
    prefix = f"{folder}/" if folder else ""
    node = {o["folder"]: o["install"] for o in offered if o["id"] == "node-test"}
    # The project itself is always offered (as before); with the project in `frontend/`, its root has no package.json of its own, so that offer's install is refused in words.
    assert set(node) == {"", folder, f"{prefix}packages/a", f"{prefix}packages/b"}, sorted(node)
    for where, view in node.items():
        if where == "" and folder:
            assert view["refused"] and view["workspaces"] == 0 and view["packages"] == 0, view
            continue
        assert view["kind"] == "node" and view["workspaces"] == 3 and view["refused"] == [] and view["packages"] > 0, (where, view)
        assert view["needs_network"] is True  # nothing is saved yet
        assert view["files"][0].endswith("package.json") and view["files"][-1].endswith("package-lock.json")
    assert {o["id"] for o in not_offered} <= {"node-jest", "node-vitest"}  # no runner among the project's packages, as for any project


def test_a_workspace_package_folder_installs_the_whole_project_once(tmp_path: Path):
    """Offered from `packages/b`, the install is the root's (npm installs workspaces together), and a second offer from the root finds it saved."""
    root = workspace_project(tmp_path)
    installer, runner, _ = ws_maker(tmp_path)
    first = installer.install("node", root, "packages/b")
    assert first.status == PASSED and len(runner.calls) == 1
    assert [p.name for p in first.workspaces] == ["@demo/a", "b", "c"] and [p.path for p in first.workspaces] == ["packages/a", "packages/b", "packages/c"]
    second = installer.install("node", root, "")
    assert second.status == PASSED and len(runner.calls) == 1  # the same list, so the saved copy
    assert second.info["from_cache"] is True and second.workspaces == first.workspaces


def test_the_test_box_is_given_the_workspace_packages_for_a_check_started_in_one_of_them(tmp_path: Path):
    root = workspace_project(tmp_path)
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
        assert set(got) == {
            "/node_modules", "/node_modules/@demo/a", "/node_modules/b", "/node_modules/c", "/skill/packages/b/node_modules", "/node_modules/b/node_modules",
        }
        assert all(not m.writable for m in each["mounts"])
        assert got["/node_modules/b"].host == work / "packages" / "b"  # the COPY's folder, not the person's and not the cache's
        assert got["/node_modules/@demo/a"].host == work / "packages" / "a"
        nested = got["/skill/packages/b/node_modules"].host
        assert nested == got["/node_modules/b/node_modules"].host and (nested / "ms" / "index.js").read_text() == "2.1.3"  # the version `b` asked for, not the hoisted one
        assert (got["/node_modules"].host / "ms" / "index.js").read_text() == "2.0.0"
    assert not work.exists() and not (root / "packages" / "b" / "node_modules").exists()  # the person's folder never gets a mount point


def test_a_check_started_at_the_project_root_gets_the_same_workspace_folders(tmp_path: Path):
    root = workspace_project(tmp_path)
    installer, _, _ = ws_maker(tmp_path)
    runner = FakeRunner(lambda image, folder, argv, limits: TAP)
    run_checks(root, propose(root, {"packages/a/a.test.js": "// changed\n"}), "node-test", runner, tmp_path / "work", installer=installer)
    for each in runner.test_extras():
        assert "workdir" not in each
        assert {m.target for m in each["mounts"]} == {"/node_modules", "/node_modules/@demo/a", "/node_modules/b", "/node_modules/c", "/skill/packages/b/node_modules", "/node_modules/b/node_modules"}


def test_a_workspaces_project_in_a_sub_folder_names_its_packages_from_the_project_root(tmp_path: Path):
    """The copy is of the whole project, so a package of a project that lives in `frontend/` is mounted from `frontend/packages/b`, and its nested packages are looked up below `/skill/frontend/...`."""
    root = workspace_project(tmp_path, "frontend")
    installer, _, _ = ws_maker(tmp_path)
    runner = FakeRunner(lambda image, folder, argv, limits: TAP)
    work = tmp_path / "work"
    run_checks(root, propose(root, {"frontend/packages/a/a.test.js": "// changed\n"}), "node-test", runner, work, folder="frontend/packages/a", installer=installer)
    for each in runner.test_extras():
        got = {m.target: m.host for m in each["mounts"]}
        assert each["workdir"] == "/skill/frontend/packages/a"
        assert got["/node_modules/b"] == work / "frontend" / "packages" / "b"
        assert "/skill/frontend/packages/b/node_modules" in got and "/skill/packages/b/node_modules" not in got
