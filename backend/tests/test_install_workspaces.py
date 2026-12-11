"""Slice BQ, task 3: installing an npm workspaces project (`conductor/install.py`, `install_assets/copy_tree.js`, docs/npm-workspaces.md).

The container is given the root's `package.json`, the lockfile and each workspace's manifest (all written again from what was checked) and runs one fixed script. Our copier then copies EVERY
top-level `node_modules` it finds: the root's to `node_modules` (where it has always gone) and each workspace's to `ws/<folder>/node_modules`. Links are still skipped; the host makes an empty
mount point for each workspace link, so the test box can mount the workspace package itself there.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from skillforge.conductor import install as install_module
from skillforge.conductor.install import INSTALL_FLAGS_VERSION, NODE_INSTALL_SCRIPT, NODE_WS_INSTALL_SCRIPT, PY_INSTALL_SCRIPT, PackageInstaller
from skillforge.conductor.install_cache import InstallCache, cache_key
from skillforge.conductor.deps import read_node
from skillforge.sandbox import INSTALL_LIMITS, InstallRun, RunResult
from tests.test_install import Call, Scripted, finished, maker, names
from tests.test_deps_workspaces import FIXTURE, edit_json, ws_project

ASSETS = Path(install_module.__file__).parent / "install_assets"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed here")


def tree(folder: Path) -> dict[str, bytes]:
    """Every file below `folder` by its `/` path."""
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


# ---- the copier, run with the real node -------------------------------------------------------------------------------------------------------


def put(root: Path, rel: str, text: str = "x") -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text, encoding="utf-8")


def copy(source: Path, target: Path, *flags: str) -> subprocess.CompletedProcess:
    return subprocess.run(["node", str(ASSETS / "copy_tree.js"), str(source), str(target), *flags], capture_output=True, text=True)


@needs_node
def test_the_workspaces_mode_copies_every_top_level_node_modules(tmp_path: Path):
    src, out = tmp_path / "src", tmp_path / "out"
    put(src, "node_modules/ms/index.js", "root ms")
    put(src, "node_modules/is-odd/index.js")
    put(src, "packages/b/node_modules/ms/index.js", "nested ms")
    put(src, "packages/b/index.js", "the package's own source")
    put(src, "libs/ui/core/node_modules/x/index.js")
    done = copy(src, out, "--workspaces")
    assert done.returncode == 0, done.stderr
    assert set(tree(out)) == {"node_modules/ms/index.js", "node_modules/is-odd/index.js", "ws/packages/b/node_modules/ms/index.js", "ws/libs/ui/core/node_modules/x/index.js"}
    assert (out / "ws" / "packages" / "b" / "node_modules" / "ms" / "index.js").read_text() == "nested ms"
    assert "COPIED 4 SKIPPED 0" in done.stdout  # a package's own files are not part of the entry: only what npm installed


@needs_node
def test_the_workspaces_mode_does_not_look_inside_node_modules_for_more(tmp_path: Path):
    src, out = tmp_path / "src", tmp_path / "out"
    put(src, "node_modules/pkg/node_modules/inner/index.js")  # part of pkg, copied with the root's tree
    put(src, "node_modules/pkg/index.js")
    done = copy(src, out, "--workspaces")
    assert done.returncode == 0
    assert set(tree(out)) == {"node_modules/pkg/node_modules/inner/index.js", "node_modules/pkg/index.js"}  # and not a second time as a workspace's


@needs_node
def test_the_workspaces_mode_always_makes_the_root_folder(tmp_path: Path):
    src, out = tmp_path / "src", tmp_path / "out"
    put(src, "packages/b/node_modules/ms/index.js")
    assert copy(src, out, "--workspaces").returncode == 0
    assert (out / "node_modules").is_dir() and set(tree(out)) == {"ws/packages/b/node_modules/ms/index.js"}


@needs_node
def test_the_workspaces_mode_leaves_out_what_is_for_another_system_below_a_workspace_too(tmp_path: Path):
    src, out = tmp_path / "src", tmp_path / "out"
    put(src, "packages/b/node_modules/native/package.json", json.dumps({"name": "native", "os": ["not-this-system"]}))
    put(src, "packages/b/node_modules/native/index.js")
    put(src, "packages/b/node_modules/plain/index.js")
    done = copy(src, out, "--workspaces")
    assert done.returncode == 0 and "NOT FOR THIS SYSTEM 1" in done.stdout
    assert set(tree(out)) == {"ws/packages/b/node_modules/plain/index.js"}


@needs_node
def test_the_two_argument_form_is_exactly_what_it_was(tmp_path: Path):
    src, out = tmp_path / "src", tmp_path / "out"
    put(src, "ms/index.js")
    put(src, "packages/b/node_modules/ms/index.js")  # looked for only in the workspaces mode
    assert copy(src, out).returncode == 0
    assert set(tree(out)) == {"ms/index.js", "packages/b/node_modules/ms/index.js"}  # the whole folder, as before


@needs_node
@pytest.mark.parametrize("flags", [("--nope",), ("--workspaces", "extra"), ("--WORKSPACES",)])
def test_any_other_form_is_a_usage_error(tmp_path: Path, flags: tuple[str, ...]):
    src = tmp_path / "src"
    put(src, "node_modules/a/index.js")
    done = copy(src, tmp_path / "out", *flags)
    assert done.returncode == 2 and "usage" in done.stderr


@needs_node
@pytest.mark.skipif(sys.platform == "win32", reason="this account cannot make file links here; the real container run proves it")
def test_a_link_in_the_workspaces_mode_is_skipped_and_counted(tmp_path: Path):
    src, out = tmp_path / "src", tmp_path / "out"
    put(src, "packages/b/index.js")
    put(src, "node_modules/ms/index.js")
    (src / "node_modules" / "b").symlink_to("../packages/b")
    done = copy(src, out, "--workspaces")
    assert done.returncode == 0 and "COPIED 1 SKIPPED 1" in done.stdout
    assert set(tree(out)) == {"node_modules/ms/index.js"}


# ---- the installer ----------------------------------------------------------------------------------------------------------------------------


def staged(folder: Path) -> dict[str, bytes]:
    return tree(folder)


class WsScripted(Scripted):
    """`Scripted`, but it reads the staged tree RECURSIVELY (a workspaces project stages folders)."""

    def install(self, image, mounts, argv, limits, *, workdir, env, watch):
        mounts = tuple(mounts)
        by_target = {m.target: m for m in mounts}
        call = Call(image, mounts, tuple(argv), limits, workdir, dict(env), watch, staged(by_target["/in"].host), staged(by_target["/tools"].host))
        self.calls.append(call)
        return self.respond(call)


def ok_workspaces(call: Call) -> InstallRun:
    out = call.out
    (out / "node_modules" / "ms").mkdir(parents=True)
    (out / "node_modules" / "ms" / "index.js").write_text("2.0.0")
    (out / "ws" / "packages" / "b" / "node_modules" / "ms").mkdir(parents=True)
    (out / "ws" / "packages" / "b" / "node_modules" / "ms" / "index.js").write_text("2.1.3")
    return finished()


def ws_maker(tmp_path: Path, respond=ok_workspaces) -> tuple[PackageInstaller, WsScripted, InstallCache]:
    cache = InstallCache(tmp_path / "data" / "installs")
    runner = WsScripted(respond)
    return PackageInstaller(cache, runner), runner, cache


def test_the_workspaces_script_is_a_constant_like_the_others():
    for script in (PY_INSTALL_SCRIPT, NODE_INSTALL_SCRIPT, NODE_WS_INSTALL_SCRIPT):
        assert isinstance(script, str) and "{" not in script and "%s" not in script and "$" not in script and "`" not in script and ";" not in script
    for part in ("cp -R /in/. /tmp/work/", "cd /tmp/work", "npm ci --ignore-scripts", "--no-audit", "--no-fund", "--loglevel=error", "--registry https://registry.npmjs.org/",
                 "--userconfig /tmp/none-user", "--globalconfig /tmp/none-global", "--cache /tmp/npm-cache", "node /tools/copy_tree.js /tmp/work /out --workspaces"):
        assert part in NODE_WS_INSTALL_SCRIPT, part


def test_the_install_command_is_the_one_of_a_project_without_workspaces():
    ws_npm = next(step for step in NODE_WS_INSTALL_SCRIPT.split(" && ") if step.startswith("npm ci"))
    plain_npm = next(step for step in NODE_INSTALL_SCRIPT.split(" && ") if step.startswith("npm ci"))
    assert ws_npm == plain_npm


def test_a_workspaces_project_stages_every_manifest_and_nothing_else(tmp_path: Path):
    project = ws_project(tmp_path / "proj")
    (project / ".npmrc").write_text("registry=https://evil.example/\n", encoding="utf-8")
    (project / "packages" / "b" / "index.js").write_text("secret source", encoding="utf-8")
    edit_json(project / "packages" / "b" / "package.json", lambda p: p.update(scripts={"postinstall": "echo hi"}))
    installer, runner, _ = ws_maker(tmp_path)
    result = installer.install("node", project, "")
    assert result.status == "passed", result.detail
    call = runner.calls[0]
    assert call.argv == ("sh", "-c", NODE_WS_INSTALL_SCRIPT)
    assert set(call.inputs) == {"package.json", "package-lock.json", "packages/a/package.json", "packages/b/package.json", "packages/c/package.json"}
    assert json.loads(call.inputs["packages/b/package.json"]) == {"name": "b", "version": "1.0.0", "dependencies": {"ms": "2.1.3"}}  # written again: no script
    assert json.loads(call.inputs["package.json"])["workspaces"] == ["packages/*"]
    assert b"evil" not in b"".join(call.inputs.values()) and b"secret source" not in b"".join(call.inputs.values())
    assert call.image == install_module.KINDS["node"].image and call.limits == INSTALL_LIMITS and call.workdir == "/tmp" and call.env == {"TMPDIR": "/tmp"}
    assert set(call.tools) == {"copy_tree.js"} and call.tools["copy_tree.js"] == (ASSETS / "copy_tree.js").read_bytes()


def test_the_host_makes_an_empty_mount_point_for_every_workspace_link(tmp_path: Path):
    installer, _, cache = ws_maker(tmp_path)
    result = installer.install("node", ws_project(tmp_path / "proj"), "")
    entry = Path(result.mounts[0].host)
    assert entry.name == "node_modules"
    for name in ("b", "c", "@demo/a"):
        assert (entry / name).is_dir() and list((entry / name).iterdir()) == []
    assert (entry / "ms" / "index.js").read_text() == "2.0.0"  # what npm installed is untouched


def test_the_result_says_where_each_workspace_is_and_which_have_packages_of_their_own(tmp_path: Path):
    installer, _, _ = ws_maker(tmp_path)
    result = installer.install("node", ws_project(tmp_path / "proj"), "")
    placed = {p.name: p for p in result.workspaces}
    assert set(placed) == {"@demo/a", "b", "c"}
    assert placed["b"].path == "packages/b" and placed["@demo/a"].path == "packages/a"
    nested = placed["b"].nested
    assert nested is not None and (nested / "ms" / "index.js").read_text() == "2.1.3" and nested.parts[-4:] == ("ws", "packages", "b", "node_modules")
    assert placed["@demo/a"].nested is None and placed["c"].nested is None  # nothing is mounted for a package that has none of its own
    assert result.info["workspaces"] == 3


def test_the_places_are_relative_to_the_project_when_the_workspace_root_is_a_sub_folder(tmp_path: Path):
    installer, _, _ = ws_maker(tmp_path)
    ws_project(tmp_path / "proj", "frontend")
    result = installer.install("node", tmp_path / "proj", "frontend/packages/b")  # the project is `proj`; its workspaces root is the `frontend` folder
    assert result.status == "passed", result.detail
    assert sorted(p.path for p in result.workspaces) == ["frontend/packages/a", "frontend/packages/b", "frontend/packages/c"]


def test_one_install_serves_every_folder_of_the_project(tmp_path: Path):
    installer, runner, _ = ws_maker(tmp_path)
    project = ws_project(tmp_path / "proj")
    first = installer.install("node", project, "")
    second = installer.install("node", project, "packages/a")
    assert len(runner.calls) == 1 and second.info["from_cache"] is True
    assert [p.name for p in first.workspaces] == [p.name for p in second.workspaces]


def test_a_saved_copy_still_says_what_it_holds(tmp_path: Path):
    installer, _, _ = ws_maker(tmp_path)
    project = ws_project(tmp_path / "proj")
    installer.install("node", project, "")
    again = installer.install("node", project, "packages/b")
    assert again.status == "passed" and again.workspaces and "workspace" in again.detail and "saved install" in again.detail


def test_a_fresh_install_says_the_other_workspace_packages_come_from_the_copy(tmp_path: Path):
    installer, _, _ = ws_maker(tmp_path)
    said = installer.install("node", ws_project(tmp_path / "proj"), "").detail
    assert "3 workspace packages" in said and "copy" in said


def test_the_key_follows_every_manifest(tmp_path: Path):
    installer, _, _ = ws_maker(tmp_path)
    spec = install_module.KINDS["node"]
    project = ws_project(tmp_path / "proj")
    before = installer._key("node", spec, read_node(project, ""))
    assert before == installer._key("node", spec, read_node(project, "packages/a"))  # the folder the tests start in is not part of it
    edit_json(project / "packages" / "c" / "package.json", lambda p: p["dependencies"].update({"is-odd": "3.0.0"}))
    assert installer._key("node", spec, read_node(project, "")) != before


def test_a_project_without_workspaces_keeps_exactly_the_key_it_had(tmp_path: Path):
    from tests.test_install import node_project

    project = node_project(tmp_path)
    deps = read_node(project, "")
    spec = install_module.KINDS["node"]
    expected = cache_key("node", spec.image, INSTALL_FLAGS_VERSION, deps.package_json + b"\0" + deps.lock)
    assert PackageInstaller._key("node", spec, deps) == expected  # saved copies made before workspaces were read are still found


def test_a_project_without_workspaces_runs_the_script_it_always_ran(tmp_path: Path):
    from tests.test_install import node_project, ok_node

    runner = Scripted(ok_node)
    result = PackageInstaller(InstallCache(tmp_path / "data" / "installs"), runner).install("node", node_project(tmp_path), "")
    assert runner.calls[0].argv == ("sh", "-c", NODE_INSTALL_SCRIPT) and result.workspaces == () and "workspaces" not in result.info


def test_the_plan_says_how_many_workspace_packages_there_are(tmp_path: Path):
    installer, _, _ = ws_maker(tmp_path)
    plan = installer.plan("node", ws_project(tmp_path / "proj"), "packages/a")
    assert plan.workspaces == 3 and not plan.refused and plan.packages == 4


def test_a_workspaces_install_that_did_not_copy_anything_keeps_nothing(tmp_path: Path):
    installer, _, cache = ws_maker(tmp_path, lambda call: finished(stdout="npm noise\n"))
    result = installer.install("node", ws_project(tmp_path / "proj"), "")
    assert result.status == "could_not_run" and "did not finish copying" in result.detail
    assert names(cache.root) == []


# ---- one rule at a time ---------------------------------------------------------------------------------------------------------------------


def _key(deps) -> str:
    from skillforge.conductor.install import KINDS

    return PackageInstaller._key("node", KINDS["node"], deps)


def test_the_key_changes_with_a_workspace_folder_with_its_manifest_and_with_nothing_else_about_the_project(tmp_path: Path):
    from dataclasses import replace

    from skillforge.conductor.workspaces import Workspace

    deps = read_node(ws_project(tmp_path), "")
    base = _key(deps)
    assert _key(read_node(tmp_path, "")) == base  # the same project, the same key
    one = deps.workspaces[1]
    moved = replace(deps, workspaces=tuple(replace(one, path="libs/b") if w is one else w for w in deps.workspaces))
    assert _key(moved) != base  # the same package in another folder is another install
    edited = replace(deps, workspaces=tuple(replace(one, manifest=one.manifest + b" ") if w is one else w for w in deps.workspaces))
    assert _key(edited) != base
    assert _key(replace(deps, workspaces=())) != base and _key(replace(deps, base="frontend")) == base  # the folder the project sits in is not part of what npm installs


def test_one_manifest_cannot_be_moved_into_the_next_one_without_changing_the_key(tmp_path: Path):
    from dataclasses import replace

    from skillforge.conductor.workspaces import Workspace

    deps = read_node(ws_project(tmp_path), "")
    two = replace(deps, workspaces=(Workspace("a", "pa", b"X"), Workspace("b", "pb", b"Y")))
    glued = replace(deps, workspaces=(Workspace("a", "pa", b"X\0pb\0Y"),))  # one package whose text happens to hold the second one's folder and text
    assert _key(two) != _key(glued)


@pytest.mark.parametrize(("count", "words"), [(1, "1 workspace package:"), (2, "2 workspace packages:"), (3, "3 workspace packages:")])
def test_the_result_says_how_many_workspace_packages_there_are_in_the_right_number(tmp_path: Path, count: int, words: str):
    from dataclasses import replace

    deps = read_node(ws_project(tmp_path), "")
    said = PackageInstaller._workspace_note(replace(deps, workspaces=deps.workspaces[:count]))
    assert words in said and "installed together" in said and "from the copy being checked" in said
    assert PackageInstaller._workspace_note(replace(deps, workspaces=())) == ""


# ---- the copier's two bounds, with the real node ---------------------------------------------------------------------------------------------


@needs_node
def test_a_node_modules_six_folders_down_is_found_and_one_seven_down_is_not(tmp_path: Path):
    src, out = tmp_path / "src", tmp_path / "out"
    put(src, "a/b/c/d/e/f/node_modules/x/index.js", "six")
    put(src, "a/b/c/d/e/f/g/node_modules/y/index.js", "seven")
    done = copy(src, out, "--workspaces")
    assert done.returncode == 0, done.stderr
    assert set(tree(out)) == {"ws/a/b/c/d/e/f/node_modules/x/index.js"}


@needs_node
def test_a_tree_of_exactly_the_most_folders_is_searched_and_one_more_stops_the_copy(tmp_path: Path):
    from skillforge.conductor.install import ASSETS  # noqa: F401  (the script's own constant is read below)

    limit = int(next(line for line in (ASSETS / "copy_tree.js").read_text(encoding="utf-8").splitlines() if line.startswith("const MAX_FOLDERS")).split("=")[1].split(";")[0])
    src, out = tmp_path / "src", tmp_path / "out"
    put(src, "node_modules/ms/index.js", "root")
    for i in range(limit - 1):  # the root itself counts as one folder looked at
        (src / f"d{i}").mkdir()
    done = copy(src, out, "--workspaces")
    assert done.returncode == 0, done.stderr
    (src / "one-more").mkdir()
    stopped = copy(src, tmp_path / "out2", "--workspaces")
    assert stopped.returncode == 1 and "the copy stopped" in stopped.stderr


# ---- slice BQ review: a folder the host cannot make is found at once, or said in its own words ------------------------------------------------


def test_a_mount_point_the_disk_cannot_make_is_said_in_words_about_that_and_nothing_is_kept(tmp_path: Path):
    """After the install the host makes an empty folder for each workspace link. When it cannot (a file is in the way here; a name too long or a disk problem in life), the person is told that,
    not that the packages 'could not be saved' as if the disk were full; and nothing is kept."""

    def respond(call: Call) -> InstallRun:
        run = ok_workspaces(call)
        (call.out / "node_modules" / "b").write_text("a file where the folder for the package must be", encoding="utf-8")
        return run

    installer, _, cache = ws_maker(tmp_path, respond)
    result = installer.install("node", ws_project(tmp_path / "proj"), "")
    assert result.status == "could_not_run"
    assert "empty folder for a workspace package could not be made" in result.detail
    assert "full" not in result.detail and "error " not in result.detail
    assert names(cache.root) == []


def test_a_workspace_name_that_makes_a_path_too_long_for_the_disk_is_refused_before_the_container_starts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from tests.test_deps_workspaces import rename_workspace_c

    rename_workspace_c(ws_project(tmp_path / "proj"), "d" * 60)
    installer, runner, _ = ws_maker(tmp_path)
    monkeypatch.setattr(install_module, "MOUNT_POINT_PATH_MAX", 10)
    result = installer.install("node", tmp_path / "proj", "")
    assert result.status == "could_not_run" and "too long" in result.detail
    assert runner.calls == []  # not a minute of npm first


def test_the_longest_mount_point_path_that_is_allowed_is_exactly_the_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from tests.test_deps_workspaces import rename_workspace_c

    rename_workspace_c(ws_project(tmp_path / "proj"), "d" * 60)
    installer, runner, cache = ws_maker(tmp_path)
    assert installer.install("node", tmp_path / "proj", "").status == "passed"
    longest = max(len(str(call.out / "node_modules" / name)) for call in runner.calls for name in ("d" * 60, "b", "@demo/a"))
    shutil.rmtree(cache.root)  # the same project again, from nothing
    installer, runner, cache = ws_maker(tmp_path)
    monkeypatch.setattr(install_module, "MOUNT_POINT_PATH_MAX", longest)
    assert installer.install("node", tmp_path / "proj", "").status == "passed"
    shutil.rmtree(cache.root)
    installer, runner, cache = ws_maker(tmp_path)
    monkeypatch.setattr(install_module, "MOUNT_POINT_PATH_MAX", longest - 1)
    assert installer.install("node", tmp_path / "proj", "").status == "could_not_run" and runner.calls == []
