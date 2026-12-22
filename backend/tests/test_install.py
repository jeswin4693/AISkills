"""Slice AV, task 5: the installer (`conductor/install.py`, `CheckRunner.install`, the copiers; docs/install-packages.md).

A scripted runner plays the install container: it can read what was staged in `/in` and `/tools` (the staging folder is removed when the install ends, so it is read at call time), write what the
real container would into `/out`, and answer the way a failing one answers. Nothing here needs Docker or a network; `tests/test_install_live.py` (task 9) runs the real thing.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pytest

from skillforge.conductor import install as install_module
from skillforge.conductor.checks import SandboxCheckRunner, _Deadline
from skillforge.conductor.install import INSTALL_FLAGS_VERSION, NODE_INSTALL_SCRIPT, PY_INSTALL_SCRIPT, PackageInstaller
from skillforge.conductor.install_cache import ENTRY_MAX_BYTES, ENTRY_MAX_FILES, InstallCache, cache_key
from skillforge.sandbox import INSTALL_LIMITS, ImageNotPulled, InstallRun, Limits, Mount, RunResult, SandboxStatus, SandboxUnavailable, Watch
from skillforge.sandbox.images import RUNNERS

PY_IMAGE = RUNNERS["python"][0]
NODE_IMAGE = RUNNERS["javascript"][0]
ASSETS = Path(install_module.__file__).parent / "install_assets"
OK_INTEGRITY = "sha512-" + "A" * 86 + "=="


# ---- the scripted container --------------------------------------------------------------------------------------------------------------------


@dataclass
class Call:
    image: str
    mounts: tuple[Mount, ...]
    argv: tuple[str, ...]
    limits: Limits
    workdir: str
    env: dict[str, str]
    watch: Watch | None
    inputs: dict[str, bytes]  # what was staged in /in, read while the container "ran"
    tools: dict[str, bytes]  # and in /tools

    def mount(self, target: str) -> Mount:
        return next(m for m in self.mounts if m.target == target)

    @property
    def out(self) -> Path:
        return self.mount("/out").host


def files_of(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir())}


def finished(stdout: str = "COPIED 1 SKIPPED 0\n", code: int = 0, stderr: str = "", timed_out: bool = False, killed_for: str = "") -> InstallRun:
    return InstallRun(RunResult(None if timed_out else code, stdout, stderr, timed_out, False), killed_for)


def ok_python(call: Call) -> InstallRun:
    (call.out / "site" / "pkg").mkdir(parents=True)
    (call.out / "site" / "pkg" / "__init__.py").write_text("x = 1\n")
    return finished()


def ok_node(call: Call) -> InstallRun:
    (call.out / "node_modules" / "left-pad").mkdir(parents=True)
    (call.out / "node_modules" / "left-pad" / "index.js").write_text("module.exports = 1\n")
    return finished()


class Scripted:
    """A `CheckRunner`. `install` plays the container; calling it as the test box is a bug in the installer."""

    def __init__(self, respond: Callable[[Call], InstallRun] = ok_python) -> None:
        self.respond = respond
        self.calls: list[Call] = []

    def status(self) -> tuple[bool, str]:
        return True, "ok"

    def __call__(self, *args, **kwargs):
        raise AssertionError("the installer must never run a command in the test box")

    def install(self, image, mounts, argv, limits, *, workdir, env, watch):
        mounts = tuple(mounts)
        by_target = {m.target: m for m in mounts}
        call = Call(image, mounts, tuple(argv), limits, workdir, dict(env), watch, files_of(by_target["/in"].host), files_of(by_target["/tools"].host))
        self.calls.append(call)
        return self.respond(call)


def maker(tmp_path: Path, respond: Callable[[Call], InstallRun] = ok_python, **cache_more) -> tuple[PackageInstaller, Scripted, InstallCache]:
    cache = InstallCache(tmp_path / "data" / "installs", **cache_more)
    runner = Scripted(respond)
    return PackageInstaller(cache, runner), runner, cache


def python_project(tmp_path: Path, requirements: str = "flask==3.0.0\npytest==9.2.0\n", folder: str = "") -> Path:
    root = tmp_path / "proj"
    target = root / folder if folder else root
    target.mkdir(parents=True, exist_ok=True)
    (target / "requirements.txt").write_text(requirements)
    return root


def node_project(tmp_path: Path, scripts: int = 0, folder: str = "") -> Path:
    root = tmp_path / "proj"
    target = root / folder if folder else root
    target.mkdir(parents=True, exist_ok=True)
    packages = {"": {"name": "app", "version": "1.0.0", "dependencies": {"left-pad": "^1.3.0"}}}
    for n in range(max(scripts, 1)):
        name = "left-pad" if n == 0 else f"dep{n}"
        packages[f"node_modules/{name}"] = {"version": "1.0.0", "resolved": f"https://registry.npmjs.org/{name}/-/{name}-1.0.0.tgz", "integrity": OK_INTEGRITY, **({"hasInstallScript": True} if n < scripts else {})}
    (target / "package.json").write_text(json.dumps({"name": "app", "version": "1.0.0", "dependencies": {"left-pad": "^1.3.0"}}))
    (target / "package-lock.json").write_text(json.dumps({"name": "app", "lockfileVersion": 3, "requires": True, "packages": packages}))
    (target / ".npmrc").write_text("registry=https://evil.example/\n//evil.example/:_authToken=SECRET\n")
    return root


def names(path: Path) -> list[str]:
    return sorted(p.name for p in path.iterdir()) if path.exists() else []


def nothing_left(tmp_path: Path, cache: InstallCache) -> bool:
    return names(cache.root) == [] and names(tmp_path / "data" / "installs-in") == []


# ---- what runs in the container ---------------------------------------------------------------------------------------------------------------


def test_python_install_runs_only_pip_with_wheels_only(tmp_path: Path):
    installer, runner, cache = maker(tmp_path)
    result = installer.install("python", python_project(tmp_path), "")
    assert result.status == "passed", result.detail
    call = runner.calls[0]
    assert call.argv == ("sh", "-c", PY_INSTALL_SCRIPT)
    for flag in ("--only-binary=:all:", "--no-input", "--no-cache-dir", "--disable-pip-version-check", "--no-compile", "--quiet", "--target /tmp/site", "-r /in/requirements.txt", "python /tools/copy_tree.py /tmp/site /out/site"):
        assert flag in PY_INSTALL_SCRIPT, flag  # `--quiet`: pip's progress lines would push the line that says the copy finished past the 200,000 bytes the sandbox keeps (the independent review's I4)
    assert call.image == PY_IMAGE and call.limits == INSTALL_LIMITS and call.workdir == "/tmp"
    assert call.env == {"PIP_CONFIG_FILE": "/dev/null", "PIP_INDEX_URL": "https://pypi.org/simple", "TMPDIR": "/tmp"}
    assert call.inputs == {"requirements.txt": b"flask==3.0.0\npytest==9.2.0\n"}  # the normalised text, nothing else
    assert set(call.tools) == {"copy_tree.py"} and call.tools["copy_tree.py"] == (ASSETS / "copy_tree.py").read_bytes()
    assert not call.mount("/in").writable and not call.mount("/tools").writable
    assert [m.target for m in call.mounts if m.writable] == ["/out"] and call.mount("/out").host.parent == cache.root  # the private folder of the cache
    assert nothing_left(tmp_path, cache) is False and names(tmp_path / "data" / "installs-in") == []  # the staging folder is gone; the entry is kept


def test_node_install_runs_only_npm_ci_with_scripts_off(tmp_path: Path):
    installer, runner, cache = maker(tmp_path, ok_node)
    result = installer.install("node", node_project(tmp_path, scripts=2), "")
    assert result.status == "passed", result.detail
    call = runner.calls[0]
    assert call.argv == ("sh", "-c", NODE_INSTALL_SCRIPT)
    for flag in ("npm ci", "--ignore-scripts", "--no-audit", "--no-fund", "--loglevel=error", "--registry https://registry.npmjs.org/", "--userconfig /tmp/none-user", "--globalconfig /tmp/none-global",
                 "--cache /tmp/npm-cache", "cp /in/package.json /in/package-lock.json /tmp/work/", "node /tools/copy_tree.js /tmp/work/node_modules /out/node_modules"):
        assert flag in NODE_INSTALL_SCRIPT, flag
    assert call.image == NODE_IMAGE and call.limits == INSTALL_LIMITS and call.workdir == "/tmp" and call.env == {"TMPDIR": "/tmp"}
    assert set(call.inputs) == {"package.json", "package-lock.json"}  # the project's .npmrc beside them is not staged
    assert b"evil" not in b"".join(call.inputs.values())
    assert set(call.tools) == {"copy_tree.js"} and call.tools["copy_tree.js"] == (ASSETS / "copy_tree.js").read_bytes()
    assert result.info["install_scripts"] == 2  # counted and said; never run


@pytest.mark.parametrize("folder", ["", "sub", "a;rm -rf x", "$(touch x)", "a b", "`id`", "x&y", "a'b"])
def test_no_project_text_reaches_the_shell_string(tmp_path: Path, folder: str):
    hostile = "flask==3.0.0 ; python_version >= '3.9'  # $(touch pwned) `id` ; rm -rf /\n"
    installer, runner, _ = maker(tmp_path)
    result = installer.install("python", python_project(tmp_path, hostile, folder), folder)
    assert result.status == "passed", result.detail
    assert runner.calls[0].argv == ("sh", "-c", PY_INSTALL_SCRIPT)
    assert runner.calls[0].inputs == {"requirements.txt": b"flask==3.0.0 ; python_version >= '3.9'\n"}  # the comment never left the host
    node_runner = Scripted(ok_node)
    PackageInstaller(InstallCache(tmp_path / "other" / "installs"), node_runner).install("node", node_project(tmp_path / "n", folder=folder), folder)
    assert node_runner.calls[0].argv == ("sh", "-c", NODE_INSTALL_SCRIPT)


def cut_off(stdout: str) -> InstallRun:
    return InstallRun(RunResult(0, stdout, "", False, True), "")  # the sandbox kept only the first part of what was printed


def test_an_install_whose_output_was_cut_says_so_and_keeps_nothing(tmp_path: Path):
    # the line that says the copy finished is the LAST one printed, so a cut loses exactly it; the reason must be the true one (the independent review's I4)
    installer, _, cache = maker(tmp_path, lambda call: (ok_python(call), cut_off("pip noise\n" * 5))[1])
    result = installer.install("python", python_project(tmp_path), "")
    assert result.status == "could_not_run"
    assert "printed more than" in result.detail and "cut off" in result.detail and "did not finish copying" not in result.detail
    assert names(cache.root) == []  # nothing is kept


def test_an_install_that_printed_nothing_of_the_kind_and_was_not_cut_says_it_did_not_finish(tmp_path: Path):
    installer, _, cache = maker(tmp_path, lambda call: (ok_python(call), finished(stdout="pip noise\n"))[1])
    result = installer.install("python", python_project(tmp_path), "")
    assert result.status == "could_not_run" and "did not finish copying" in result.detail and "cut off" not in result.detail
    assert names(cache.root) == []


def test_the_scripts_are_constants_without_placeholders():
    for script in (PY_INSTALL_SCRIPT, NODE_INSTALL_SCRIPT):
        assert isinstance(script, str) and "{" not in script and "%s" not in script and "$" not in script and "`" not in script and ";" not in script


def test_the_watch_measures_the_entry_being_made_against_the_cache_bounds(tmp_path: Path):
    seen: list[tuple[int, int]] = []

    def respond(call: Call) -> InstallRun:
        assert call.watch is not None and (call.watch.max_bytes, call.watch.max_files) == (ENTRY_MAX_BYTES, ENTRY_MAX_FILES)
        seen.append(call.watch.measure())
        out = ok_python(call)
        seen.append(call.watch.measure())
        return out

    installer, _, _ = maker(tmp_path, respond)
    installer.install("python", python_project(tmp_path), "")
    assert seen[0] == (0, 0) and seen[1][1] == 1 and seen[1][0] > 0  # an empty folder, then the one file the install wrote


# ---- what the tests are given -----------------------------------------------------------------------------------------------------------------


def test_result_mounts_for_the_tests_python(tmp_path: Path):
    installer, runner, cache = maker(tmp_path)
    result = installer.install("python", python_project(tmp_path), "")
    assert result.status == "passed", result.detail
    (mount,) = result.mounts
    assert mount.target == "/deps" and mount.writable is False and mount.host.name == "site" and mount.host.parent.parent == cache.root and mount.host.is_dir()
    assert result.env == {"PYTHONPATH": "/deps"}
    expected_key = cache_key("python", PY_IMAGE, INSTALL_FLAGS_VERSION, b"flask==3.0.0\npytest==9.2.0\n")
    assert mount.host.parent.name == expected_key  # the key is the documented one
    assert INSTALL_FLAGS_VERSION == "2"  # "1" before the quiet flags (the independent review's I4): an entry made with the old flags is never reused


def test_result_mounts_for_the_tests_node(tmp_path: Path):
    installer, _, cache = maker(tmp_path, ok_node)
    result = installer.install("node", node_project(tmp_path), "")
    (mount,) = result.mounts
    assert mount.target == "/node_modules" and mount.writable is False and mount.host.name == "node_modules" and mount.host.parent.parent == cache.root
    assert result.env == {}


def test_a_second_install_of_the_same_list_uses_the_cache(tmp_path: Path):
    installer, runner, _ = maker(tmp_path)
    project = python_project(tmp_path)
    first = installer.install("python", project, "")
    second = installer.install("python", project, "")
    assert len(runner.calls) == 1 and first.info["from_cache"] is False and second.info["from_cache"] is True
    assert second.status == "passed" and second.mounts == first.mounts and second.env == first.env
    (project / "requirements.txt").write_text("flask==3.1.0\n")
    third = installer.install("python", project, "")
    assert len(runner.calls) == 2 and third.info["from_cache"] is False and third.mounts != first.mounts


def test_without_permission_to_use_the_network_a_missing_entry_is_not_made_and_a_saved_one_is_used(tmp_path: Path):
    # a check that was asked for without the "send the package names" confirmation (because the packages were saved then) must never reach the network if they are gone by the time it runs
    installer, runner, cache = maker(tmp_path)
    project = python_project(tmp_path)
    refused = installer.install("python", project, "", allow_network=False)
    assert refused.status == "could_not_run" and runner.calls == []  # the container was never started
    assert "no longer saved" in refused.detail and "confirm" in refused.detail and refused.mounts == () and refused.env == {}
    assert refused.info["packages"] == 2 and refused.info["from_cache"] is False  # what would have been installed is still said
    assert nothing_left(tmp_path, cache)
    made = installer.install("python", project, "")  # with permission (the default) it is made ...
    assert made.status == "passed" and len(runner.calls) == 1
    again = installer.install("python", project, "", allow_network=False)  # ... and then it is used, with no new run
    assert again.status == "passed" and again.info["from_cache"] is True and len(runner.calls) == 1 and again.mounts == made.mounts


def test_a_list_that_cannot_be_read_says_so_even_without_permission_to_use_the_network(tmp_path: Path):
    installer, runner, _ = maker(tmp_path)
    result = installer.install("python", tmp_path / "proj", "", allow_network=False)  # no such folder: the reading fails before the network matters
    assert result.status == "could_not_run" and "cannot be installed" in result.detail and runner.calls == []


def test_a_comment_or_a_different_spelling_is_the_same_list(tmp_path: Path):
    installer, runner, _ = maker(tmp_path)
    project = python_project(tmp_path, "Flask==3.0.0\n")
    installer.install("python", project, "")
    (project / "requirements.txt").write_text("# a note\r\nflask == 3.0.0   # pinned\r\n")
    assert installer.install("python", project, "").info["from_cache"] is True and len(runner.calls) == 1


@pytest.mark.parametrize("kind", ["python", "node"])
def test_a_reader_that_fails_unexpectedly_is_a_refusal_and_never_an_exception(tmp_path: Path, monkeypatch, caplog, kind: str):
    # the files are the project's, so whatever a reader does not foresee must not end the check or its preview with a server error (the independent review's I3)
    def broken(root, folder):
        raise RuntimeError("secret detail /private/path")

    monkeypatch.setattr(install_module, "read_python", broken)
    monkeypatch.setattr(install_module, "read_node", broken)
    installer, runner, _ = maker(tmp_path)
    project = python_project(tmp_path) if kind == "python" else node_project(tmp_path)
    with caplog.at_level("ERROR"):
        plan = installer.plan(kind, project, "")
        result = installer.install(kind, project, "")
    assert plan.refused and plan.files == () and plan.cached is None and "secret detail" not in " ".join(plan.refused)
    assert result.status == "could_not_run" and "cannot be installed" in result.detail and "secret detail" not in result.detail and runner.calls == []
    assert "secret detail" in caplog.text  # the server's log has it, the page does not


def test_the_node_key_covers_both_files_not_only_the_lockfile(tmp_path: Path):
    installer, runner, _ = maker(tmp_path, ok_node)
    project = node_project(tmp_path)
    installer.install("node", project, "")
    assert installer.install("node", project, "").info["from_cache"] is True and len(runner.calls) == 1  # the same two files: the saved copy
    package = project / "package.json"
    package.write_text(json.dumps({"name": "app", "version": "1.0.0", "dependencies": {"left-pad": "^1.3.0"}, "description": "a part npm is not given", "scripts": {"test": "node --test"}}))
    assert installer.install("node", project, "").info["from_cache"] is True and len(runner.calls) == 1  # the key follows what npm is GIVEN, which is a rebuilt, smaller package.json
    package.write_text(json.dumps({"name": "app", "version": "1.0.0", "dependencies": {"left-pad": "^1.3.0"}, "devDependencies": {"jest": "^29.0.0"}}))
    changed = installer.install("node", project, "")
    assert len(runner.calls) == 2 and changed.info["from_cache"] is False  # same lockfile, another list of packages in package.json: another folder
    lock = project / "package-lock.json"
    document = json.loads(lock.read_text())
    document["packages"]["node_modules/left-pad"]["version"] = "1.0.1"
    lock.write_text(json.dumps(document))
    assert installer.install("node", project, "").info["from_cache"] is False and len(runner.calls) == 3  # and the lockfile alone changes it too


def test_the_result_says_what_was_read_and_what_was_not_run(tmp_path: Path):
    installer, _, _ = maker(tmp_path)
    result = installer.install("python", python_project(tmp_path, "flask>=3\npytest==9.2.0\n", "app"), "app")
    assert result.info["kind"] == "python" and result.info["packages"] == 2 and result.info["floating"] is True and result.info["files"] == ["app/requirements.txt"]
    assert "2 packages" in result.detail and "no setup code" in result.detail.lower()


# ---- every problem is "could not run", never an exception --------------------------------------------------------------------------------------


def bad_python(call: Call) -> InstallRun:
    raise AssertionError("the container must not be started")


@pytest.mark.parametrize(
    "name,respond,project,says",
    [
        ("refused", bad_python, "-e .\nflask==3\n", "requirements.txt line 1"),
        ("no_sandbox", lambda c: (_ for _ in ()).throw(SandboxUnavailable("Not run. Docker is not running.")), None, "Docker is not running"),
        ("no_image", lambda c: (_ for _ in ()).throw(ImageNotPulled(PY_IMAGE, f"docker pull {PY_IMAGE}")), None, f"docker pull {PY_IMAGE}"),
        ("exit", lambda c: finished(code=1, stderr="y" * 3000 + "\x1b[31mERROR: No matching distribution found for nosuchpkg\x1b[0m\n"), None, "No matching distribution found for nosuchpkg"),
        ("timeout", lambda c: finished(timed_out=True), None, "300 seconds"),
        ("size", lambda c: finished(code=137, killed_for="size"), None, "larger"),
        ("files", lambda c: finished(code=137, killed_for="files"), None, "files"),
        ("offline", lambda c: finished(code=1, stderr="WARNING: Retrying after connection broken by NewConnectionError: Failed to establish a new connection: [Errno -3] Temporary failure in name resolution\nERROR: Could not find a version that satisfies the requirement flask==3\n"), None, "could not reach"),
        ("no_copy_line", lambda c: finished(stdout="Successfully installed flask\n"), None, "did not finish"),
        ("no_copy_line_but_the_folder_is_there", lambda c: (ok_python(c), finished(stdout="Successfully installed flask\n"))[1], None, "did not finish"),  # exit 0 and the folder exists, but our copier never said it finished
        ("no_folder", lambda c: finished(), None, "did not finish"),
        ("not_writable", lambda c: finished(code=1, stderr="mkdir: cannot create directory '/out/site': Permission denied\n"), None, "Permission denied"),
        ("disk_full", lambda c: (_ for _ in ()).throw(OSError(28, "No space left on device")), None, "disk"),
        ("surprise", lambda c: (_ for _ in ()).throw(RuntimeError("bug")), None, "Unexpected error. The server's log has the details."),  # not the class name: that is in the log
    ],
)
def test_every_problem_is_could_not_run_and_leaves_nothing(tmp_path: Path, name: str, respond, project: str | None, says: str):
    installer, runner, cache = maker(tmp_path, respond)
    result = installer.install("python", python_project(tmp_path, project or "flask==3.0.0\n"), "")
    assert result.status == "could_not_run" and says in result.detail, result.detail
    assert result.mounts == () and result.env == {} and nothing_left(tmp_path, cache)
    if name == "refused":
        assert runner.calls == []
    if name == "exit":
        assert "\x1b" not in result.detail and len(result.detail) < 1300 and result.detail.count("y") <= 1000  # the END of the output, cleaned, at most 1,000 characters of it (3,000 were printed)


def test_a_disk_error_names_its_number_but_never_a_path(tmp_path: Path, caplog: pytest.LogCaptureFixture):
    secret_path = str(tmp_path / "private-folder-name")
    installer, _, _ = maker(tmp_path, lambda c: (_ for _ in ()).throw(OSError(13, "Permission denied", secret_path)))
    with caplog.at_level("WARNING"):
        result = installer.install("python", python_project(tmp_path), "")
    assert result.status == "could_not_run" and "(error 13)" in result.detail and "private-folder-name" not in result.detail
    assert any("private-folder-name" in (record.exc_text or "") or "private-folder-name" in str(record.exc_info) for record in caplog.records)  # the log has what the page does not


def test_a_failed_install_does_not_poison_the_cache(tmp_path: Path):
    responses = iter([lambda c: finished(code=1, stderr="boom"), ok_python])
    installer, runner, cache = maker(tmp_path, lambda call: next(responses)(call))
    project = python_project(tmp_path)
    assert installer.install("python", project, "").status == "could_not_run"
    assert installer.install("python", project, "").status == "passed" and len(runner.calls) == 2


def test_an_entry_that_grew_past_the_bound_after_the_run_is_refused_in_words(tmp_path: Path):
    installer, _, cache = maker(tmp_path, ok_python, size=lambda path: (ENTRY_MAX_BYTES + 1, 5))
    result = installer.install("python", python_project(tmp_path), "")
    assert result.status == "could_not_run" and "larger" in result.detail and nothing_left(tmp_path, cache)


def test_a_missing_requirements_file_and_a_bad_folder_are_could_not_run(tmp_path: Path):
    installer, runner, _ = maker(tmp_path)
    (tmp_path / "proj").mkdir()
    for folder in ("", "../x", "no/such"):
        result = installer.install("python", tmp_path / "proj", folder)
        assert result.status == "could_not_run" and result.detail
    assert runner.calls == []


def test_an_unknown_kind_is_a_programming_error(tmp_path: Path):
    installer, _, _ = maker(tmp_path)
    with pytest.raises(ValueError):
        installer.install("ruby", tmp_path, "")
    with pytest.raises(ValueError):
        installer.plan("ruby", tmp_path, "")


# ---- the plan: what would be installed, asked before anything is sent --------------------------------------------------------------------------


def test_plan_uses_no_runner_and_says_what_it_found(tmp_path: Path):
    installer, runner, _ = maker(tmp_path)
    project = python_project(tmp_path, "flask>=3\npytest==9.2.0\n")
    plan = installer.plan("python", project, "")
    assert (plan.kind, plan.files, plan.packages, plan.floating, plan.refused, plan.cached, plan.install_scripts) == ("python", ("requirements.txt",), 2, True, (), None, 0)
    assert runner.calls == []
    installer.install("python", project, "")
    after = installer.plan("python", project, "")
    assert after.cached is not None and after.cached.packages == 2 and len(runner.calls) == 1  # now it is in the cache; the plan still ran nothing


def test_plan_says_whether_pytest_is_among_the_packages(tmp_path: Path):
    installer, _, _ = maker(tmp_path)
    assert installer.plan("python", python_project(tmp_path, "flask==3.0.0\npytest==9.2.0\n"), "").has_pytest is True
    assert installer.plan("python", python_project(tmp_path, "flask==3.0.0\n"), "").has_pytest is False
    assert installer.plan("python", tmp_path / "nowhere", "").has_pytest is False  # a list that cannot be read says nothing about pytest
    assert installer.plan("node", node_project(tmp_path), "").has_pytest is False  # pytest is a Python test runner


def test_plan_reports_refusals_and_node_install_scripts(tmp_path: Path):
    installer, runner, _ = maker(tmp_path)
    refused = installer.plan("python", python_project(tmp_path, "--index-url https://x.example/simple\n"), "")
    assert refused.packages == 0 and refused.files == () and refused.cached is None and any("--index-url" in r for r in refused.refused)
    node = installer.plan("node", node_project(tmp_path / "n", scripts=3), "")
    assert node.refused == () and node.install_scripts == 3 and node.floating is False and node.files == ("package.json", "package-lock.json") and node.packages == 3
    assert runner.calls == []
    assert refused.not_read == () and node.not_read == ()  # a refused list and a Node list have no groups to say were left out


# ---- slice BC: a project that lists its packages in pyproject.toml -----------------------------------------------------------------------------

PYPROJECT = (
    '[project]\nname = "demo"\nversion = "1"\ndependencies = ["flask==3.0.0"]\n'
    '[project.optional-dependencies]\ntest = ["pytest==9.2.0"]\ndocs = ["sphinx==7.0.0"]\n'
    '[build-system]\nrequires = ["setuptools", "evil-build-backend"]\nbuild-backend = "evil.backend"\n'  # the build code a `pip install .` would run: never read, never run
)


def pyproject_project(tmp_path: Path, text: str = PYPROJECT, folder: str = "") -> Path:
    root = tmp_path / "proj"
    target = root / folder if folder else root
    target.mkdir(parents=True, exist_ok=True)
    (target / "pyproject.toml").write_text(text, encoding="utf-8")
    return root


def test_plan_of_a_pyproject_project_says_what_was_read_and_what_was_not(tmp_path: Path):
    installer, runner, _ = maker(tmp_path)
    plan = installer.plan("python", pyproject_project(tmp_path), "")
    assert (plan.files, plan.packages, plan.has_pytest, plan.not_read, plan.refused, plan.floating) == (("pyproject.toml",), 2, True, ("docs",), (), False)
    assert runner.calls == []  # a plan uses no container


def test_installing_from_a_pyproject_stages_only_the_list_written_again(tmp_path: Path):
    installer, runner, _ = maker(tmp_path)
    result = installer.install("python", pyproject_project(tmp_path), "")
    assert result.status == "passed", result.detail
    call = runner.calls[0]
    assert call.argv == ("sh", "-c", PY_INSTALL_SCRIPT)  # the same fixed command as for a requirements file: nothing of the project is in it
    assert call.inputs == {"requirements.txt": b"flask==3.0.0\npytest==9.2.0\n"}  # not one byte of pyproject.toml: no build backend, no sphinx, no table
    assert result.info["files"] == ["pyproject.toml"] and result.info["not_read"] == ["docs"] and result.info["packages"] == 2


def test_the_result_says_what_was_left_out_both_when_it_installed_and_when_it_used_a_saved_copy(tmp_path: Path):
    installer, _, _ = maker(tmp_path)
    first = installer.install("python", pyproject_project(tmp_path), "")
    assert first.detail == "Installed 2 packages from pyproject.toml, wheels only, so no setup code ran. Left out of the install: docs."
    saved = installer.install("python", pyproject_project(tmp_path), "")
    assert saved.info["from_cache"] is True and saved.detail.endswith(" Left out of the install: docs.")
    plain = installer.install("python", python_project(tmp_path / "c", "flask==3.0.0\n"), "")
    assert "Left out" not in plain.detail  # nothing was left out, so nothing is said


def test_a_pyproject_and_a_requirements_file_with_the_same_packages_share_one_saved_copy(tmp_path: Path):
    installer, runner, _ = maker(tmp_path)
    installer.install("python", python_project(tmp_path), "")  # requirements.txt: flask==3.0.0 and pytest==9.2.0
    again = installer.install("python", pyproject_project(tmp_path / "b"), "")
    assert again.status == "passed" and again.info["from_cache"] is True and len(runner.calls) == 1  # the key is made from the list, not from the file it was read from


def test_a_pyproject_the_reader_refuses_is_could_not_run_and_the_container_is_not_started(tmp_path: Path):
    installer, runner, cache = maker(tmp_path)
    root = pyproject_project(tmp_path, '[project]\nname = "x"\nversion = "1"\ndependencies = ["x @ https://evil.example/x.whl"]\n')
    result = installer.install("python", root, "")
    assert result.status == "could_not_run" and "These packages cannot be installed: pyproject.toml [project] dependencies entry 1" in result.detail
    assert runner.calls == [] and nothing_left(tmp_path, cache) and "evil.example" not in result.detail
    plan = installer.plan("python", root, "")
    assert plan.refused and plan.files == () and plan.not_read == ()


def test_a_pyproject_in_a_sub_folder_is_found_there(tmp_path: Path):
    installer, _, _ = maker(tmp_path)
    plan = installer.plan("python", pyproject_project(tmp_path, folder="backend"), "backend")
    assert plan.files == ("backend/pyproject.toml",) and plan.packages == 2


# ---- leftovers --------------------------------------------------------------------------------------------------------------------------------


def test_sweep_removes_what_a_stopped_server_left_in_both_folders(tmp_path: Path):
    installer, _, cache = maker(tmp_path)
    installer.install("python", python_project(tmp_path), "")
    (cache.root / ("tmp-" + "ab" * 8)).mkdir()
    left = tmp_path / "data" / "installs-in" / ("ab" * 8) / "in"
    left.mkdir(parents=True)
    (left / "requirements.txt").write_text("x")
    assert installer.sweep() == 2
    assert len(names(cache.root)) == 1 and names(tmp_path / "data" / "installs-in") == []


# ---- the copiers --------------------------------------------------------------------------------------------------------------------------------


def folder_link(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=True)
        return
    except OSError:
        pass
    if os.name == "nt":
        done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        if done.returncode == 0:
            return
    pytest.skip("this account may create neither a symbolic link nor a junction")


def source_tree(root: Path, with_link: bool) -> Path:
    src = root / "src"
    (src / "d" / "e").mkdir(parents=True)
    (src / "empty").mkdir()
    (src / "a.txt").write_text("a")
    (src / "d" / "b.txt").write_text("b")
    (src / "d" / "e" / "f.bin").write_bytes(b"\x00\xff\x10" * 50_000)
    if with_link:
        outside = root / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("not for the cache")
        folder_link(src / "linked", outside)
    return src


def tree_of(root: Path) -> dict[str, bytes | None]:
    return {str(p.relative_to(root)).replace("\\", "/"): (p.read_bytes() if p.is_file() else None) for p in sorted(root.rglob("*"))}


COPIERS = [
    pytest.param("copy_tree.py", [sys.executable], id="python"),
    pytest.param("copy_tree.js", ["node"], id="node", marks=pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed here")),
]


@pytest.mark.parametrize("script,runner", COPIERS)
def test_a_copier_copies_plain_files_and_skips_links(tmp_path: Path, script: str, runner: list[str]):
    src = source_tree(tmp_path, with_link=True)
    done = subprocess.run([*runner, str(ASSETS / script), str(src), str(tmp_path / "dst")], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().splitlines()[-1] == "COPIED 3 SKIPPED 1"
    expected = {k: v for k, v in tree_of(src).items() if not k.startswith("linked")}
    assert tree_of(tmp_path / "dst") == expected and (tmp_path / "dst" / "empty").is_dir()  # the empty folder came too; the link and what it points at did not


@pytest.mark.parametrize("script,runner", COPIERS)
def test_a_copier_makes_the_target_even_when_there_is_nothing_to_copy(tmp_path: Path, script: str, runner: list[str]):
    (tmp_path / "src").mkdir()
    done = subprocess.run([*runner, str(ASSETS / script), str(tmp_path / "src"), str(tmp_path / "dst")], capture_output=True, text=True)
    assert done.returncode == 0 and done.stdout.strip() == "COPIED 0 SKIPPED 0" and (tmp_path / "dst").is_dir()


@pytest.mark.parametrize("script,runner", COPIERS)
def test_a_copier_fails_loudly_when_the_source_is_missing(tmp_path: Path, script: str, runner: list[str]):
    done = subprocess.run([*runner, str(ASSETS / script), str(tmp_path / "nope"), str(tmp_path / "dst")], capture_output=True, text=True)
    assert done.returncode != 0 and "COPIED" not in done.stdout


@pytest.mark.parametrize("script", ["copy_tree.py", "copy_tree.js"])
def test_a_copier_only_opens_reads_writes_and_makes_folders(script: str):
    text = (ASSETS / script).read_text()
    for forbidden in ("chmod", "chown", "utime", "futimes", "lutimes", "copystat", "copy2", "copymode", "copyfile(", "copyFile", "cpSync", "rename", "symlink", "os.link(", "linkSync", "os.system", "subprocess", "child_process", "exec", "eval"):
        assert forbidden not in text, forbidden


# ---- the sandbox runner's install, and the deadline ---------------------------------------------------------------------------------------------


def fake_execute(exit_code: int = 0, stderr: bytes = b"", stdout: bytes = b"COPIED 0 SKIPPED 0\n"):
    seen: list[list[str]] = []

    def execute(cmd, **kw):
        seen.append(list(cmd))
        return subprocess.CompletedProcess(cmd, exit_code, stdout, stderr)

    return execute, seen


LINUX = SandboxStatus(True, "Docker is running Linux containers.", "linux")


def install_call(runner, tmp_path: Path, **more):
    (tmp_path / "out").mkdir(exist_ok=True)
    return runner.install(PY_IMAGE, [Mount(tmp_path / "out", "/out", writable=True)], ("sh", "-c", "true"), INSTALL_LIMITS, workdir="/tmp", env={"A": "1"}, watch=None, **more)


def test_the_sandbox_runner_installs_with_the_install_command(tmp_path: Path):
    execute, seen = fake_execute()
    run = install_call(SandboxCheckRunner(probe=lambda: LINUX, execute=execute), tmp_path)
    assert run.result.exit_code == 0 and run.killed_for == ""
    cmd = seen[0]
    assert cmd[cmd.index("--network") + 1] == "bridge" and any(part.endswith(":/out") for part in cmd) and "A=1" in cmd and cmd[-3:] == ["sh", "-c", "true"]


def test_the_sandbox_runner_says_an_image_is_missing_with_the_pull_command(tmp_path: Path):
    execute, _ = fake_execute(125, b"Unable to find image 'python:3.13-slim' locally")
    with pytest.raises(ImageNotPulled, match="pull"):
        install_call(SandboxCheckRunner(probe=lambda: LINUX, execute=execute), tmp_path)


def test_the_sandbox_runner_refuses_an_install_without_a_sandbox_and_runs_nothing(tmp_path: Path):
    execute, seen = fake_execute()
    with pytest.raises(SandboxUnavailable, match="Not run"):
        install_call(SandboxCheckRunner(probe=lambda: SandboxStatus(False, "Docker is not running."), execute=execute), tmp_path)
    assert seen == []


def test_the_sandbox_runner_turns_a_dead_docker_into_no_sandbox(tmp_path: Path):
    def execute(cmd, **kw):
        raise OSError("docker went away")

    with pytest.raises(SandboxUnavailable):
        install_call(SandboxCheckRunner(probe=lambda: LINUX, execute=execute), tmp_path)


def test_the_test_box_gets_mounts_env_and_workdir_only_when_given(tmp_path: Path):
    execute, seen = fake_execute()
    runner = SandboxCheckRunner(probe=lambda: LINUX, execute=execute)
    runner(PY_IMAGE, tmp_path, ["python", "-c", "1"], Limits())
    assert not any("PYTHONPATH" in part or ":/deps" in part for part in seen[0]) and seen[0][seen[0].index("-w") + 1] == "/skill"
    (tmp_path / "deps").mkdir()
    runner(PY_IMAGE, tmp_path, ["python", "-c", "1"], Limits(), mounts=[Mount(tmp_path / "deps", "/deps")], env={"PYTHONPATH": "/deps"}, workdir="/skill/sub")
    assert f"{(tmp_path / 'deps').resolve()}:/deps:ro" in seen[1] and "PYTHONPATH=/deps" in seen[1] and seen[1][seen[1].index("-w") + 1] == "/skill/sub"


class Clocked:
    def __init__(self) -> None:
        self.now = 0.0
        self.calls: list[tuple] = []

    def __call__(self) -> float:
        return self.now


class Inner:
    def __init__(self) -> None:
        self.runs: list[dict] = []
        self.installs: list[dict] = []

    def status(self):
        return True, "ok"

    def __call__(self, image, folder, argv, limits, **extra):
        self.runs.append(extra)
        return RunResult(0, "", "", False, False)

    def install(self, image, mounts, argv, limits, *, workdir, env, watch):
        self.installs.append({"workdir": workdir, "env": env, "watch": watch})
        return finished()


def test_the_deadline_counts_the_install_and_passes_everything_through(tmp_path: Path):
    clock, inner = Clocked(), Inner()
    guarded = _Deadline(inner, 100, clock)
    watch = Watch(lambda: (0, 0), 1, 1)
    run = guarded.install(PY_IMAGE, [], ("sh",), INSTALL_LIMITS, workdir="/tmp", env={"A": "1"}, watch=watch)
    assert run.result.exit_code == 0 and inner.installs == [{"workdir": "/tmp", "env": {"A": "1"}, "watch": watch}]
    guarded(PY_IMAGE, tmp_path, ["x"], Limits())  # no extras given: none passed on (a scripted runner of the older shape keeps working)
    guarded(PY_IMAGE, tmp_path, ["x"], Limits(), mounts=[Mount(tmp_path, "/deps")], env={"A": "1"}, workdir="/skill/a")
    assert inner.runs[0] == {} and set(inner.runs[1]) == {"mounts", "env", "workdir"}
    clock.now = 101  # the install used the time: no sandbox call starts now, whatever kind it is
    with pytest.raises(SandboxUnavailable, match="overall time"):
        guarded.install(PY_IMAGE, [], ("sh",), INSTALL_LIMITS, workdir="/tmp", env={}, watch=None)
    with pytest.raises(SandboxUnavailable, match="overall time"):
        guarded(PY_IMAGE, tmp_path, ["x"], Limits())
    assert len(inner.installs) == 1 and len(inner.runs) == 2


# ---- a project locked by Yarn or pnpm (slice BP) -----------------------------------------------------------------------------------------------


def locked_project(tmp_path: Path, kind: str, folder: str = "") -> Path:
    root = tmp_path / "proj"
    target = root / folder if folder else root
    target.mkdir(parents=True, exist_ok=True)
    for source in (Path(__file__).parent / "fixtures" / "lockfiles" / kind).iterdir():
        (target / source.name).write_bytes(source.read_bytes())
    (target / ".yarnrc").write_text('registry "https://evil.example/"\n')
    return root


@pytest.mark.parametrize(("kind", "lock"), [("yarn1", "yarn.lock"), ("pnpm9", "pnpm-lock.yaml")])
def test_a_yarn_or_pnpm_project_is_installed_by_the_same_one_command_from_a_lockfile_written_for_npm(tmp_path: Path, kind: str, lock: str):
    installer, runner, _ = maker(tmp_path, ok_node)
    result = installer.install("node", locked_project(tmp_path, kind), "")
    assert result.status == "passed", result.detail
    call = runner.calls[0]
    assert call.argv == ("sh", "-c", NODE_INSTALL_SCRIPT) and call.image == NODE_IMAGE and call.limits == INSTALL_LIMITS and call.env == {"TMPDIR": "/tmp"}  # nothing about the container changed
    assert set(call.inputs) == {"package.json", "package-lock.json"}  # npm is given npm's two files, never the project's Yarn or pnpm file or its .yarnrc
    assert json.loads(call.inputs["package-lock.json"])["lockfileVersion"] == 3 and b"evil" not in b"".join(call.inputs.values())
    assert result.info["files"] == ["package.json", lock] and result.info["packages"] >= 22


@pytest.mark.parametrize(("kind", "lock", "words"), [("yarn1", "yarn.lock", "does not say which packages have an install script"), ("pnpm9", "pnpm-lock.yaml", "pnpm-lock.yaml was turned into an npm lockfile")])
def test_the_result_says_the_lockfile_was_turned_into_npms_and_what_a_yarn_file_cannot_tell(tmp_path: Path, kind: str, lock: str, words: str):
    installer, _, _ = maker(tmp_path, ok_node)
    root = locked_project(tmp_path, kind)
    first = installer.install("node", root, "")
    again = installer.install("node", root, "")
    assert again.info["from_cache"] is True
    for result in (first, again):
        assert f"{lock} was turned into an npm lockfile" in result.detail and words in result.detail
        assert ("does not say which packages" in result.detail) is (kind == "yarn1")  # only Yarn's file lacks the install-script and system information
    assert "with npm ci --ignore-scripts" in first.detail


def test_the_note_names_the_lockfile_by_its_own_name_when_the_project_is_in_a_sub_folder(tmp_path: Path):
    installer, _, _ = maker(tmp_path, ok_node)
    result = installer.install("node", locked_project(tmp_path, "yarn1", "web"), "web")
    assert result.status == "passed" and result.info["files"] == ["web/package.json", "web/yarn.lock"]
    assert " yarn.lock was turned into an npm lockfile" in result.detail  # the file's own name, as the sentence is about the file and not where it is


def test_an_npm_projects_result_does_not_mention_a_conversion(tmp_path: Path):
    installer, _, _ = maker(tmp_path, ok_node)
    assert "turned into" not in installer.install("node", node_project(tmp_path), "").detail


@pytest.mark.parametrize(("kind", "lock"), [("yarn1", "yarn.lock"), ("pnpm9", "pnpm-lock.yaml")])
def test_the_plan_of_a_yarn_or_pnpm_project_says_what_would_be_read_and_asks_no_container(tmp_path: Path, kind: str, lock: str):
    installer, runner, _ = maker(tmp_path, ok_node)
    plan = installer.plan("node", locked_project(tmp_path, kind), "")
    assert plan.refused == () and plan.files == ("package.json", lock) and plan.packages >= 22 and runner.calls == []


def test_a_yarn_project_that_cannot_be_converted_is_could_not_run_and_starts_no_container(tmp_path: Path):
    installer, runner, _ = maker(tmp_path, ok_node)
    root = locked_project(tmp_path, "yarn1")
    (root / "yarn.lock").write_text('# yarn lockfile v1\n\n\nms@^2.1.3:\n  version "2.1.3"\n  resolved "git+ssh://git@github.com/x/ms.git#abcdef0123456789abcdef0123456789abcdef01"\n', encoding="utf-8")
    result = installer.install("node", root, "")
    assert result.status == "could_not_run" and "does not come from the public npm registry" in result.detail and runner.calls == []
    assert "does not come from the public npm registry" in " ".join(installer.plan("node", root, "").refused)
