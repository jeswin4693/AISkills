"""Slice BP, task 1: lay a flat dependency graph out as the `node_modules` tree an npm lockfile holds (`conductor/lock_convert.py`, docs/yarn-pnpm.md).

yarn.lock and pnpm-lock.yaml say WHICH version of every package is used and what each one needs, but not WHERE it sits on disk. `npm ci` rebuilds a tree from the lockfile and compares it with the
lockfile, so what is written here must be a tree that npm itself finds consistent: every package can find every package it asks for, by walking up the folders, at the version it was given.
"""

from __future__ import annotations

import random

import pytest

from skillforge.conductor import lock_convert
from skillforge.conductor.lock_convert import MAX_PLACES, ConvertError, Edge, Graph, Pkg, _layout, _TooDeep, layout

HASH = "sha512-" + "A" * 86 + "=="


def pkg(name: str, version: str = "1.0.0", needs: tuple[Edge, ...] = (), optional: tuple[Edge, ...] = (), **more) -> Pkg:
    return Pkg(name, version, f"https://registry.npmjs.org/{name}/-/{name.split('/')[-1]}-{version}.tgz", HASH, needs, optional, **more)


def edge(name: str, key: str, spec: str = "*") -> Edge:
    return Edge(name, key, spec)


def graph(packages: dict[str, Pkg], root: tuple[Edge, ...], root_optional: tuple[Edge, ...] = ()) -> Graph:
    return Graph(packages, root, root_optional)


def where(tree: dict[str, dict], name: str) -> list[tuple[str, str]]:
    """(location, version) of every copy of a package, sorted."""
    return sorted((place, entry["version"]) for place, entry in tree.items() if place.endswith(f"node_modules/{name}") and entry.get("name", name) == name)


# ---- the plain cases ------------------------------------------------------------------------------------------------------------------------


def test_every_package_that_does_not_clash_is_lifted_to_the_top():
    tree = layout(graph({"a": pkg("a", needs=(edge("b", "b"),)), "b": pkg("b", needs=(edge("c", "c"),)), "c": pkg("c")}, (edge("a", "a"),)))
    assert sorted(tree) == ["node_modules/a", "node_modules/b", "node_modules/c"]


def test_an_entry_holds_the_version_the_address_the_hash_and_what_it_asks_for():
    tree = layout(graph({"a": pkg("a", "2.3.4", needs=(edge("b", "b", "^1.0.0"),)), "b": pkg("b")}, (edge("a", "a", "^2.0.0"),)))
    entry = tree["node_modules/a"]
    assert entry["version"] == "2.3.4" and entry["integrity"] == HASH
    assert entry["resolved"] == "https://registry.npmjs.org/a/-/a-2.3.4.tgz"
    assert entry["dependencies"] == {"b": "^1.0.0"}
    assert "dependencies" not in tree["node_modules/b"]


def test_a_second_version_of_a_package_is_kept_below_the_package_that_needs_it():
    packages = {
        "a1": pkg("a", "1.0.0"),
        "a2": pkg("a", "2.0.0"),
        "b": pkg("b", needs=(edge("a", "a2", "^2.0.0"),)),
    }
    tree = layout(graph(packages, (edge("a", "a1", "^1.0.0"), edge("b", "b"))))
    assert where(tree, "a") == [("node_modules/a", "1.0.0"), ("node_modules/b/node_modules/a", "2.0.0")]


def test_the_top_level_packages_keep_the_top_even_when_a_deeper_package_asked_first():
    """Direct dependencies are placed before anything they pull in, so the version the project itself asked for is the one at the top."""
    packages = {
        "z": pkg("z", needs=(edge("a", "a2", "^2.0.0"),)),
        "a1": pkg("a", "1.0.0"),
        "a2": pkg("a", "2.0.0"),
    }
    tree = layout(graph(packages, (edge("z", "z"), edge("a", "a1", "^1.0.0"))))
    assert ("node_modules/a", "1.0.0") in where(tree, "a") and ("node_modules/z/node_modules/a", "2.0.0") in where(tree, "a")


def test_a_package_below_one_that_holds_its_own_copy_does_not_see_the_top_copy_by_mistake():
    """r keeps its own x@2. c is below r and needs x@1, which sits at the top: walking up from c would meet r's x@2 first, so c gets its own x@1."""
    packages = {
        "x1": pkg("x", "1.0.0"),
        "x2": pkg("x", "2.0.0"),
        "c1": pkg("c", "1.0.0", needs=(edge("x", "x1", "^1.0.0"),)),
        "c2": pkg("c", "2.0.0"),
        "r": pkg("r", needs=(edge("x", "x2", "^2.0.0"), edge("c", "c1", "^1.0.0"))),
    }
    tree = layout(graph(packages, (edge("x", "x1", "^1.0.0"), edge("c", "c2", "^2.0.0"), edge("r", "r"))))
    assert tree["node_modules/r/node_modules/c"]["version"] == "1.0.0"
    assert tree["node_modules/r/node_modules/c/node_modules/x"]["version"] == "1.0.0"
    assert tree["node_modules/r/node_modules/x"]["version"] == "2.0.0"
    assert tree["node_modules/x"]["version"] == "1.0.0"


def test_every_package_finds_every_package_it_asks_for_at_the_version_it_was_given():
    """The one property that matters, checked on a larger graph by walking up the folders the way Node does."""
    rng = random.Random(7)
    names = [f"p{i}" for i in range(14)]
    packages: dict[str, Pkg] = {}
    for name in names:
        for version in ("1.0.0", "2.0.0", "3.0.0"):
            packages[f"{name}@{version}"] = pkg(name, version)
    keys = list(packages)
    for key in keys:  # every package asks for up to four packages that come LATER in the alphabet of names, at any version: a graph like a real one, with clashes but no loop (loops are tested apart)
        mine = packages[key]
        later = [k for k in keys if int(packages[k].name[1:]) > int(mine.name[1:])]
        chosen: dict[str, str] = {}
        for pick in rng.sample(later, min(8, len(later))):
            chosen.setdefault(packages[pick].name, pick)
        packages[key] = pkg(mine.name, mine.version, needs=tuple(edge(packages[k].name, k, packages[k].version) for k in sorted(chosen.values())[:4]))
    top = tuple(edge(name, f"{name}@1.0.0", "1.0.0") for name in names[:5])
    tree = layout(graph(packages, top))
    for place, entry in tree.items():
        for dep, spec in entry.get("dependencies", {}).items():
            found = _resolve(tree, place, dep)
            assert found is not None, f"{place} cannot find {dep}"
            assert tree[found]["version"] == spec, f"{place} asked for {dep} {spec} and found {tree[found]['version']}"
    for e in top:
        assert tree[f"node_modules/{e.name}"]["version"] == "1.0.0"


def _resolve(tree: dict[str, dict], place: str, name: str) -> str | None:
    here = place
    while True:
        candidate = f"{here}/node_modules/{name}" if here else f"node_modules/{name}"
        if candidate in tree:
            return candidate
        if not here:
            return None
        cut = here.rfind("/node_modules/")
        here = here[:cut] if cut >= 0 else ""


# ---- cycles, aliases, optional packages, platforms ------------------------------------------------------------------------------------------


def test_packages_that_need_each_other_are_placed_once():
    packages = {"a": pkg("a", needs=(edge("b", "b"),)), "b": pkg("b", needs=(edge("a", "a"),)), "c": pkg("c", needs=(edge("c", "c"),))}
    tree = layout(graph(packages, (edge("a", "a"), edge("c", "c"))))
    assert sorted(tree) == ["node_modules/a", "node_modules/b", "node_modules/c"]


def test_a_package_installed_under_another_name_keeps_its_real_name_in_the_entry():
    packages = {"real": pkg("string-width", "4.2.3")}
    tree = layout(graph(packages, (edge("string-width-cjs", "real", "npm:string-width@^4.2.0"),)))
    assert tree["node_modules/string-width-cjs"]["name"] == "string-width"
    assert tree["node_modules/string-width-cjs"]["version"] == "4.2.3"
    assert "name" not in layout(graph(packages, (edge("string-width", "real", "^4.0.0"),)))["node_modules/string-width"]


def test_a_scoped_package_sits_in_a_scope_folder():
    packages = {"a": pkg("@s/a", needs=(edge("@s/b", "b"),)), "b": pkg("@s/b")}
    assert sorted(layout(graph(packages, (edge("@s/a", "a"),)))) == ["node_modules/@s/a", "node_modules/@s/b"]


def test_only_packages_reached_through_an_optional_dependency_alone_are_marked_optional():
    packages = {
        "a": pkg("a", optional=(edge("native", "native"), edge("both", "both"))),
        "native": pkg("native", needs=(edge("deep", "deep"),), os=("darwin",), cpu=("arm64",)),
        "deep": pkg("deep"),
        "both": pkg("both"),
        "b": pkg("b", needs=(edge("both", "both"),)),
    }
    tree = layout(graph(packages, (edge("a", "a"), edge("b", "b"))))
    assert tree["node_modules/native"]["optional"] is True and tree["node_modules/deep"]["optional"] is True
    assert "optional" not in tree["node_modules/both"] and "optional" not in tree["node_modules/a"]
    assert tree["node_modules/a"]["optionalDependencies"] == {"native": "*", "both": "*"} and "dependencies" not in tree["node_modules/a"]
    assert (tree["node_modules/native"]["os"], tree["node_modules/native"]["cpu"]) == (["darwin"], ["arm64"])


def test_a_root_optional_dependency_is_optional():
    tree = layout(graph({"f": pkg("f")}, (), (edge("f", "f"),)))
    assert tree["node_modules/f"]["optional"] is True


def test_a_package_with_an_install_script_says_so_and_one_without_does_not():
    tree = layout(graph({"a": pkg("a", has_install_script=True), "b": pkg("b")}, (edge("a", "a"), edge("b", "b"))))
    assert tree["node_modules/a"]["hasInstallScript"] is True and "hasInstallScript" not in tree["node_modules/b"]


# ---- what is refused ------------------------------------------------------------------------------------------------------------------------


def test_a_dependency_on_a_package_the_graph_does_not_hold_is_refused_in_words():
    with pytest.raises(ConvertError) as caught:
        layout(graph({"a": pkg("a", needs=(edge("b", "missing"),))}, (edge("a", "a"),)))
    assert "'b'" in str(caught.value) and "'a'" in str(caught.value)


def test_a_layout_with_more_places_than_the_limit_is_refused_not_built():
    """Each package asks for the OTHER version of the next one, so every second package needs a copy of its own: the count of places passes the limit and the layout stops there."""
    packages: dict[str, Pkg] = {}
    for i in range(40):
        for v, other in (("1.0.0", "2.0.0"), ("2.0.0", "1.0.0")):
            packages[f"p{i}@{v}"] = pkg(f"p{i}", v, needs=(edge(f"p{i + 1}", f"p{i + 1}@{other}"),) if i < 39 else ())
    with pytest.raises(ConvertError) as caught:
        layout(graph(packages, (edge("p0", "p0@1.0.0"), edge("p0x", "p0@2.0.0"))), limit=30)
    assert "30" in str(caught.value)


def test_a_path_longer_than_the_lockfile_check_allows_is_refused_in_words_by_the_layout():
    """The lockfile checks refuse a `node_modules/...` path over 300 characters, so the layout says so itself, in its own words, instead of handing over a file that is refused for no stated reason."""
    names = ["n" * 90 + str(i) for i in range(3)]
    packages = {
        "n0": pkg(names[0], needs=(edge(names[1], "n1a"),)),
        "n1a": pkg(names[1], "1.0.0", needs=(edge(names[2], "n2a"),)),
        "n1b": pkg(names[1], "2.0.0"),
        "n2a": pkg(names[2], "1.0.0"),
        "n2b": pkg(names[2], "2.0.0"),
    }
    top = (edge(names[0], "n0"), edge(names[1], "n1b"), edge(names[2], "n2b"))
    with pytest.raises(ConvertError) as caught:
        layout(graph(packages, top))
    assert "too deeply" in str(caught.value)


# ---- the same answer every time -------------------------------------------------------------------------------------------------------------


def test_the_layout_does_not_depend_on_the_order_the_edges_were_listed_in():
    packages = {
        "a1": pkg("a", "1.0.0"),
        "a2": pkg("a", "2.0.0"),
        "b": pkg("b", needs=(edge("a", "a2"), edge("c", "c"))),
        "c": pkg("c", needs=(edge("a", "a1"),)),
    }
    top = (edge("b", "b"), edge("c", "c"), edge("a", "a1"))
    first = layout(graph(packages, top))
    shuffled = {key: pkg(p.name, p.version, needs=tuple(reversed(p.dependencies))) for key, p in packages.items()}
    second = layout(graph(shuffled, tuple(reversed(top))))
    assert first == second and list(first) == sorted(first)


# ---- boundaries and the smaller rules (added after listing what each line of `layout` is for) ---------------------------------------------------


def test_the_limit_on_places_is_exact_that_many_are_fine_and_one_more_is_refused():
    packages = {name: pkg(name) for name in ("a", "b", "c")}
    top = tuple(edge(name, name) for name in ("a", "b", "c"))
    assert len(layout(graph(packages, top), limit=3)) == 3
    with pytest.raises(ConvertError):
        layout(graph(packages, top), limit=2)


def test_the_libc_list_of_a_package_is_written_with_its_os_and_cpu():
    tree = layout(graph({"a": pkg("a", os=("linux",), cpu=("x64",), libc=("glibc",))}, (edge("a", "a"),)))
    assert tree["node_modules/a"]["libc"] == ["glibc"] and "libc" not in layout(graph({"a": pkg("a")}, (edge("a", "a"),)))["node_modules/a"]


def test_a_package_that_asks_for_one_name_at_two_versions_is_refused_in_words():
    packages = {"a1": pkg("a", "1.0.0"), "a2": pkg("a", "2.0.0")}
    with pytest.raises(ConvertError) as caught:
        layout(graph(packages, (edge("a", "a1"), edge("a", "a2"))))
    assert "twice" in str(caught.value) and "'a'" in str(caught.value)


def test_the_written_bytes_do_not_depend_on_the_order_the_dependencies_were_listed_in():
    """Dict equality ignores order, the cache key does not: two lockfiles that list the same things in another order must give the same bytes, or they would not share a saved install."""
    import json

    packages = {"a": pkg("a", needs=(edge("b", "b"), edge("c", "c")), optional=(edge("e", "e"), edge("d", "d"))), "b": pkg("b"), "c": pkg("c"), "d": pkg("d"), "e": pkg("e")}
    shuffled = {**packages, "a": pkg("a", needs=(edge("c", "c"), edge("b", "b")), optional=(edge("d", "d"), edge("e", "e")))}
    top = (edge("a", "a"),)
    assert json.dumps(layout(graph(packages, top))) == json.dumps(layout(graph(shuffled, top)))


# ---- survivors of the first round of deliberate breaks (slice BP): the order a file lists things in must not matter ----------------------------------


def test_which_version_holds_the_top_does_not_depend_on_the_order_the_requests_were_listed_in():
    """Two packages ask for the same name at different versions: whoever is placed first holds the top of the tree. The files list things in sorted order, but the bytes written are the cache key of the
    saved install, so a different listing of the same lockfile must give the same tree (and a project with both orders must not install twice)."""
    packages = {
        "a": pkg("a", needs=(edge("c", "c1"),)),
        "b": pkg("b", needs=(edge("c", "c2"),)),
        "c1": pkg("c", "1.0.0"),
        "c2": pkg("c", "2.0.0"),
    }
    forward = layout(graph(packages, (edge("a", "a"), edge("b", "b"))))
    assert layout(graph(packages, (edge("b", "b"), edge("a", "a")))) == forward  # the project's own requests, reversed
    assert where(forward, "c") == [("node_modules/b/node_modules/c", "2.0.0"), ("node_modules/c", "1.0.0")]

    both = {"x": pkg("x", needs=(edge("b", "b"), edge("a", "a"))), **packages}  # one package's own requests, reversed
    assert layout(graph(both, (edge("x", "x"),))) == layout(graph({**both, "x": pkg("x", needs=(edge("a", "a"), edge("b", "b")))}, (edge("x", "x"),)))
    optional = {"x": pkg("x", optional=(edge("b", "b"), edge("a", "a"))), **packages}
    assert layout(graph(optional, (edge("x", "x"),))) == layout(graph({**optional, "x": pkg("x", optional=(edge("a", "a"), edge("b", "b")))}, (edge("x", "x"),)))


# ---- the independent review of slice BP --------------------------------------------------------------------------------------------------------------


def test_the_size_of_what_is_written_is_bounded_not_only_the_number_of_places():
    """Review finding I2: a package that conflicts with the top is copied under every package that asks for it, and each copy lists everything the package needs. 50 parents x 200 dependencies is 50 big
    entries: the number of places is small and the written file is not. The size is judged BEFORE any entry is written, so the work is bounded too."""
    needs = tuple(edge(f"d{i}", f"d{i}") for i in range(200))
    packages = {"big2": pkg("big", "2.0.0"), "big1": pkg("big", "1.0.0", needs=needs)}
    packages.update({f"d{i}": pkg(f"d{i}") for i in range(200)})
    packages.update({f"p{j}": pkg(f"p{j}", needs=(edge("big", "big1"),)) for j in range(50)})
    top = (edge("big", "big2"), *(edge(f"p{j}", f"p{j}") for j in range(50)))
    assert len(layout(graph(packages, top), max_bytes=10_000_000)) == 1 + 200 + 50 + 50  # the same graph is fine when the file may be that big
    with pytest.raises(ConvertError) as caught:
        layout(graph(packages, top), max_bytes=100_000)
    assert "more than 100,000 bytes" in str(caught.value)


def test_the_size_bound_also_counts_what_a_package_asks_for_as_optional():
    """Round three of the breaks: a package whose whole weight is optional dependencies is as heavy in every copy as one that asks for the same things as required ones."""
    optional_needs = tuple(edge(f"d{i}", f"d{i}") for i in range(200))
    packages = {"big2": pkg("big", "2.0.0"), "big1": pkg("big", "1.0.0", optional=optional_needs)}
    packages.update({f"d{i}": pkg(f"d{i}") for i in range(200)})
    packages.update({f"p{j}": pkg(f"p{j}", needs=(edge("big", "big1"),)) for j in range(50)})
    top = (edge("big", "big2"), *(edge(f"p{j}", f"p{j}") for j in range(50)))
    assert len(layout(graph(packages, top), max_bytes=10_000_000)) == 1 + 200 + 50 + 50
    with pytest.raises(ConvertError) as caught:
        layout(graph(packages, top), max_bytes=100_000)
    assert "more than 100,000 bytes" in str(caught.value)


def test_the_default_bound_on_the_written_size_is_the_one_of_an_npm_lockfile(monkeypatch: pytest.MonkeyPatch):
    from skillforge.conductor import deps, lock_convert

    assert lock_convert.MAX_BYTES == deps.LOCK_MAX  # an npm lockfile cannot be larger than this, so a converted one may not be either
    monkeypatch.setattr(lock_convert, "MAX_BYTES", 100)
    with pytest.raises(ConvertError):
        layout(graph({"a": pkg("a")}, (edge("a", "a"),)))


@pytest.mark.parametrize("version", ["1.0.0", "10.20.30", "1.0.0-beta.1", "1.0.0+build.5", "1.0.0-rc.1+b"])
def test_an_exact_version_is_written_with_ascii_digits(version: str):
    from skillforge.conductor.lock_convert import EXACT_VERSION

    assert EXACT_VERSION.match(version)


@pytest.mark.parametrize("version", ["\u0661.\u0660.\u0660", "1.0.\u0660", "\uff11.0.0", "1.0", "1.0.0.0", "1.0.0\n", "^1.0.0", ""])
def test_review_m2_a_version_with_digits_of_another_script_is_not_exact(version: str):
    from skillforge.conductor.lock_convert import EXACT_VERSION

    assert EXACT_VERSION.match(version) is None


@pytest.mark.parametrize("spec", ["^1.2.3", "~1.2", "latest", "1.x || 2.x", ">=1.0.0 <2", "*", "next", "1.0.0-beta.1"])
def test_a_plain_range_is_a_range_or_a_tag(spec: str):
    from skillforge.conductor.lock_convert import ALIAS, PLAIN_RANGE

    assert PLAIN_RANGE.match(spec) and ALIAS.match(f"npm:real-name@{spec}")


@pytest.mark.parametrize("spec", ["a.tgz", "1.0.0.tar", "x.tar.gz", "pkg.TGZ", "1.0.0.Tar.Gz", "latest.tgz"])
def test_review_m3_a_spec_that_npm_would_read_as_a_local_tarball_is_not_a_plain_range(spec: str):
    """npm's own parser takes anything that ends in `.tgz`, `.tar` or `.tar.gz` for a FILE, not for a registry tag. Nothing hostile could be reached (no such file is in the install folder), but it is
    not a registry request, and the rule says only registry requests are accepted."""
    from skillforge.conductor.lock_convert import ALIAS, PLAIN_RANGE

    assert PLAIN_RANGE.match(spec) is None and ALIAS.match(f"npm:real-name@{spec}") is None
    assert PLAIN_RANGE.match("tgz") and PLAIN_RANGE.match("1.tar-x")  # a word that only contains those letters is still a tag


# ---- circles with several versions (slice BU, docs/yarn-pnpm.md) -----------------------------------------------------------------------------


def _graph_from(asks: dict[str, tuple[str, ...]], roots: tuple[str, ...]) -> tuple[Graph, tuple[Edge, ...]]:
    """A graph from `"name@n"` keys: package `name` at version `n.0.0`; each key lists the keys it asks for; `roots` are what the project itself asks for."""

    def request(key: str) -> Edge:
        name, number = key.split("@")
        return edge(name, key, f"{number}.0.0")

    packages = {key: pkg(key.split("@")[0], f"{key.split('@')[1]}.0.0", needs=tuple(request(k) for k in needs)) for key, needs in asks.items()}
    top = tuple(request(key) for key in roots)
    return graph(packages, top), top


def circle_graph() -> tuple[Graph, tuple[Edge, ...]]:
    """The smallest graph found that the first rule refuses as "nested too deeply" although a tree exists: `d2 -> b2 -> d1 -> a2 -> d2` is a circle and each name has two versions."""
    asks = {"a@1": (), "a@2": ("b@1", "d@2"), "b@1": (), "b@2": ("a@1", "d@1"), "d@1": ("a@2",), "d@2": ("b@2",)}
    return _graph_from(asks, ("d@2",))


def random_circular_graph(rng: random.Random, names: list[str], versions: int, max_asks: int, roots: int) -> tuple[Graph, tuple[Edge, ...]]:
    """Packages with several versions that ask for each other at random, loops included. A package never asks for another version of its OWN name (no folder tree can hold that)."""
    keys = [f"{n}@{v}" for n in names for v in range(1, versions + 1)]
    asks: dict[str, tuple[str, ...]] = {}
    for key in keys:
        picked, seen = [], set()
        for other in rng.sample(keys, rng.randint(0, max_asks)):
            name = other.split("@")[0]
            if name not in seen and name != key.split("@")[0]:
                seen.add(name)
                picked.append(other)
        asks[key] = tuple(picked)
    roots_picked, seen = [], set()
    for other in rng.sample(keys, roots):
        if other.split("@")[0] not in seen:
            seen.add(other.split("@")[0])
            roots_picked.append(other)
    return _graph_from(asks, tuple(roots_picked))


def assert_valid(tree: dict[str, dict], top: tuple[Edge, ...]) -> None:
    """The property that matters: walking up the folders the way Node does, every entry finds each package it asked for at exactly that version, and so does the project."""
    for place, entry in tree.items():
        for dep, spec in entry.get("dependencies", {}).items():
            found = _resolve(tree, place, dep)
            assert found is not None and tree[found]["version"] == spec, f"{place} asked for {dep} {spec}"
    for each in top:
        found = _resolve(tree, "", each.name)
        assert found is not None and tree[found]["version"] == each.spec


def spy(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Which tries `layout` made: one entry per call of `_layout`, the value of its `shadow_aware` switch."""
    seen: list[bool] = []
    real = lock_convert._layout

    def watched(g: Graph, **kwargs):
        seen.append(kwargs["shadow_aware"])
        return real(g, **kwargs)

    monkeypatch.setattr(lock_convert, "_layout", watched)
    return seen


SWEEPS = [("abcde", 2, 3, 3, 400), ("abcdef", 3, 4, 3, 300)]  # names, versions of each, most a package asks for, what the project asks for, graphs (seed 11)


def test_a_layout_that_works_the_first_time_is_not_tried_again(monkeypatch: pytest.MonkeyPatch):
    seen = spy(monkeypatch)
    layout(graph({"a": pkg("a", needs=(edge("b", "b"),)), "b": pkg("b")}, (edge("a", "a"),)))
    assert seen == [False]


def test_the_limits_never_start_a_second_try(monkeypatch: pytest.MonkeyPatch):
    chain = {"a": pkg("a", needs=(edge("b", "b"),)), "b": pkg("b", needs=(edge("c", "c"),)), "c": pkg("c")}
    seen = spy(monkeypatch)
    for kwargs in ({"limit": 1}, {"max_bytes": 1}):
        with pytest.raises(ConvertError) as caught:
            layout(graph(chain, (edge("a", "a"),)), **kwargs)
        assert not isinstance(caught.value, _TooDeep)
    assert seen == [False, False]


def test_the_path_refusal_starts_one_second_try_and_stays_refused_when_every_folder_is_too_long(monkeypatch: pytest.MonkeyPatch):
    """`node_modules/<150 characters>/node_modules/<150 characters>` is 327 characters, over `MAX_PATH`, and the clash can only be nested under the first name: no choice of folder helps."""
    names = ["n" * 150 + str(i) for i in range(2)]
    packages = {"n0": pkg(names[0], needs=(edge(names[1], "n1a"),)), "n1a": pkg(names[1], "1.0.0"), "n1b": pkg(names[1], "2.0.0")}
    seen = spy(monkeypatch)
    with pytest.raises(ConvertError, match="too deeply"):
        layout(graph(packages, (edge(names[0], "n0"), edge(names[1], "n1b"))))
    assert seen == [False, True]


@pytest.mark.parametrize("names, versions, max_asks, roots, count", SWEEPS)
def test_a_graph_that_lays_out_today_comes_out_identical(names: str, versions: int, max_asks: int, roots: int, count: int):
    rng = random.Random(11)
    worked = 0
    for _ in range(count):
        g, _top = random_circular_graph(rng, list(names), versions, max_asks, roots)
        try:
            today = _layout(g, limit=MAX_PLACES, max_bytes=None, shadow_aware=False)
        except _TooDeep:
            continue
        worked += 1
        assert layout(g) == today
    assert worked > count // 2  # the sweep means something only if most graphs lay out the first time


def test_the_six_package_circle_is_refused_by_the_first_rule_and_laid_out_by_the_second():
    g, top = circle_graph()
    with pytest.raises(_TooDeep):
        _layout(g, limit=MAX_PLACES, max_bytes=None, shadow_aware=False)
    tree = layout(g)
    assert list(tree) == [
        "node_modules/a",
        "node_modules/b",
        "node_modules/b/node_modules/d",
        "node_modules/b/node_modules/d/node_modules/a",
        "node_modules/b/node_modules/d/node_modules/a/node_modules/b",
        "node_modules/b/node_modules/d/node_modules/d",
        "node_modules/d",
    ]
    assert_valid(tree, top)


def test_two_versions_of_one_name_that_need_each_other_are_still_refused():
    """`b@1` needs `b@2` and `b@2` needs `b@1`: whichever sits in the folder `b`, the other one is hidden from itself, so no tree exists and the words stay the same."""
    g, _top = _graph_from({"b@1": ("b@2",), "b@2": ("b@1",)}, ("b@2",))
    with pytest.raises(ConvertError, match="too deeply"):
        layout(g)


@pytest.mark.parametrize("names, versions, max_asks, roots, count, today, now", [(*SWEEPS[0], 9, 4), (*SWEEPS[1], 72, 55), ("abcde", 3, 3, 3, 400, 31, 22), ("abcdefgh", 3, 3, 4, 300, 30, 14)])
def test_a_sweep_of_circular_graphs_refuses_fewer_and_every_tree_written_is_valid(names: str, versions: int, max_asks: int, roots: int, count: int, today: int, now: int):
    """The numbers are measured: the first two are in docs/superpowers/specs/2026-12-14-circular-layout-design.md, the last two came from the deliberate-break hunt (a rule that leaves a note too far up
    refuses one more graph in each). If they differ, the random graphs are not the ones measured: look there before loosening them."""
    rng = random.Random(11)
    refused_first = refused_now = 0
    for _ in range(count):
        g, top = random_circular_graph(rng, list(names), versions, max_asks, roots)
        try:
            _layout(g, limit=MAX_PLACES, max_bytes=None, shadow_aware=False)
        except _TooDeep:
            refused_first += 1
        try:
            assert_valid(layout(g), top)
        except ConvertError:
            refused_now += 1
    assert (refused_first, refused_now) == (today, now)


def hostile_graph(requesters: int, listed: int) -> tuple[Graph, tuple[Edge, ...]]:
    """`requesters` packages each ask for `big@2`, which clashes with the project's own `big@1`, so each gets a copy of its own, and every copy asks for `listed` packages that all sit at the top: the second
    rule has to remember an answer for each of those requests. `b@1 <-> b@2` makes the first rule refuse the path (so the second try starts) and leaves no tree for the second one either."""
    asks: dict[str, tuple[str, ...]] = {"big@1": (), "big@2": tuple(f"y{j}@1" for j in range(listed)), "b@1": ("b@2",), "b@2": ("b@1",)}
    asks.update({f"y{j}@1": () for j in range(listed)})
    asks.update({f"x{i}@1": ("big@2",) for i in range(requesters)})
    roots = ("big@1", *(f"y{j}@1" for j in range(listed)), *(f"x{i}@1" for i in range(requesters)), "b@2")
    return _graph_from(asks, roots)


def test_the_second_try_stops_when_its_budget_is_spent_and_the_person_is_told_the_first_refusal(monkeypatch: pytest.MonkeyPatch):
    g, _top = circle_graph()
    monkeypatch.setattr(lock_convert, "MAX_SECOND_TRY_STEPS", 5)  # the six-package graph needs more than five steps
    with pytest.raises(_TooDeep, match="too deeply"):
        layout(g)


def test_the_work_of_the_second_try_is_bounded_by_its_budget_on_a_hostile_graph(monkeypatch: pytest.MonkeyPatch):
    g, _top = hostile_graph(300, 120)  # about 72,000 steps to remember every answer
    monkeypatch.setattr(lock_convert, "MAX_SECOND_TRY_STEPS", 20_000)
    with pytest.raises(lock_convert._SecondTrySpent):
        _layout(g, limit=MAX_PLACES, max_bytes=None, shadow_aware=True)
    monkeypatch.setattr(lock_convert, "MAX_SECOND_TRY_STEPS", 10**9)  # control: only the budget stopped it
    with pytest.raises(_TooDeep):
        _layout(g, limit=MAX_PLACES, max_bytes=None, shadow_aware=True)


def test_every_kind_of_step_the_second_try_takes_is_counted(monkeypatch: pytest.MonkeyPatch):
    """The smallest budget with which the second try lays the six-package graph out is a number of steps: remembering answers, asking whether a folder is safe and looking at what a copy asks for are all in it.
    A kind of step that stopped being counted would make the bound a lie, and this number would move."""
    g, _top = circle_graph()

    def lays_out(budget: int) -> bool:
        monkeypatch.setattr(lock_convert, "MAX_SECOND_TRY_STEPS", budget)
        try:
            _layout(g, limit=MAX_PLACES, max_bytes=None, shadow_aware=True)
        except lock_convert._SecondTrySpent:
            return False
        return True

    low, high = 0, 1_000
    assert lays_out(high) and not lays_out(low)
    while high - low > 1:
        middle = (low + high) // 2
        low, high = (low, middle) if lays_out(middle) else (middle, high)
    assert high == 19  # measured: the six-package graph needs 19 steps
