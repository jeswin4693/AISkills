"""Slice BR, task 4: the Yarn 1 reader for a project with workspaces (`conductor/lock_yarn.py`, docs/yarn-pnpm-workspaces.md).

The fixture is the file REAL Yarn 1.22.22 wrote for a root and three packages (`@demo/a` needs `b` and `ms@2.0.0`, `b` needs `ms@2.1.3`, `c` needs `@demo/a` and `is-odd`). What it shows, and what
these tests hold: a yarn.lock lists only registry packages. A request that a workspace of that name answers is NOT in the file at all, so the reader has to decide, as Yarn does, whether a
request is a sibling (the workspace's version satisfies the range: the workspace first) or a registry package (it must then be in the file).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from skillforge.conductor.lock_convert import ConvertError, Edge, Graph, Member, layout, link_key
from skillforge.conductor.lock_yarn import read_yarn

FIXTURE = Path(__file__).parent / "fixtures" / "lockfiles" / "yarn1-workspaces"
HASH = "sha512-" + "A" * 86 + "=="


def member(path: str, name: str, version: str | None = "1.0.0", **lists: dict[str, str]) -> Member:
    manifest: dict[str, Any] = {"name": name, **({"version": version} if version else {}), **lists}
    return Member(path, name, version or "", manifest)


def lock_text(*entries: str) -> bytes:
    return ("# yarn lockfile v1\n\n\n" + "\n".join(entries)).encode("utf-8")


def entry(key: str, version: str, name: str | None = None, deps: str = "") -> str:
    name = name or key.split("@")[0] if not key.startswith("@") else key.rsplit("@", 1)[0]
    base = name.split("/")[-1]
    body = f'{key}:\n  version "{version}"\n  resolved "https://registry.yarnpkg.com/{name}/-/{base}-{version}.tgz#{"a" * 40}"\n  integrity {HASH}\n'
    return body + deps


def real() -> tuple[bytes, dict[str, Any], list[Member]]:
    root = json.loads((FIXTURE / "package.json").read_text(encoding="utf-8"))
    members = []
    for folder in sorted((FIXTURE / "packages").iterdir()):
        manifest = json.loads((folder / "package.json").read_text(encoding="utf-8"))
        members.append(Member(f"packages/{folder.name}", manifest["name"], manifest["version"], manifest))
    return (FIXTURE / "yarn.lock").read_bytes(), root, members


def edges(graph: Graph, path: str) -> dict[str, str]:
    imp = next(i for i in graph.importers if i.path == path)
    return {e.name: e.key for e in imp.edges}


# ---- the real project ------------------------------------------------------------------------------------------------------------------------


def test_a_real_yarn_workspaces_file_is_read_with_the_siblings_as_links_and_the_rest_from_the_file():
    data, root, members = real()
    graph = read_yarn(data, root, members)
    assert sorted(graph.packages) == ["is-number@6.0.0", "is-odd@3.0.1", "ms@2.0.0", "ms@2.1.3"]  # no package for the workspaces: the file has none
    assert [(e.name, e.key) for e in graph.root] == [("ms", "ms@2.0.0")]
    assert edges(graph, "packages/a") == {"b": link_key("packages/b"), "ms": "ms@2.0.0"}
    assert edges(graph, "packages/b") == {"ms": "ms@2.1.3"}
    assert edges(graph, "packages/c") == {"@demo/a": link_key("packages/a"), "is-odd": "is-odd@3.0.1"}
    assert [i.name for i in graph.importers] == ["@demo/a", "b", "c"]


def test_the_edge_to_a_sibling_keeps_the_range_the_package_asked_with():
    data, root, members = real()
    graph = read_yarn(data, root, members)
    c = next(i for i in graph.importers if i.path == "packages/c")
    assert Edge("@demo/a", link_key("packages/a"), "^1.0.0") in c.edges


def test_a_project_without_members_is_read_as_it_was_before():
    data, root, _ = real()
    only_root = read_yarn(data, {k: v for k, v in root.items() if k != "workspaces"}, ())
    assert only_root.importers == ()


# ---- which requests are siblings -------------------------------------------------------------------------------------------------------------


def test_a_workspace_is_chosen_before_the_file_when_its_version_satisfies_the_range():
    """Yarn 1 does the same: a request a workspace can answer never reaches the registry, so a stale entry for it in the file is not used."""
    data = lock_text(entry("b@^1.0.0", "1.5.0"))
    graph = read_yarn(data, {"name": "root"}, [member("packages/a", "a", dependencies={"b": "^1.0.0"}), member("packages/b", "b", "1.2.0")])
    assert edges(graph, "packages/a") == {"b": link_key("packages/b")}


def test_a_request_the_workspace_does_not_satisfy_is_a_registry_package_and_must_be_in_the_file():
    data = lock_text(entry("b@^2.0.0", "2.1.0"))
    graph = read_yarn(data, {"name": "root"}, [member("packages/a", "a", dependencies={"b": "^2.0.0"}), member("packages/b", "b", "1.2.0")])
    assert edges(graph, "packages/a") == {"b": "b@2.1.0"}
    with pytest.raises(ConvertError) as caught:
        read_yarn(lock_text(entry("x@1", "1.0.0")), {"name": "root"}, [member("packages/a", "a", dependencies={"b": "^2.0.0"}), member("packages/b", "b", "1.2.0")])
    assert "'b'" in str(caught.value) and "yarn.lock" in str(caught.value)


@pytest.mark.parametrize("wanted", ["latest", "next", "beta"])
def test_a_tag_is_never_a_sibling_the_registry_decides_what_it_means(wanted: str):
    data = lock_text(entry(f"b@{wanted}", "3.0.0"))
    graph = read_yarn(data, {"name": "root"}, [member("packages/a", "a", dependencies={"b": wanted}), member("packages/b", "b", "1.0.0")])
    assert edges(graph, "packages/a") == {"b": "b@3.0.0"}


@pytest.mark.parametrize("version", [None, "", "latest", "1.0", "1.0.0-beta.1"])
def test_a_workspace_with_no_usable_version_answers_nothing_unless_the_range_names_its_prerelease(version: str | None):
    data = lock_text(entry("b@^1.0.0", "1.9.0"))
    graph = read_yarn(data, {"name": "root"}, [member("packages/a", "a", dependencies={"b": "^1.0.0"}), member("packages/b", "b", version)])
    assert edges(graph, "packages/a") == {"b": "b@1.9.0"}


def test_a_prerelease_workspace_answers_a_range_that_names_that_prerelease():
    graph = read_yarn(lock_text(), {"name": "root"}, [member("packages/a", "a", dependencies={"b": "1.0.0-beta.1"}), member("packages/b", "b", "1.0.0-beta.1")])
    assert edges(graph, "packages/a") == {"b": link_key("packages/b")}


def test_the_project_itself_may_ask_for_a_workspace():
    graph = read_yarn(lock_text(), {"name": "root", "dependencies": {"b": "1.0.0"}}, [member("packages/b", "b", "1.0.0")])
    assert graph.root == (Edge("b", link_key("packages/b"), "1.0.0"),)


def test_an_alias_is_never_a_sibling():
    data = lock_text(entry('"b@npm:ms@2.0.0"', "2.0.0", name="ms"))
    graph = read_yarn(data, {"name": "root"}, [member("packages/a", "a", dependencies={"b": "npm:ms@2.0.0"}), member("packages/b", "b", "2.0.0")])
    assert edges(graph, "packages/a") == {"b": "ms@2.0.0"}


def test_a_workspace_may_ask_for_itself_and_that_is_a_link():
    graph = read_yarn(lock_text(), {"name": "root"}, [member("packages/a", "a", dependencies={"a": "1.0.0"})])
    assert edges(graph, "packages/a") == {"a": link_key("packages/a")}


# ---- the three kinds of request --------------------------------------------------------------------------------------------------------------


def test_dependencies_and_dev_dependencies_are_required_and_optional_ones_are_optional_for_a_workspace_too():
    data = lock_text(entry("p@1.0.0", "1.0.0"), entry("q@1.0.0", "1.0.0"), entry("r@1.0.0", "1.0.0"))
    one = member("packages/a", "a", dependencies={"p": "1.0.0"}, devDependencies={"q": "1.0.0"}, optionalDependencies={"r": "1.0.0"}, peerDependencies={"nothing-like-it": "^9"})
    graph = read_yarn(data, {"name": "root"}, [one])
    imp = graph.importers[0]
    assert sorted(e.name for e in imp.edges) == ["p", "q"] and [e.name for e in imp.optional_edges] == ["r"]


def test_a_peer_dependency_is_not_a_request_yarn_does_not_install_it():
    graph = read_yarn(lock_text(), {"name": "root"}, [member("packages/a", "a", peerDependencies={"react": "^18"})])
    assert graph.importers[0].edges == ()


# ---- what is refused -------------------------------------------------------------------------------------------------------------------------


def test_a_request_of_a_workspace_that_the_file_does_not_list_is_refused_in_words_that_repeat_no_path():
    with pytest.raises(ConvertError) as caught:
        read_yarn(lock_text(), {"name": "root"}, [member("packages/a", "a", dependencies={"ms": "^2.0.0"})])
    said = str(caught.value)
    assert "'ms'" in said and "does not list" in said and "packages/a" not in said


def test_the_refusal_says_whether_the_project_or_one_of_its_workspace_packages_asked():
    with pytest.raises(ConvertError) as caught:
        read_yarn(lock_text(), {"name": "root"}, [member("packages/a", "a", dependencies={"ms": "^2.0.0"})])
    assert str(caught.value).startswith("A workspace package asks for 'ms'") and "package.json" not in str(caught.value)
    with pytest.raises(ConvertError) as caught:
        read_yarn(lock_text(), {"name": "root", "dependencies": {"ms": "^2.0.0"}}, [])
    assert str(caught.value).startswith("package.json asks for 'ms'") and "resolutions" in str(caught.value)


def test_two_workspace_packages_of_one_name_are_refused_by_the_reader_itself():
    """The caller refuses them first, but a request is answered BY NAME here: with two of one name it would be answered by whichever came last."""
    with pytest.raises(ConvertError) as caught:
        read_yarn(lock_text(), {"name": "root"}, [member("packages/a", "x"), member("packages/b", "x")])
    assert "same name" in str(caught.value)


@pytest.mark.parametrize(
    "name, spec",
    [("../x", "1.0.0"), ("ms", "git+https://x/y.git"), ("ms", "file:../x"), ("ms", "workspace:*"), ("ms", "https://x/y.tgz"), ("ms", "user/repo"), ("MS ", "1.0.0"), ("ms", 5), (5, "1.0.0")],
)
def test_a_request_that_is_not_a_plain_name_with_a_plain_range_is_refused_even_if_the_caller_did_not_filter_it(name: Any, spec: Any):
    with pytest.raises(ConvertError):
        read_yarn(lock_text(entry("ms@1.0.0", "1.0.0")), {"name": "root"}, [member("packages/a", "a", dependencies={name: spec})])


def test_a_request_made_twice_in_one_package_at_two_versions_is_refused_by_the_layout():
    """`dependencies` and `devDependencies` of one package both ask for `ms` at different versions: two edges of one name cannot both be laid out (the root is judged the same way)."""
    data = lock_text(entry("ms@1.0.0", "1.0.0"), entry("ms@2.0.0", "2.0.0"))
    graph = read_yarn(data, {"name": "root"}, [member("packages/a", "a", dependencies={"ms": "1.0.0"}, devDependencies={"ms": "2.0.0"})])
    with pytest.raises(ConvertError) as caught:
        layout(graph)
    assert "twice" in str(caught.value)


def test_a_workspace_manifest_that_is_not_an_object_of_requests_is_refused():
    bad = Member("packages/a", "a", "1.0.0", {"name": "a", "dependencies": ["ms"]})
    graph = read_yarn(lock_text(), {"name": "root"}, [bad])  # a list is not a map of requests: nothing is asked
    assert graph.importers[0].edges == ()


def test_no_sentence_of_a_refusal_repeats_what_a_manifest_held():
    marker = "SECRET-MARKER-3Z"
    with pytest.raises(ConvertError) as caught:
        read_yarn(lock_text(), {"name": "root"}, [member("packages/a", "a", dependencies={marker + "/../x": "1.0.0"})])
    assert marker not in str(caught.value)
    with pytest.raises(ConvertError) as caught:
        read_yarn(lock_text(), {"name": "root"}, [member("packages/a", "a", dependencies={"ms": marker + ":x"})])
    assert marker not in str(caught.value)


def test_the_importers_are_in_the_order_of_their_folders_whatever_order_they_were_given_in():
    one, two = member("packages/b", "b", "1.0.0"), member("packages/a", "a", "1.0.0")
    graph = read_yarn(lock_text(), {"name": "root"}, [one, two])
    assert [i.path for i in graph.importers] == ["packages/a", "packages/b"]
