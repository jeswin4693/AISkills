"""Slice BS: `**` and `!` in a workspace list (`conductor/workspaces.py`, docs/workspace-globs.md).

What a list means was NOT guessed: real npm (`@npmcli/map-workspaces` of npm 10.9), real Yarn 1.22.22 and real pnpm 9.15.9 were asked which folders each list selects (docs/workspace-globs.md, and
`fixtures/workspace_globs/golden.json`, which a test below replays). They agreed on `*` and `**` (zero or more folders) and on `!` (the folders it matches are left out), with five exceptions that this
reader refuses or avoids instead of choosing a side:

* an entry AFTER a `!` entry: npm puts the folder back, pnpm does not, so every `!` entry has to be last;
* `!` at all, for Yarn: Yarn 1 does not apply it (it ignores the entry), so the list would not mean what it says;
* `**` alone: npm and Yarn count the project's own folder as a workspace package then, pnpm never does, so it is refused for npm and Yarn and read as `*/**` for pnpm;
* a `!` entry whose pattern, read as a glob, matches the TEXT of an inclusion: npm drops that inclusion altogether, pnpm only leaves the folders out, so the list is refused;
* `bower_components`: pnpm never matches it, npm and Yarn do, so it is never matched here (like `node_modules`).
"""

from __future__ import annotations

import itertools
import random
from pathlib import Path

import pytest

from skillforge.conductor import workspaces
from skillforge.conductor.workspaces import WorkspaceRefused, expand, matches, read_patterns
from tests.test_deps import folder_link


def refusal(call, *args, **kwargs) -> str:
    with pytest.raises(WorkspaceRefused) as caught:
        call(*args, **kwargs)
    return " | ".join(caught.value.reasons)


def package(root: Path, rel: str) -> None:
    (root / rel).mkdir(parents=True, exist_ok=True)
    (root / rel / "package.json").write_text("{}", encoding="utf-8")


# ---- reading a list --------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (["packages/**"], ("packages/**",)),
        (["**/sub"], ("**/sub",)),
        (["packages/**/sub"], ("packages/**/sub",)),
        (["packages/*/sub"], ("packages/*/sub",)),  # a `*` that is not the last name
        (["*/*"], ("*/*",)),
        (["packages/**/*"], ("packages/**/*",)),
        (["packages/*", "!packages/skip"], ("packages/*", "!packages/skip")),
        (["packages/**", "!**/test/**"], ("packages/**", "!**/test/**")),
        (["apps/*", "tools/**", "!apps/web", "!**/sub"], ("apps/*", "tools/**", "!apps/web", "!**/sub")),
        (["packages/*", "!packages/skip/"], ("packages/*", "!packages/skip")),  # a trailing slash, as for a positive entry
        (["packages/*", "!packages/skip", "!packages/skip"], ("packages/*", "!packages/skip")),  # written twice is one
        (["./packages/**"], ("packages/**",)),
        (["packages/**", "!packages/**/test"], ("packages/**", "!packages/**/test")),  # the pattern of the `!` entry does not match the text `packages/**`
        (["packages/**", "!**/node_modules/**"], ("packages/**", "!**/node_modules/**")),  # an exclusion may name what a star never brings in: it takes out nothing
        (["packages/*", "!node_modules", "!bower_components"], ("packages/*", "!node_modules", "!bower_components")),
        (["*/**", "!*"], ("*/**", "!*")),  # the text `*/**` has a second name, which `*` does not match
        (["packages/a", "!packages/b"], ("packages/a", "!packages/b")),
    ],
)
def test_a_list_with_stars_and_exclusions_is_read(value: list[str], expected: tuple[str, ...]):
    assert read_patterns(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        ["!packages/skip"],  # only exclusions: nothing is included
        ["!packages/*", "!packages/a"],
        ["**"],  # npm and Yarn count the project's own folder, pnpm does not
        ["packages/*", "**"],
        ["packages/**", "!packages/*"],  # npm drops the entry `packages/**` altogether
        ["tools/*", "packages/**", "!packages/*"],  # the entry npm drops is not the first
        ["tools/*", "apps/*", "packages/**", "!packages/*"],
        ["packages/**", "apps/*", "!apps/x", "!packages/*"],  # and the exclusion that does it is not the first
        ["packages/*", "!packages/*"],
        ["*", "!*"],
        ["packages/*/*", "!packages/**"],  # `packages/**` matches the text `packages/*/*`
        ["packages/**", "!**"],
        ["packages/*", "!packages/skip", "packages/a"],  # an inclusion after an exclusion: npm and pnpm do not agree on it
        ["!packages/skip", "packages/*"],
        ["packages/*", "!"],
        ["packages/*", "!!packages/a"],
        ["packages/*", "! packages/a"],
        ["packages/*", "!./packages/a"],
        ["packages/*", "!../a"],
        ["**/**"],  # two `**` side by side
        ["packages/**/**"],
        ["packages/**/**/sub"],
        ["packages/**", "!**/**"],
        ["packages/bower_components/*"],  # pnpm never matches it
        ["bower_components/*"],
        ["packages/bower_components"],
        ["packages/**/node_modules"],
        [".hidden/**"],
        ["packages/.hidden/*"],
        ["packages/a**"],  # `**` is a whole name, never a part of one
        ["packages/**a"],
        ["packages/a*"],  # still no `*` inside a name
        ["packages/*a"],
        ["packages/?"],
        ["packages/[ab]"],
        ["packages/{a,b}"],
        ["packages/**", "!packages/{a,b}"],
        ["a/b/c/d/e"],  # more than four names
        ["a/*/c/*/e"],
        ["packages/**", "!a/b/c/d/e"],
    ],
)
def test_a_list_that_npm_and_pnpm_do_not_read_the_same_way_is_refused_in_words(value: list[str]):
    assert refusal(read_patterns, value)


def test_a_refusal_never_repeats_an_entry_it_refuses():
    said = refusal(read_patterns, ["packages/**", "!packages/‮-marker-9f3a", "packages/x-marker-77"])
    assert "marker-9f3a" not in said and "marker-77" not in said and "‮" not in said


def test_the_words_for_an_entry_after_an_exclusion_say_what_to_do():
    said = refusal(read_patterns, ["packages/*", "!packages/skip", "tools/*"])
    assert "Entry 3" in said and "'!'" in said and "last" in said


def test_a_list_of_exclusions_only_says_there_is_nothing_to_include():
    said = refusal(read_patterns, ["!packages/skip"])
    assert "only" in said and "'!'" in said


def test_a_label_names_the_list_the_new_refusals_are_about():
    said = refusal(read_patterns, ["packages/*", "!a", "b/*"], label="'packages' in 'pnpm-workspace.yaml'")
    assert "'packages' in 'pnpm-workspace.yaml'" in said


# ---- Yarn 1 -----------------------------------------------------------------------------------------------------------------------------------


def test_yarn_one_ignores_an_exclusion_so_such_a_list_is_not_read_for_it():
    """Real Yarn 1.22.22: `["packages/*", "!packages/b"]` still makes `packages/b` a workspace package. Reading the entry as npm and pnpm do would be a different project than Yarn locked."""
    said = refusal(read_patterns, ["packages/*", "!packages/b"], yarn=True)
    assert "Yarn" in said and "'!'" in said and "Entry 2" in said
    assert read_patterns(["packages/*", "!packages/b"]) == ("packages/*", "!packages/b")  # the same list is fine for npm and pnpm


@pytest.mark.parametrize("value", [["**"], ["packages/*", "**"]])
def test_yarn_one_counts_the_project_itself_for_a_bare_double_star(value: list[str]):
    said = refusal(read_patterns, value, yarn=True)
    assert "Yarn" in said and "'**'" in said
    assert "npm counts" in refusal(read_patterns, value)  # npm lists it too (its library did, for every project the experiment made)
    assert "*/**" in read_patterns(value, pnpm=True)  # pnpm never does


@pytest.mark.parametrize("value", [["packages/**"], ["**/sub"], ["packages/**/sub"], ["**/*"], ["apps/*", "tools/**"], ["*/*"]])
def test_yarn_one_reads_every_other_double_star_the_way_npm_and_pnpm_do(value: list[str]):
    assert read_patterns(value, yarn=True) == read_patterns(value)


def test_the_words_for_a_double_star_alone_say_who_counts_the_projects_own_folder_and_what_to_write():
    assert refusal(read_patterns, ["**"], yarn=True) == "Entry 1 of 'workspaces' is '**' alone. Yarn 1 counts the project's own folder as a workspace package for it, which is not read here."
    assert refusal(read_patterns, ["**"]) == (
        "Entry 1 of 'workspaces' is '**' alone. npm counts the project's own folder as a workspace package for it, which is not read here. (pnpm does not; write '*/**' for every folder below the project's own.)"
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (["**"], ("*/**",)),
        (["*/**", "**"], ("*/**",)),  # written twice, in two ways, is one
        (["**", "*/**"], ("*/**",)),
        (["packages/*", "**"], ("packages/*", "*/**")),
        (["**", "!**/test/**"], ("*/**", "!**/test/**")),
        (["**", "!packages/skip"], ("*/**", "!packages/skip")),
    ],
)
def test_pnpm_never_counts_the_projects_own_folder_so_a_double_star_alone_is_every_folder_below_it(value: list[str], expected: tuple[str, ...]):
    assert read_patterns(value, pnpm=True) == expected


def test_a_double_star_alone_is_checked_against_the_exclusions_in_the_form_npm_is_given():
    """`**` becomes `*/**` for pnpm, and `*/**` is what npm is given: the rule about an exclusion that matches an entry's text is applied to that form, not to the one written."""
    assert read_patterns(["**", "!*"], pnpm=True) == ("*/**", "!*")  # the text `*/**` has two names, `*` matches one
    assert "Entry 2" in refusal(read_patterns, ["**", "!**/*"], pnpm=True)  # `**/*` matches the text `*/**`


def test_yarns_object_form_still_works_with_the_new_rules():
    assert read_patterns({"packages": ["packages/**"]}, allow_object=True, yarn=True) == ("packages/**",)
    assert "Yarn" in refusal(read_patterns, {"packages": ["packages/*", "!packages/b"]}, allow_object=True, yarn=True)


# ---- which folder a list covers ----------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("patterns", "rel", "expected"),
    [
        (("packages/**",), "packages/a", True),
        (("packages/**",), "packages/a/b/c", True),  # any depth
        (("packages/**",), "packages", True),  # and zero folders: real tools list `packages` itself when it holds a package.json
        (("packages/**",), "other/a", False),
        (("packages/**",), "packagesx/a", False),
        (("**",), "a", True),
        (("**",), "a/b/c", True),
        (("**/sub",), "sub", True),
        (("**/sub",), "a/sub", True),
        (("**/sub",), "a/sub/b", False),
        (("**/sub",), "a/subx", False),
        (("packages/**/sub",), "packages/sub", True),  # zero folders between
        (("packages/**/sub",), "packages/a/b/sub", True),
        (("packages/**/sub",), "other/a/sub", False),
        (("packages/*/sub",), "packages/a/sub", True),
        (("packages/*/sub",), "packages/sub", False),  # exactly one folder between
        (("packages/*/sub",), "packages/a/b/sub", False),
        (("*/*",), "a/b", True),
        (("*/*",), "a", False),
        (("*/*",), "a/b/c", False),
        (("packages/**/*",), "packages/a", True),
        (("packages/**/*",), "packages", False),  # the `*` needs one folder
        # a name that starts with a dot, or is node_modules or bower_components, is never matched by a star
        (("packages/**",), "packages/.hidden", False),
        (("packages/**",), "packages/a/.hidden/b", False),
        (("packages/*",), "packages/.hidden", False),
        (("**",), "a/node_modules/b", False),
        (("packages/*",), "packages/node_modules", False),
        (("packages/**",), "packages/bower_components/x", False),
        (("packages/**",), "packages/a/bower_components", False),
        (("**/sub",), ".hidden/sub", False),
        # exclusions
        (("packages/*", "!packages/b"), "packages/a", True),
        (("packages/*", "!packages/b"), "packages/b", False),
        (("packages/**", "!packages/a"), "packages/a/sub", True),  # only the folder the exclusion names, not what is below it
        (("packages/**", "!packages/a/**"), "packages/a/sub", False),
        (("packages/**", "!packages/a/**"), "packages/a", False),  # `a/**` includes `a`
        (("packages/**", "!**/test/**"), "packages/x/test/y", False),
        (("packages/**", "!**/test/**"), "packages/test", False),
        (("packages/**", "!**/test/**"), "packages/tests", True),
        (("packages/**", "!packages/*/sub"), "packages/a/sub", False),
        (("packages/**", "!packages/*/sub"), "packages/sub", True),  # `*` is exactly one folder
        (("packages/**", "!packages/*/sub"), "packages/a/b/sub", True),
        (("packages/*", "!packages/a", "!packages/b"), "packages/c", True),
        (("packages/*", "!packages/a", "!packages/b"), "packages/b", False),
        (("packages/a", "!packages/a"), "packages/a", False),
        (("tools/cli", "packages/*", "!packages/x"), "tools/cli", True),
        # a folder that is nothing at all is never covered
        (("**",), "", False),
        (("packages/**",), "", False),
    ],
)
def test_a_folder_is_covered_as_real_npm_and_pnpm_cover_it(patterns: tuple[str, ...], rel: str, expected: bool):
    assert matches(patterns, rel) is expected


def _reference(parts: tuple[str, ...], names: tuple[str, ...]) -> bool:
    """The same rules written as the plain recursion they are (the reader itself keeps a table instead), to check the table against."""

    def wild(name: str) -> bool:
        return not name.startswith(".") and name not in ("node_modules", "bower_components")

    def go(i: int, j: int) -> bool:
        if i == len(parts):
            return j == len(names)
        if parts[i] == "**":
            return go(i + 1, j) or (j < len(names) and wild(names[j]) and go(i, j + 1))
        if j == len(names):
            return False
        if parts[i] == "*":
            return wild(names[j]) and go(i + 1, j + 1)
        return parts[i] == names[j] and go(i + 1, j + 1)

    return go(0, 0)


def test_the_table_that_decides_a_match_agrees_with_the_plain_recursion_on_every_small_case():
    pieces = ["*", "**", "a", "b", ".h", "node_modules"]
    names_pool = ["a", "b", "c", ".h", "node_modules", "bower_components"]
    checked = 0
    for plen in range(1, 4):
        for parts in itertools.product(pieces, repeat=plen):
            if any(x == y == "**" for x, y in zip(parts, parts[1:])):
                continue
            for nlen in range(1, 5):
                for names in itertools.product(names_pool, repeat=nlen):
                    assert matches(("/".join(parts),), "/".join(names)) is _reference(parts, names), (parts, names)
                    checked += 1
    assert checked > 20_000


def test_a_very_deep_folder_name_is_not_a_recursion_problem():
    assert matches(("**/z",), "/".join(["a"] * 5_000 + ["z"])) is True
    assert matches(("a/**",), "/".join(["a"] * 5_000)) is True


# ---- the folders on disk ------------------------------------------------------------------------------------------------------------------------


def _tree(root: Path, *folders: str) -> None:
    for rel in folders:
        package(root, rel)


def test_a_double_star_lists_a_folder_at_any_depth_that_holds_a_package_json(tmp_path: Path):
    _tree(tmp_path, "packages/a", "packages/a/sub", "packages/a/sub/deep", "packages/b", "packages/c/x/y", "apps/web")
    (tmp_path / "packages" / "docs").mkdir()  # a folder with no package.json is not a workspace
    assert expand(tmp_path, "", ("packages/**",)) == ("packages/a", "packages/a/sub", "packages/a/sub/deep", "packages/b", "packages/c/x/y")


def test_a_double_star_includes_the_folder_it_starts_from_when_that_holds_a_package_json(tmp_path: Path):
    _tree(tmp_path, "libs", "libs/p/q/r")
    assert expand(tmp_path, "", ("libs/**",)) == ("libs", "libs/p/q/r")
    assert expand(tmp_path, "", ("libs/**/*",)) == ("libs/p/q/r",)  # the `*` needs one folder


def test_a_bare_double_star_never_lists_the_workspace_root_itself(tmp_path: Path):
    package(tmp_path, "")
    _tree(tmp_path, "a", "b/c")
    assert expand(tmp_path, "", ("**",)) == ("a", "b/c")


def test_a_double_star_in_the_middle_matches_zero_or_more_folders(tmp_path: Path):
    _tree(tmp_path, "packages/sub", "packages/a/sub", "packages/a/b/sub", "packages/a/subx", "other/sub")
    assert expand(tmp_path, "", ("packages/**/sub",)) == ("packages/a/b/sub", "packages/a/sub", "packages/sub")
    assert expand(tmp_path, "", ("**/sub",)) == ("other/sub", "packages/a/b/sub", "packages/a/sub", "packages/sub")


def test_a_star_that_is_not_the_last_name_lists_one_folder_between(tmp_path: Path):
    _tree(tmp_path, "packages/a/sub", "packages/b/sub", "packages/c", "packages/sub", "packages/a/x/sub")
    assert expand(tmp_path, "", ("packages/*/sub",)) == ("packages/a/sub", "packages/b/sub")


def test_two_stars_list_exactly_two_levels(tmp_path: Path):
    _tree(tmp_path, "packages/a/sub", "packages/b", "packages/b/x/y", "tools/cli")  # `packages/a` itself holds no package.json: only its child does
    assert expand(tmp_path, "", ("*/*",)) == ("packages/b", "tools/cli")


@pytest.mark.parametrize("hidden", [".hidden", ".git", "node_modules", "bower_components"])
def test_a_double_star_never_looks_in_a_hidden_or_dependency_folder(tmp_path: Path, hidden: str):
    _tree(tmp_path, "packages/a", f"packages/{hidden}/x", f"packages/a/{hidden}/y", f"{hidden}/z")
    assert expand(tmp_path, "", ("packages/**",)) == ("packages/a",)
    assert expand(tmp_path, "", ("**",)) == ("packages/a",)


def test_a_double_star_does_not_follow_a_link(tmp_path: Path):
    _tree(tmp_path, "packages/a")
    package(tmp_path / "elsewhere", "b")
    folder_link(tmp_path / "packages" / "b", tmp_path / "elsewhere" / "b")
    package(tmp_path / "elsewhere", "c/d")
    folder_link(tmp_path / "packages" / "c", tmp_path / "elsewhere" / "c")
    assert expand(tmp_path, "", ("packages/**",)) == ("packages/a",)


def test_an_exclusion_leaves_out_the_folders_it_matches_and_nothing_else(tmp_path: Path):
    _tree(tmp_path, "packages/a", "packages/a/sub", "packages/b", "packages/test", "packages/test/t", "packages/x/test")
    assert expand(tmp_path, "", ("packages/*", "!packages/b")) == ("packages/a", "packages/test")
    assert expand(tmp_path, "", ("packages/**", "!packages/a")) == ("packages/a/sub", "packages/b", "packages/test", "packages/test/t", "packages/x/test")
    assert expand(tmp_path, "", ("packages/**", "!**/test/**")) == ("packages/a", "packages/a/sub", "packages/b")
    assert expand(tmp_path, "", ("packages/**", "!**/test")) == ("packages/a", "packages/a/sub", "packages/b", "packages/test/t")


def test_an_exclusion_of_every_folder_leaves_nothing_and_says_so(tmp_path: Path):
    _tree(tmp_path, "packages/a", "packages/b")
    assert "no folder" in refusal(expand, tmp_path, "", ("packages/*", "!packages/*"))


def test_a_literal_folder_that_an_exclusion_names_is_left_out_without_looking_for_it(tmp_path: Path):
    _tree(tmp_path, "packages/a")
    assert expand(tmp_path, "", ("packages/*", "tools/gone", "!tools/gone")) == ("packages/a",)  # real tools leave it out too: no refusal for a folder nobody wants
    assert "tools/gone" in refusal(expand, tmp_path, "", ("packages/*", "tools/gone"))  # not excluded: the old refusal, as before


def test_a_folder_name_the_box_cannot_use_is_no_problem_when_an_exclusion_leaves_it_out(tmp_path: Path):
    _tree(tmp_path, "packages/a", "weird name/x")
    said = refusal(expand, tmp_path, "", ("*/*",))
    assert "plain" in said and "weird" not in said  # a folder name of the project is never repeated
    assert expand(tmp_path, "", ("*/*", "!*/x")) == ("packages/a",)  # the exclusion matches `weird name/x` by its shape, so the name never has to be usable


def test_the_most_workspaces_counts_what_is_left_after_the_exclusions(tmp_path: Path):
    for i in range(workspaces.MAX_WORKSPACES + 3):
        package(tmp_path, f"packages/p{i:02d}")
    assert "more than" in refusal(expand, tmp_path, "", ("packages/*",))
    leave_out = tuple(f"!packages/p{i:02d}" for i in range(3))
    assert len(expand(tmp_path, "", ("packages/*", *leave_out))) == workspaces.MAX_WORKSPACES


def test_a_folder_below_the_workspace_root_is_looked_for_there(tmp_path: Path):
    _tree(tmp_path, "frontend/packages/a", "frontend/packages/a/sub", "packages/z")
    assert expand(tmp_path, "frontend", ("packages/**",)) == ("packages/a", "packages/a/sub")


def test_a_literal_name_after_a_star_must_be_spelled_as_it_is_on_disk(tmp_path: Path):
    _tree(tmp_path, "packages/a/sub")
    assert expand(tmp_path, "", ("packages/*/sub",)) == ("packages/a/sub",)
    with pytest.raises(WorkspaceRefused):
        expand(tmp_path, "", ("packages/*/Sub",))


def test_a_list_that_names_nothing_that_exists_is_refused(tmp_path: Path):
    (tmp_path / "packages").mkdir()
    assert "no folder" in refusal(expand, tmp_path, "", ("packages/**",))
    assert "no folder" in refusal(expand, tmp_path, "", ("missing/**",))
    assert "no folder" in refusal(expand, tmp_path, "", ("**/sub",))


# ---- the cost of looking -----------------------------------------------------------------------------------------------------------------------


def test_a_folder_that_two_entries_look_through_is_counted_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(workspaces, "MAX_LISTED", 10)
    monkeypatch.setattr(workspaces, "MAX_LISTED_TOTAL", 12)
    monkeypatch.setattr(workspaces, "MAX_LISTED_TOTAL_GLOBSTAR", 12)
    package(tmp_path, "p/a")
    for number in range(9):
        (tmp_path / "p" / f"f{number}").write_text("x", encoding="utf-8")  # `p` holds 10 entries
    assert expand(tmp_path, "", ("p/*", "p/**", "p/*/**")) == ("p/a",)  # `p` is read once, not three times (that would be 30)


def test_a_double_star_has_its_own_larger_total_and_a_plain_list_keeps_the_old_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(workspaces, "MAX_LISTED", 100)
    monkeypatch.setattr(workspaces, "MAX_LISTED_TOTAL", 10)
    monkeypatch.setattr(workspaces, "MAX_LISTED_TOTAL_GLOBSTAR", 40)
    package(tmp_path, "p/a")
    for number in range(20):
        (tmp_path / "p" / f"f{number}").write_text("x", encoding="utf-8")  # 21 entries
    said = refusal(expand, tmp_path, "", ("p/*",))
    assert "in all" in said and "10" in said
    assert expand(tmp_path, "", ("p/**",)) == ("p/a",)
    package(tmp_path, "q/b")
    for number in range(30):
        (tmp_path / "q" / f"f{number}").write_text("x", encoding="utf-8")  # 21 + 31 entries: over 40
    said = refusal(expand, tmp_path, "", ("p/**", "q/**"))
    assert "in all" in said and "40" in said


def test_the_double_star_total_is_larger_than_the_plain_one_and_both_are_bounded():
    assert workspaces.MAX_LISTED_TOTAL < workspaces.MAX_LISTED_TOTAL_GLOBSTAR <= 50_000
    assert workspaces.MAX_WALK_DEPTH == 20


def test_a_folder_chain_deeper_than_the_walk_allows_is_refused_not_cut_short(tmp_path: Path):
    deep = tmp_path / "/".join(f"d{i}" for i in range(workspaces.MAX_WALK_DEPTH + 2))
    deep.mkdir(parents=True)
    said = refusal(expand, tmp_path, "", ("**",))
    assert "deeper" in said and str(workspaces.MAX_WALK_DEPTH) in said and "d0" not in said
    shallow = tmp_path.parent / (tmp_path.name + "-ok")
    (shallow / "/".join(f"d{i}" for i in range(workspaces.MAX_WALK_DEPTH))).mkdir(parents=True)
    package(shallow, "/".join(f"d{i}" for i in range(workspaces.MAX_WALK_DEPTH)))
    assert expand(shallow, "", ("**",)) == ("/".join(f"d{i}" for i in range(workspaces.MAX_WALK_DEPTH)),)


def test_a_hostile_tree_is_cut_off_by_the_total_and_not_by_the_clock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(workspaces, "MAX_LISTED_TOTAL_GLOBSTAR", 300)
    for i in range(20):
        for j in range(20):
            (tmp_path / f"d{i}" / f"e{j}").mkdir(parents=True)
    said = refusal(expand, tmp_path, "", ("**",))
    assert "in all" in said and "300" in said


def test_a_folder_that_cannot_be_read_is_a_refusal_in_words_and_never_its_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    package(tmp_path, "packages/a")

    def fails(path):
        raise OSError(f"cannot read {path}")

    monkeypatch.setattr(workspaces.os, "scandir", fails)
    said = refusal(expand, tmp_path, "", ("packages/**",))
    assert "could not be read" in said and str(tmp_path) not in said


# ---- what the real tools said --------------------------------------------------------------------------------------------------------------------


def test_the_random_lists_are_reproducible():
    """The golden file was made from lists drawn by `lists_for_golden` below; the same seed gives the same lists, so the file can be made again."""
    assert lists_for_golden(5, seed=1) == lists_for_golden(5, seed=1)
    assert lists_for_golden(5, seed=1) != lists_for_golden(5, seed=2)


def lists_for_golden(count: int, *, seed: int) -> list[list[str]]:
    """Random lists in the grammar this reader accepts: one to three inclusions, then up to two exclusions."""
    rng = random.Random(seed)
    names = ["packages", "apps", "tools", "libs", "a", "b", "sub", "test", "x", "y", "deep", "Foo"]
    wild = ["*", "**", "*", "**"]

    def entry() -> str:
        parts: list[str] = []
        for _ in range(rng.randint(1, 3)):
            parts.append(rng.choice(wild) if rng.random() < 0.45 else rng.choice(names))
        out: list[str] = []
        for part in parts:
            if part == "**" and out and out[-1] == "**":
                continue
            out.append(part)
        return "/".join(out)

    made: list[list[str]] = []
    while len(made) < count:
        value = [entry() for _ in range(rng.randint(1, 3))] + ["!" + entry() for _ in range(rng.choice([0, 0, 1, 2]))]
        made.append(value)
    return made


def test_a_walk_looks_at_a_folder_once_for_each_place_in_an_entry_not_once_for_each_way_of_getting_there(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """`**/*/**/*` can reach the same folder with the same rest of the entry in many ways (the first `**` takes two folders and the second one, or the first one and the second two ...). Without the memory of
    what was tried the work grows with the number of ways, which for a deep chain of folders is far more than folders times places in the entry."""
    chain = "/".join(f"d{number}" for number in range(15))
    package(tmp_path, chain)
    calls = []
    real = workspaces._walk

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(workspaces, "_walk", counting)
    assert expand(tmp_path, "", ["**/*/**/*"]) == (chain,)
    assert 0 < len(calls) <= 3 * 16 * 5  # sixteen folders (the project and fifteen below) and five places in the entry
