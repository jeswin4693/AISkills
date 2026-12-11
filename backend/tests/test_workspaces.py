"""Slice BQ, task 1: the strict reader of npm `workspaces` (`conductor/workspaces.py`, docs/npm-workspaces.md).

A root `package.json` lists the folders that hold the project's other packages (`"workspaces": ["packages/*"]`). The file is the project's, so the list is read as strictly as everything else here:
only plain relative folder names, at most one `*` and only as the last name, nothing that npm's glob would read as something else. Folders are listed with links never followed.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from skillforge.conductor import workspaces
from skillforge.conductor.workspaces import MAX_WORKSPACES, WorkspaceRefused, expand, matches, name_ok, read_patterns
from tests.test_deps import folder_link


def refusal(call, *args, **kwargs) -> str:
    with pytest.raises(WorkspaceRefused) as caught:
        call(*args, **kwargs)
    return " | ".join(caught.value.reasons)


# ---- the patterns ---------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (["packages/*"], ("packages/*",)),
        (["packages/*", "tools/cli"], ("packages/*", "tools/cli")),
        (["apps/web"], ("apps/web",)),
        (["./packages/*"], ("packages/*",)),  # npm accepts a leading `./`; it is the same folder
        (["packages/*/"], ("packages/*",)),  # and a trailing slash
        (["packages/*", "packages/*"], ("packages/*",)),  # written twice is one
        (["a/b/c/*"], ("a/b/c/*",)),
        (["*"], ("*",)),  # every folder of the project that holds a package.json
        (["my.pkgs/the-libs_2/*"], ("my.pkgs/the-libs_2/*",)),
    ],
)
def test_a_plain_list_of_folders_is_read(value: list[str], expected: tuple[str, ...]):
    assert read_patterns(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "packages/*",  # a string, not a list
        {"packages": ["packages/*"]},  # Yarn's object form: not npm's
        None,
        [],  # no folder at all
        [1],
        [None],
        [["packages/*"]],
        [""],
        ["."],
        ["./"],
        ["packages/**"],  # a glob that looks in every folder below
        ["**"],
        ["**/pkg"],
        ["*/pkg"],  # a `*` that is not the last name
        ["pa*ges/*"],  # a `*` inside a name
        ["packages/p*"],
        ["packages/?"],
        ["packages/[ab]"],
        ["packages/{a,b}"],
        ["!packages/skip"],  # a negation
        ["packages/*", "!packages/skip"],
        ["../outside"],
        ["packages/../outside"],
        ["packages/./a"],
        ["/abs/path"],
        ["C:/abs"],
        ["packages\\a"],
        ["packages//a"],
        [".hidden/*"],
        ["packages/.hidden"],
        ["node_modules/*"],
        ["packages/node_modules"],
        ["packages/a b"],
        ["packages/\u00e9"],
        ["packages/a\nb"],
        ["packages/a\x00"],
        ["a/b/c/d/e"],  # more than four levels
        ["x" * 101],  # a name over 100 characters
        [f"p{i}/*" for i in range(51)],  # more than 50 lists
    ],
)
def test_anything_else_in_the_list_is_refused_in_words(value: object):
    assert refusal(read_patterns, value)


def test_a_refusal_never_repeats_what_the_file_wrote():
    said = refusal(read_patterns, ["packages/\u202e-marker-9f3a"])
    assert "marker-9f3a" not in said and "\u202e" not in said


# ---- which folder a list covers -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("patterns", "rel", "expected"),
    [
        (("packages/*",), "packages/a", True),
        (("packages/*",), "packages/a/b", False),  # one level only
        (("packages/*",), "packages", False),
        (("packages/*",), "other/a", False),
        (("packages/*",), "packagesx/a", False),
        (("tools/cli",), "tools/cli", True),
        (("tools/cli",), "tools/cli/src", False),
        (("tools/cli",), "tools", False),
        (("a/*", "b/*"), "b/x", True),
        (("*",), "anything", True),
        (("*",), "any/thing", False),
        (("packages/*",), "", False),
        (("*",), "", False),  # no folder at all is never covered, not even by the plain star
    ],
)
def test_a_folder_is_covered_by_the_pattern_that_names_it(patterns: tuple[str, ...], rel: str, expected: bool):
    assert matches(patterns, rel) is expected


# ---- the names ------------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["a", "b2", "@demo/a", "my.pkg", "pkg_1", "a~b", "@my-org/core-lib", "x" * 100, "@" + "s" * 100 + "/" + "n" * 100])
def test_a_workspace_name_the_box_can_use_is_accepted(name: str):
    assert name_ok(name)


@pytest.mark.parametrize("name", ["", "A b", "node_modules", "@/a", "@demo", "@demo/", ".a", "a/b", "@a/b/c", "x" * 101, "@" + "s" * 101 + "/n", "a\n", "\u00e9", "a:b", "a,b", None, 5])
def test_any_other_workspace_name_is_not(name: object):
    assert not name_ok(name)


# ---- the folders on disk --------------------------------------------------------------------------------------------------------------------


def package(root: Path, rel: str) -> None:
    (root / rel).mkdir(parents=True, exist_ok=True)
    (root / rel / "package.json").write_text("{}", encoding="utf-8")


def test_a_star_lists_the_folders_that_hold_a_package_json(tmp_path: Path):
    for rel in ("packages/b", "packages/a", "packages/c"):
        package(tmp_path, rel)
    (tmp_path / "packages" / "docs").mkdir()  # a folder with no package.json is not a workspace
    (tmp_path / "packages" / "notes.txt").write_text("x", encoding="utf-8")
    assert expand(tmp_path, "", ("packages/*",)) == ("packages/a", "packages/b", "packages/c")  # sorted, so the same every time


def test_a_star_skips_hidden_and_node_modules_folders(tmp_path: Path):
    package(tmp_path, "packages/a")
    package(tmp_path, "packages/.hidden")
    package(tmp_path, "packages/node_modules")
    assert expand(tmp_path, "", ("packages/*",)) == ("packages/a",)


def test_a_folder_that_is_a_link_is_not_followed(tmp_path: Path):
    package(tmp_path, "packages/a")
    package(tmp_path / "elsewhere", "b")
    folder_link(tmp_path / "packages" / "b", tmp_path / "elsewhere" / "b")
    assert expand(tmp_path, "", ("packages/*",)) == ("packages/a",)


def test_a_literal_folder_must_hold_a_package_json(tmp_path: Path):
    package(tmp_path, "tools/cli")
    assert expand(tmp_path, "", ("tools/cli",)) == ("tools/cli",)
    (tmp_path / "tools" / "empty").mkdir()
    assert "tools/empty" in refusal(expand, tmp_path, "", ("tools/empty",))
    assert refusal(expand, tmp_path, "", ("tools/missing",))


def test_a_literal_folder_that_is_a_link_is_refused(tmp_path: Path):
    package(tmp_path / "elsewhere", "b")
    (tmp_path / "tools").mkdir()
    folder_link(tmp_path / "tools" / "b", tmp_path / "elsewhere" / "b")
    assert refusal(expand, tmp_path, "", ("tools/b",))


def test_two_patterns_naming_one_folder_give_it_once(tmp_path: Path):
    package(tmp_path, "packages/a")
    assert expand(tmp_path, "", ("packages/*", "packages/a")) == ("packages/a",)


def test_a_list_that_matches_nothing_is_refused(tmp_path: Path):
    (tmp_path / "packages").mkdir()
    assert "no folder" in refusal(expand, tmp_path, "", ("packages/*",))
    assert "no folder" in refusal(expand, tmp_path, "", ("missing/*",))


def test_the_folders_are_looked_for_below_the_workspace_root(tmp_path: Path):
    package(tmp_path, "frontend/packages/a")
    package(tmp_path, "packages/z")  # not below the root that asked
    assert expand(tmp_path, "frontend", ("packages/*",)) == ("packages/a",)


def test_the_most_workspaces_is_a_limit_that_is_said(tmp_path: Path):
    for i in range(MAX_WORKSPACES):
        package(tmp_path, f"packages/p{i:02d}")
    assert len(expand(tmp_path, "", ("packages/*",))) == MAX_WORKSPACES
    package(tmp_path, "packages/p99")
    said = refusal(expand, tmp_path, "", ("packages/*",))
    assert str(MAX_WORKSPACES) in said and "p99" not in said


def test_a_folder_name_the_box_cannot_use_is_left_out_with_a_word_about_it(tmp_path: Path):
    package(tmp_path, "packages/a")
    package(tmp_path, "packages/has space")
    said = refusal(expand, tmp_path, "", ("packages/*",))
    assert "plain" in said and "has space" not in said  # a folder name of the project is never repeated


def test_the_limits_are_the_documented_ones():
    assert (workspaces.MAX_WORKSPACES, workspaces.MAX_PATTERNS, workspaces.MAX_DEPTH) == (20, 50, 4)


# ---- the edges of every limit ---------------------------------------------------------------------------------------------------------------


def test_exactly_the_most_entries_are_read_and_one_more_is_not():
    assert len(read_patterns([f"p{i}/*" for i in range(workspaces.MAX_PATTERNS)])) == workspaces.MAX_PATTERNS
    assert refusal(read_patterns, [f"p{i}/*" for i in range(workspaces.MAX_PATTERNS + 1)])


def test_a_folder_of_exactly_the_most_entries_is_looked_through_and_one_more_is_too_many(tmp_path: Path):
    folder = tmp_path / "packages"
    folder.mkdir()
    for i in range(workspaces.MAX_LISTED - 1):
        (folder / f"n{i}").mkdir()  # no package.json: not workspaces, but they are entries
    package(tmp_path, "packages/real")
    assert expand(tmp_path, "", ("packages/*",)) == ("packages/real",)  # exactly the limit: all of them were looked at
    (folder / "one-more").mkdir()
    said = refusal(expand, tmp_path, "", ("packages/*",))
    assert "too many" in said and str(workspaces.MAX_LISTED).replace("000", ",000") in said


def test_a_plain_star_lists_the_folders_directly_below_the_workspace_root(tmp_path: Path):
    package(tmp_path, "a")
    package(tmp_path, "b")
    package(tmp_path, "c/d")  # two levels down: not covered
    (tmp_path / "docs").mkdir()
    assert expand(tmp_path, "", ("*",)) == ("a", "b")
    assert expand(tmp_path, "c", ("*",)) == ("d",)


def test_the_object_form_is_refused_with_words_about_it_and_a_non_list_with_other_words():
    assert "object" in refusal(read_patterns, {"packages": ["a"]})
    assert "not a list" in refusal(read_patterns, "packages/*")
    assert "object" not in refusal(read_patterns, "packages/*")


# ---- slice BQ review ------------------------------------------------------------------------------------------------------------------------


def test_the_object_form_is_refused_without_claiming_whose_form_it_is():
    """npm itself also reads `{"packages": [...]}` (a form Yarn made common): it is not read HERE, and the words must not say it is something npm does not know."""
    said = refusal(read_patterns, {"packages": ["a"]})
    assert "object" in said and "only a plain list of folders is read" in said and "Yarn" not in said and "npm's form" not in said


def make_package(folder: Path) -> None:
    folder.mkdir(parents=True)
    (folder / "package.json").write_text("{}", encoding="utf-8")


@pytest.mark.parametrize("pattern", ["Packages/a", "packages/A", "PACKAGES/A", "Packages/*"])
def test_a_folder_must_be_spelled_as_it_is_on_disk(tmp_path: Path, pattern: str):
    """On Windows `Packages/a` finds `packages/a`; the box would then be told `/skill/Packages/a` and the lockfile could agree with the wrong spelling. A folder is read only under its real name, on every system."""
    make_package(tmp_path / "packages" / "a")
    assert expand(tmp_path, "", ("packages/a",)) == ("packages/a",)
    assert expand(tmp_path, "", ("packages/*",)) == ("packages/a",)
    with pytest.raises(WorkspaceRefused):
        expand(tmp_path, "", (pattern,))


def test_the_spelling_of_a_folder_below_the_base_is_judged_the_same_way(tmp_path: Path):
    make_package(tmp_path / "sub" / "packages" / "a")
    assert expand(tmp_path, "sub", ("packages/a",)) == ("packages/a",)
    with pytest.raises(WorkspaceRefused):
        expand(tmp_path, "sub", ("Packages/a",))


def test_every_listing_counts_toward_one_total_for_the_whole_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Each pattern may list a big folder, but 50 patterns times a big folder is a hundred thousand entries read for one preview (about ten seconds, measured), and the preview reads once for every
    folder it offers. The total across the whole list is bounded too."""
    monkeypatch.setattr(workspaces, "MAX_LISTED", 10)
    monkeypatch.setattr(workspaces, "MAX_LISTED_TOTAL", 25)
    for name, count in (("p1", 10), ("p2", 10), ("p3", 5)):
        make_package(tmp_path / name / "pkg")
        for number in range(count - 1):
            (tmp_path / name / f"file{number}").write_text("x", encoding="utf-8")
    patterns = ("p1/*", "p2/*", "p3/*")
    assert expand(tmp_path, "", patterns) == ("p1/pkg", "p2/pkg", "p3/pkg")  # 10 + 10 + 5 = exactly the total
    (tmp_path / "p3" / "one-more").write_text("x", encoding="utf-8")
    said = refusal(expand, tmp_path, "", patterns)
    assert "in all" in said and "25" in said


def test_the_whole_total_is_below_what_the_per_folder_bound_alone_would_allow():
    assert workspaces.MAX_LISTED_TOTAL < workspaces.MAX_PATTERNS * workspaces.MAX_LISTED
    assert workspaces.MAX_LISTED_TOTAL >= workspaces.MAX_LISTED  # a single big folder that the per-folder bound accepts is not refused by the total


@pytest.mark.parametrize("error", [OSError("the disk said no"), ValueError("embedded null byte")])
def test_a_spelling_that_the_system_cannot_check_is_not_taken_as_right(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception):
    """When the two spellings cannot even be compared the folder is not read: a failed check is never a yes."""
    make_package(tmp_path / "packages" / "a")

    def fails(path):
        raise error

    with monkeypatch.context() as patched:
        patched.setattr(workspaces.os.path, "realpath", fails)
        with pytest.raises(WorkspaceRefused):
            expand(tmp_path, "", ("packages/a",))


# ---- slice BR: Yarn's object form and pnpm's own list ------------------------------------------------------------------------------------------


def test_yarns_object_form_is_read_when_it_is_asked_for():
    assert read_patterns({"packages": ["packages/*", "apps/web"]}, allow_object=True) == ("packages/*", "apps/web")
    assert read_patterns({"packages": ["a"], "nohoist": []}, allow_object=True) == ("a",)  # an empty nohoist asks for nothing


def test_the_object_form_is_still_refused_unless_it_is_asked_for():
    assert "object" in refusal(read_patterns, {"packages": ["a"]})


@pytest.mark.parametrize(
    "value",
    [
        {"packages": ["a"], "nohoist": ["**/react"]},
        {"packages": ["a"], "nohoist": {}},
        {"packages": ["a"], "nohoist": ""},
        {"packages": ["a"], "other": 1},
        {"nohoist": []},
        {},
        {"packages": "a"},
        {"packages": {"x": 1}},
        {"packages": []},
        {"packages": [".."]},
        {"packages": ["**"]},
    ],
)
def test_the_object_form_with_anything_but_a_plain_list_of_folders_is_refused_in_words(value: object):
    assert refusal(read_patterns, value, allow_object=True)


def test_a_refused_object_form_names_nohoist_and_never_repeats_what_it_held():
    said = refusal(read_patterns, {"packages": ["a"], "nohoist": ["SECRET-MARKER-7Q"]}, allow_object=True)
    assert "nohoist" in said and "SECRET-MARKER-7Q" not in said
    said = refusal(read_patterns, {"packages": ["a"], "SECRET-MARKER-7Q": 1}, allow_object=True)
    assert "SECRET-MARKER-7Q" not in said


def test_the_words_of_a_refusal_name_the_list_they_are_about():
    label = "'packages' in pnpm-workspace.yaml"
    assert refusal(read_patterns, ["../x"], label=label).startswith(f"Entry 1 of {label}")
    assert label in refusal(read_patterns, "packages/*", label=label)
    assert label in refusal(read_patterns, [], label=label)
    assert label in refusal(read_patterns, ["a"] * 51 + [str(i) for i in range(51)], label=label)
    assert "'workspaces'" in refusal(read_patterns, ["../x"])  # the default is what it always was


def test_the_object_form_and_nohoist_refusals_name_the_list_they_are_about_too():
    label = "'packages' in pnpm-workspace.yaml"
    assert label in refusal(read_patterns, {"packages": ["a"]}, label=label)  # the object form, where it is not read
    assert label in refusal(read_patterns, {"packages": ["a"], "nohoist": ["x"]}, label=label, allow_object=True)
    assert label in refusal(read_patterns, {"packages": ["a"], "other": 1}, label=label, allow_object=True)
    assert "'workspaces'" in refusal(read_patterns, {"packages": ["a"]})
    assert "'workspaces'" in refusal(read_patterns, {"packages": ["a"], "nohoist": ["x"]}, allow_object=True)
