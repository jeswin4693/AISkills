"""Slice BS, task 6: the folders this program picks for a workspace list are the folders the REAL tools pick (`conductor/workspaces.py`, docs/workspace-globs.md).

`fixtures/workspace_globs/golden.json` was made by asking the real tools, in a `node:22-slim` container, the same question about the same tree: npm 10.9.9 (`@npmcli/map-workspaces`, the library `npm` itself
calls), Yarn 1.22.22 (`yarn workspaces info --json`) and pnpm 9.15.9 (`pnpm ls -r --depth -1 --json`). The tree (`manifests`: every folder that holds a `package.json`) has the awkward places on purpose: a folder
that holds a package and has packages below it (`packages/a`), a hidden folder, a package inside `node_modules`, names that begin alike (`packages/a`, `packages/ab`, `packages/a-b`), a capital (`Foo`), a dot in a
name (`v1.2`), a folder with no package that has one below (`packages/empty`), and a project's own `package.json`. It has no link (this program never follows one, the tools do) and nothing below
`bower_components` (pnpm never matches it, npm and Yarn do; this program never does, and refuses the name as a literal one). About 60 lists were written by hand (a trailing slash, `./`, a `**` in the middle,
an exclusion of a folder and of the folders below it, `node_modules` in an exclusion) and the rest are random, in the grammar this program reads (`tests/test_workspace_globs.py::lists_for_golden`), kept
whether or not the program ends up reading them: the lists it REFUSES are in the file too, because they are the evidence that the refusals are needed.

What the tests say:

* where the three tools agree, so does this program (`*`, `**` anywhere, `!`, trailing slashes, `./`);
* where they do NOT agree, the program refuses the list (npm lists the project's own folder for a `**` alone, Yarn does too, pnpm never does; Yarn ignores `!`; npm drops an inclusion that an exclusion matches
  as text) or, for pnpm's `**`, reads it as the `*/**` that npm is then given, and npm's answer for that form is pnpm's answer for the original;
* the test that decides whether an exclusion matches an inclusion's text answers as npm's own `minimatch` did for thousands of pairs.

The file is data, made by the scripts named in the doc, and never edited by hand.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from skillforge.conductor.workspaces import MAX_WORKSPACES, WorkspaceRefused, _text_glob, expand, read_patterns

GOLDEN: dict[str, Any] = json.loads((Path(__file__).parent / "fixtures" / "workspace_globs" / "golden.json").read_text(encoding="utf-8"))
MANIFESTS: list[str] = GOLDEN["manifests"]
SKIP = "SKIP"  # Yarn was not asked: the list has an entry that starts with `!`, which Yarn 1 ignores


def folders(answer: Any) -> list[str] | str:
    """A tool's answer as folder names ('' is the project itself), or the text a tool that did not answer left."""
    return answer if isinstance(answer, str) else sorted("" if n < 0 else MANIFESTS[n] for n in answer)


CASES: list[dict[str, Any]] = [{"list": c["list"], **{tool: folders(c[tool]) for tool in ("npm", "yarn", "pnpm")}} for c in GOLDEN["cases"]]
BY_LIST = {tuple(case["list"]): case for case in CASES}


@pytest.fixture(scope="module")
def tree(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("golden")
    for folder in MANIFESTS:
        (root / folder).mkdir(parents=True, exist_ok=True)
        (root / folder / "package.json").write_text(json.dumps({"name": "p-" + "".join(c if c.isalnum() else "_" for c in folder), "version": "1.0.0"}), encoding="utf-8")
    (root / "packages" / "empty").mkdir(parents=True, exist_ok=True)
    return root


def read(patterns: list[str], **kwargs: bool) -> tuple[str, ...] | None:
    """What this program reads the list as, or None when it refuses."""
    try:
        return read_patterns(patterns, **kwargs)
    except WorkspaceRefused:
        return None


UNREAD, MISSING, NONE, TOO_MANY = "the list is not read", "a name with no star is not a folder that holds a package.json", "no folder", "too many folders"


def pick(tree: Path, patterns: list[str], **kwargs: bool) -> list[str] | str:
    """The folders this program picks, or one of the four words above for why it picks none. MISSING is a rule older than this slice: a name with no star has to be a real folder (a typo is far more likely
    than a wish to name nothing), where the tools quietly pick nothing for it."""
    read_as = read(patterns, **kwargs)
    if read_as is None:
        return UNREAD
    try:
        return sorted(expand(tree, "", read_as))
    except WorkspaceRefused as exc:
        said = exc.reasons[0]
        return MISSING if said.startswith("The folder '") else NONE if "matches no folder" in said else TOO_MANY if said.startswith("The project has more than") else said


def usable(answer: Any) -> list[str] | str:
    """What a tool said, in the form `pick` has: the folders, or why it picked none (nothing matched, or too many for one project)."""
    assert isinstance(answer, list), answer  # a tool that failed is not an answer: the file would be wrong
    return answer if 0 < len(answer) <= MAX_WORKSPACES else NONE if not answer else TOO_MANY


def agrees(got: list[str] | str, want: list[str] | str) -> bool:
    """This program and a tool picked the same folders, or both picked none for the same reason; the older rule about a name with no star is not a disagreement (it is counted by the callers)."""
    return got == MISSING or got == want


def without_root(answer: list[str]) -> list[str]:
    return [each for each in answer if each]


def test_the_file_is_large_and_covers_every_shape_of_list():
    lists = [case["list"] for case in CASES]
    assert len(lists) >= 750
    entries = [entry for one in lists for entry in one]
    assert any(e.startswith("!") for e in entries) and any(e == "**" for e in entries) and any("**" in e and e != "**" for e in entries)
    assert any(e.endswith("/") for e in entries) and any(e.startswith("./") for e in entries) and any(e.startswith("!") and "**" in e for e in entries)
    assert any("node_modules" in e for e in entries)
    assert any(case["npm"] == [] for case in CASES) and any(case["npm"] for case in CASES)  # lists that pick folders and lists that pick none
    assert sum(1 for case in CASES if any(e.startswith("!") for e in case["list"])) >= 300
    assert sum(1 for case in CASES if isinstance(case["yarn"], list)) >= 250
    assert not [case["list"] for case in CASES if any(isinstance(case[tool], str) and case[tool] != SKIP for tool in ("npm", "yarn", "pnpm"))]  # no tool failed on a list


# ---- the tools against each other ----------------------------------------------------------------------------------------------------------


def test_npm_and_pnpm_pick_the_same_folders_unless_the_list_has_a_double_star_alone_or_an_exclusion_npm_reads_as_text():
    """The ground this program stands on. The lists where they differ are the ones the reader refuses, and each difference has a reason that can be named."""
    different = [case for case in CASES if without_root(case["npm"]) != case["pnpm"]]
    assert different, "the file should hold the evidence for the refusals"
    for case in different:
        assert read(case["list"]) is None, case["list"]  # refused where npm's reading is the one that counts (npm and Yarn projects)
        as_pnpm = read(case["list"], pnpm=True)
        # for pnpm it is refused too, or it is a different list (a `**` alone becomes `*/**`) and test 3 below shows npm picks pnpm's folders for THAT list
        assert as_pnpm is None or list(as_pnpm) != case["list"], case["list"]


def test_yarn_lists_the_projects_own_folder_for_every_double_star_alone_and_npm_for_some_of_them():
    """Why a `**` alone is refused for npm and Yarn: Yarn counts the project's own folder every time; npm's library does for some lists (and not for others, by a rule nobody wrote down), so it cannot
    be read either way. pnpm's own project is always there and never a `workspaces` entry, which is why the file leaves it out of pnpm's answers."""
    bare = [case for case in CASES if "**" in case["list"] and not any(e.startswith("!") for e in case["list"])]
    assert len(bare) >= 40
    assert all("" in case["yarn"] for case in bare)
    assert 1 <= sum("" in case["npm"] for case in bare) < len(bare)
    assert all("" not in case["pnpm"] for case in CASES)


# ---- this program against the tools ----------------------------------------------------------------------------------------------------------


def test_the_folders_this_program_picks_are_the_folders_npm_and_pnpm_pick_for_every_list_it_reads(tree: Path):
    read_lists = missing = 0
    bad = []
    for case in CASES:
        got = pick(tree, case["list"])
        if got == UNREAD:
            continue  # refused: the tests above say why that is right
        read_lists += 1
        missing += got == MISSING
        if not agrees(got, usable(case["npm"])) or not agrees(got, usable(case["pnpm"])):
            bad.append((case["list"], got, usable(case["npm"]), usable(case["pnpm"])))
    assert read_lists >= 400 and 0 < missing < read_lists / 2
    assert bad == []


def test_the_folders_this_program_picks_for_a_pnpm_list_are_the_folders_pnpm_picks_and_the_folders_npm_picks_for_the_form_npm_is_given(tree: Path):
    checked = rewritten = 0
    bad = []
    for case in CASES:
        read_as = read(case["list"], pnpm=True)
        if read_as is None:
            continue
        checked += 1
        got = pick(tree, case["list"], pnpm=True)
        if not agrees(got, usable(case["pnpm"])):
            bad.append((case["list"], got, usable(case["pnpm"])))
        if "**" in case["list"]:  # a `**` alone: what npm is given is the `*/**` form
            assert list(read_as) != case["list"]
            rewritten += 1
            given = BY_LIST.get(tuple(read_as))  # the list npm is given must be one the real npm was asked about
            if given is None or without_root(given["npm"]) != case["pnpm"]:
                bad.append(("npm is given", case["list"], list(read_as)))
    assert checked >= 500 and rewritten >= 40
    assert bad == []


def test_the_folders_this_program_picks_are_the_folders_yarn_picks_for_every_list_yarn_reads_the_same_way(tree: Path):
    checked = 0
    bad = []
    for case in CASES:
        if case["yarn"] == SKIP:  # a `!` somewhere: Yarn 1 ignores it, so the list is refused for Yarn
            assert read(case["list"], yarn=True) is None, case["list"]
            continue
        if read(case["list"], yarn=True) is None:
            assert "**" in case["list"] and "" in case["yarn"], case["list"]  # the only other refusals: a `**` alone, for which Yarn counts the project's own folder
            continue
        checked += 1
        got = pick(tree, case["list"], yarn=True)
        if not agrees(got, usable(case["yarn"])):
            bad.append((case["list"], got, usable(case["yarn"])))
    assert checked >= 250
    assert bad == []


def why(patterns: list[str], **kwargs: bool) -> str:
    try:
        read_patterns(patterns, **kwargs)
    except WorkspaceRefused as exc:
        return " | ".join(exc.reasons)
    return ""


def test_the_lists_refused_only_for_the_text_rule_are_measured_and_some_of_them_are_lists_where_the_tools_differ():
    """Over-refusal is measured, not hidden: a list is refused for the text rule when no other rule is the reason; the tools gave different folders for some of them and the same for the rest."""
    marker = "read as a pattern, matches the text of entry"
    text_rule = [case for case in CASES if marker in why(case["list"], pnpm=True)]
    assert len(text_rule) >= 10
    different = [case for case in text_rule if without_root(case["npm"]) != case["pnpm"]]
    assert 2 <= len(different) <= len(text_rule)
    assert [case["list"] for case in different if read(case["list"], pnpm=True) is not None] == []  # a list where they differ is never read


# ---- the rule about an exclusion and the text of an inclusion ----------------------------------------------------------------------------------


def test_the_pair_rule_answers_as_npms_own_minimatch_did_for_every_pair_in_the_file():
    pairs = GOLDEN["drops"]
    assert len(pairs) >= 3000 and any(p[2] for p in pairs) and any(not p[2] for p in pairs)
    wrong = [(inclusion, exclusion, bool(says)) for inclusion, exclusion, says in pairs if _text_glob(exclusion.split("/"), inclusion.split("/")) != bool(says)]
    assert wrong == []
