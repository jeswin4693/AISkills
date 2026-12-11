"""Slice BR, task 6: `read_node` reads a project with workspaces that Yarn 1 or pnpm installed (`conductor/deps.py`, docs/yarn-pnpm-workspaces.md).

The fixtures are REAL: `yarn.lock` written by Yarn 1.22.22 and `pnpm-lock.yaml` written by pnpm 9.15.9 (pnpm 10.12.1 wrote the same bytes) for the same three packages slice BQ's npm fixture has
(`@demo/a` needs `b` and `ms@2.0.0`, `b` needs `ms@2.1.3`, `c` needs `@demo/a` and `is-odd`). Where each tool keeps the list of workspace folders differs: Yarn reads `workspaces` of package.json (a list,
or an object with a `packages` list), pnpm reads `packages` of `pnpm-workspace.yaml` and IGNORES package.json's `workspaces`. What the install container is given does not change: an npm lockfile that passed
the npm lockfile's own checks, with every workspace manifest written again, and pnpm's `workspace:` requests written as the plain version ranges npm can be told.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from skillforge.conductor.deps import edits_dependencies, read_node
from skillforge.conductor.workspaces import WorkspaceRefused, expand
from tests.test_deps import write
from tests.test_deps_workspaces import edit_json, edit_lock, refusal

FIXTURES = Path(__file__).parent / "fixtures" / "lockfiles"
NPM, YARN, PNPM = FIXTURES / "npm-workspaces", FIXTURES / "yarn1-workspaces", FIXTURES / "pnpm9-workspaces"
MANAGERS = [("yarn", YARN, "yarn.lock"), ("pnpm", PNPM, "pnpm-lock.yaml")]


def project(root: Path, fixture: Path, folder: str = "") -> Path:
    target = root / folder if folder else root
    shutil.copytree(fixture, target, dirs_exist_ok=True)
    return target


def lock_of(root: Path, folder: str = "") -> dict[str, Any]:
    """The lockfile npm is given, as `packages`."""
    return json.loads(read_node(root, folder).lock)["packages"]


def replace_in(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    path.write_text(text.replace(old, new), encoding="utf-8")


# ---- the real projects -----------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("manager, fixture, lock", MANAGERS)
def test_a_real_workspaces_project_is_read(tmp_path: Path, manager: str, fixture: Path, lock: str):
    project(tmp_path, fixture)
    found = read_node(tmp_path, "")
    assert [(w.name, w.path) for w in found.workspaces] == [("@demo/a", "packages/a"), ("b", "packages/b"), ("c", "packages/c")]
    assert found.manager == manager and found.base == "" and found.packages == 4
    listed = ("pnpm-workspace.yaml",) if manager == "pnpm" else ()  # the file that says which folders are workspaces is one of the files read, just before the lockfile (which is last)
    assert found.files == ("package.json", "packages/a/package.json", "packages/b/package.json", "packages/c/package.json", *listed, lock)


@pytest.mark.parametrize("manager, fixture, lock", MANAGERS)
def test_the_tree_laid_out_from_the_lockfile_is_the_tree_npm_wrote_for_the_same_project(tmp_path: Path, manager: str, fixture: Path, lock: str):
    real_root, ours_root = tmp_path / "npm", tmp_path / "ours"
    project(real_root, NPM)
    project(ours_root, fixture)
    # the npm fixture's package `c` asks for `@demo/a` at `1.0.0`; the other two ask for `^1.0.0`: make the npm project the same project before comparing what each tool's file says
    edit_json(real_root / "packages" / "c" / "package.json", lambda p: p["dependencies"].update({"@demo/a": "^1.0.0"}))
    edit_lock(real_root, lambda lock: lock["packages"]["packages/c"]["dependencies"].update({"@demo/a": "^1.0.0"}))
    real, ours = lock_of(real_root), lock_of(ours_root)
    assert sorted(ours) == sorted(real)

    def plain(key: str, entry: dict[str, Any]) -> dict[str, Any]:
        """npm leaves `name` out of a workspace folder's entry when it is the folder's own name (`packages/b`); this program always writes it, which npm reads the same."""
        return {k: v for k, v in entry.items() if not (k == "name" and v == key.rsplit("/", 1)[-1])}

    for key, entry in real.items():
        if key.startswith("node_modules/") and not entry.get("link") or "/node_modules/" in key:
            assert {k: ours[key].get(k) for k in ("version", "integrity")} == {k: entry.get(k) for k in ("version", "integrity")}, key
            assert ours[key]["resolved"] == entry["resolved"], key  # the registry's standard address, whatever address the other tool's file used
        else:
            assert plain(key, ours[key]) == plain(key, entry), key  # the project's own entry, every workspace folder and every link are npm's


@pytest.mark.parametrize("manager, fixture, lock", MANAGERS)
def test_what_npm_is_given_says_the_workspaces_whichever_file_the_list_was_read_from(tmp_path: Path, manager: str, fixture: Path, lock: str):
    project(tmp_path, fixture)
    found = read_node(tmp_path, "")
    assert json.loads(found.package_json)["workspaces"] == ["packages/*"]
    assert json.loads(found.lock)["packages"][""]["workspaces"] == ["packages/*"]  # npm compares the two, so they are written the same way


def test_a_pnpm_project_keeps_its_own_package_json_without_workspaces_and_npm_is_given_the_list(tmp_path: Path):
    project(tmp_path, PNPM)
    assert "workspaces" not in json.loads((tmp_path / "package.json").read_text(encoding="utf-8"))
    assert json.loads(read_node(tmp_path, "").package_json)["workspaces"] == ["packages/*"]


@pytest.mark.parametrize("manager, fixture, lock", MANAGERS)
def test_every_folder_of_the_project_gets_the_same_install(tmp_path: Path, manager: str, fixture: Path, lock: str):
    project(tmp_path, fixture)
    root, inner = read_node(tmp_path, ""), read_node(tmp_path, "packages/c")
    assert (root.package_json, root.lock, root.workspaces, root.base, root.files) == (inner.package_json, inner.lock, inner.workspaces, inner.base, inner.files)


def test_a_workspace_folder_is_refused_with_the_reason_the_list_above_it_cannot_be_read_not_with_untrue_ones(tmp_path: Path):
    """Found by the independent review: with a list in `pnpm-workspace.yaml` that cannot be read (then `!packages/c`, which slice BS made readable; now a brace set) the ROOT said why, but picking `packages/a` was read as a project of its own and answered "package-lock.json does not exist"
    and "not a plain version range", which are not what is wrong with the project. A folder that has no lockfile of its own and sits below a list that cannot be read is told the list's reason."""
    target = project(tmp_path, PNPM)
    (target / "pnpm-workspace.yaml").write_text('packages:\n  - "packages/*"\n  - "packages/{a,b}"\n', encoding="utf-8")
    from_root = refusal(tmp_path)
    for folder in ("packages/a", "packages/b"):
        said = refusal(tmp_path, folder)
        assert "pnpm-workspace.yaml" in said and "not a plain folder" in said, said
        assert "package-lock.json" not in said and "plain version range" not in said, said
        assert said.endswith(from_root)  # what is wrong is the one thing the root says, after one sentence of context
        assert "packages/c" not in said  # no folder of the project is named


def test_a_workspace_folder_below_a_yarn_list_with_nohoist_is_told_that_reason(tmp_path: Path):
    target = project(tmp_path, YARN)
    edit_json(target / "package.json", lambda p: p.update(workspaces={"packages": ["packages/*"], "nohoist": ["**/ms"]}))
    said = refusal(tmp_path, "packages/b")
    assert "nohoist" in said and "package-lock.json" not in said and "yarn.lock" not in said.split("nohoist")[0]


def test_the_nearest_list_that_cannot_be_read_is_the_one_whose_reason_is_given(tmp_path: Path):
    """Two lists above the folder cannot be read, for different reasons: the pnpm list at the top of the project ('not a plain folder') and a Yarn list in `inner` ('nohoist'). The folder sits below
    both, so the closer one is what the person should fix first, and the farther one's reason is not given (a break that kept the farthest one was not caught by the tests of the first review fix)."""
    project(tmp_path, PNPM)
    (tmp_path / "pnpm-workspace.yaml").write_text('packages:\n  - "packages/{a,b}"\n', encoding="utf-8")
    inner = project(tmp_path, YARN, "inner")
    edit_json(inner / "package.json", lambda p: p.update(workspaces={"packages": ["packages/*"], "nohoist": ["**/ms"]}))
    said = refusal(tmp_path, "inner/packages/b")
    assert "nohoist" in said, said
    assert "not a plain folder" not in said, said


def test_a_folder_with_a_lockfile_of_its_own_is_still_read_on_its_own_whatever_the_list_above_says(tmp_path: Path):
    """The early refusal is only for a folder that has NO lockfile of its own: one that has can be installed on its own, so a list it may not even be named by does not decide it."""
    target = project(tmp_path, PNPM)
    (target / "pnpm-workspace.yaml").write_text('packages:\n  - "!packages/c"\n', encoding="utf-8")
    project(tmp_path, NPM, "tools/own")
    found = read_node(tmp_path, "tools/own")
    assert found.base == "tools/own" and found.manager == "npm"


def test_a_folder_that_no_list_names_and_that_has_no_lockfile_keeps_its_old_refusal(tmp_path: Path):
    project(tmp_path, PNPM)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "package.json").write_text('{"name": "docs"}', encoding="utf-8")
    said = refusal(tmp_path, "docs")
    assert "package-lock.json" in said and "pnpm-workspace.yaml" not in said  # the list above is readable and does not name it: the old answer is the true one


RESOLUTIONS = FIXTURES / "yarn1-resolutions-sibling"  # written by REAL Yarn 1.22.22: a workspace `is-number` 6.0.0, a sibling that asks `^6.0.0`, and `resolutions: {"is-number": "7.0.0"}`


def test_real_yarn_used_the_registry_package_for_a_request_a_resolution_names_so_the_project_is_refused():
    """Found by the independent review (suspected) and then shown with real Yarn: `resolutions` are applied BEFORE a workspace is linked, so Yarn installed `is-number` 7.0.0 from the registry although
    the workspace of that name satisfies `^6.0.0`. The lockfile says so (`is-number@7.0.0`), and a reader that linked the workspace would write a lockfile that installs something else."""
    assert "is-number@7.0.0:" in (RESOLUTIONS / "yarn.lock").read_text(encoding="utf-8")  # the fact, in the file the real tool wrote
    assert "is-number@^6.0.0" not in (RESOLUTIONS / "yarn.lock").read_text(encoding="utf-8")


def test_a_resolution_that_names_a_workspace_package_is_refused_in_words(tmp_path: Path):
    project(tmp_path, RESOLUTIONS)
    said = refusal(tmp_path)
    assert "resolutions" in said and "workspace package" in said and "yarn.lock" in said
    assert "is-number" not in said  # the name is the project's, and the sentence needs none


@pytest.mark.parametrize("key", ["is-number", "**/is-number", "b/is-number", "is-number@^6.0.0", "**/is-number/**"])
def test_every_way_a_resolution_can_name_a_workspace_is_refused(tmp_path: Path, key: str):
    target = project(tmp_path, RESOLUTIONS)
    edit_json(target / "package.json", lambda p: p.update(resolutions={key: "7.0.0"}))
    assert "resolutions" in refusal(tmp_path)


@pytest.mark.parametrize("key", ["b", "@demo/a", "@demo/a@^1.0.0", "**/@demo/a", "c/**/b", "x/@demo/a/**"])
def test_a_resolution_names_a_workspace_by_its_scope_and_name_exactly(tmp_path: Path, key: str):
    target = project(tmp_path, YARN)
    edit_json(target / "package.json", lambda p: p.update(resolutions={key: "1.0.0"}))
    assert "resolutions" in refusal(tmp_path)


@pytest.mark.parametrize("key", ["is-number", "**/is-number", "ab", "**/bb/**", "@demo/ab", "@other/a", "@demo", "demo/a", "a@1.0.0", "x@b"])
def test_a_resolution_that_only_looks_like_a_workspace_name_is_not_one(tmp_path: Path, key: str):
    """`b` is in `is-number` and `@demo/a` is in `@demo/ab`, but a name is compared whole: refusing these would refuse projects for nothing."""
    target = project(tmp_path, YARN)
    edit_json(target / "package.json", lambda p: p.update(resolutions={key: "1.0.0"}))
    assert read_node(tmp_path, "").manager == "yarn"


def test_a_resolution_for_some_other_package_is_still_what_it_was(tmp_path: Path):
    """`resolutions` that name no workspace package are already in the lockfile, which is used as it is (docs/yarn-pnpm.md): not refused."""
    target = project(tmp_path, YARN)
    edit_json(target / "package.json", lambda p: p.update(resolutions={"ms": "2.0.0", "**/is-number": "6.0.0"}))
    assert read_node(tmp_path, "").manager == "yarn"


@pytest.mark.parametrize("manager, fixture, lock", MANAGERS)
def test_a_workspace_package_inside_the_folder_of_another_is_refused_in_words(tmp_path: Path, manager: str, fixture: Path, lock: str):
    """Found by the independent review: `packages/*` and `packages/a/sub` are both workspaces, `a` needs `ms` at a version that is nested below it, and `sub` asks for the top one. Node would find `a`'s
    copy from `sub` (it walks up through `packages/a/node_modules`), the layout does not put a workspace below another's, and real npm refuses the lockfile written. Refused here, before any install."""
    target = project(tmp_path, fixture)
    sub = target / "packages" / "a" / "sub"
    sub.mkdir()
    (sub / "package.json").write_text('{"name": "sub", "version": "1.0.0"}', encoding="utf-8")
    if manager == "pnpm":
        (target / "pnpm-workspace.yaml").write_text("packages:\n  - 'packages/*'\n  - 'packages/a/sub'\n", encoding="utf-8")
    else:
        edit_json(target / "package.json", lambda p: p.update(workspaces=["packages/*", "packages/a/sub"]))
    said = refusal(tmp_path)
    assert "inside the folder of another workspace package" in said
    assert "sub" not in said.replace("workspace", "")  # no folder of the project is named


def test_a_nested_workspace_package_is_found_even_when_another_folder_sorts_between_the_two(tmp_path: Path):
    """`packages/a`, `packages/a-b` and `packages/a/x`: after sorting, `a-b` sits between the outer and the inner folder, so comparing neighbours would miss it."""
    target = project(tmp_path, YARN)
    (target / "packages" / "a-b").mkdir()
    (target / "packages" / "a-b" / "package.json").write_text('{"name": "ab", "version": "1.0.0"}', encoding="utf-8")
    (target / "packages" / "a" / "x").mkdir()
    (target / "packages" / "a" / "x" / "package.json").write_text('{"name": "x", "version": "1.0.0"}', encoding="utf-8")
    edit_json(target / "package.json", lambda p: p.update(workspaces=["packages/a", "packages/a-b", "packages/a/x"]))
    assert "inside the folder of another workspace package" in refusal(tmp_path)


@pytest.mark.parametrize(
    "folders, nested",
    [
        (["packages/a", "packages/a/sub"], True),
        (["packages/a/sub", "packages/a"], True),  # the order the folders are given in does not matter
        (["packages/a", "packages/a-b"], False),  # a name that only STARTS the same is a different folder
        (["packages/a", "packages/ab", "packages/a.b", "packages/a_b"], False),
        (["packages/a", "packages/a-b", "packages/a/sub"], True),
        (["packages/a"], False),
        ([], False),
    ],
)
def test_a_folder_is_below_another_only_when_the_other_is_a_whole_folder_of_its_path(folders: list[str], nested: bool):
    from skillforge.conductor import deps

    assert deps._nested(folders) is nested


def test_two_workspace_folders_whose_names_only_start_the_same_are_not_nested(tmp_path: Path):
    """`packages/a` and `packages/a-b` are two folders side by side: the project is read, not refused as nested."""
    target = project(tmp_path, YARN)
    (target / "packages" / "a-b").mkdir()
    (target / "packages" / "a-b" / "package.json").write_text('{"name": "ab", "version": "1.0.0"}', encoding="utf-8")
    found = read_node(tmp_path, "")
    assert [w.path for w in found.workspaces] == ["packages/a", "packages/a-b", "packages/b", "packages/c"]


def test_an_npm_project_with_a_workspace_inside_another_is_not_refused_for_it(tmp_path: Path):
    """The nesting refusal is for a Yarn or pnpm lockfile, whose npm lockfile THIS program writes (and real npm refuses what it writes for a nested one). An npm project's own lockfile was written by npm
    itself, which handles the nesting: the project is read as it was before this slice (the lockfile checks are the same)."""
    target = project(tmp_path, NPM)
    sub = target / "packages" / "a" / "sub"
    sub.mkdir()
    (sub / "package.json").write_text('{"name": "sub", "version": "1.0.0"}', encoding="utf-8")
    edit_json(target / "package.json", lambda p: p.update(workspaces=["packages/*", "packages/a/sub"]))

    def lock(data: dict[str, Any]) -> None:
        data["packages"][""]["workspaces"] = ["packages/*", "packages/a/sub"]
        data["packages"]["packages/a/sub"] = {"name": "sub", "version": "1.0.0"}
        data["packages"]["node_modules/sub"] = {"resolved": "packages/a/sub", "link": True}

    edit_lock(target, lock)
    found = read_node(tmp_path, "")
    assert found.manager == "npm" and [w.path for w in found.workspaces] == ["packages/a", "packages/a/sub", "packages/b", "packages/c"]


def test_a_nested_folder_that_holds_no_package_is_not_a_workspace_package(tmp_path: Path):
    """Only a folder the list MATCHES and that holds a package.json is a workspace package: a plain folder below one (or a `node_modules`) is not a second one, and nothing is refused for it."""
    target = project(tmp_path, YARN)
    (target / "packages" / "a" / "src").mkdir()
    assert [w.path for w in read_node(tmp_path, "").workspaces] == ["packages/a", "packages/b", "packages/c"]


@pytest.mark.parametrize("manager, fixture, lock", MANAGERS)
def test_a_workspaces_project_inside_the_project_is_found_from_its_own_root(tmp_path: Path, manager: str, fixture: Path, lock: str):
    project(tmp_path, fixture, "frontend")
    found = read_node(tmp_path, "frontend/packages/b")
    assert found.base == "frontend" and found.files[0] == "frontend/package.json" and found.files[-1] == f"frontend/{lock}"
    assert [w.path for w in found.workspaces] == ["packages/a", "packages/b", "packages/c"]


# ---- pnpm: `workspace:` requests ------------------------------------------------------------------------------------------------------------


def test_a_pnpm_request_for_a_sibling_is_written_for_npm_as_the_plain_range_it_stands_for(tmp_path: Path):
    project(tmp_path, PNPM)
    manifests = {w.name: json.loads(w.manifest) for w in read_node(tmp_path, "").workspaces}
    assert manifests["@demo/a"]["dependencies"] == {"b": "1.0.0", "ms": "2.0.0"}  # `workspace:*` is the version
    assert manifests["c"]["dependencies"] == {"@demo/a": "^1.0.0", "is-odd": "3.0.1"}  # `workspace:^` is `^` and the version
    folder = lock_of(tmp_path)["packages/c"]
    assert folder["dependencies"] == manifests["c"]["dependencies"]  # npm compares the lockfile's entry with the manifest, so they are written the same way


def test_the_project_itself_may_ask_for_a_sibling_in_pnpm_form(tmp_path: Path):
    target = project(tmp_path, PNPM)
    edit_json(target / "package.json", lambda p: p.update(dependencies={"b": "workspace:~"}))
    replace_in(target / "pnpm-lock.yaml", "  .:\n    devDependencies:", "  .:\n    dependencies:\n      b:\n        specifier: workspace:~\n        version: link:packages/b\n    devDependencies:")
    found = read_node(tmp_path, "")
    assert json.loads(found.package_json)["dependencies"] == {"b": "~1.0.0"} and json.loads(found.lock)["packages"][""]["dependencies"] == {"b": "~1.0.0"}
    assert lock_of(tmp_path)["node_modules/b"] == {"resolved": "packages/b", "link": True}


def test_a_peer_request_for_a_sibling_is_written_as_a_plain_range_too(tmp_path: Path):
    target = project(tmp_path, PNPM)
    edit_json(target / "packages" / "c" / "package.json", lambda p: p.update(peerDependencies={"b": "workspace:^"}))
    manifest = json.loads(next(w.manifest for w in read_node(tmp_path, "").workspaces if w.name == "c"))
    assert manifest["peerDependencies"] == {"b": "^1.0.0"}


@pytest.mark.parametrize(
    "spec, change",
    [
        ("workspace:*", "nothing"),  # a name no workspace package has
        ("workspace:^2.0.0", "satisfied"),  # a range the sibling is not in
        ("workspace:*", "version"),  # a sibling with no version to write
        ("workspace:other@*", "alias"),
    ],
)
def test_a_workspace_request_that_cannot_be_written_as_a_plain_range_is_refused_in_words(tmp_path: Path, spec: str, change: str):
    target = project(tmp_path, PNPM)
    name = "zzz" if change == "nothing" else "b"
    edit_json(target / "packages" / "a" / "package.json", lambda p: p["dependencies"].update({name: spec}))
    if change == "version":
        edit_json(target / "packages" / "b" / "package.json", lambda p: p.pop("version"))
    said = refusal(tmp_path)
    assert f"'{name}'" in said and "workspace" in said and "packages/a/package.json" in said


@pytest.mark.parametrize("version", ["1.0.0-" + "a" * 60, "latest", "^1.0.0", "1.0", "", 5])
def test_a_sibling_whose_version_is_not_one_a_lockfile_could_have_written_answers_no_request(tmp_path: Path, version: Any):
    """`workspace:*` is written as the sibling's exact version, so a sibling with none that a request can be written with (a tag, a range, a 60-character prerelease the lockfile readers would refuse) is refused in words."""
    target = project(tmp_path, PNPM)
    edit_json(target / "packages" / "b" / "package.json", lambda p: p.update(version=version))
    said = refusal(tmp_path)
    assert "'b'" in said and "workspace" in said and "packages/a/package.json" in said


def test_a_manifest_full_of_bad_requests_does_not_fill_the_list_of_problems(tmp_path: Path):
    """Found by the independent review: 20 manifests of 950 KB each, full of `workspace:*` requests for names nobody has, took 8 seconds and 278 MB, because every request added a problem to the list. The
    refusal shows ten of them and counts the rest, so the list is bounded and the scan of a manifest stops once it is full (the npm path had the same cost before this slice)."""
    from skillforge.conductor import deps

    cap = deps.MAX_PROBLEMS
    assert 10 < cap <= 1_000  # more than a refusal shows, and few enough to be cheap: a bound of "twenty million" is no bound (the checks below compare with it, so it is pinned on its own)
    hostile ={"name": "w", "version": "1.0.0", "dependencies": {f"missing{i}": "workspace:*" for i in range(5_000)}}
    problems: list[str] = []
    deps._translated(hostile, {}, "'w'", problems)
    assert 1 <= len(problems) <= cap
    problems = []
    deps._check_requests("'w'", {"dependencies": {f"p{i}": "git+https://x/y.git" for i in range(5_000)}}, problems)
    assert 1 <= len(problems) <= cap
    full = ["x"] * cap  # a list that is already full: nothing more is added and nothing is scanned
    deps._translated(hostile, {}, "'w'", full)
    deps._check_requests("'w'", {"dependencies": {"p": "git+https://x/y.git"}}, full)
    assert len(full) == cap
    target = project(tmp_path, PNPM)
    edit_json(target / "packages" / "a" / "package.json", lambda p: p["dependencies"].update({f"missing{i}": "workspace:*" for i in range(5_000)}))
    said = refusal(tmp_path)
    assert said.count("|") <= 10  # ten reasons and the line that counts the rest


def test_a_workspace_request_by_a_name_that_is_not_a_plain_name_is_refused_without_repeating_it(tmp_path: Path):
    target = project(tmp_path, PNPM)
    edit_json(target / "packages" / "a" / "package.json", lambda p: p["dependencies"].update({"SECRETNAME7K z": "workspace:*"}))
    assert "SECRETNAME7K" not in refusal(tmp_path)


@pytest.mark.parametrize("manager, fixture, lock", [("npm", NPM, "package-lock.json"), ("yarn", YARN, "yarn.lock")])
def test_a_workspace_request_is_only_pnpms_and_is_refused_for_the_others(tmp_path: Path, manager: str, fixture: Path, lock: str):
    target = project(tmp_path, fixture)
    edit_json(target / "packages" / "a" / "package.json", lambda p: p["dependencies"].update(b="workspace:*"))
    assert "not a plain version range" in refusal(tmp_path)


def test_a_workspace_request_the_lockfile_resolved_from_the_registry_is_refused(tmp_path: Path):
    target = project(tmp_path, PNPM)
    replace_in(target / "pnpm-lock.yaml", "        specifier: workspace:*\n        version: link:../b", "        specifier: workspace:*\n        version: 2.1.3")
    assert "workspace" in refusal(tmp_path) and "registry" in refusal(tmp_path)


# ---- where the list of folders is read from --------------------------------------------------------------------------------------------------


def test_pnpm_reads_the_list_from_its_own_file_and_ignores_the_workspaces_of_package_json(tmp_path: Path):
    target = project(tmp_path, PNPM)
    edit_json(target / "package.json", lambda p: p.update(workspaces=["apps/*"]))
    found = read_node(tmp_path, "")
    assert [w.path for w in found.workspaces] == ["packages/a", "packages/b", "packages/c"]
    assert json.loads(found.package_json)["workspaces"] == ["packages/*"]  # the file's, never the ignored one


def test_pnpm_without_its_workspace_file_has_no_workspaces_whatever_package_json_says(tmp_path: Path):
    target = project(tmp_path, PNPM)
    (target / "pnpm-workspace.yaml").unlink()
    edit_json(target / "package.json", lambda p: p.update(workspaces=["packages/*"]))
    said = refusal(tmp_path)  # the lockfile has an importer for each folder, which the project does not list as workspaces
    assert "workspace" in said and "pnpm-lock.yaml" in said


def test_yarn_reads_the_list_from_package_json_and_not_from_a_pnpm_file(tmp_path: Path):
    project(tmp_path, YARN)
    write(tmp_path, "pnpm-workspace.yaml", 'packages:\n  - "apps/*"\n')
    found = read_node(tmp_path, "")
    assert [w.path for w in found.workspaces] == ["packages/a", "packages/b", "packages/c"]
    assert "pnpm-workspace.yaml" not in found.files  # Yarn never read it, so it is not a file that was read


def test_yarns_object_form_of_the_list_is_read(tmp_path: Path):
    target = project(tmp_path, YARN)
    edit_json(target / "package.json", lambda p: p.update(workspaces={"packages": ["packages/*"]}))
    assert [w.path for w in read_node(tmp_path, "").workspaces] == ["packages/a", "packages/b", "packages/c"]
    assert json.loads(read_node(tmp_path, "").package_json)["workspaces"] == ["packages/*"]  # npm is given the plain list


def test_yarns_nohoist_cannot_be_reproduced_and_is_refused(tmp_path: Path):
    target = project(tmp_path, YARN)
    edit_json(target / "package.json", lambda p: p.update(workspaces={"packages": ["packages/*"], "nohoist": ["**/x"]}))
    assert "nohoist" in refusal(tmp_path)


def test_the_object_form_is_yarns_and_npm_refuses_it_as_before(tmp_path: Path):
    target = project(tmp_path, NPM)
    edit_json(target / "package.json", lambda p: p.update(workspaces={"packages": ["packages/*"]}))
    assert "object" in refusal(tmp_path)


@pytest.mark.parametrize(
    "text, words",
    [
        ("packages:\n  - &x 'packages/*'\n", "pnpm-workspace.yaml' line 2"),  # an anchor
        ("packages:\n  - 'packages/*'\n  - 'packages/{a,b}'\n", "Entry 2 of 'packages' in 'pnpm-workspace.yaml'"),  # a brace set
        ("packages:\n  - 'packages/*'\n  - '!packages/c'\n  - 'tools/*'\n", "Entry 3 of 'packages' in 'pnpm-workspace.yaml'"),  # an inclusion after an exclusion
        ("packages:\n  - '!packages/c'\n", "only entries that start with '!'"),
        ("catalog:\n  ms: 2.0.0\n", "has no 'packages' list"),  # no list at all
        ("packages: []\n", "lists no folder"),
    ],
)
def test_a_list_pnpm_cannot_be_read_is_refused_in_words(tmp_path: Path, text: str, words: str):
    target = project(tmp_path, PNPM)
    (target / "pnpm-workspace.yaml").write_text(text, encoding="utf-8")
    assert words in refusal(tmp_path)


def test_a_hostile_pnpm_list_is_refused_without_repeating_a_line_of_it(tmp_path: Path):
    target = project(tmp_path, PNPM)
    (target / "pnpm-workspace.yaml").write_text("packages:\n  - 'packages/*'\n  - &SECRETLINE9K 'x'\n", encoding="utf-8")
    said = refusal(tmp_path)
    assert "pnpm-workspace.yaml' line 3" in said and "SECRETLINE9K" not in said


def test_other_keys_of_the_pnpm_file_are_skipped_without_being_read(tmp_path: Path):
    target = project(tmp_path, PNPM)
    (target / "pnpm-workspace.yaml").write_text("packages:\n  - 'packages/*'\ncatalog:\n  ms: &anchor 2.0.0\nonlyBuiltDependencies:\n  - esbuild\n", encoding="utf-8")
    assert [w.path for w in read_node(tmp_path, "").workspaces] == ["packages/a", "packages/b", "packages/c"]


def test_a_pnpm_file_that_is_too_large_is_refused_before_it_is_read(tmp_path: Path):
    target = project(tmp_path, PNPM)
    (target / "pnpm-workspace.yaml").write_bytes(b"packages:\n  - 'packages/*'\n" + b"# x\n" * 100_000)
    assert "pnpm-workspace.yaml" in refusal(tmp_path)


def test_a_pnpm_file_that_is_a_folder_is_refused_in_words(tmp_path: Path):
    target = project(tmp_path, PNPM)
    (target / "pnpm-workspace.yaml").unlink()
    (target / "pnpm-workspace.yaml").mkdir()
    assert "pnpm-workspace.yaml' is not a file" in refusal(tmp_path)


def test_a_literal_folder_of_the_pnpm_list_that_holds_no_package_is_named_by_that_list_not_by_workspaces(tmp_path: Path):
    target = project(tmp_path, PNPM)
    (target / "nope").mkdir()
    (target / "pnpm-workspace.yaml").write_text("packages:\n  - 'packages/*'\n  - 'nope'\n", encoding="utf-8")
    said = refusal(tmp_path)
    assert "'packages' in 'pnpm-workspace.yaml'" in said and "'workspaces'" not in said


def asked(tmp_path: Path, patterns: tuple[str, ...], label: str = "'THE LIST'") -> str:
    with pytest.raises(WorkspaceRefused) as caught:
        expand(tmp_path, "", patterns, label=label)
    return caught.value.reasons[0]


def test_expand_names_the_list_it_was_given_in_every_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "package.json").write_text("{}", encoding="utf-8")
    (tmp_path / "bad name").mkdir()
    (tmp_path / "bad name" / "package.json").write_text("{}", encoding="utf-8")
    (tmp_path / "empty").mkdir()
    said = {
        "a folder that is not there": asked(tmp_path, ("nope",)),
        "a pattern that matches nothing": asked(tmp_path, ("empty/*",)),
        "a name that is not plain": asked(tmp_path, ("*",)),
    }
    monkeypatch.setattr("skillforge.conductor.workspaces.MAX_LISTED", 1)
    said["a folder with too many entries"] = asked(tmp_path, ("*",))
    monkeypatch.setattr("skillforge.conductor.workspaces.MAX_LISTED", 2_000)
    monkeypatch.setattr("skillforge.conductor.workspaces.MAX_LISTED_TOTAL", 1)
    said["too many entries in all"] = asked(tmp_path, ("*",))
    monkeypatch.undo()

    def broken(_path: object) -> object:
        raise OSError("no")

    monkeypatch.setattr("skillforge.conductor.workspaces.os.scandir", broken)
    said["a folder that cannot be read"] = asked(tmp_path, ("*",))
    for what, reason in said.items():
        assert "'THE LIST'" in reason and "'workspaces'" not in reason, what


def test_expand_still_calls_the_list_workspaces_when_it_is_not_told_otherwise(tmp_path: Path):
    with pytest.raises(WorkspaceRefused) as caught:
        expand(tmp_path, "", ("nope",))
    assert "'workspaces'" in caught.value.reasons[0]


# ---- the lockfile has to agree ---------------------------------------------------------------------------------------------------------------


def test_a_yarn_lockfile_that_does_not_list_what_a_workspace_asks_for_is_refused(tmp_path: Path):
    target = project(tmp_path, YARN)
    edit_json(target / "packages" / "b" / "package.json", lambda p: p["dependencies"].update(ms="9.9.9"))
    said = refusal(tmp_path)
    assert "yarn.lock" in said and "does not list" in said


def test_a_pnpm_lockfile_with_an_importer_the_project_does_not_have_is_refused(tmp_path: Path):
    target = project(tmp_path, PNPM)
    (target / "pnpm-workspace.yaml").write_text("packages:\n  - 'packages/a'\n  - 'packages/b'\n", encoding="utf-8")  # the lockfile still has an importer for packages/c
    said = refusal(tmp_path)
    assert "workspace" in said and "pnpm-lock.yaml" in said and "packages/c" not in said


def test_a_pnpm_specifier_that_differs_from_the_package_json_is_refused_as_out_of_step(tmp_path: Path):
    target = project(tmp_path, PNPM)
    edit_json(target / "packages" / "c" / "package.json", lambda p: p["dependencies"].update({"@demo/a": "workspace:*"}))
    assert "out of step" in refusal(tmp_path)


def test_both_other_lockfiles_are_still_unclear_for_a_workspaces_project(tmp_path: Path):
    project(tmp_path, PNPM)
    shutil.copy(YARN / "yarn.lock", tmp_path / "yarn.lock")
    assert "not clear which package manager" in refusal(tmp_path)


# ---- which files decide what is installed ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["pnpm-workspace.yaml", "frontend/pnpm-workspace.yaml", "PNPM-Workspace.YAML"])
def test_the_pnpm_workspace_file_is_a_file_that_decides_what_is_installed(path: str):
    assert edits_dependencies([path]) == [path]


@pytest.mark.parametrize("manager, fixture, lock", MANAGERS)
def test_a_change_to_a_workspace_manifest_is_a_change_to_what_is_installed(tmp_path: Path, manager: str, fixture: Path, lock: str):
    project(tmp_path, fixture)
    found = read_node(tmp_path, "")
    assert edits_dependencies(["packages/b/package.json", "src/x.js"], found.files) == ["packages/b/package.json"]
    assert edits_dependencies(["pnpm-workspace.yaml"], found.files) == ["pnpm-workspace.yaml"]
