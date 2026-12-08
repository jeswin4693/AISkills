"""Test helpers for the slice that makes a commit (slice AZ, docs/branch-commit.md): real git in scratch repositories.

Every helper here runs git itself, so a test that uses them must first call `isolate_git`: it points git's own idea of "home" at a temporary folder, so no test reads or is changed by the
machine's real git settings (a signing key, a hook folder, a filter). `GIT_CONFIG_NOSYSTEM` keeps the machine's system file out too, and the temporary global file sets
`core.autocrlf = false` on purpose: Git for Windows sets it to `true` in the system file, which would make a stored-text test depend on the machine it runs on.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import subprocess
from collections.abc import Iterable, Sequence
from pathlib import Path

import pytest

HAS_GIT = shutil.which("git") is not None

# What a test says when it skips itself because there is no git: the one sign that it starts a real git (slice BA, task 9). Two wordings exist in the suite today; a new test that uses either is marked
# `real_git` by `mark_real_git` below, with no change to the file it is in.
GIT_SKIP_REASONS = ("git is not on this machine", "git is not installed")


def mark_real_git(items: Iterable) -> int:
    """Add the `real_git` marker to every collected test that skips itself with one of `GIT_SKIP_REASONS` (through a decorator on the test, a `pytestmark` on its module or class, or `needs_git`), and
    return how many it marked. `-m "not real_git"` then leaves them out of a quick run, and a plain run is unchanged. It reads the marker's reason, not whether git is here, so it marks the same tests on a
    machine with no git."""
    marked = 0
    for item in items:
        if any(m.kwargs.get("reason") in GIT_SKIP_REASONS for m in item.iter_markers("skipif")):
            item.add_marker(pytest.mark.real_git)
            marked += 1
    return marked

HOME_CONFIG = "[user]\n\tname = Pat\n\temail = pat@example.com\n[core]\n\tautocrlf = false\n"


def isolate_git(monkeypatch, tmp_path: Path) -> Path:
    """A temporary home with a global git file (a name, an email, `autocrlf = false`); every `GIT_*` variable of the real environment is removed. Returns the home folder."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / ".gitconfig").write_text(HOME_CONFIG, encoding="utf-8")
    for var in [k for k in os.environ if k.upper().startswith("GIT_")]:
        monkeypatch.delenv(var)
    for var in ("HOME", "USERPROFILE", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(var, str(home))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    return home


def git(repo: Path, *args: str, input: bytes | None = None, check: bool = True) -> str:
    """Run git in `repo` (plain, no overrides: this is the TEST's own git, never the code under test) and return its output as text without the final line break."""
    done = subprocess.run(["git", "-C", str(repo), *args], input=input, capture_output=True, check=False)
    if check and done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed ({done.returncode}): {done.stderr.decode('utf-8', 'replace')}")
    return done.stdout.decode("utf-8", "replace").rstrip("\r\n")


def make_repo(root: Path, files: dict[str, bytes], *, config: dict[str, str] | None = None) -> None:
    """A repository at `root` with `files` in one commit on `main`. `config` is written to the repository's own settings BEFORE the files are added (so `core.autocrlf` applies to them)."""
    root.mkdir(parents=True, exist_ok=True)
    git(root, "-c", "init.defaultBranch=main", "init", "-q")
    for key, value in (config or {}).items():
        git(root, "config", key, value)
    for rel, data in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    git(root, "add", "-A")
    git(root, "-c", "user.name=Setup", "-c", "user.email=setup@example.com", "commit", "-q", "-m", "first")


def split_repository(root: Path) -> tuple[Path, Path, Path]:
    """The contrived layout of review item M3 (slice BA, task 4): a project folder whose own `.git` file points at one git folder, while that folder's `core.worktree` names the working tree of a
    DIFFERENT repository. Both have the same history (the git folder is a bare clone of the other repository), so their `HEAD` is the same commit and nothing looks wrong until the paths are compared.
    From the project folder git says: repository = the git folder, top = the other repository's folder. Run again from that top, git finds the other repository's own `.git`.
    Returns (the project folder, the other repository's top, the git folder the project folder belongs to)."""
    other = root / "other"
    make_repo(other, {"proj/a.py": b"a = 1\n", "README.md": b"hi\n"})
    gitdir = root / "g.git"
    git(root, "clone", "-q", "--bare", str(other), str(gitdir))
    project = other / "proj"
    (project / ".git").write_text(f"gitdir: {gitdir.as_posix()}\n", encoding="utf-8")
    git(root, "config", "--file", str(gitdir / "config"), "core.bare", "false")
    git(root, "config", "--file", str(gitdir / "config"), "core.worktree", other.as_posix())
    return project, other, gitdir


def _script(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8", newline="\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def install_markers(repo: Path, marker: Path) -> list[str]:
    """Every way a repository can make git start one of ITS OWN programs while a commit is made: five hooks, a `core.fsmonitor` command, a signing program and an editor. Each appends its name to
    `marker`, so a test that ends with an empty `marker` has shown that none of them started. Returns the names. Call it AFTER `make_repo`, so the set-up commit does not trigger them."""
    mark = marker.as_posix()
    hooks = repo / ".git" / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    names = ["pre-commit", "commit-msg", "post-commit", "reference-transaction", "post-index-change"]
    for name in names:
        _script(hooks / name, f'echo {name} >> "{mark}"\nexit 0\n')
    fsm = repo / ".git" / "marker-fsmonitor.sh"
    _script(fsm, f'echo fsmonitor >> "{mark}"\nprintf "\\0"\n')
    git(repo, "config", "core.fsmonitor", f"'{fsm.as_posix()}'")
    gpg = repo / ".git" / "marker-gpg.sh"
    _script(gpg, f'echo gpg >> "{mark}"\nexit 1\n')
    git(repo, "config", "commit.gpgsign", "true")
    git(repo, "config", "gpg.program", f"'{gpg.as_posix()}'")
    editor = repo / ".git" / "marker-editor.sh"
    _script(editor, f'echo editor >> "{mark}"\nexit 0\n')
    git(repo, "config", "core.editor", f"'{editor.as_posix()}'")
    return names + ["fsmonitor", "gpg", "editor"]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(repo: Path, *, ignore: Sequence[str] = ()) -> dict[str, str]:
    """What a commit must not change, as a comparable value: the SHA-256 of `.git/HEAD`, `.git/index`, `.git/config`, `.git/packed-refs`, every file under `.git/refs`, and every working file
    (everything outside `.git`), keyed by its path; plus the key `"objects"` holding how many files `.git/objects` has (so a test can tell that nothing was written there).
    A path that starts with any of `ignore` (a new branch's ref, say) is left out."""
    out: dict[str, str] = {}
    git_dir = repo / ".git"
    for name in ("HEAD", "index", "config", "packed-refs"):
        if (git_dir / name).is_file():
            out[f".git/{name}"] = _sha(git_dir / name)
    for path in sorted((git_dir / "refs").rglob("*")):
        if path.is_file():
            out[path.relative_to(repo).as_posix()] = _sha(path)
    for path in sorted(repo.rglob("*")):
        rel = path.relative_to(repo).as_posix()
        if path.is_file() and rel != ".git" and not rel.startswith(".git/"):
            out[rel] = _sha(path)
    out["objects"] = str(sum(1 for p in (git_dir / "objects").rglob("*") if p.is_file()))
    return {k: v for k, v in out.items() if not any(k.startswith(prefix) for prefix in ignore)}
