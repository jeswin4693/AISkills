"""Slice BR, task 5: the pnpm reader for a project with workspaces (`conductor/lock_pnpm.py`, docs/yarn-pnpm-workspaces.md).

The fixture is the file REAL pnpm 9.15.9 wrote for a root and three packages (pnpm 10.12.1 wrote the same bytes): one entry under `importers:` per folder, each with its own requests, and a sibling
written as `specifier: workspace:*` with `version: link:../b`. These tests hold what is read from it, and a long table of what is refused: the folders under `importers:` must be exactly the
project's workspace packages, a link must go to one of them under its own name, and the specifier in the file must be the one in the package's own package.json.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from skillforge.conductor.lock_convert import ConvertError, Edge, Graph, Member, layout, link_key
from skillforge.conductor.lock_pnpm import read_pnpm

FIXTURE = Path(__file__).parent / "fixtures" / "lockfiles" / "pnpm9-workspaces"
SHA512 = "sha512-" + "A" * 86 + "=="
HEAD = "lockfileVersion: '9.0'\n\nsettings:\n  autoInstallPeers: true\n  excludeLinksFromLockfile: false\n\nimporters:\n\n"
TAIL = f"\npackages:\n\n  ms@2.0.0:\n    resolution: {{integrity: {SHA512}}}\n\n  ms@2.1.3:\n    resolution: {{integrity: {SHA512}}}\n\nsnapshots:\n\n  ms@2.0.0: {{}}\n\n  ms@2.1.3: {{}}\n"


def member(path: str, name: str, version: str | None = "1.0.0", **lists: dict[str, str]) -> Member:
    manifest: dict[str, Any] = {"name": name, **({"version": version} if version else {}), **lists}
    return Member(path, name, version or "", manifest)


def scalar(text: str) -> str:
    """A value the way pnpm writes it: quoted when plain YAML would read it as something else (`*` is an alias, a trailing colon a mapping key)."""
    if text == "" or text[0] in "&*!|>%@`{[,]}#'\"" or ": " in text or " #" in text or text.endswith(":"):
        return "'" + text.replace("'", "''") + "'"
    return text


def importer(path: str, **fields: dict[str, tuple[str, str]]) -> str:
    """One entry of `importers:` as pnpm writes it: `fields` is {"dependencies": {name: (specifier, version)}}."""
    if not any(fields.values()):
        return f"  {path}: {{}}\n\n"
    out = f"  {path}:\n"
    for field, entries in fields.items():
        if not entries:
            continue
        out += f"    {field}:\n"
        for name, (specifier, version) in entries.items():
            out += f"      {name if not name.startswith('@') else repr(name)}:\n        specifier: {scalar(specifier)}\n        version: {scalar(version)}\n"
    return out + "\n"


def doc(*importers: str) -> bytes:
    return (HEAD + "".join(importers) + TAIL).encode("utf-8")


def real() -> tuple[bytes, dict[str, Any], list[Member]]:
    root = json.loads((FIXTURE / "package.json").read_text(encoding="utf-8"))
    members = []
    for folder in sorted((FIXTURE / "packages").iterdir()):
        manifest = json.loads((folder / "package.json").read_text(encoding="utf-8"))
        members.append(Member(f"packages/{folder.name}", manifest["name"], manifest["version"], manifest))
    return (FIXTURE / "pnpm-lock.yaml").read_bytes(), root, members


def refused(data: bytes, root: dict[str, Any], members: list[Member]) -> str:
    with pytest.raises(ConvertError) as caught:
        read_pnpm(data, root, members)
    return str(caught.value)


def edges(graph: Graph, path: str) -> dict[str, tuple[str, str]]:
    imp = next(i for i in graph.importers if i.path == path)
    return {e.name: (e.key, e.spec) for e in imp.edges}


# ---- the real project ------------------------------------------------------------------------------------------------------------------------


def test_a_real_pnpm_workspaces_file_is_read_with_the_links_as_links_and_the_rest_from_the_file():
    data, root, members = real()
    graph = read_pnpm(data, root, members)
    assert sorted(graph.packages) == ["is-number@6.0.0", "is-odd@3.0.1", "ms@2.0.0", "ms@2.1.3"]
    assert [(e.name, e.key, e.spec) for e in graph.root] == [("ms", "ms@2.0.0", "2.0.0")]
    assert edges(graph, "packages/a") == {"b": (link_key("packages/b"), "1.0.0"), "ms": ("ms@2.0.0", "2.0.0")}  # `workspace:*` is written for npm as the version it stands for
    assert edges(graph, "packages/b") == {"ms": ("ms@2.1.3", "2.1.3")}
    assert edges(graph, "packages/c") == {"@demo/a": (link_key("packages/a"), "^1.0.0"), "is-odd": ("is-odd@3.0.1", "3.0.1")}  # `workspace:^` is `^` and the version
    assert [i.name for i in graph.importers] == ["@demo/a", "b", "c"]


def test_the_same_lockfile_laid_out_is_what_npm_wrote_for_the_same_project():
    """The tree npm made for the same three packages (slice BQ's fixture): the project's ms@2.0.0 at the top, b's own ms@2.1.3 below b, and a link for every workspace."""
    data, root, members = real()
    tree = layout(read_pnpm(data, root, members))
    assert tree["node_modules/ms"]["version"] == "2.0.0" and tree["packages/b/node_modules/ms"]["version"] == "2.1.3"
    assert {k: v for k, v in tree.items() if v.get("link")} == {
        "node_modules/@demo/a": {"resolved": "packages/a", "link": True},
        "node_modules/b": {"resolved": "packages/b", "link": True},
        "node_modules/c": {"resolved": "packages/c", "link": True},
    }
    assert tree["packages/a"] == {} and tree["packages/b"] == {} and tree["packages/c"] == {}  # the folder entries are written from the manifests by the caller, not made up here


def test_a_project_without_members_is_read_as_it_was_before():
    graph = read_pnpm(doc(importer(".")), {}, ())
    assert graph.importers == () and graph.root == ()


# ---- the importers are the workspaces --------------------------------------------------------------------------------------------------------


def test_a_folder_under_importers_that_is_not_a_workspace_of_the_project_is_refused_without_naming_it():
    said = refused(doc(importer("."), importer("SECRETFOLDER5K/x")), {}, [])
    assert "workspace" in said and "SECRETFOLDER5K" not in said


def test_a_workspace_the_lockfile_has_no_importer_for_is_refused():
    said = refused(doc(importer(".")), {}, [member("packages/a", "a")])
    assert "workspace" in said and "packages/a" not in said


def test_an_importer_for_a_folder_the_project_does_not_list_is_refused_even_beside_the_ones_it_does():
    said = refused(doc(importer("."), importer("packages/a"), importer("packages/zzz")), {}, [member("packages/a", "a")])
    assert "workspace" in said


def test_the_importer_of_the_project_itself_is_still_needed():
    assert "no importer for the project itself" in refused(doc(importer("packages/a")), {}, [member("packages/a", "a")])


def test_a_workspace_package_that_is_the_project_itself_or_two_in_one_folder_is_refused():
    """The caller (`deps`) never offers either, but the reader does not rely on that: a member at `.` would be read twice (as the project and as a package), and two in one folder share one importer."""
    assert "the project itself" in refused(doc(importer(".")), {}, [member(".", "a")])
    assert "one folder" in refused(doc(importer("."), importer("packages/a")), {}, [member("packages/a", "a"), member("packages/a", "b")])


def test_a_link_between_packages_deep_in_the_tree_is_read_however_long_its_path_is():
    """pnpm writes the SHORTEST relative path, which for two packages four folders deep with long names is over 300 characters. The one rule is that the text equals that path for a real member."""
    x, y = "/".join(c * 90 for c in "wxyz"), "/".join(c * 90 for c in "abcd")
    relative = "../../../../" + y
    assert len(relative) > 300
    data = doc(importer("."), importer(x, dependencies={"y": ("workspace:*", f"link:{relative}")}), importer(y))
    graph = read_pnpm(data, {}, [member(x, "x", dependencies={"y": "workspace:*"}), member(y, "y")])
    assert edges(graph, x) == {"y": (link_key(y), "1.0.0")}


@pytest.mark.parametrize("path", ["..", "../x", "/abs", "packages//a", "packages/a/", "./packages/a", "packages\\a"])
def test_a_folder_spelled_any_other_way_is_not_the_workspace(path: str):
    with pytest.raises(ConvertError):
        read_pnpm(doc(importer("."), f"  '{path}': {{}}\n\n"), {}, [member("packages/a", "a")])


def test_an_importer_that_is_not_a_mapping_is_refused_for_a_workspace_too():
    text = (HEAD + importer(".") + "  packages/a: x\n" + TAIL).encode("utf-8")
    assert "workspace package that is not a mapping" in refused(text, {}, [member("packages/a", "a")])


def test_injected_packages_in_any_importer_are_refused():
    text = (HEAD + importer(".") + "  packages/a:\n    dependenciesMeta:\n      b:\n        injected: true\n\n" + TAIL).encode("utf-8")
    assert "dependenciesMeta" in refused(text, {}, [member("packages/a", "a")])


# ---- links and specifiers --------------------------------------------------------------------------------------------------------------------


def link_doc(spec: str, version: str, *, path: str = "packages/a", extra: str = "") -> bytes:
    return doc(importer("."), importer(path, dependencies={"b": (spec, version)}), importer("packages/b") if path != "packages/b" else "", extra)


@pytest.mark.parametrize(
    "spec, member_version, written",
    [
        ("workspace:*", "1.2.3", "1.2.3"),
        ("workspace:^", "1.2.3", "^1.2.3"),
        ("workspace:~", "1.2.3", "~1.2.3"),
        ("workspace:^1.0.0", "1.2.3", "^1.0.0"),
        ("workspace:1.2.3", "1.2.3", "1.2.3"),
        ("workspace:>=1.0.0 <2.0.0", "1.2.3", ">=1.0.0 <2.0.0"),
        ("^1.0.0", "1.2.3", "^1.0.0"),  # pnpm linked a plain range (`link-workspace-packages`): the workspace has to satisfy it, or npm would go to the registry
        ("*", "5.0.0", "*"),
    ],
)
def test_a_specifier_for_a_sibling_is_written_for_npm_as_the_plain_range_it_stands_for(spec: str, member_version: str, written: str):
    graph = read_pnpm(link_doc(spec, "link:../b"), {}, [member("packages/a", "a", dependencies={"b": spec}), member("packages/b", "b", member_version)])
    assert edges(graph, "packages/a")["b"] == (link_key("packages/b"), written)


@pytest.mark.parametrize(
    "spec, member_version",
    [
        ("workspace:^2.0.0", "1.2.3"),  # the workspace is not in the range
        ("workspace:1.2.4", "1.2.3"),
        ("^2.0.0", "1.2.3"),  # a plain range the workspace does not satisfy
        ("latest", "1.2.3"),
        ("workspace:other@*", "1.2.3"),  # an alias
        ("workspace:../b", "1.2.3"),  # a path
        ("workspace:*", ""),  # no version to write
        ("workspace:latest", "1.2.3"),
        ("workspace:", "1.2.3"),
    ],
)
def test_a_specifier_for_a_sibling_that_cannot_be_written_as_a_plain_range_the_sibling_satisfies_is_refused(spec: str, member_version: str):
    said = refused(link_doc(spec, "link:../b"), {}, [member("packages/a", "a", dependencies={"b": spec}), member("packages/b", "b", member_version or None)])
    assert "workspace" in said and "'b'" in said


def test_a_link_to_a_workspace_is_read():
    graph = read_pnpm(link_doc("workspace:*", "link:../b"), {}, [member("packages/a", "a", dependencies={"b": "workspace:*"}), member("packages/b", "b")])
    assert edges(graph, "packages/a")["b"][0] == link_key("packages/b")


@pytest.mark.parametrize(
    "version",
    [
        "link:../zzz",  # not a workspace
        "link:..",  # the project's root
        "link:../../..",
        "link:/abs/b",
        "link:../b/",
        "link:../../packages/b",  # a way round to a real workspace: pnpm writes the plain one
        "link:./../b",
        "link:..\\b",
        "link:",
        "link:../b c",
        "file:../b",
        "workspace:../b",
        "portal:../b",
    ],
)
def test_a_link_that_is_not_the_plain_relative_path_of_a_workspace_is_refused(version: str):
    with pytest.raises(ConvertError):
        read_pnpm(link_doc("workspace:*", version), {}, [member("packages/a", "a", dependencies={"b": "workspace:*"}), member("packages/b", "b")])


def test_a_link_to_a_workspace_under_a_name_that_is_not_the_workspaces_own_is_refused():
    text = doc(importer("."), importer("packages/a", dependencies={"x": ("workspace:*", "link:../b")}), importer("packages/b"))
    assert "name that is not its own" in refused(text, {}, [member("packages/a", "a", dependencies={"x": "workspace:*"}), member("packages/b", "b")])


def test_a_sibling_that_pnpm_resolved_from_the_registry_although_package_json_says_workspace_is_refused():
    text = doc(importer("."), importer("packages/a", dependencies={"ms": ("workspace:*", "2.0.0")}))
    assert "workspace" in refused(text, {}, [member("packages/a", "a", dependencies={"ms": "workspace:*"})])


def test_the_specifier_in_the_file_must_be_the_one_in_the_package_json():
    one = refused(link_doc("workspace:^", "link:../b"), {}, [member("packages/a", "a", dependencies={"b": "workspace:*"}), member("packages/b", "b")])
    assert "out of step" in one and "'b'" in one


def test_the_requests_of_the_file_and_of_the_package_json_must_be_the_same_names_for_a_workspace_too():
    data = doc(importer("."), importer("packages/a", dependencies={"ms": ("2.0.0", "2.0.0")}))
    assert "out of step" in refused(data, {}, [member("packages/a", "a", dependencies={"ms": "2.0.0", "other": "1.0.0"})])
    assert "out of step" in refused(data, {}, [member("packages/a", "a")])


def test_the_project_itself_may_ask_for_a_workspace():
    text = doc(importer(".", dependencies={"a": ("workspace:*", "link:packages/a")}), importer("packages/a"))
    graph = read_pnpm(text, {"dependencies": {"a": "workspace:*"}}, [member("packages/a", "a")])
    assert graph.root == (Edge("a", link_key("packages/a"), "1.0.0"),)


def test_a_workspace_may_ask_for_itself():
    text = doc(importer("."), importer("packages/a", dependencies={"a": ("workspace:*", "link:.")}))
    graph = read_pnpm(text, {}, [member("packages/a", "a", dependencies={"a": "workspace:*"})])
    assert edges(graph, "packages/a") == {"a": (link_key("packages/a"), "1.0.0")}


def test_the_three_kinds_of_request_of_a_workspace_are_read_and_the_optional_ones_are_optional():
    text = doc(
        importer("."),
        importer("packages/a", dependencies={"ms": ("2.0.0", "2.0.0")}, devDependencies={"b": ("workspace:*", "link:../b")}, optionalDependencies={"is-odd": ("3.0.1", "3.0.1")}),
        importer("packages/b"),
    ).replace(b"snapshots:", b"  is-odd@3.0.1:\n    resolution: {integrity: " + SHA512.encode() + b"}\n\nsnapshots:\n\n  is-odd@3.0.1: {}\n", 1)
    graph = read_pnpm(text, {}, [member("packages/a", "a", dependencies={"ms": "2.0.0"}, devDependencies={"b": "workspace:*"}, optionalDependencies={"is-odd": "3.0.1"}), member("packages/b", "b")])
    imp = next(i for i in graph.importers if i.path == "packages/a")
    assert sorted(e.name for e in imp.edges) == ["b", "ms"] and [e.name for e in imp.optional_edges] == ["is-odd"]


def test_a_workspace_with_nothing_to_ask_for_is_fine():
    graph = read_pnpm(doc(importer("."), importer("packages/a")), {}, [member("packages/a", "a")])
    assert graph.importers[0].edges == () and graph.importers[0].optional_edges == ()


def test_no_refusal_repeats_what_a_file_held():
    marker = "SECRETMARK8K"
    odd = doc(importer("."), importer("packages/a", dependencies={"b": ("workspace:*", f"link:../{marker}/..\\x")}), importer("packages/b"))
    assert marker not in refused(odd, {}, [member("packages/a", "a", dependencies={"b": "workspace:*"}), member("packages/b", "b")])
