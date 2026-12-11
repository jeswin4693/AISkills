"""Slice BS: the lists the real tools are asked about, and the merging of their answers between the two rounds (docs/workspace-globs.md).

Run from `backend/` (it imports the test helper that makes the random lists):

    python ../scripts/workspace-globs/make_cases.py stage1 <work folder>   # writes gc0..3.json (the lists, four parts) and drops_in.json (the pairs)
    ... run run_in_container.sh on <work folder>, prefix gout ...
    python ../scripts/workspace-globs/make_cases.py stage2 <work folder>   # reads gout0..3.json, writes stage1_all.json and the second round's gc0..3.json
    ... run run_in_container.sh again, prefix gout2_ ...
    python ../scripts/workspace-globs/build_golden.py <work folder> backend/tests/fixtures/workspace_globs/golden.json

Round one asks about every list the grammar allows (`_plain` for each entry, no entry after a `!` one, at least one inclusion): the lists this program refuses for the reasons found LATER (a `**` alone, an
exclusion that matches an inclusion's text) are in it on purpose, they are the evidence. Round two asks about a few more hand-written lists and about the form npm is given for every list with a `**` alone.
"""

import json
import random
import sys
from pathlib import Path

from skillforge.conductor.workspaces import WorkspaceRefused, _plain, read_patterns
from tests.test_workspace_globs import lists_for_golden

HAND = [
    ["packages/*"], ["packages/**"], ["packages/*/"], ["./packages/*"], ["packages/**/"], ["libs/**"], ["libs/*"], ["**/test"], ["**/sub"], ["**/*"],
    ["packages/**", "!packages/b"], ["packages/**", "!packages/b/"], ["packages/**", "!packages/a/**"], ["packages/**", "!**/sub"], ["packages/**", "!packages/*"],
    ["packages/*", "!packages/a", "!packages/b"], ["apps/*", "tools/*", "!apps/api"], ["**", "!packages/**"], ["**", "!**/test"], ["packages/*/*", "!packages/*/x"],
    ["packages/a/**"], ["packages/a/*"], ["packages/*/sub"], ["packages/**/sub"], ["packages/**/x/y"], ["Foo"], ["packages/Foo"], ["packages/foo"], ["packages/v1.2"], ["packages/.dot/d"],
    ["packages/.dot/*"], ["packages/*/d"], [".hidden/*"], ["apps/web/node_modules/*"], ["apps/**"], ["apps/*/node_modules/*"], ["packages/test/*"], ["packages/test/**"], ["packages/test"],
]
EXTRA = [
    ["packages/**", "!**/node_modules/**"], ["packages/*", "!node_modules"], ["**/x", "!**/node_modules"], ["*/**"], ["*/**", "!*"], ["*/**", "!**/test/**"], ["*/**", "!packages/*"],
    ["libs/**", "!libs/p/**"], ["packages/**/", "!packages/**/test/"], ["*/*", "!*/b"], ["packages/*", "!bower_components"], ["**/*", "!**/bower_components/**"],
    ["packages/**", "!packages/**/test"], ["packages/**", "!packages/a/**"], ["packages/*/*", "!packages/*/x"], ["apps/*", "packages/**", "!**/test/**", "!apps/api"],
    ["*", "!*"], ["packages/*", "!packages/*"], ["packages/*/*", "!packages/**"], ["packages/**", "!**"], ["**/test", "!**/test"], ["packages/a", "!packages/*"],
]


def grammatical(patterns: list[str]) -> bool:
    """A list of entries this reader's grammar allows (the rules that depend on a package manager are NOT applied: the tools are asked about those lists too)."""
    seen_exclusion = False
    for entry in patterns:
        plain = _plain(entry)
        if plain is None or (seen_exclusion and not plain.startswith("!")):
            return False
        seen_exclusion = seen_exclusion or plain.startswith("!")
    return any(not _plain(entry).startswith("!") for entry in patterns)


def entries(rng: random.Random, count: int) -> list[str]:
    names = ["packages", "apps", "a", "b", "test", "x", "Foo", "sub"]
    out: set[str] = set()
    while len(out) < count:
        parts = [rng.choice(["*", "**", "*"] if rng.random() < 0.5 else names) for _ in range(rng.randint(1, 4))]
        out.add("/".join(p for i, p in enumerate(parts) if not (p == "**" and i and parts[i - 1] == "**")))
    return sorted(out)


def write_chunks(work: Path, lists: list[list[str]]) -> None:
    for number in range(4):
        (work / f"gc{number}.json").write_text(json.dumps(lists[number::4]), encoding="utf-8")


def main() -> None:
    stage, work = sys.argv[1], Path(sys.argv[2])
    work.mkdir(parents=True, exist_ok=True)
    if stage == "stage1":
        seen: set[tuple[str, ...]] = set()
        lists: list[list[str]] = []
        for one in HAND + lists_for_golden(700, seed=2026):
            if tuple(one) not in seen and grammatical(one):
                seen.add(tuple(one))
                lists.append(one)
        write_chunks(work, lists)
        rng = random.Random(7)
        included, excluded = entries(rng, 120), entries(rng, 120)  # the pairs npm's own minimatch is asked about
        pairs = [[i, e] for i in included if _plain(i) for e in excluded if _plain("!" + e)]
        (work / "drops_in.json").write_text(json.dumps(pairs), encoding="utf-8")
        print(len(lists), "lists,", len(pairs), "pairs")
    elif stage == "stage2":
        first = [row for number in range(4) for row in json.loads((work / f"gout{number}.json").read_text(encoding="utf-8"))]
        (work / "stage1_all.json").write_text(json.dumps(first), encoding="utf-8")
        seen = {tuple(row["list"]) for row in first}
        extra = list(EXTRA)
        for row in first:  # what npm is given for a list with a `**` alone: the form this program reads it as for pnpm
            if "**" in row["list"]:
                try:
                    extra.append(list(read_patterns(row["list"], pnpm=True)))
                except WorkspaceRefused:
                    pass
        new = []
        for one in extra:
            if tuple(one) not in seen:
                seen.add(tuple(one))
                new.append(one)
        write_chunks(work, new)
        print(len(new), "more lists")
    else:
        sys.exit(__doc__)


main()
