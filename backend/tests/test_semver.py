"""Slice BR, task 1: does a workspace package's version satisfy the range somebody asked for (`conductor/semver.py`, docs/yarn-pnpm-workspaces.md)?

Yarn 1 links a package to the workspace of that name when the workspace's version satisfies the range, and goes to the registry when it does not. A yarn.lock has no entry for the first and has one
for the second, so the converter has to make the SAME decision. Doing it with a small reader of our own (nothing here may run a package manager on the project's files) is only safe when the reader
is as strict as the real one and says "no" whenever it does not understand a range: a "no" costs a refusal in words, a wrong "yes" would write a lockfile npm does not agree with.

The table is the grammar; the last tests ask the real `semver` package that npm itself uses, on thousands of random pairs.
"""

from __future__ import annotations

import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from skillforge.conductor.semver import satisfies, workspace_range

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed here")


# ---- the grammar -----------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "version, spec, expected",
    [
        ("1.2.3", "1.2.3", True),
        ("1.2.3", "1.2.4", False),
        ("1.2.3", "=1.2.3", True),
        ("1.2.3", "v1.2.3", True),
        ("1.2.3", "=v1.2.3", True),
        ("1.2.3", "*", True),
        ("1.2.3", "", True),
        ("1.2.3", "  ", True),
        ("1.2.3", "x", True),
        ("1.2.3", "X", True),
        ("1.9.9", "1.x", True),
        ("2.0.0", "1.x", False),
        ("1.2.9", "1.2.x", True),
        ("1.3.0", "1.2.*", False),
        ("1.5.0", "1", True),
        ("2.0.0", "1", False),
        ("1.2.9", "1.2", True),
        ("1.3.0", "1.2", False),
        # caret: nothing that changes the first non-zero part
        ("1.9.0", "^1.2.3", True),
        ("2.0.0", "^1.2.3", False),
        ("1.2.2", "^1.2.3", False),
        ("0.2.9", "^0.2.3", True),
        ("0.3.0", "^0.2.3", False),
        ("0.0.3", "^0.0.3", True),
        ("0.0.4", "^0.0.3", False),
        ("1.9.0", "^1.2", True),
        ("0.9.0", "^0", True),
        ("1.0.0", "^0", False),
        ("0.0.9", "^0.0", True),
        ("0.1.0", "^0.0", False),
        ("1.2.3", "^1.x", True),
        ("1.2.3", "^x", True),
        # tilde: patch changes only (minor when only the major is given)
        ("1.2.9", "~1.2.3", True),
        ("1.3.0", "~1.2.3", False),
        ("1.9.0", "~1", True),
        ("2.0.0", "~1", False),
        ("1.2.9", "~1.2", True),
        # comparators and sets
        ("1.5.0", ">=1.0.0 <2.0.0", True),
        ("2.0.0", ">=1.0.0 <2.0.0", False),
        ("1.0.1", ">1.0.0", True),
        ("1.0.0", ">1.0.0", False),
        ("1.0.0", "<=1.0.0", True),
        ("1.0.0", "<1.0.0", False),
        ("2.0.0", ">1", True),  # ">1" is ">=2.0.0": 1.x is not greater than 1
        ("1.9.0", ">1", False),
        ("1.9.0", "<=1", True),
        ("2.0.0", "<=1", False),
        ("2.0.0", "<2", False),
        ("1.2.3", ">= 1.0.0", True),  # space after the operator
        ("1.2.3", "^ 1.0.0", True),
        ("1.0.5", "~  1.0.0", True),
        ("1.0.0", "> =1.0.0", True),  # the space after the operator is dropped once, so this is `>=1.0.0` (and `> = 1.0.0` is refused: it is in the next table)
        ("0.9.9", "> =1.0.0", False),
        ("1.0.0", "< =1.0.0", True),
        ("1.0.1", "< =1.0.0", False),
        ("3.1.0", "^1 || ^3", True),
        ("2.1.0", "^1 || ^3", False),
        ("3.1.0", "^1||^3", True),
        ("1.2.3", "1.0.0 - 2.0.0", True),
        ("2.0.1", "1.0.0 - 2.0.0", False),
        ("2.9.9", "1.2 - 2", True),
        ("3.0.0", "1.2 - 2", False),
        ("1.2.3", "1.2.3 - 1.2.3", True),
        ("1.1.9", "1.2 - 2", False),
        # a prerelease is only matched by a range that names a prerelease of the same version
        ("1.0.0-beta.1", "^1.0.0", False),
        ("1.0.0-beta.1", "*", False),
        ("1.0.0-beta.1", ">=1.0.0-beta.0 <2.0.0", True),
        ("1.0.1-beta", ">=1.0.0-beta.0 <2.0.0", False),
        ("1.0.0-beta.1", "^1.0.0-beta.0", True),
        ("1.0.1-beta.1", "^1.0.0-beta.0", False),
        ("1.0.0-beta.1", "1.0.0-beta.1", True),
        ("1.0.0-beta.2", "1.0.0-beta.1", False),
        ("1.0.0-rc.1", "1.0.0-beta.1 || 1.0.0-rc.1", True),
        ("1.0.0", "^1.0.0-beta.0", True),
        ("1.0.0+build.5", "1.0.0", True),  # build metadata never counts
        ("1.2.0-beta.0", "* || ~1.2.0-0", False),  # npm's own quirk: an alternative that is `*` makes the whole range `*`, and no prerelease satisfies that
        ("1.2.0-beta.0", "~1.2.0-0", True),
        ("1.2.0", "* || ~1.2.0-0", True),
    ],
)
def test_a_version_satisfies_a_range_as_node_semver_says(version: str, spec: str, expected: bool):
    assert satisfies(version, spec) is expected


@pytest.mark.parametrize(
    "spec",
    [  # the real library accepts some of these (an empty side of `||`, a trailing line break): this reader is stricter on purpose, and a "no" is only ever a refusal in words
        "latest", "next", "beta", "workspace:*", "workspace:^", "npm:foo@1", "file:../a", "link:../a", "git+https://x/y.git", "https://x/y.tgz", "user/repo", "1.2.3.4", "^1.2.3.4",
        "1.2.3-", "1..3", "^", "~", ">=", ">=>1.0.0", "1.2.3 -", "- 1.2.3", "||", "1.2.3 ||", "|| 1.2.3", "1.2.3 - 2.0.0 - 3.0.0", "1.x.3", "*.1", "01.2.3", "1.02.3", "1.2.03",
        "99999999999999999999.0.0", "^1.2.3 junk", "1.2.3\n", "\t1.2.3\x00", "1.2.3#abc",
        # found by the independent review: npm's `semver` says "no" to a doubled `=` (and to one inside a hyphen range), and this reader said "yes"
        "==1.2.3", ">==1.2.3", "<==1.2.3", "<= =1.2.3", ">= =1.2.3", "=1.0.0 - 2.0.0", "1.0.0 - =2.0.0", "=1.0.0 - =2.0.0", "v=1.2.3", "1.0.0 - v=2.0.0",
        # an `=` with a space on BOTH sides: npm trims the space after an operator once, so `> =1.2.3` is `>=1.2.3` and `> = 1.2.3` is `>= 1.2.3`, a comparator with a space in it, which it refuses
        "> = 0", "< = 3", ">  = 0", "<= = 0", "^ = 1.2.3", "= = 1.2.3",
        # npm reads these; this reader does not (a "no" costs a refusal in words, never a wrong lockfile)
        "^=1.2.3", "~=1.2.3",
    ],
)
def test_a_range_the_reader_does_not_understand_is_not_satisfied(spec: str):
    assert satisfies("1.2.3", spec) is False


@pytest.mark.parametrize("version", ["", "1.2", "1", "v1.2.3", "^1.2.3", "01.2.3", "1.2.3.4", "latest", "1.2.3\n", "1.2.3-", "a.b.c", "1.2.3 "])
def test_only_an_exact_version_is_a_version(version: str):
    assert satisfies(version, "*") is False


@pytest.mark.parametrize("version", ["0.0.0", "10.20.30", "1.2.3-alpha.1", "1.2.3-0.3.7", "1.2.3+build", "1.2.3-x.7.z.92+exp.sha.5114f85"])
def test_every_kind_of_exact_version_is_read(version: str):
    assert satisfies(version, version.split("+")[0]) is True


def test_a_very_long_range_is_not_satisfied_and_does_not_take_long():
    assert satisfies("1.2.3", "1.2.3 || " * 5000 + "1.2.3") is False  # past the length a plain range may have
    assert satisfies("1.2.3", " " * 100_000 + "1.2.3") is False


# ---- `workspace:` ----------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "spec, version, expected",
    [
        ("workspace:*", "1.2.3", "1.2.3"),
        ("workspace:^", "1.2.3", "^1.2.3"),
        ("workspace:~", "1.2.3", "~1.2.3"),
        ("workspace:^1.0.0", "1.2.3", "^1.0.0"),
        ("workspace:1.2.3", "1.2.3", "1.2.3"),
        ("workspace:>=1.0.0 <2.0.0", "1.2.3", ">=1.0.0 <2.0.0"),
        ("workspace:^1.0.0", "2.0.0", None),  # the workspace is not in the range it is asked for
        ("workspace:1.2.4", "1.2.3", None),
        ("workspace:*", "1.2.3-beta.1", "1.2.3-beta.1"),
        ("workspace:^", "1.2.3-beta.1", "^1.2.3-beta.1"),
        ("workspace:*", "", None),  # a package with no version cannot be linked by version
        ("workspace:*", "latest", None),
        ("workspace:other@*", "1.2.3", None),  # an alias: the package is under another name
        ("workspace:../b", "1.2.3", None),  # a path
        ("workspace:", "1.2.3", None),
        ("workspace", "1.2.3", None),
        ("^1.0.0", "1.2.3", None),  # not a workspace: spec: it is not translated here
        ("workspace:latest", "1.2.3", None),
        ("workspace:file:../b", "1.2.3", None),
        # build metadata is not part of what npm is told (it ignores it when it compares, and a `+` in a request is not a plain range)
        ("workspace:*", "1.2.3+build.5", "1.2.3"),
        ("workspace:^", "1.2.3+build.5", "^1.2.3"),
        ("workspace:~", "1.2.3-beta.1+exp.sha.5", "~1.2.3-beta.1"),
        # a range after `workspace:` is written as it is, an open one too (not turned into the version)
        ("workspace:x", "1.2.3", "x"),
        ("workspace:1.x", "1.2.3", "1.x"),
        # a spec that is LONGER than `workspace:` and does not start with it is not read as one (the text after the first ten characters is never looked at)
        ("^1.0.0 || ^2.0.0", "2.1.0", None),
        ("xxxxxxxxxx*", "1.2.3", None),
        ("0123456789^", "1.2.3", None),
    ],
)
def test_a_workspace_specifier_is_written_for_npm_as_the_range_it_stands_for(spec: str, version: str, expected: str | None):
    assert workspace_range(spec, version) == expected


# ---- the real thing --------------------------------------------------------------------------------------------------------------------------


def _real_semver() -> Path | None:
    """npm's own copy of the `semver` package, the one npm decides with."""
    npm = shutil.which("npm")
    if npm is None:
        return None
    try:
        root = subprocess.run([npm, "root", "-g"], capture_output=True, text=True, timeout=60, check=False).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    found = Path(root) / "npm" / "node_modules" / "semver"
    return found if (found / "package.json").is_file() else None


def _ask_semver(library: Path, pairs: list[tuple[str, str]]) -> list[bool]:
    script = (
        "const s=require(process.argv[1]);const pairs=JSON.parse(require('fs').readFileSync(0,'utf8'));"
        "process.stdout.write(JSON.stringify(pairs.map(([v,r])=>{try{return s.satisfies(v,r)}catch(e){return false}})))"
    )
    run = subprocess.run(["node", "-e", script, str(library)], input=json.dumps(pairs), capture_output=True, text=True, timeout=120, check=True)
    return json.loads(run.stdout)


@pytest.fixture(scope="module")
def real_semver() -> Path:
    found = _real_semver()
    if found is None:
        pytest.skip("node is not installed here (or npm's own semver package is not found)")
    return found


def _number(rng: random.Random) -> str:
    return str(rng.choice([0, 0, 1, 1, 2, 3, 10]))


def _partial(rng: random.Random, allow_pre: bool = True) -> str:
    wild = rng.choice(["x", "X", "*"])
    kind = rng.random()
    major = _number(rng)
    if kind < 0.1:
        return wild
    if kind < 0.3:
        return major
    if kind < 0.45:
        return f"{major}.{wild}"
    if kind < 0.6:
        return f"{major}.{_number(rng)}"
    if kind < 0.7:
        return f"{major}.{_number(rng)}.{wild}"
    text = f"{major}.{_number(rng)}.{_number(rng)}"
    if allow_pre and rng.random() < 0.25:
        text += "-" + rng.choice(["beta", "beta.1", "rc.2", "0", "alpha.beta"])
    return text


def _simple(rng: random.Random) -> str:
    operator = rng.choice(["", "", "^", "~", ">=", ">", "<=", "<", "=", "^", "~"])
    space = rng.choice(["", "", " "]) if operator else ""
    prefix = rng.choice(["", "", "", "v"])
    return f"{operator}{space}{prefix}{_partial(rng)}"


def _range(rng: random.Random) -> str:
    sets = []
    for _ in range(rng.choice([1, 1, 1, 2, 3])):
        if rng.random() < 0.15:
            sets.append(f"{_partial(rng)} - {_partial(rng)}")
        else:
            sets.append(" ".join(_simple(rng) for _ in range(rng.choice([1, 1, 2, 3]))))
    return rng.choice([" || ", "||", " ||  "]).join(sets)


def _version(rng: random.Random) -> str:
    text = f"{_number(rng)}.{_number(rng)}.{_number(rng)}"
    if rng.random() < 0.2:
        text += "-" + rng.choice(["beta", "beta.1", "rc.2", "0", "alpha.beta", "beta.0"])
    if rng.random() < 0.05:
        text += "+build.1"
    return text


@needs_node
def test_the_real_semver_agrees_on_thousands_of_random_ranges_and_versions(real_semver: Path):
    rng = random.Random(20261212)
    pairs = [(_version(rng), _range(rng)) for _ in range(20_000)]
    real = _ask_semver(real_semver, pairs)
    wrong = [(pair, mine, theirs) for pair, theirs in zip(pairs, real) if (mine := satisfies(*pair)) is not theirs]
    assert not wrong, f"{len(wrong)} of {len(pairs)} differ, first: {wrong[:5]}"
    assert 0.2 < sum(real) / len(real) < 0.8  # the pairs are interesting: neither all matches nor all misses


_NEAR_PIECES = ["=", "==", ">", "<", "^", "~", ">=", "=>", "<=", "=<", ">==", "<==", "^=", "~=", "~>", "<>", " ", "  ", "\t", "\n", "v", "V", "v=", "=v", "-", " - ", "||", "x", "*", "0", "01", "."]


def _near_range(rng: random.Random) -> str:
    """A range that is well-formed, with one or two small mistakes put in at random places: a doubled or swapped operator, an `=` or a `v` beside a hyphen, a space or a tab where there should be none. About
    half of these npm still reads, so there is a real answer to compare with on both sides."""
    text = _range(rng)
    for _ in range(rng.choice([0, 1, 1, 1, 2])):
        at = rng.randint(0, len(text))
        text = text[:at] + rng.choice(_NEAR_PIECES) + text[at:]
    return text


@needs_node
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_the_reader_never_says_yes_when_the_real_semver_says_no_on_ranges_that_are_nearly_right(real_semver: Path, seed: int):
    """Random characters (the next test) almost never make a valid version follow a doubled operator, so they cannot find a reader that is too generous about the shapes people really mistype. The
    independent review of slice BR started from well-formed ranges with a mistake put in, and found `==1.0.0`, `>==1.0.0`, `<= =1.0.0` and a `=` inside a hyphen range (72 to 98 in 60,000 pairs)."""
    rng = random.Random(seed)
    pairs = [(_version(rng), _near_range(rng)) for _ in range(20_000)]
    real = _ask_semver(real_semver, pairs)
    too_generous = [(pair, mine) for pair, theirs in zip(pairs, real) if (mine := satisfies(*pair)) and not theirs]
    assert not too_generous, f"{len(too_generous)} said yes where the real one says no, first: {too_generous[:5]}"
    assert 0.03 < sum(real) / len(real) < 0.9  # about 8% are ranges npm still reads (1,600 of 20,000): the check has real matches to compare, and mistakes that make npm say no


@needs_node
def test_the_reader_never_says_yes_when_the_real_semver_says_no_even_on_junk(real_semver: Path):
    rng = random.Random(99)
    alphabet = list("0123456789.xX*^~<>=| -v+abcdefg:/@#\n\t_") + ["||", "- ", " - ", "beta", "-rc.1", ">=", "<="]
    pairs = [(_version(rng), "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 14)))) for _ in range(30_000)]
    real = _ask_semver(real_semver, pairs)
    too_generous = [(pair, mine) for pair, theirs in zip(pairs, real) if (mine := satisfies(*pair)) and not theirs]
    assert not too_generous, f"said yes where the real one says no: {too_generous[:5]}"
