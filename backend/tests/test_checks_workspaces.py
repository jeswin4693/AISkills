"""Slice BQ, task 4: a check on a project with npm workspaces gives the test box the workspace packages (`conductor/checks.py::run_checks`, `conductor/workspaces.py::mounts_for`, docs/npm-workspaces.md).

The sandbox is a scripted runner here, as in `test_checks.py`. What is tested: which folders the test command is given, that the mount points are in the COPY while it runs, that a
workspace folder the copy lacks is "could not run" in fixed words (never a crash, never a project's name), and that a project without workspaces is called exactly as before.
"""

from __future__ import annotations

from pathlib import Path

from test_checks import PASSED, FakeInstaller, FakeRunner, answer_tests, by_id, installed, project, propose

from skillforge.conductor.checks import COULD_NOT_RUN, run_checks
from skillforge.conductor.install import InstallResult
from skillforge.conductor.workspaces import Placed
from skillforge.sandbox import Mount, RunResult

TAP = RunResult(0, "TAP version 13\nok 1 - a\n# tests 1\n# pass 1\n# fail 0\n", "", False, False)
LAYOUT = {
    "package.json": '{"name": "root", "workspaces": ["packages/*"]}\n',
    "packages/a/package.json": '{"name": "@demo/a"}\n',
    "packages/a/a.test.js": "// a\n",
    "packages/b/package.json": '{"name": "b"}\n',
    "packages/b/index.js": "module.exports = 1;\n",
    "packages/c/package.json": '{"name": "c"}\n',
}
EDIT = {"packages/b/index.js": "module.exports = 2;\n"}


def workspace_install(tmp_path: Path, *placed: Placed, files: tuple[str, ...] = ("package.json", "packages/a/package.json", "package-lock.json")) -> tuple[FakeInstaller, Path]:
    cache = tmp_path / "cache"
    (cache / "node_modules").mkdir(parents=True, exist_ok=True)
    base = installed(kind="node", files=files)
    result = InstallResult(base.status, base.detail, (Mount(cache / "node_modules", "/node_modules"),), base.env, base.info, workspaces=tuple(placed))
    return FakeInstaller(result), cache


def nested_of(tmp_path: Path, folder: str) -> Path:
    path = tmp_path / "cache" / "ws" / folder / "node_modules"
    path.mkdir(parents=True, exist_ok=True)
    return path


def test_the_test_command_is_given_each_workspace_package_from_the_copy(tmp_path):
    root = project(tmp_path, LAYOUT)
    installer, cache = workspace_install(tmp_path, Placed("@demo/a", "packages/a", None), Placed("b", "packages/b", nested_of(tmp_path, "packages/b")), Placed("c", "packages/c", None))
    work = tmp_path / "work"
    seen: list[list[str]] = []

    def respond(image, folder, argv, limits):
        if "--test" in argv:
            seen.append(sorted(p.relative_to(folder).as_posix() for p in folder.rglob("node_modules")))  # what exists in the copy WHILE the test command runs
        return TAP

    runner = FakeRunner(respond)
    report = run_checks(root, propose(root, EDIT), "node-test", runner, work, installer=installer)
    assert by_id(report)["packages"].status == PASSED
    for extras in runner.test_extras():  # the run before and the run after, the same folders
        got = [(m.target, m.host, m.writable) for m in extras["mounts"]]
        assert got == [
            ("/node_modules", cache / "node_modules", False),
            ("/node_modules/@demo/a", work / "packages" / "a", False),
            ("/node_modules/b", work / "packages" / "b", False),
            ("/skill/packages/b/node_modules", cache / "ws" / "packages" / "b" / "node_modules", False),
            ("/node_modules/b/node_modules", cache / "ws" / "packages" / "b" / "node_modules", False),
            ("/node_modules/c", work / "packages" / "c", False),
        ]
    assert seen == [["packages/b/node_modules"]] * 2  # an empty mount point in the copy for the one package with packages of its own, and for no other
    assert not work.exists()  # the copy is still removed


def test_a_project_without_workspaces_is_called_exactly_as_before(tmp_path):
    root = project(tmp_path, {"a.js": "let a = 1;\n", "package.json": '{"name": "p"}\n'})
    installer = FakeInstaller(installed(kind="node"))
    runner = answer_tests(TAP, TAP)
    run_checks(root, propose(root, {"a.js": "let a = 2;\n"}), "node-test", runner, tmp_path / "work", installer=installer)
    assert runner.test_extras() == [{"mounts": installer.result.mounts}] * 2  # the installer's mounts and nothing else


def test_the_tests_start_in_the_chosen_workspace_package(tmp_path):
    root = project(tmp_path, LAYOUT)
    installer, _ = workspace_install(tmp_path, Placed("b", "packages/b", nested_of(tmp_path, "packages/b")), Placed("c", "packages/c", None))
    runner = answer_tests(TAP, TAP)
    run_checks(root, propose(root, EDIT), "node-test", runner, tmp_path / "work", folder="packages/b", installer=installer)
    assert installer.calls == [("node", root, "packages/b")]
    for extras in runner.test_extras():
        assert extras["workdir"] == "/skill/packages/b"
        assert "/skill/packages/b/node_modules" in [m.target for m in extras["mounts"]]


def test_a_workspace_folder_the_copy_lacks_is_could_not_run_in_fixed_words(tmp_path):
    root = project(tmp_path, LAYOUT)
    installer, _ = workspace_install(tmp_path, Placed("zqmark-pkg", "packages/zqmark-folder", None))
    runner = answer_tests(TAP, TAP)
    report = run_checks(root, propose(root, EDIT), "node-test", runner, tmp_path / "work", installer=installer)
    row = by_id(report)["packages"]
    assert row.status == COULD_NOT_RUN
    assert row.detail == "The packages were installed, but the test box could not be given the workspace packages: A workspace package's folder is not in the copy of the project, so the test box cannot be given it."
    assert "zqmark" not in repr(report.as_dict())  # nothing the project named
    assert runner.test_calls() == []  # no test ran without its packages
    tests = by_id(report)["tests"]
    assert tests.status == COULD_NOT_RUN and row.detail in tests.detail  # the reason is the same sentence, and it is in the list of what did not run
    assert any(row.detail in line for line in report.did_not_run)
    assert not (tmp_path / "work").exists()


def test_a_change_to_a_workspace_manifest_is_a_change_to_what_is_installed(tmp_path):
    root = project(tmp_path, LAYOUT)
    installer, _ = workspace_install(
        tmp_path, Placed("b", "packages/b", None), files=("package.json", "packages/a/package.json", "packages/b/package.json", "package-lock.json"),
    )
    runner = answer_tests(TAP)
    report = run_checks(root, propose(root, {"packages/b/package.json": '{"name": "b", "dependencies": {"x": "1"}}\n'}), "node-test", runner, tmp_path / "work", installer=installer)
    assert "packages/b/package.json" in by_id(report)["tests"].detail  # named, and the tests after the change were not run on the old packages
    assert len(runner.test_calls()) == 1  # only the run before


def test_a_change_to_a_workspace_source_file_is_seen_through_the_mount_of_the_copy(tmp_path):
    """The mounted folder IS the copy, so the run after the change sees the proposed text of a sibling's file (the point of mounting from the copy and not from the cache)."""
    root = project(tmp_path, LAYOUT)
    installer, _ = workspace_install(tmp_path, Placed("b", "packages/b", None))
    texts: list[str] = []

    def respond(image, folder, argv, limits):
        if "--test" in argv:
            texts.append((folder / "packages" / "b" / "index.js").read_text(encoding="utf-8"))
        return TAP

    run_checks(root, propose(root, EDIT), "node-test", FakeRunner(respond), tmp_path / "work", installer=installer)
    assert texts == ["module.exports = 1;\n", "module.exports = 2;\n"]  # before, then after
