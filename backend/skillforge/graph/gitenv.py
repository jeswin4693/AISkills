"""The environment every `git` call of the graph and of the evidence checks runs in.

Everything SkillForge keeps for a person (a downloaded copy of a repository, a build, a library) lives inside the data folder. When that folder
itself sits inside a git work tree, `git -C <copy> ls-files` or `git log` would climb out of the copy, find the PARENT repository and report its
files and history as if they were the copy's. `GIT_CEILING_DIRECTORIES` tells git not to look at, or above, the listed folders, so a folder inside
the data folder is only ever its own repository, or none.

A folder the person points at themselves (not inside the data folder) is left exactly as it was: a subfolder of a repository must keep working.

The second job of this file (slice CD, docs/guarded-git-reads.md): `run_git` is the ONE way the graph and the evidence checks start git. A repository's own files can name a program that git
starts (a `core.fsmonitor` command, a hook, a signature program, a clean filter, the same in a submodule), so a folder somebody else made could run a program as the person just by being
read. Every call therefore carries switches that a repository's own settings cannot undo, and never refreshes (writes) the person's index. A clean filter has a name the repository chooses, so no
fixed switch can turn it off: `filter_state` asks whether the repository's OWN settings define one, and the caller then does not run the one command (`status`) that would start it.
"""

from __future__ import annotations

import atexit
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .store import data_dir

# What `filter_state` answers. Only NO_FILTERS and UNREADABLE let `git status` run (or, for UNREADABLE, fail by itself as it always did).
NO_FILTERS = "the repository's own settings define no filter"
HAS_FILTERS = "the repository's own settings define a filter"
UNREADABLE = "git could not read the repository's settings"
UNKNOWN = "it is not known whether the repository defines a filter"
GIT_FAILURES = (OSError, subprocess.SubprocessError)  # what `run_git` raises when git is missing, cannot start or does not answer in time: a caller catches this and answers "no git"
_SCOPES = frozenset({"system", "global", "local", "worktree", "command"})  # the words `git config --show-scope` uses
_REPOSITORY_SCOPES = frozenset({"local", "worktree"})  # the repository's own files: the only settings somebody else can have written
_NAMES = ("filter.", "lfs.extension.")  # the setting names that can make git, or the person's trusted Git LFS filter, start a command of the repository's choosing
_ASKED_FOR = r"^(filter\.|lfs\.extension\.)"  # the same two, as the pattern `git config --get-regexp` takes

# The variables that aim git at ANOTHER repository, or at another view of this one (slice CG). Git reads them before it looks at any folder, so a `GIT_DIR` inherited from the shell, or from a git hook
# that started the server, would make `git -C <the folder asked about> ...` answer for that other repository: its files, its head, its history. `GIT_CONFIG` makes `git config` read another FILE
# instead of the repository's settings (so `filter_state` would miss a filter and `git status` would run it); `GIT_SHALLOW_FILE` and `GIT_GRAFT_FILE` cut or rewrite the history; the replace-object
# variables change which objects count. The list is git's own (`git rev-parse --local-env-vars`: the variables git itself clears when it runs git in another repository) minus the two that inject
# SETTINGS from the person's own environment (`GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT`: trusted like their global settings), plus `GIT_NAMESPACE` and `GIT_QUARANTINE_PATH`. A test compares it with the
# machine's git, so a newer git that adds a variable fails there until it is decided. A FIXED list and not every `GIT_*` as `conductor/gitrun.py` does: the tests keep the machine's real settings out
# with `GIT_CONFIG_NOSYSTEM` and `git_env` sets `GIT_CEILING_DIRECTORIES` on purpose, and both must reach git. Names are compared as they are: Python on Windows already gives every name in capitals
# (measured: `Git_Dir` reaches a child as `GIT_DIR`), and git on Linux does not read a lower-case one.
AIMING_VARIABLES = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR", "GIT_PREFIX", "GIT_IMPLICIT_WORK_TREE", "GIT_CONFIG", "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE",
    "GIT_NO_REPLACE_OBJECTS", "GIT_REPLACE_REF_BASE", "GIT_NAMESPACE", "GIT_QUARANTINE_PATH",
)


def git_env(root: Path | str) -> dict[str, str] | None:
    """`None` (run git in the environment as it is) unless `root` is strictly inside the data folder; then a copy of the environment with
    `GIT_CEILING_DIRECTORIES` set to the data folder, keeping any ceiling already set. Both paths are resolved (links, `..`, short names) and compared
    without regard to case on a disk that ignores it."""
    data = os.path.realpath(data_dir())
    folder = os.path.realpath(root)
    try:
        inside = os.path.commonpath([os.path.normcase(data), os.path.normcase(folder)]) == os.path.normcase(data)
    except ValueError:  # another drive, or one path relative and one absolute: not inside
        return None
    if not inside or os.path.normcase(folder) == os.path.normcase(data):
        return None
    env = dict(os.environ)
    existing = env.get("GIT_CEILING_DIRECTORIES", "")
    env["GIT_CEILING_DIRECTORIES"] = existing + os.pathsep + data if existing else data
    return env


_no_hooks: Path | None = None


def _empty_hooks_folder() -> Path:
    """One empty folder for the whole process (removed when it ends): git looks for hooks there and finds none."""
    global _no_hooks
    if _no_hooks is None or not _no_hooks.is_dir():
        folder = Path(tempfile.mkdtemp(prefix="skillforge-nohooks-"))
        atexit.register(shutil.rmtree, folder, ignore_errors=True)
        _no_hooks = folder
    return _no_hooks


def guarded_args() -> list[str]:
    """The settings every read-only call is given on its command line, which a repository's own settings cannot undo (a `-c` also reaches the git processes git itself starts, a submodule's
    included). Hooks: none are looked up. `core.fsmonitor=false`: the command a repository names there is not started. `log.showSignature=false`: no signature program is started by `git log`.
    `core.quotepath=false`: names come back as they are written. `safe.bareRepository=explicit`: a folder that only looks like a bare repository (an embedded one, which comes with an ordinary clone)
    is not taken for one, as in `conductor/gitrun.py` (git older than 2.38 ignores the setting)."""
    return [
        "-c", f"core.hooksPath={_empty_hooks_folder()}",
        "-c", "core.fsmonitor=false",
        "-c", "log.showSignature=false",
        "-c", "core.quotepath=false",
        "-c", "safe.bareRepository=explicit",
    ]


def guarded_env(root: Path | str) -> dict[str, str]:
    """The environment of `git_env` (the ceiling inside the data folder) without the variables that aim git at another repository or cut its history (`AIMING_VARIABLES`: a `GIT_DIR` the server inherited must not
    turn a read of one folder into an answer about another), and `GIT_OPTIONAL_LOCKS=0`: git does not refresh the index, so a read never writes into the person's `.git` (and the
    `post-index-change` hook, which that write fires, never has a reason to run). `GIT_NO_LAZY_FETCH=1`: a repository that names a "promisor" remote (a partial clone) cannot make `git log` fetch a
    missing object from it, which would start that remote's program (its `uploadpack`, or the `core.sshCommand` of an ssh address; git older than 2.44 ignores it). Both reach git's child
    processes too. This process's own environment is not changed."""
    env = git_env(root)
    env = dict(os.environ) if env is None else env
    for name in AIMING_VARIABLES:
        env.pop(name, None)
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_NO_LAZY_FETCH"] = "1"
    return env


def run_git(root: Path | str, *args: str, timeout: float) -> subprocess.CompletedProcess[bytes]:
    """`git <the guarded switches> -C <root> <args>`: output and errors captured as bytes, no input, the guarded environment. Raises what `subprocess.run` raises (`OSError`, `TimeoutExpired`);
    each caller already handles those."""
    return subprocess.run(["git", *guarded_args(), "-C", str(root), *args], capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout, env=guarded_env(root))


def filter_state(root: Path | str) -> str:
    """Whether the repository's OWN settings (its `.git/config`, a `config.worktree`, anything they include) define a filter: `NO_FILTERS`, `HAS_FILTERS`, `UNREADABLE` (git could not read the
    settings at all, so it could not start anything either) or `UNKNOWN` (any other answer: an old git, a line this code cannot read, a timeout). Only NAMES are asked for, never a value, and
    reading settings starts no program. The person's own global and system settings are trusted: Git LFS installed for them is a filter, and must not make every repository look changed.
    One exception, found by the fresh review: that trusted LFS filter runs the command a repository names in `lfs.extension.<name>.clean`, so those keys, in the repository's own settings, count as
    a filter too (the other `lfs.*` keys git-lfs writes into every LFS repository do not)."""
    try:
        done = run_git(root, "config", "--show-scope", "--name-only", "--get-regexp", _ASKED_FOR, timeout=30)
    except GIT_FAILURES:
        return UNKNOWN
    if done.returncode == 1:  # git's own "nothing matched"
        return NO_FILTERS
    if done.returncode == 128:
        return UNREADABLE
    if done.returncode != 0:
        return UNKNOWN
    state = NO_FILTERS
    for line in done.stdout.decode("utf-8", "replace").splitlines():
        if not line.strip():
            continue
        scope, tab, name = line.partition("\t")
        if not tab or scope not in _SCOPES or not name.startswith(_NAMES):
            return UNKNOWN  # a line this code cannot read is never taken as "no filter"
        if scope in _REPOSITORY_SCOPES:
            state = HAS_FILTERS
    return state
