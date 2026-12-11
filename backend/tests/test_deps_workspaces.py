"""Slice BQ, task 2: `read_node` reads a project that uses npm workspaces (`conductor/deps.py`, `conductor/workspaces.py`, docs/npm-workspaces.md).

The fixture is a REAL project: `package-lock.json` written by npm 10.9 for a root and three packages (`@demo/a` needs `b` and `ms@2.0.0`, `b` needs `ms@2.1.3`, `c` needs `@demo/a` and `is-odd`).
What the install container is given is still an npm lockfile that passed the npm lockfile's own checks, plus each workspace's manifest written again from what was checked.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Callable

import pytest

from skillforge.conductor.deps import DepsRefused, edits_dependencies, read_node
from tests.test_deps import write

FIXTURE = Path(__file__).parent / "fixtures" / "lockfiles" / "npm-workspaces"


def ws_project(root: Path, folder: str = "") -> Path:
    """Copy the real workspaces project into `root/folder`."""
    target = root / folder if folder else root
    shutil.copytree(FIXTURE, target, dirs_exist_ok=True)
    return target


def edit_lock(target: Path, change: Callable[[dict[str, Any]], None]) -> None:
    path = target / "package-lock.json"
    lock = json.loads(path.read_text(encoding="utf-8"))
    change(lock)
    path.write_text(json.dumps(lock), encoding="utf-8")


def edit_json(path: Path, change: Callable[[dict[str, Any]], None]) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def refusal(root: Path, folder: str = "") -> str:
    with pytest.raises(DepsRefused) as caught:
        read_node(root, folder)
    return " | ".join(caught.value.reasons)


# ---- the real project -----------------------------------------------------------------------------------------------------------------------


def test_a_real_npm_workspaces_project_is_read(tmp_path: Path):
    ws_project(tmp_path)
    found = read_node(tmp_path, "")
    assert [(w.name, w.path) for w in found.workspaces] == [("@demo/a", "packages/a"), ("b", "packages/b"), ("c", "packages/c")]
    assert found.manager == "npm" and found.base == ""
    assert found.packages == 4  # is-number, is-odd, ms (hoisted) and b's own ms: the three workspace folders and their three links are not packages from the registry
    assert found.files == ("package.json", "packages/a/package.json", "packages/b/package.json", "packages/c/package.json", "package-lock.json")


def test_what_npm_is_given_for_the_root_says_the_workspaces_the_project_lists(tmp_path: Path):
    ws_project(tmp_path)
    found = read_node(tmp_path, "")
    root = json.loads(found.package_json)
    assert root["workspaces"] == ["packages/*"] and root["devDependencies"] == {"ms": "2.0.0"}
    shipped = json.loads(found.lock)
    assert shipped["packages"][""]["workspaces"] == ["packages/*"]  # npm compares the two, so they are written the same way
    assert shipped["packages"]["node_modules/b"] == {"resolved": "packages/b", "link": True}
    assert shipped["packages"]["packages/b/node_modules/ms"]["version"] == "2.1.3"


def test_each_workspace_manifest_is_written_again_from_what_was_checked(tmp_path: Path):
    target = ws_project(tmp_path)
    edit_json(target / "packages" / "b" / "package.json", lambda p: p.update(scripts={"postinstall": "echo hi"}, bin="./x.js", description="notes"))
    found = read_node(tmp_path, "")
    manifest = json.loads(next(w.manifest for w in found.workspaces if w.name == "b"))
    assert manifest == {"name": "b", "version": "1.0.0", "dependencies": {"ms": "2.1.3"}}  # nothing the project wrote that was not looked at


def test_every_folder_of_the_project_gets_the_same_install(tmp_path: Path):
    ws_project(tmp_path)
    root, inner = read_node(tmp_path, ""), read_node(tmp_path, "packages/a")
    assert (root.package_json, root.lock, root.workspaces, root.base) == (inner.package_json, inner.lock, inner.workspaces, inner.base)
    assert inner.files == root.files  # so one saved copy serves every folder and a change to any of the files is a change to what is installed


def test_a_workspace_folder_of_a_project_inside_the_project_is_found_from_its_own_root(tmp_path: Path):
    ws_project(tmp_path, "frontend")
    found = read_node(tmp_path, "frontend/packages/b")
    assert found.base == "frontend" and found.files[0] == "frontend/package.json" and found.files[-1] == "frontend/package-lock.json"
    assert found.files[1] == "frontend/packages/a/package.json"
    assert [w.path for w in found.workspaces] == ["packages/a", "packages/b", "packages/c"]  # relative to the folder that holds the list


def test_a_folder_with_a_lockfile_of_its_own_is_its_own_project(tmp_path: Path):
    ws_project(tmp_path)
    write(tmp_path, "packages/c/package-lock.json", json.dumps({"lockfileVersion": 3, "packages": {"": {"name": "c"}}}))
    found = read_node(tmp_path, "packages/c")
    assert found.workspaces == () and found.base == "packages/c" and found.files == ("packages/c/package.json", "packages/c/package-lock.json")


def test_a_folder_the_list_does_not_name_is_not_a_workspace(tmp_path: Path):
    ws_project(tmp_path)
    write(tmp_path, "tools/x/package.json", "{}")
    assert "package-lock.json" in refusal(tmp_path, "tools/x")  # there is no lockfile there, as before workspaces were read


def test_a_runner_is_found_among_the_root_lists_and_the_chosen_packages_own(tmp_path: Path):
    target = ws_project(tmp_path)
    edit_json(target / "package.json", lambda p: p["devDependencies"].update(ms="2.0.0"))
    # `ms` is not a runner; use the runner name to test the rule: only names in RUNNERS count, and only when the lockfile holds them hoisted
    edit_lock(target, lambda lock: lock["packages"].update({"node_modules/jest": {"version": "29.7.0", "resolved": "https://registry.npmjs.org/jest/-/jest-29.7.0.tgz", "integrity": "sha512-" + "A" * 86 + "=="}}))
    edit_json(target / "packages" / "a" / "package.json", lambda p: p.update(devDependencies={"jest": "29.7.0"}))
    assert read_node(tmp_path, "packages/a").runners == (("jest", "29.7.0"),)  # listed by the chosen package
    assert read_node(tmp_path, "packages/b").runners == ()  # listed by a package that is not the chosen one
    edit_json(target / "package.json", lambda p: p["devDependencies"].update(jest="29.7.0"))
    assert read_node(tmp_path, "packages/b").runners == (("jest", "29.7.0"),)  # listed by the root


# ---- what is refused ------------------------------------------------------------------------------------------------------------------------


def test_the_lockfile_must_list_the_same_workspaces(tmp_path: Path):
    target = ws_project(tmp_path)
    edit_lock(target, lambda lock: lock["packages"][""].update(workspaces=["apps/*"]))
    assert "same workspaces" in refusal(tmp_path)


def test_a_lockfile_that_does_not_know_the_workspaces_is_refused(tmp_path: Path):
    target = ws_project(tmp_path)
    edit_lock(target, lambda lock: lock["packages"][""].pop("workspaces"))
    assert "same workspaces" in refusal(tmp_path)


@pytest.mark.parametrize("key", ["packages/a", "node_modules/b"])
def test_a_workspace_the_lockfile_has_no_entry_for_is_refused(tmp_path: Path, key: str):
    target = ws_project(tmp_path)
    edit_lock(target, lambda lock: lock["packages"].pop(key))
    said = refusal(tmp_path)
    assert "workspace" in said and "npm install" in said


def test_an_entry_for_a_folder_that_is_not_a_workspace_is_refused(tmp_path: Path):
    target = ws_project(tmp_path)
    edit_lock(target, lambda lock: lock["packages"].update({"packages/zzz": {"version": "1.0.0"}}))
    assert "not a plain node_modules path" in refusal(tmp_path)


@pytest.mark.parametrize(
    "link",
    [
        {"resolved": "../outside", "link": True},  # a link that leaves the project
        {"resolved": "packages/c", "link": True},  # a link to ANOTHER workspace under this name
        {"resolved": "packages/b", "link": True, "extra": 1},
        {"resolved": "packages/b"},  # not a link
        {"resolved": "packages/b", "link": False},
        {"resolved": "packages/b", "link": 1},  # true to Python's ==, but not the `true` npm writes
        {"resolved": "packages/b", "link": "true"},
        {"resolved": "https://registry.npmjs.org/b/-/b-1.0.0.tgz", "link": True},
        {"link": True},
    ],
)
def test_a_workspace_link_must_be_exactly_the_one_npm_writes(tmp_path: Path, link: dict):
    target = ws_project(tmp_path)
    edit_lock(target, lambda lock: lock["packages"].update({"node_modules/b": link}))
    assert refusal(tmp_path)


def test_a_workspace_entry_may_not_come_from_the_registry(tmp_path: Path):
    target = ws_project(tmp_path)
    edit_lock(target, lambda lock: lock["packages"]["packages/b"].update(resolved="https://example.com/b.tgz", integrity="sha512-" + "A" * 86 + "=="))
    assert "workspace" in refusal(tmp_path)


def test_a_link_that_is_not_a_workspace_is_still_refused(tmp_path: Path):
    target = ws_project(tmp_path)
    edit_lock(target, lambda lock: lock["packages"].update({"node_modules/other": {"resolved": "packages/b", "link": True}}))
    assert "link" in refusal(tmp_path)


def test_a_workspace_that_asks_for_a_package_by_address_is_refused(tmp_path: Path):
    target = ws_project(tmp_path)
    edit_json(target / "packages" / "b" / "package.json", lambda p: p["dependencies"].update(evil="http://example.com/evil.tgz"))
    said = refusal(tmp_path)
    assert "evil" in said and "version" in said and "example.com" not in said  # the name is shown (it passed the strict pattern); the address never is


def test_the_lockfile_entry_of_a_workspace_is_judged_like_any_other(tmp_path: Path):
    target = ws_project(tmp_path)
    edit_lock(target, lambda lock: lock["packages"]["packages/b"]["dependencies"].update(evil="git+https://example.com/x.git"))
    said = refusal(tmp_path)
    assert "evil" in said and "example.com" not in said


def test_a_package_under_a_workspace_must_come_from_the_registry(tmp_path: Path):
    target = ws_project(tmp_path)
    edit_lock(target, lambda lock: lock["packages"]["packages/b/node_modules/ms"].update(resolved="https://example.com/ms.tgz"))
    assert "registry" in refusal(tmp_path)


def test_a_workspace_with_workspaces_of_its_own_is_refused(tmp_path: Path):
    target = ws_project(tmp_path)
    edit_json(target / "packages" / "b" / "package.json", lambda p: p.update(workspaces=["inner/*"]))
    assert "workspaces of its own" in refusal(tmp_path)


def test_two_workspaces_with_one_name_are_refused(tmp_path: Path):
    target = ws_project(tmp_path)
    edit_json(target / "packages" / "c" / "package.json", lambda p: p.update(name="b"))
    assert "same name" in refusal(tmp_path)


@pytest.mark.parametrize("name", [None, "", 5, "has space", "node_modules", "@scope"])
def test_a_workspace_needs_a_name_the_box_can_use(tmp_path: Path, name: object):
    target = ws_project(tmp_path)
    edit_json(target / "packages" / "c" / "package.json", lambda p: p.update(name=name))
    said = refusal(tmp_path)
    assert "packages/c" in said and "name" in said and "has space" not in said


def test_a_workspace_without_a_name_is_refused_not_guessed(tmp_path: Path):
    target = ws_project(tmp_path)
    edit_json(target / "packages" / "c" / "package.json", lambda p: p.pop("name"))
    assert "name" in refusal(tmp_path)


def test_a_workspace_manifest_that_is_not_json_is_refused_by_its_folder(tmp_path: Path):
    target = ws_project(tmp_path)
    (target / "packages" / "c" / "package.json").write_text("{not json", encoding="utf-8")
    said = refusal(tmp_path)
    assert "packages/c/package.json" in said and "not valid JSON" in said


def test_a_hostile_list_is_refused_in_words(tmp_path: Path):
    target = ws_project(tmp_path)
    edit_json(target / "package.json", lambda p: p.update(workspaces=["packages/{a,b}"]))
    assert "Entry 1 of 'workspaces'" in refusal(tmp_path)


def test_a_workspaces_project_with_a_yarn_lockfile_is_judged_by_the_yarn_reader_and_no_longer_skipped_as_not_read_yet(tmp_path: Path):
    """Before slice BR a project with workspaces and a `yarn.lock` or `pnpm-lock.yaml` was refused outright; now the lockfile's own reader judges it (a file that lists nothing is refused in its words)."""
    target = ws_project(tmp_path)
    (target / "package-lock.json").unlink()
    write(tmp_path, "yarn.lock", "# yarn lockfile v1\n")
    said = refusal(tmp_path)
    assert "yarn.lock" in said and "does not list" in said and "not read yet" not in said


def test_more_workspaces_than_the_limit_are_refused(tmp_path: Path):
    target = ws_project(tmp_path)
    for i in range(21):
        write(tmp_path, f"packages/x{i:02d}/package.json", json.dumps({"name": f"x{i:02d}", "version": "1.0.0"}))
    assert "20" in refusal(tmp_path)


def test_an_empty_lockfile_is_still_refused_in_words(tmp_path: Path):
    target = ws_project(tmp_path)
    (target / "package-lock.json").write_text("", encoding="utf-8")
    assert "valid JSON" in refusal(tmp_path)


# ---- the files a change must not touch ------------------------------------------------------------------------------------------------------


def test_a_change_to_a_workspace_manifest_is_a_change_to_what_is_installed(tmp_path: Path):
    ws_project(tmp_path)
    found = read_node(tmp_path, "packages/a")
    assert edits_dependencies(["packages/b/package.json", "src/app.js"], found.files) == ["packages/b/package.json"]
    assert edits_dependencies(["packages/b/src/index.js"], found.files) == []


# ---- one rule at a time ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("key", "value"), [("resolved", "packages/b"), ("integrity", "sha512-" + "A" * 86 + "=="), ("link", True), ("inBundle", True)])
def test_a_workspace_entry_with_any_one_of_an_address_a_hash_a_link_or_a_bundle_flag_is_refused(tmp_path: Path, key: str, value: object):
    target = ws_project(tmp_path)
    edit_lock(target, lambda lock: lock["packages"]["packages/b"].update({key: value}))
    assert "a workspace is a folder of the project" in refusal(tmp_path)


def test_a_workspace_entry_that_names_another_package_is_refused_and_its_own_name_is_not(tmp_path: Path):
    target = ws_project(tmp_path)
    edit_lock(target, lambda lock: lock["packages"]["packages/b"].update(name="not-b"))
    assert "names a different package" in refusal(tmp_path)
    edit_lock(target, lambda lock: lock["packages"]["packages/b"].update(name="b"))  # npm writes the name only when it differs from the folder's, and the right one is fine
    assert read_node(tmp_path, "").packages == 4


@pytest.mark.parametrize("key", ["elsewhere/node_modules/ms", "packages/zzz/node_modules/ms", "packages/node_modules/ms", "packages/b/extra/node_modules/ms"])
def test_a_package_is_installed_only_at_the_top_or_below_a_workspace_folder(tmp_path: Path, key: str):
    target = ws_project(tmp_path)
    edit_lock(target, lambda lock: lock["packages"].update({key: json.loads(json.dumps(lock["packages"]["node_modules/ms"]))}))
    assert "not a plain node_modules path" in refusal(tmp_path)


def test_a_key_of_300_characters_is_read_and_one_of_301_is_not(tmp_path: Path):
    def key_of(length: int) -> str:  # `node_modules/` + a name + 19 more `/node_modules/a`
        return "node_modules/" + "a" * (length - 298) + "/node_modules/a" * 19

    assert len(key_of(300)) == 300 and len(key_of(301)) == 301
    target = ws_project(tmp_path)
    edit_lock(target, lambda lock: lock["packages"].update({key_of(300): json.loads(json.dumps(lock["packages"]["node_modules/ms"]))}))
    assert read_node(tmp_path, "").packages == 5
    edit_lock(target, lambda lock: (lock["packages"].pop(key_of(300)), lock["packages"].update({key_of(301): json.loads(json.dumps(lock["packages"]["node_modules/ms"]))})))
    assert "not a plain node_modules path" in refusal(tmp_path)


def test_an_ancestor_with_a_list_that_cannot_be_read_does_not_hide_the_workspace_root_above_it(tmp_path: Path):
    """`packages/` itself has a package.json whose `workspaces` is unusable: it names nothing, so the search goes on to the root, which lists `packages/*`."""
    ws_project(tmp_path)
    write(tmp_path, "packages/package.json", json.dumps({"name": "not-a-root", "workspaces": ["{a,b}"]}))
    found = read_node(tmp_path, "packages/b")
    assert found.base == "" and [w.path for w in found.workspaces] == ["packages/a", "packages/b", "packages/c"]


def test_a_folder_the_list_covers_but_that_holds_no_package_is_said_not_to_be_a_workspace(tmp_path: Path):
    ws_project(tmp_path)
    (tmp_path / "packages" / "docs").mkdir()  # `packages/*` covers it, but it holds no package.json, so it is not one of the packages
    assert "is not one of the project's workspace packages" in refusal(tmp_path, "packages/docs")


def test_a_refused_list_gives_its_own_reasons_and_nothing_misleading_on_top(tmp_path: Path):
    target = ws_project(tmp_path)
    edit_json(target / "package.json", lambda p: p.update(workspaces=["packages/{a,b}"]))
    said = refusal(tmp_path)
    assert "Entry 1 of 'workspaces'" in said
    assert "lists none" not in said and "workspaces, but" not in said  # the lockfile is not judged against a list that was refused


# ---- slice BQ review: names the disk folds or refuses, the project's own lock entry, the count ---------------------------------------------------


def rename_workspace_c(target: Path, new: str) -> None:
    """`c` gets a new name everywhere the project says it (its manifest and its link in the lockfile), so only the NAME is what is judged."""
    edit_json(target / "packages" / "c" / "package.json", lambda manifest: manifest.update(name=new))

    def relink(lock: dict[str, Any]) -> None:
        lock["packages"][f"node_modules/{new}"] = lock["packages"].pop("node_modules/c")

    edit_lock(target, relink)


@pytest.mark.parametrize("name", ["nul", "NUL", "con", "aux", "prn", "com1", "lpt9", "nul.txt", "@demo/nul", "@demo/Con.x", "c.", "c..", "@demo/c."])
def test_a_workspace_name_that_windows_cannot_make_a_folder_of_is_refused_before_anything_is_installed(tmp_path: Path, name: str):
    """The host makes an empty folder with the package's name in the cache (the mount point for the sibling). `nul` is a device on Windows, `c.` and `c` are one folder: found only after the
    network install, as a wrong 'disk is full'. It is now found in the reading, on every system, so the answer does not depend on where the project is read."""
    rename_workspace_c(ws_project(tmp_path), name)
    said = refusal(tmp_path)
    assert "'packages/c'" in said and "Windows" in said and "a name that" in said


@pytest.mark.parametrize("name", ["con-x", "nulls", "@nul/c", "c.js", "comm1", "c-1"])
def test_a_name_that_only_looks_like_a_device_or_has_a_dot_inside_is_read(tmp_path: Path, name: str):
    rename_workspace_c(ws_project(tmp_path), name)
    assert name in [w.name for w in read_node(tmp_path, "").workspaces]


@pytest.mark.parametrize(("name", "other"), [("B", "packages/b"), ("@Demo/A", "packages/a")])
def test_two_workspace_names_that_differ_only_in_capitals_are_one_folder_and_are_refused(tmp_path: Path, name: str, other: str):
    """`Foo` and `foo` are one folder on Windows and macOS, so two mount targets would share one host folder and the later mount would hide the earlier: one package's tests would run against
    the other's files."""
    rename_workspace_c(ws_project(tmp_path), name)
    said = refusal(tmp_path)
    assert f"'{other}'" in said and "'packages/c'" in said and "same folder on some systems" in said


def test_a_name_that_is_another_ones_with_a_final_dot_is_refused_by_the_windows_rule_before_it_can_clash(tmp_path: Path):
    rename_workspace_c(ws_project(tmp_path), "b.")  # `b.` would be the folder `b` on Windows, which `b` already is: it never gets as far as the comparison
    said = refusal(tmp_path)
    assert "Windows cannot make a folder of" in said and "same folder on some systems" not in said


def test_two_workspace_names_that_are_equal_keep_the_older_message(tmp_path: Path):
    target = ws_project(tmp_path)
    edit_json(target / "packages" / "c" / "package.json", lambda manifest: manifest.update(name="b"))
    assert "have the same name" in refusal(tmp_path)


def test_a_workspaces_lockfile_with_no_entry_for_the_project_itself_is_refused(tmp_path: Path):
    """The root entry is where the lockfile says which workspaces it was made for: without it the list in package.json would be compared with nothing."""
    target = ws_project(tmp_path)
    edit_lock(target, lambda lock: lock["packages"].pop(""))
    said = refusal(tmp_path)
    assert "no entry for the project itself" in said and "package-lock.json" in said


def test_a_lockfile_with_no_entry_for_the_project_is_still_read_when_the_project_has_no_workspaces(tmp_path: Path):
    """Unchanged for every other project (its checks are those of slice AV): the new rule is for workspaces only."""
    target = tmp_path
    write(target, "package.json", json.dumps({"name": "plain", "version": "1.0.0", "dependencies": {"ms": "2.0.0"}}))
    write(
        target,
        "package-lock.json",
        json.dumps(
            {
                "lockfileVersion": 3,
                "packages": {
                    "node_modules/ms": {"version": "2.0.0", "resolved": "https://registry.npmjs.org/ms/-/ms-2.0.0.tgz", "integrity": "sha512-" + "A" * 86 + "=="}
                },
            }
        ),
    )
    assert read_node(tmp_path, "").packages == 1


def test_the_package_count_leaves_out_the_workspace_folders_and_their_links(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The lockfile has 11 entries: the project's own, three workspace folders, three links and four packages. Only the four are packages the registry serves, and only they are counted against the limit."""
    from skillforge.conductor import deps

    ws_project(tmp_path)
    monkeypatch.setattr(deps, "MAX_PACKAGES", 4)
    assert read_node(tmp_path, "").packages == 4
    monkeypatch.setattr(deps, "MAX_PACKAGES", 3)
    assert "lists 4 packages" in refusal(tmp_path)
