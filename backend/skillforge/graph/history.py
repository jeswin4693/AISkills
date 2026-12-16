"""Git history: how often files change, and which files change together."""

from __future__ import annotations

import itertools
from pathlib import Path

from .gitenv import GIT_FAILURES, run_git

MAX_COMMITS = 1500
MAX_FILES_PER_COMMIT = 40  # bigger commits (mass renames, formatting) say nothing about coupling
MIN_SHARED = 2
MAX_PAIRS = 4000


Collected = tuple[int | None, dict[str, int], list[tuple[str, str, int, float]]]


def collect(root: Path, indexed: set[str]) -> Collected:
    """Returns (commits read or None outside git, churn per file, co-change pairs). `collect_with_notes` also says what was cut.

    A pair is (a, b, commits that touched both, shared / the smaller of the two files' commit counts).
    """
    commits, churn, co, _ = collect_with_notes(root, indexed)
    return commits, churn, co


def collect_with_notes(root: Path, indexed: set[str]) -> tuple[int | None, dict[str, int], list[tuple[str, str, int, float]], list[str]]:
    """`collect`, and a fourth value: notes saying what the two limits (MAX_COMMITS, MAX_PAIRS) left out. Nothing is cut without a note, and a note is made
    only when something really was cut: a history of exactly MAX_COMMITS commits, or exactly MAX_PAIRS pairs, is whole."""
    try:
        out = run_git(
            root,
            # one commit more than will be used: seeing it is the proof that older history exists. `--no-renames`: names only, so git never needs a file's content (a person's own partial clone
            # does not hold it and may not fetch it, docs/guarded-git-reads.md), and a repository's own `diff.renames` setting cannot change the answer
            "log", "--no-merges", "--no-renames", "--relative", "--name-only", "--pretty=format:%x00", "-n", str(MAX_COMMITS + 1),
            timeout=120,
        )
    except GIT_FAILURES:
        return None, {}, [], []
    if out.returncode != 0:
        return None, {}, [], []

    notes: list[str] = []
    if (root / ".git" / "shallow").is_file():  # git's own mark of a clone made with --depth: it holds only the newest commits, whatever MAX_COMMITS is
        notes.append("This repository is a shallow clone, so git history stops where the clone does: churn and co-change cover only the commits it holds.")
    blocks = out.stdout.decode("utf-8", errors="replace").split("\0")  # git prints one NUL per commit (also for one that changed no file), newest first
    if out.stdout.count(b"\0") > MAX_COMMITS:
        blocks = blocks[:-1]  # the oldest block is the extra commit: it only proved there is more, and is not counted
        notes.append(f"Only the newest {MAX_COMMITS:,} commits were read and the repository has more, so churn and co-change leave out older changes.")

    churn: dict[str, int] = {}
    pairs: dict[tuple[str, str], int] = {}
    commits = 0
    for block in blocks:
        names = [line.strip() for line in block.splitlines() if line.strip()]
        if not names:
            continue
        commits += 1
        files = sorted({n for n in names if n in indexed})
        for f in files:
            churn[f] = churn.get(f, 0) + 1
        if 2 <= len(names) <= MAX_FILES_PER_COMMIT:
            for a, b in itertools.combinations(files, 2):
                pairs[(a, b)] = pairs.get((a, b), 0) + 1

    co = [
        (a, b, n, round(n / min(churn[a], churn[b]), 3))
        for (a, b), n in pairs.items()
        if n >= MIN_SHARED
    ]
    co.sort(key=lambda t: (-t[2], -t[3], t[0], t[1]))
    if len(co) > MAX_PAIRS:
        notes.append(
            f"{len(co):,} pairs of files changed together in at least {MIN_SHARED} commits; only the strongest {MAX_PAIRS:,} are kept, so weaker co-change is not shown."
        )
    return commits, churn, co[:MAX_PAIRS], notes
