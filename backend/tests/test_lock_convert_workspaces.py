"""Slice BR, task 2: the layout of a workspaces project (`conductor/lock_convert.py`, docs/yarn-pnpm-workspaces.md).

A Yarn or pnpm workspaces project has ONE lockfile that says which version of each package every workspace package (and the project's root) uses. npm's lockfile for the same project is a tree:
the packages npm installed once at the top, a different version a workspace needs below that workspace (`packages/b/node_modules/ms`), one folder entry per workspace, and one link per
workspace at `node_modules/<name>`. These tests hold the properties that matter, as for slice BP's layout: every package, walking up the folders the way Node does, finds each package it asked
for at the version it was given, and a sibling is a link, never a package from the registry.
"""

from __future__ import annotations

import random

import pytest

from skillforge.conductor.lock_convert import MAX_PLACES, ConvertError, Edge, Graph, Importer, Pkg, _layout, _TooDeep, layout, link_key
from tests.test_lock_convert import HASH, circle_graph, edge, pkg


def where(tree: dict[str, dict], name: str) -> list[tuple[str, str]]:
    """(location, version) of every copy of a registry package, sorted: a link has no version and is not one."""
    return sorted((place, entry["version"]) for place, entry in tree.items() if place.endswith(f"node_modules/{name}") and not entry.get("link") and entry.get("name", name) == name)


def importer(path: str, name: str, needs: tuple[Edge, ...] = (), optional: tuple[Edge, ...] = (), **entry) -> Importer:
    return Importer(path, name, needs, optional, {"name": name, "version": "1.0.0", **entry})


def graph(packages: dict[str, Pkg], root: tuple[Edge, ...], importers: tuple[Importer, ...], root_optional: tuple[Edge, ...] = ()) -> Graph:
    return Graph(packages, root, root_optional, importers)


def sibling(path: str, name: str, spec: str = "1.0.0") -> Edge:
    return Edge(name, link_key(path), spec)


def resolve(tree: dict[str, dict], folder: str, name: str) -> str | None:
    """Where Node finds `name` for code that runs from `folder` (a path of the tree, `""` for the project): every folder up to the top, except a `node_modules` folder itself."""
    parts = folder.split("/") if folder else []
    for cut in range(len(parts), -1, -1):
        if cut and parts[cut - 1] == "node_modules":
            continue
        base = "/".join(parts[:cut])
        candidate = f"{base}/node_modules/{name}" if base else f"node_modules/{name}"
        if candidate in tree:
            return candidate
    return None


# ---- the folders and the links ---------------------------------------------------------------------------------------------------------------


def test_a_workspace_is_a_folder_entry_and_a_link_and_not_a_package():
    tree = layout(graph({}, (), (importer("packages/a", "a", dependencies={"b": "1.0.0"}),)))
    assert tree["packages/a"] == {"name": "a", "version": "1.0.0", "dependencies": {"b": "1.0.0"}}  # the entry the caller made, as it is
    assert tree["node_modules/a"] == {"resolved": "packages/a", "link": True}
    assert sorted(tree) == ["node_modules/a", "packages/a"]


def test_every_workspace_is_linked_whether_or_not_anything_asks_for_it():
    tree = layout(graph({}, (), (importer("packages/a", "a"), importer("packages/b", "b"), importer("packages/c", "c"))))
    assert [k for k in tree if k.startswith("node_modules/")] == ["node_modules/a", "node_modules/b", "node_modules/c"]


def test_a_scoped_workspace_is_linked_in_its_scope_folder():
    tree = layout(graph({}, (), (importer("packages/a", "@demo/a"),)))
    assert tree["node_modules/@demo/a"] == {"resolved": "packages/a", "link": True}


def test_a_request_for_a_sibling_is_answered_by_the_link_and_makes_no_registry_package():
    packages = {"ms": pkg("ms", "2.0.0")}
    tree = layout(graph(packages, (), (importer("packages/a", "a", (sibling("packages/b", "b"), edge("ms", "ms", "2.0.0"))), importer("packages/b", "b"))))
    assert where(tree, "b") == []  # `b` is a workspace: no copy of a registry package of that name
    assert tree["node_modules/b"] == {"resolved": "packages/b", "link": True}
    assert tree["node_modules/ms"]["version"] == "2.0.0"


def test_the_project_itself_may_ask_for_a_sibling():
    tree = layout(graph({}, (sibling("packages/a", "a"),), (importer("packages/a", "a"),)))
    assert tree["node_modules/a"]["link"] is True


def test_a_workspace_that_asks_for_itself_or_for_a_sibling_that_asks_back_is_laid_out_once():
    tree = layout(graph({}, (), (importer("packages/a", "a", (sibling("packages/b", "b"), sibling("packages/a", "a"))), importer("packages/b", "b", (sibling("packages/a", "a"),)))))
    assert sorted(tree) == ["node_modules/a", "node_modules/b", "packages/a", "packages/b"]


def test_the_folder_entry_is_a_copy_the_layout_does_not_change_what_it_was_given():
    entry = {"name": "a", "version": "1.0.0"}
    one = Importer("packages/a", "a", (), (), entry)
    tree = layout(graph({}, (), (one,)))
    tree["packages/a"]["version"] = "9.9.9"
    assert entry == {"name": "a", "version": "1.0.0"}


# ---- where the third-party packages go -------------------------------------------------------------------------------------------------------


def test_a_version_a_workspace_needs_that_differs_from_the_projects_is_kept_below_that_workspace():
    """The case npm's own lockfile showed: the project and `a` use ms@2.0.0 (hoisted), `b` needs ms@2.1.3 (`packages/b/node_modules/ms`)."""
    packages = {"ms@2.0.0": pkg("ms", "2.0.0"), "ms@2.1.3": pkg("ms", "2.1.3")}
    tree = layout(
        graph(
            packages,
            (edge("ms", "ms@2.0.0", "2.0.0"),),
            (importer("packages/a", "a", (edge("ms", "ms@2.0.0", "2.0.0"),)), importer("packages/b", "b", (edge("ms", "ms@2.1.3", "2.1.3"),))),
        )
    )
    assert where(tree, "ms") == [("node_modules/ms", "2.0.0"), ("packages/b/node_modules/ms", "2.1.3")]


def test_the_versions_the_project_asked_for_hold_the_top_before_the_ones_the_workspaces_asked_for():
    packages = {"ms@1": pkg("ms", "1.0.0"), "ms@2": pkg("ms", "2.0.0")}
    tree = layout(graph(packages, (edge("ms", "ms@2", "2.0.0"),), (importer("packages/a", "a", (edge("ms", "ms@1", "1.0.0"),)),)))
    assert where(tree, "ms") == [("node_modules/ms", "2.0.0"), ("packages/a/node_modules/ms", "1.0.0")]


def test_when_the_project_asks_for_nothing_the_first_workspace_in_folder_order_holds_the_top():
    packages = {"ms@1": pkg("ms", "1.0.0"), "ms@2": pkg("ms", "2.0.0")}
    one = importer("packages/b", "b", (edge("ms", "ms@2", "2.0.0"),))
    two = importer("packages/a", "a", (edge("ms", "ms@1", "1.0.0"),))
    tree = layout(graph(packages, (), (one, two)))
    assert where(tree, "ms") == [("node_modules/ms", "1.0.0"), ("packages/b/node_modules/ms", "2.0.0")]  # `packages/a` sorts before `packages/b`


def test_a_package_pulled_in_by_a_package_under_a_workspace_finds_what_it_needs_by_walking_up():
    packages = {
        "x1": pkg("x", "1.0.0"),
        "x2": pkg("x", "2.0.0"),
        "r": pkg("r", needs=(edge("x", "x2", "2.0.0"),)),
    }
    tree = layout(graph(packages, (edge("x", "x1", "1.0.0"),), (importer("packages/a", "a", (edge("r", "r", "1.0.0"),)),)))
    assert tree["node_modules/r"]["version"] == "1.0.0"
    assert tree["node_modules/r/node_modules/x"]["version"] == "2.0.0"
    assert resolve(tree, "node_modules/r", "x") == "node_modules/r/node_modules/x"


def test_a_package_under_a_workspace_is_found_from_code_in_that_workspace_and_not_from_another():
    packages = {"ms@1": pkg("ms", "1.0.0"), "ms@2": pkg("ms", "2.0.0")}
    tree = layout(graph(packages, (edge("ms", "ms@2", "2.0.0"),), (importer("packages/a", "a", (edge("ms", "ms@1", "1.0.0"),)), importer("packages/b", "b", (edge("ms", "ms@2", "2.0.0"),)))))
    assert tree[resolve(tree, "packages/a", "ms") or ""]["version"] == "1.0.0"
    assert tree[resolve(tree, "packages/b", "ms") or ""]["version"] == "2.0.0"
    assert tree[resolve(tree, "", "ms") or ""]["version"] == "2.0.0"


def test_a_registry_package_that_has_the_name_of_a_workspace_is_kept_below_its_asker_and_the_link_keeps_the_top():
    """Yarn lists a request for `b` at a range the workspace `b` does not satisfy as a registry package; npm cannot put two things at `node_modules/b`."""
    packages = {"b@2": pkg("b", "2.0.0")}
    tree = layout(graph(packages, (), (importer("packages/a", "a", (edge("b", "b@2", "^2.0.0"),)), importer("packages/b", "b"))))
    assert tree["node_modules/b"] == {"resolved": "packages/b", "link": True}
    assert tree["packages/a/node_modules/b"]["version"] == "2.0.0"


def test_the_project_asking_for_a_registry_package_that_has_a_workspaces_name_is_refused_in_words():
    packages = {"b@2": pkg("b", "2.0.0")}
    with pytest.raises(ConvertError) as caught:
        layout(graph(packages, (edge("b", "b@2", "^2.0.0"),), (importer("packages/b", "b"),)))
    assert "'b'" in str(caught.value) and "workspace" in str(caught.value)


def test_a_request_for_a_link_that_meets_a_different_package_first_is_refused_in_words():
    """`x@1` is nested under the workspace `a` (the top holds `x@2`), and `a` also holds its own registry `b`: walking up from `x@1`, the first `b` is not the workspace."""
    packages = {"b@2": pkg("b", "2.0.0"), "x1": pkg("x", "1.0.0", needs=(sibling("packages/b", "b"),)), "x2": pkg("x", "2.0.0")}
    importers = (importer("packages/a", "a", (edge("b", "b@2", "^2.0.0"), edge("x", "x1", "1.0.0"))), importer("packages/b", "b"))
    with pytest.raises(ConvertError) as caught:
        layout(graph(packages, (edge("x", "x2", "2.0.0"),), importers))
    assert "workspace package 'b'" in str(caught.value)


def test_a_link_to_a_folder_that_is_not_one_of_the_workspaces_is_refused_in_words():
    with pytest.raises(ConvertError) as caught:
        layout(graph({}, (), (importer("packages/a", "a", (sibling("packages/zzz", "zzz"),)),)))
    assert "does not list" in str(caught.value) or "workspace" in str(caught.value)


def test_a_link_asked_for_under_a_name_that_is_not_its_own_is_refused_in_words():
    """The readers never make one (Yarn finds a sibling by its name, pnpm checks the name), but `node_modules/<name>` is where code looks, so the layout does not rely on that."""
    with pytest.raises(ConvertError) as caught:
        layout(graph({}, (), (importer("packages/a", "a", (sibling("packages/b", "other"),)), importer("packages/b", "b"))))
    assert "not its own" in str(caught.value)


def test_the_entries_of_the_workspace_folders_count_toward_the_size_the_lockfile_may_have():
    packages = {"p": pkg("p")}
    big = (importer("packages/a", "a", (edge("p", "p"),), description="x" * 5000),)
    with pytest.raises(ConvertError) as caught:
        layout(graph(packages, (), big), max_bytes=4000)
    assert "bytes" in str(caught.value)
    assert "packages/a" in layout(graph(packages, (), big), max_bytes=40000)  # the same project under a larger limit is written


def test_two_workspaces_of_one_name_or_one_folder_are_refused_in_words():
    for pair in ((importer("packages/a", "x"), importer("packages/b", "x")), (importer("packages/a", "x"), importer("packages/a", "y"))):
        with pytest.raises(ConvertError):
            layout(graph({}, (), pair))


def test_a_workspace_whose_name_would_sit_on_a_top_package_the_project_asked_for_is_refused_in_words():
    packages = {"a@1": pkg("a", "1.0.0")}
    with pytest.raises(ConvertError):
        layout(graph(packages, (edge("a", "a@1", "1.0.0"),), (importer("packages/a", "a"),)))


# ---- optional and required -------------------------------------------------------------------------------------------------------------------


def test_a_package_reached_only_through_a_workspaces_optional_dependencies_is_optional_and_one_it_needs_is_not():
    packages = {"need": pkg("need"), "maybe": pkg("maybe"), "both": pkg("both")}
    one = importer("packages/a", "a", (edge("need", "need"), edge("both", "both")), (edge("maybe", "maybe"),))
    two = importer("packages/b", "b", (), (edge("both", "both"),))
    tree = layout(graph(packages, (), (one, two)))
    assert "optional" not in tree["node_modules/need"] and "optional" not in tree["node_modules/both"]  # one workspace needs `both` for certain
    assert tree["node_modules/maybe"]["optional"] is True


def test_a_package_the_project_itself_needs_is_not_optional_even_if_a_workspace_lists_it_as_optional():
    packages = {"p": pkg("p")}
    tree = layout(graph(packages, (edge("p", "p"),), (importer("packages/a", "a", (), (edge("p", "p"),)),)))
    assert "optional" not in tree["node_modules/p"]


def test_a_package_a_workspace_needs_is_found_through_a_required_edge_of_another_package_too():
    packages = {"top": pkg("top", needs=(edge("leaf", "leaf"),)), "leaf": pkg("leaf")}
    tree = layout(graph(packages, (), (importer("packages/a", "a", (edge("top", "top"),)),)))
    assert "optional" not in tree["node_modules/leaf"]


# ---- bounds and determinism ------------------------------------------------------------------------------------------------------------------


def test_the_order_the_workspaces_were_given_in_does_not_change_one_byte_of_the_result():
    packages = {"ms@1": pkg("ms", "1.0.0"), "ms@2": pkg("ms", "2.0.0"), "x": pkg("x", needs=(edge("ms", "ms@1", "1.0.0"),))}
    a = importer("packages/a", "a", (edge("ms", "ms@2", "2.0.0"), edge("x", "x")))
    b = importer("packages/b", "b", (edge("ms", "ms@1", "1.0.0"), sibling("packages/a", "a")))
    c = importer("tools/c", "c", (sibling("packages/b", "b"),))
    one = layout(graph(packages, (), (a, b, c)))
    two = layout(graph(packages, (), (c, b, a)))
    assert list(one.items()) == list(two.items())


def test_the_layout_of_a_project_without_workspaces_is_what_it_was_before():
    packages = {"a": pkg("a", needs=(edge("b", "b"),)), "b": pkg("b")}
    plain = layout(Graph(packages, (edge("a", "a"),)))
    assert sorted(plain) == ["node_modules/a", "node_modules/b"]


def test_a_workspace_folder_path_is_not_cut_by_the_limit_on_places_and_a_package_is():
    packages = {f"p{i}": pkg(f"p{i}") for i in range(5)}
    tree = layout(graph(packages, (), (importer("packages/a", "a", tuple(edge(f"p{i}", f"p{i}") for i in range(5))),)), limit=5)
    assert len([k for k in tree if k.startswith("node_modules/p")]) == 5
    with pytest.raises(ConvertError):
        layout(graph(packages, (), (importer("packages/a", "a", tuple(edge(f"p{i}", f"p{i}") for i in range(5))),)), limit=4)


def test_a_path_that_a_workspace_makes_too_long_is_refused_in_words():
    packages = {"a1": pkg("a", "1.0.0"), "a2": pkg("a", "2.0.0")}
    folder = "/".join(["d" * 60] * 5)  # 304 characters: the copy of `a` below it would be a path of 319, and `deps._check_lock` refuses a key of more than 300
    with pytest.raises(ConvertError) as caught:
        layout(graph(packages, (edge("a", "a1", "1.0.0"),), (importer(folder, "w", (edge("a", "a2", "2.0.0"),)),)))
    assert "too deeply" in str(caught.value)


# ---- the property that matters ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(40))
def test_every_package_of_every_workspace_finds_every_package_it_asks_for_at_the_version_it_was_given(seed: int):
    rng = random.Random(seed)
    names = [f"p{i}" for i in range(10)]
    packages: dict[str, Pkg] = {}
    for name in names:
        for version in ("1.0.0", "2.0.0", "3.0.0"):
            packages[f"{name}@{version}"] = pkg(name, version)
    for key in list(packages):
        mine = packages[key]
        later = [k for k in packages if int(packages[k].name[1:]) > int(mine.name[1:])]
        picked: dict[str, str] = {}
        for choice in rng.sample(later, min(6, len(later))):
            picked.setdefault(packages[choice].name, choice)
        packages[key] = pkg(mine.name, mine.version, needs=tuple(edge(packages[k].name, k, packages[k].version) for k in sorted(picked.values())[:3]))

    def some(count: int) -> tuple[Edge, ...]:
        chosen: dict[str, str] = {}
        for _ in range(count):
            key = rng.choice(list(packages))
            chosen.setdefault(packages[key].name, key)
        return tuple(edge(packages[k].name, k, packages[k].version) for k in sorted(chosen.values()))

    folders = [("packages/" + letter, letter) for letter in "abcd"]
    importers = []
    for path, name in folders:
        links = tuple(sibling(p, n) for p, n in rng.sample(folders, 2) if p != path)
        importers.append(importer(path, name, (*some(rng.randint(0, 4)), *links)))
    top = some(rng.randint(0, 3))
    tree = layout(graph(packages, top, tuple(importers)))
    for place, entry in tree.items():
        if entry.get("link"):
            assert entry["resolved"] in {p for p, _ in folders}
            continue
        asks = entry.get("dependencies", {})
        if place in {p for p, _ in folders}:
            continue  # the folder entries' lists are checked below from the edges
        for dep, spec in asks.items():
            found = resolve(tree, place, dep)
            assert found is not None, f"{place} cannot find {dep}"
            assert tree[found]["version"] == spec
    for each in importers:
        for e in each.edges:
            found = resolve(tree, each.path, e.name)
            assert found is not None, f"{each.path} cannot find {e.name}"
            if e.key.startswith("ws:"):
                assert tree[found].get("link") is True and tree[found]["resolved"] == e.key[3:]
            else:
                assert tree[found]["version"] == packages[e.key].version
    for e in top:
        found = resolve(tree, "", e.name)
        assert found is not None and tree[found]["version"] == packages[e.key].version
    assert all(entry.get("integrity", HASH) == HASH for entry in tree.values())


def test_the_second_rule_never_puts_a_package_from_the_registry_where_it_would_hide_a_link():
    """`w` asks for the workspace package `s`. A package under `w` asks for a registry package that is ALSO called `s`, and that one needs an `a` which the nearer `a` of its asker would hide, so it cannot
    sit in its asker's folder and the second rule looks higher. The folder of `w` is higher, but a copy of `s` there would answer `w`'s own request for `s` instead of the link."""
    packages = {
        "p1a": pkg("p1", "1.0.0", needs=(edge("a", "a1", "1.0.0"), edge("s", "sreg", "1.0.0"))),
        "p1b": pkg("p1", "2.0.0"),
        "sreg": pkg("s", "1.0.0", needs=(edge("a", "a2", "2.0.0"),)),
        "a1": pkg("a", "1.0.0"),
        "a2": pkg("a", "2.0.0"),
    }
    top = (edge("p1", "p1b", "2.0.0"), edge("a", "a2", "2.0.0"))
    importers = (importer("packages/w", "w", (edge("p1", "p1a", "1.0.0"), sibling("packages/s", "s"))), importer("packages/s", "s"))
    tree = _layout(graph(packages, top, importers), limit=MAX_PLACES, max_bytes=None, shadow_aware=True)
    answer = resolve(tree, "packages/w", "s")
    assert answer is not None and tree[answer].get("link") is True
    registry = resolve(tree, "packages/w/node_modules/p1", "s")
    assert registry is not None and not tree[registry].get("link") and tree[registry]["version"] == "1.0.0"
    for place, entry in tree.items():
        if entry.get("link") or place in {"packages/w", "packages/s"}:
            continue
        for dep, spec in entry.get("dependencies", {}).items():
            found = resolve(tree, place, dep)
            assert found is not None and tree[found]["version"] == spec, f"{place} asked for {dep} {spec}"


def test_a_second_try_that_fails_answers_with_the_first_refusal_not_with_a_sentence_of_its_own():
    """The second rule can put a registry copy of `s` into the folder of `w` before a package below it, not yet looked at, asks for the workspace package `s`: that later request says the registry package
    is "in the way", which blames the project for the rule's own choice. Whatever the second try says, the person is told what the first try said."""
    circle, circle_top = circle_graph()
    packages = {
        **circle.packages,
        "p1a": pkg("p1", "1.0.0", needs=(edge("c", "c1", "1.0.0"), edge("s", "sreg", "1.0.0"))),
        "p1b": pkg("p1", "2.0.0"),
        "sreg": pkg("s", "1.0.0", needs=(edge("c", "c2", "2.0.0"),)),
        "c1": pkg("c", "1.0.0"),
        "c2": pkg("c", "2.0.0"),
        "q1": pkg("q", "1.0.0", needs=(sibling("packages/s", "s"),)),
        "q2": pkg("q", "2.0.0"),
    }
    top = (edge("p1", "p1b", "2.0.0"), edge("c", "c2", "2.0.0"), edge("q", "q2", "2.0.0"), *circle_top)
    importers = (importer("packages/w", "w", (edge("p1", "p1a", "1.0.0"), edge("q", "q1", "1.0.0"))), importer("packages/s", "s"))
    g = graph(packages, top, importers)
    with pytest.raises(_TooDeep):
        _layout(g, limit=MAX_PLACES, max_bytes=None, shadow_aware=False)
    with pytest.raises(ConvertError) as second:
        _layout(g, limit=MAX_PLACES, max_bytes=None, shadow_aware=True)
    assert "in the way" in str(second.value)  # the premise: the second try alone says the untrue thing
    with pytest.raises(_TooDeep) as caught:
        layout(g)
    assert "too deeply" in str(caught.value) and "in the way" not in str(caught.value)
