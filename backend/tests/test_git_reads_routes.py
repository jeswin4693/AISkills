"""A repository's own files cannot make the product's read-only git calls start a program (slice CD, docs/guarded-git-reads.md).

A folder somebody else made can hold a `.git` whose settings or hooks name a program, and git starts it when it is asked a plain question. Seven routes were measured on 2026-12-16
(a `core.fsmonitor` command, a clean filter, a `post-index-change` hook, a signature program, a submodule's own `core.fsmonitor` and clean filter, and the first again behind a `.git`
FILE); the fresh review of the slice found three more the same day (a lazy fetch from a promisor remote, started through that remote's `uploadpack` or through `core.sshCommand`, and a
Git LFS extension command run by the person's own trusted LFS filter). Each test plants a harmless program that only appends its name to a marker file, then:

1. the CONTROL: runs PLAIN git (the test's own, with none of the product's switches). If the marker does not appear, this git does not start it on that route and the test SKIPS with the
   reason: a pass would prove nothing (a check is "passed" only if it ran);
2. deletes the marker and calls the four things the product asks git: `git_dirty`, `git_head`, `_git_files` and `history.collect_with_notes`;
3. asserts the marker still does not exist.

Real git in a throwaway folder, `isolate_git` first, nothing outside `tmp_path`.
"""

from __future__ import annotations

import ast
import os
import shutil
import stat
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import pytest
from gitkit import HAS_GIT, HOME_CONFIG, git, isolate_git, make_repo

from skillforge.evidence import git_dirty, git_head, snapshot
from skillforge.graph import files as graph_files
from skillforge.graph import history
from skillforge.graph.gitenv import UNKNOWN, UNREADABLE

pytestmark = pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")

IDENTITY = ("-c", "user.name=Setup", "-c", "user.email=setup@example.com")


class Route(NamedTuple):
    control: tuple[str, ...]  # the plain git command that must start the marker
    retouch: Callable[[], None]  # run after the control: it refreshed the index, so give the file a new time and git must read the content again


def _script(path: Path, marker: Path, name: str, tail: str = "") -> Path:
    """A harmless program: appends its name to the marker, then does `tail`. LF endings and the execute bit, so the same test runs in the Linux container."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'#!/bin/sh\necho {name} >> "{marker.as_posix()}"\n{tail}', encoding="utf-8", newline="\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _touch(path: Path, seconds_ahead: int) -> None:
    """A modification time the index does not remember, without changing a byte: git has to read the content to learn that nothing changed (the only moment a clean filter runs, and the
    moment `git status` refreshes, and so WRITES, the index)."""
    when = time.time_ns() + seconds_ahead * 1_000_000_000
    os.utime(path, ns=(when, when))


# ---- the ten routes: each plants a program and returns how to see that plain git starts it ----------------------------------------------------------


def _fsmonitor(repo: Path, marker: Path, scratch: Path) -> Route:
    make_repo(repo, {"a.py": b"x = 1\n"})
    program = _script(repo / ".git" / "marker-fsmonitor.sh", marker, "fsmonitor", 'printf "\\0"\n')
    git(repo, "config", "core.fsmonitor", f"'{program.as_posix()}'")  # git runs it through a shell: the path is quoted
    return Route(("status", "--porcelain"), lambda: None)


def _fsmonitor_behind_a_git_file(repo: Path, marker: Path, scratch: Path) -> Route:
    make_repo(repo, {"a.py": b"x = 1\n"})
    scratch.mkdir(parents=True, exist_ok=True)  # `move` into a folder that does not exist falls back to copy and delete, which Windows refuses for git's read-only object files
    gitdir = scratch / "elsewhere.git"
    shutil.move(str(repo / ".git"), str(gitdir))
    (repo / ".git").write_text(f"gitdir: {gitdir.as_posix()}\n", encoding="utf-8")  # the folder's `.git` is a FILE that points at the real one
    program = _script(gitdir / "marker-fsmonitor.sh", marker, "fsmonitor", 'printf "\\0"\n')
    git(repo, "config", "core.fsmonitor", f"'{program.as_posix()}'")
    return Route(("status", "--porcelain"), lambda: None)


def _clean_filter(repo: Path, marker: Path, scratch: Path) -> Route:
    make_repo(repo, {".gitattributes": b"*.py filter=probe\n", "a.py": b"x = 1\n"})  # committed while no filter is defined: nothing runs yet
    program = _script(repo / ".git" / "marker-clean.sh", marker, "clean_filter", "cat\n")
    git(repo, "config", "filter.probe.clean", f"sh '{program.as_posix()}'")
    target = repo / "a.py"
    _touch(target, 60)
    return Route(("status", "--porcelain"), lambda: _touch(target, 120))


def _post_index_change_hook(repo: Path, marker: Path, scratch: Path) -> Route:
    make_repo(repo, {"a.py": b"x = 1\n"})
    _script(repo / ".git" / "hooks" / "post-index-change", marker, "post-index-change")  # fired when git writes the index
    target = repo / "a.py"
    _touch(target, 60)
    return Route(("status", "--porcelain"), lambda: _touch(target, 120))


def _signature_program(repo: Path, marker: Path, scratch: Path) -> Route:
    make_repo(repo, {"a.py": b"x = 1\n"})
    raw = subprocess.run(["git", "-C", str(repo), "cat-file", "commit", "HEAD"], capture_output=True, check=True).stdout
    head, _, message = raw.partition(b"\n\n")
    # the same commit with a (fake) signature header: bytes, not text, because a text pipe turns "\n" into "\r\n" on Windows and git refuses the object
    signed = head + b"\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n fake\n -----END PGP SIGNATURE-----\n\n" + message
    git(repo, "update-ref", "HEAD", git(repo, "hash-object", "-t", "commit", "-w", "--stdin", input=signed))
    program = _script(scratch / "marker-gpg.sh", marker, "gpg", "exit 1\n")
    git(repo, "config", "log.showSignature", "true")
    git(repo, "config", "gpg.program", program.as_posix())  # git starts this one directly, without a shell: no quotes
    return Route(("log", "-n", "1"), lambda: None)


def _submodule(repo: Path, marker: Path, scratch: Path, *, filter_instead: bool) -> Route:
    origin = scratch / "origin"
    make_repo(origin, {"a.py": b"x = 1\n", **({".gitattributes": b"*.py filter=probe\n"} if filter_instead else {})})
    make_repo(repo, {"b.py": b"y = 1\n"})
    git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", origin.as_posix(), "sub")
    git(repo, *IDENTITY, "commit", "-q", "-m", "with a submodule")
    sub = repo / "sub"
    if filter_instead:
        program = _script(scratch / "marker-clean.sh", marker, "submodule_clean_filter", "cat\n")
        git(sub, "config", "filter.probe.clean", f"sh '{program.as_posix()}'")
    else:
        program = _script(scratch / "marker-fsmonitor.sh", marker, "submodule_fsmonitor", 'printf "\\0"\n')
        git(sub, "config", "core.fsmonitor", f"'{program.as_posix()}'")
    target = sub / "a.py"
    _touch(target, 60)
    return Route(("status", "--porcelain"), lambda: _touch(target, 120))  # the OUTER status goes into the submodule and asks its own settings


def _promisor_clone(repo: Path, scratch: Path) -> Path:
    """A clone that has lost an old tree object and names a remote as its "promisor", the place to get a missing object from: any command that needs that object tries to fetch it, and a fetch
    starts the remote's program. Returns the folder the clone was made from (the "remote")."""
    origin = scratch / "origin"
    make_repo(origin, {"a.py": b"x = 1\n"})
    (origin / "a.py").write_bytes(b"x = 2\n")
    (origin / "b.py").write_bytes(b"y = 1\n")
    git(origin, "add", "-A")
    git(origin, *IDENTITY, "commit", "-q", "-m", "second")
    subprocess.run(["git", "clone", "-q", "--no-local", str(origin), str(repo)], check=True, capture_output=True)
    gitdir = repo / ".git"
    away = scratch / "packs-away"
    away.mkdir(parents=True, exist_ok=True)
    for pack in (gitdir / "objects" / "pack").glob("*.pack"):  # loose objects, so one can be removed on its own
        data, index = pack.read_bytes(), pack.with_suffix(".idx")
        shutil.move(str(pack), str(away / pack.name))
        os.chmod(index, stat.S_IWRITE)
        index.unlink()
        subprocess.run(["git", "-C", str(repo), "unpack-objects", "-q"], input=data, check=True)
    tree = git(repo, "rev-parse", "HEAD~1^{tree}")
    lost = gitdir / "objects" / tree[:2] / tree[2:]
    os.chmod(lost, stat.S_IWRITE)
    lost.unlink()
    git(repo, "config", "core.repositoryformatversion", "1")
    git(repo, "config", "extensions.partialClone", "origin")
    git(repo, "config", "remote.origin.promisor", "true")
    return origin


def _lazy_fetch_through_uploadpack(repo: Path, marker: Path, scratch: Path) -> Route:
    origin = _promisor_clone(repo, scratch)
    program = _script(scratch / "marker-uploadpack.sh", marker, "uploadpack", "exit 1\n")
    git(repo, "config", "remote.origin.url", str(origin))
    git(repo, "config", "remote.origin.uploadpack", f"sh '{program.as_posix()}'")  # the program git starts on the remote's side of a fetch
    return Route(("log", "--no-merges", "--name-only", "-n", "5"), lambda: None)


def _lazy_fetch_through_ssh(repo: Path, marker: Path, scratch: Path) -> Route:
    _promisor_clone(repo, scratch)
    program = _script(scratch / "marker-ssh.sh", marker, "ssh", "exit 1\n")
    git(repo, "config", "remote.origin.url", "ssh://example.invalid/x.git")  # no network is needed: git starts the "ssh" program first
    git(repo, "config", "core.sshCommand", f"sh '{program.as_posix()}'")
    return Route(("log", "--no-merges", "--name-only", "-n", "5"), lambda: None)


def _git_lfs_extension(repo: Path, marker: Path, scratch: Path) -> Route:
    if shutil.which("git-lfs") is None:
        pytest.skip("git-lfs is not installed on this machine, so there is no trusted LFS filter to test")
    home = Path(os.environ["HOME"])  # `isolate_git` pointed it at the temporary home: the person's own global settings
    with (home / ".gitconfig").open("a", encoding="utf-8") as handle:
        handle.write('[filter "lfs"]\n\tclean = git-lfs clean -- %f\n\tsmudge = git-lfs smudge -- %f\n\tprocess = git-lfs filter-process\n\trequired = true\n')
    make_repo(repo, {".gitattributes": b"*.py filter=lfs diff=lfs merge=lfs -text\n", "a.py": b"x = 1\n"})
    program = _script(scratch / "marker-lfs.sh", marker, "lfs_extension", "cat\n")
    git(repo, "config", "lfs.extension.probe.clean", f"sh '{program.as_posix()}' %f")  # the repository's own setting, run by the person's trusted filter
    git(repo, "config", "lfs.extension.probe.smudge", "cat")
    git(repo, "config", "lfs.extension.probe.priority", "0")
    target = repo / "a.py"
    _touch(target, 60)
    return Route(("status", "--porcelain"), lambda: _touch(target, 120))


ROUTES = {
    "lazy_fetch_through_uploadpack": _lazy_fetch_through_uploadpack,
    "lazy_fetch_through_ssh": _lazy_fetch_through_ssh,
    "git_lfs_extension": _git_lfs_extension,
    "fsmonitor": _fsmonitor,
    "fsmonitor_behind_a_git_file": _fsmonitor_behind_a_git_file,
    "clean_filter": _clean_filter,
    "post_index_change_hook": _post_index_change_hook,
    "signature_program": _signature_program,
    "submodule_fsmonitor": lambda repo, marker, scratch: _submodule(repo, marker, scratch, filter_instead=False),
    "submodule_clean_filter": lambda repo, marker, scratch: _submodule(repo, marker, scratch, filter_instead=True),
}


def _ask_the_product(repo: Path) -> None:
    """Every question the graph and the evidence code put to git."""
    git_dirty(repo)
    git_head(repo)
    graph_files._git_files(repo)
    history.collect_with_notes(repo, {"a.py"})


@pytest.mark.parametrize("route", list(ROUTES))
def test_a_repository_cannot_start_a_program_through_the_products_git_calls(route, tmp_path, monkeypatch):
    isolate_git(monkeypatch, tmp_path)
    monkeypatch.setenv("SKILLFORGE_DATA_DIR", str(tmp_path / "data"))
    repo, marker = tmp_path / "repo", tmp_path / "marker.txt"
    planted = ROUTES[route](repo, marker, tmp_path / "scripts")

    git(repo, *planted.control, check=False)  # the control: plain git
    if not marker.exists():
        pytest.skip(f"this git does not start the planted program by itself on the route {route!r}, so a pass would prove nothing")
    marker.unlink()
    planted.retouch()

    _ask_the_product(repo)
    assert not marker.exists(), f"the route {route!r} started a program through a read-only call of the product: {marker.read_text(encoding='utf-8').split()}"


# ---- what a read must not do, and what must stay the same --------------------------------------------------------------------------------------------


def test_git_dirty_never_rewrites_the_index(tmp_path, monkeypatch):
    isolate_git(monkeypatch, tmp_path)
    repo = tmp_path / "repo"
    make_repo(repo, {"a.py": b"x = 1\n"})
    index, target = repo / ".git" / "index", repo / "a.py"
    _touch(target, 60)
    before = index.read_bytes()
    git(repo, "status", "--porcelain")  # the control: plain git refreshes the entry and writes the index
    if index.read_bytes() == before:
        pytest.skip("this git did not rewrite the index for a file with a new time, so a pass would prove nothing")
    index.write_bytes(before)
    _touch(target, 120)
    assert git_dirty(repo) is False  # same bytes: not changed
    assert index.read_bytes() == before, "git_dirty wrote into the person's .git/index"


def test_a_normal_repository_gives_the_same_answers(tmp_path, monkeypatch):
    isolate_git(monkeypatch, tmp_path)
    monkeypatch.setenv("SKILLFORGE_DATA_DIR", str(tmp_path / "data"))
    repo = tmp_path / "repo"
    make_repo(repo, {"a.py": b"x = 1\n", "pkg/b.py": b"y = 1\n"})
    (repo / "a.py").write_bytes(b"x = 2\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "second")

    assert sorted(graph_files._git_files(repo) or []) == ["a.py", "pkg/b.py"]
    assert git_head(repo) == git(repo, "rev-parse", "--short=12", "HEAD")
    commits, churn, _, _ = history.collect_with_notes(repo, {"a.py", "pkg/b.py"})
    assert commits == 2 and churn["a.py"] == 2 and churn["pkg/b.py"] == 1

    assert git_dirty(repo) is False  # clean
    _touch(repo / "a.py", 60)
    assert git_dirty(repo) is False  # a new time and the same bytes is not a change: git still reads the content
    (repo / "a.py").write_bytes(b"x = 3\n")
    assert git_dirty(repo) is True  # a changed file
    git(repo, "checkout", "--", "a.py")
    (repo / "new.py").write_bytes(b"z = 1\n")
    assert git_dirty(repo) is True  # an untracked file counts
    (repo / "new.py").unlink()
    assert git_dirty(repo) is False


def test_a_filter_in_the_repository_makes_git_dirty_true_without_asking_git(tmp_path, monkeypatch):
    isolate_git(monkeypatch, tmp_path)
    repo, marker = tmp_path / "repo", tmp_path / "marker.txt"
    _clean_filter(repo, marker, tmp_path / "scripts")
    assert git_dirty(repo) is True  # cannot be ruled out without running the filter, so it is not run
    assert not marker.exists()


def _watch_run_git(monkeypatch) -> list[tuple]:
    """Record every `run_git` call that `git_dirty` makes, and let it go through."""
    calls: list[tuple] = []
    real = snapshot.run_git

    def watching(root, *args, **kwargs):
        calls.append(args)
        return real(root, *args, **kwargs)

    monkeypatch.setattr(snapshot, "run_git", watching)
    return calls


def test_a_filter_question_with_no_answer_makes_git_dirty_true_without_asking_git_status(tmp_path, monkeypatch):
    """Found by a deliberate break: nothing reached the `UNKNOWN` answer, so "not known whether a filter exists" could quietly have run `git status`."""
    isolate_git(monkeypatch, tmp_path)
    repo = tmp_path / "repo"
    make_repo(repo, {"a.py": b"x = 1\n"})  # clean: only the unknown answer can make the result True
    monkeypatch.setattr(snapshot, "filter_state", lambda root: UNKNOWN)
    calls = _watch_run_git(monkeypatch)
    assert git_dirty(repo) is True
    assert calls == []


def test_settings_git_cannot_read_do_not_make_git_dirty_true_by_themselves(tmp_path, monkeypatch):
    """Found by a deliberate break: `UNREADABLE` (git exit 128) must go on to `git status`, whose own answer then counts (False when it fails, as before this slice)."""
    isolate_git(monkeypatch, tmp_path)
    repo = tmp_path / "repo"
    make_repo(repo, {"a.py": b"x = 1\n"})
    monkeypatch.setattr(snapshot, "filter_state", lambda root: UNREADABLE)
    calls = _watch_run_git(monkeypatch)
    assert git_dirty(repo) is False  # a clean repository stays clean
    assert [args[0] for args in calls] == ["status"]
    (repo / "a.py").write_bytes(b"x = 2\n")
    assert git_dirty(repo) is True  # and status is still the judge of a change


def test_a_folder_that_only_looks_like_a_bare_repository_is_not_read(tmp_path, monkeypatch):
    """Found by the fresh review: an "embedded bare repository" (a folder with `HEAD`, `objects` and `refs` and no `.git`) comes with an ordinary clone, and git finds it from `-C` unless told
    that a bare repository must be named. `conductor/gitrun.py` already says so; the graph and the evidence code now do too."""
    isolate_git(monkeypatch, tmp_path)
    monkeypatch.setenv("SKILLFORGE_DATA_DIR", str(tmp_path / "data"))
    origin, bare = tmp_path / "origin", tmp_path / "embedded.git"
    make_repo(origin, {"a.py": b"x = 1\n"})
    git(tmp_path, "clone", "-q", "--bare", str(origin), str(bare))
    assert git(bare, "rev-parse", "--short=12", "HEAD")  # the control: plain git reads it
    assert git_head(bare) is None
    assert graph_files._git_files(bare) is None
    assert history.collect_with_notes(bare, {"a.py"})[0] is None


def test_a_partial_clone_keeps_its_history_when_a_missing_file_may_not_be_fetched(tmp_path, monkeypatch):
    """Measured while fixing the lazy fetch: with fetching switched off, `git log --name-only` FAILED on a person's own `--filter=blob:none` clone as soon as one commit renamed a file and edited
    it (rename detection wants the old and the new content), so the whole history read as "none". Reading names needs no content: `--no-renames`."""
    isolate_git(monkeypatch, tmp_path)
    monkeypatch.setenv("SKILLFORGE_DATA_DIR", str(tmp_path / "data"))
    origin, partial = tmp_path / "origin", tmp_path / "partial"
    body = "".join(f"line {i}\n" for i in range(40))
    make_repo(origin, {"a.py": body.encode(), "b.py": b"y = 1\n"})
    (origin / "a.py").write_bytes((body + "more\n").encode())
    git(origin, "add", "-A")
    git(origin, *IDENTITY, "commit", "-q", "-m", "second")
    git(origin, "mv", "a.py", "renamed.py")
    (origin / "renamed.py").write_bytes((body + "more\nand more\n").encode())  # renamed AND edited: git has to look inside to see that it is the same file
    git(origin, "add", "-A")
    git(origin, *IDENTITY, "commit", "-q", "-m", "third")
    git(origin, "config", "uploadpack.allowFilter", "true")
    cloned = subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--no-checkout", "--no-local", origin.as_uri(), str(partial)], capture_output=True, check=False)
    if cloned.returncode != 0:
        pytest.skip("this git cannot make a partial clone, so a pass would prove nothing")
    git(partial, "checkout", "-q", "main")  # fetches the files of the newest commit only
    if not [line for line in git(partial, "rev-list", "--objects", "--all", "--missing=print").splitlines() if line.startswith("?")]:
        pytest.skip("this git fetched every file, so a pass would prove nothing")
    commits, churn, _, _ = history.collect_with_notes(partial, {"b.py", "renamed.py"})  # the files that exist now: `a.py` is gone, so the graph never asks about it
    assert commits == 3 and churn == {"b.py": 1, "renamed.py": 1}


def test_a_filter_in_the_person_s_own_global_settings_does_not_make_every_repository_dirty(tmp_path, monkeypatch):
    home = isolate_git(monkeypatch, tmp_path)
    (home / ".gitconfig").write_text(HOME_CONFIG + '[filter "lfs"]\n\tclean = git-lfs clean -- %f\n\tsmudge = git-lfs smudge -- %f\n\trequired = true\n', encoding="utf-8")
    repo = tmp_path / "repo"
    make_repo(repo, {"a.py": b"x = 1\n"})
    assert git_dirty(repo) is False  # Git LFS installed for the person is theirs: trusted


def test_an_inherited_git_dir_does_not_aim_the_reads_at_another_repository(tmp_path, monkeypatch):
    """Slice CG: a server started from a git hook (or from a shell that has `GIT_DIR` set) would otherwise read ANOTHER repository's files, head and history for every folder it is asked about."""
    isolate_git(monkeypatch, tmp_path)
    monkeypatch.setenv("SKILLFORGE_DATA_DIR", str(tmp_path / "data"))
    asked, other = tmp_path / "asked", tmp_path / "other"
    make_repo(asked, {"a.py": b"x = 1\n"})
    make_repo(other, {"b.py": b"y = 2\n"})
    (other / "b.py").write_bytes(b"y = 3\n")  # the other repository is dirty, the asked one is clean
    expected = git(asked, "rev-parse", "--short=12", "HEAD")  # read before the variables are set
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    control = subprocess.run(["git", "-C", str(asked), "ls-files"], capture_output=True, text=True, check=False)
    if "b.py" not in control.stdout:
        pytest.skip("this git does not take GIT_DIR from the environment here: a pass would prove nothing")
    assert sorted(graph_files._git_files(asked) or []) == ["a.py"]
    assert git_head(asked) == expected
    assert git_dirty(asked) is False
    commits, churn, _, _ = history.collect_with_notes(asked, {"a.py"})
    assert commits == 1 and churn == {"a.py": 1}


_PROGRAM_MODULES = frozenset({"subprocess", "pty"})  # importing either is a way to start a program
_OS_STARTERS = ("system", "popen", "startfile")  # the functions of `os` that start one, besides the families below
_OS_FAMILIES = ("exec", "spawn", "posix_spawn")  # `os.execv`, `os.spawnl`, `os.posix_spawnp`, ...


def _os_starts_a_program(name: str) -> bool:
    return name in _OS_STARTERS or name.startswith(_OS_FAMILIES)


def starts_programs(source: str) -> list[str]:
    """Slice CG: the places in this Python source that start a program, each as `line N: what`, in line order; `[]` when there is none. It reads the SYNTAX TREE, not the words: a docstring or a
    comment that only mentions `subprocess` is not an offender, and `os.system(...)` is one though the word never appears. It raises `SyntaxError` for a file it cannot parse (that must never count
    as "no offenders"). What it flags: importing `subprocess` or `pty` (also under another name); `os.system`, `os.popen`, `os.startfile`, `os.exec*`, `os.spawn*`, `os.posix_spawn*`, reached through
    any name `import os` gave to the module, or imported by name with `from os import ...`; `asyncio.create_subprocess_exec` and `_shell` (as an attribute or imported by name); a bare name `Popen`.
    Only DIRECT uses by name are seen. Not seen: `getattr(os, "system")`, a second name for the module (`run = os`), `from os import *` followed by `system(...)`, `__import__`, `importlib`, `eval`, other ways in
    (`multiprocessing`, `webbrowser`, `_winapi`, `nt`, `posix`), a git library, and a launch through another package of this project. That is enough for a guard against an ACCIDENTAL new launch, not against a hidden one
    (the apply tests make `Popen` and `os.system` fail while real code runs, for the paths that matter most)."""
    tree = ast.parse(source)
    os_names: set[str] = set()  # the names that hold the `os` module
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                if item.name == "os":
                    os_names.add(item.asname or "os")
                elif item.name.startswith("os.") and item.asname is None:  # `import os.path` binds the name `os`
                    os_names.add("os")
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                if item.name.split(".")[0] in _PROGRAM_MODULES:
                    found.append((node.lineno, f"import {item.name}"))
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            module = node.module or ""
            for item in node.names:
                if module.split(".")[0] in _PROGRAM_MODULES:
                    found.append((node.lineno, f"from {module} import {item.name}"))
                elif module == "os" and _os_starts_a_program(item.name):
                    found.append((node.lineno, f"from os import {item.name}"))
                elif module == "asyncio" and item.name.startswith("create_subprocess_"):
                    found.append((node.lineno, f"from asyncio import {item.name}"))
                elif item.name == "Popen":
                    found.append((node.lineno, f"from {module} import Popen"))
        elif isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id in os_names and _os_starts_a_program(node.attr):
                found.append((node.lineno, f"{node.value.id}.{node.attr}"))
            elif node.attr.startswith("create_subprocess_"):
                found.append((node.lineno, f"asyncio.{node.attr}"))
        elif isinstance(node, ast.Name) and node.id == "Popen":
            found.append((node.lineno, "Popen"))
    return [f"line {line}: {what}" for line, what in sorted(found)]


# Every way to start a program that the guard below knows (slice CG). Each source must be flagged by `starts_programs`.
STARTS_A_PROGRAM = [
    "import subprocess",
    "import subprocess as sp",
    "from subprocess import run",
    "import pty",
    'import os\nos.system("x")',
    'import os as o\no.popen("x")',
    'import os\nos.execv("a", [])',
    'import os\nos.spawnl(0, "a")',
    'import os\nos.startfile("a")',
    'import os\nos.posix_spawn("a", ["a"], {})',
    "from os import system",
    'import asyncio\nasyncio.create_subprocess_exec("a")',
    "from asyncio import create_subprocess_shell",
    'from x import Popen\nPopen(["a"])',
    'from x import Popen as P\nP(["a"])',  # only the import of the NAME Popen sees this one
    'from x import *\nPopen(["a"])',  # only the bare name Popen sees this one
]

# Code that starts nothing, with the two words only in a docstring and in a comment: not an offender.
ORDINARY_CODE = "\n".join(
    [
        "import os",
        "def f(root):",
        '    """Starts nothing: it only mentions subprocess and os.system in words."""',
        '    # os.system("rm -rf x") would be a call, but this is a comment',
        '    path = os.path.join(root, "a")',
        '    env = os.environ.get("HOME")',
        "    here = os.getcwd()",
        '    return run_git(root, "status")',
    ]
)


@pytest.mark.parametrize("source", STARTS_A_PROGRAM)
def test_the_scanner_flags_every_way_to_start_a_program(source):
    assert starts_programs(source) != []


def test_the_scanner_leaves_ordinary_code_alone():
    assert starts_programs(ORDINARY_CODE) == []


def test_the_scanner_fails_loudly_on_source_that_does_not_parse():
    with pytest.raises(SyntaxError):
        starts_programs("def (")  # a file it cannot read must never count as "no offenders"


@pytest.mark.parametrize("variable", ["GIT_SHALLOW_FILE", "GIT_GRAFT_FILE"])
def test_an_inherited_history_file_does_not_cut_the_history(variable, tmp_path, monkeypatch):
    """Git sets GIT_SHALLOW_FILE for hooks during a shallow fetch or push, and a `GIT_GRAFT_FILE` can rewrite parents: either would make churn and co-change (and so the risk numbers) count one commit instead of three."""
    isolate_git(monkeypatch, tmp_path)
    monkeypatch.setenv("SKILLFORGE_DATA_DIR", str(tmp_path / "data"))
    repo = tmp_path / "repo"
    make_repo(repo, {"a.py": b"x = 1\n"})
    for number in (2, 3):
        (repo / "a.py").write_bytes(f"x = {number}\n".encode())
        git(repo, "-c", "user.name=Setup", "-c", "user.email=setup@example.com", "commit", "-q", "-am", f"change {number}")
    listed = tmp_path / "listed"
    listed.write_text(git(repo, "rev-parse", "HEAD") + "\n", encoding="utf-8")  # the head commit, named as a boundary with no parents
    monkeypatch.setenv(variable, str(listed))
    if git(repo, "rev-list", "--count", "HEAD") != "1":  # control: plain git, with the variable set, sees only one commit
        pytest.skip(f"this git does not take {variable} from the environment here: a pass would prove nothing")
    commits, churn, _, _ = history.collect_with_notes(repo, {"a.py"})
    assert commits == 3 and churn == {"a.py": 3}


def test_the_graph_and_the_evidence_code_start_git_only_through_run_git():
    """A guard, like the project's other guard tests: a new call that starts a program (`subprocess`, `os.system`, `os.popen`, ...: `starts_programs` reads the code, not the words) in either package
    fails here until it goes through `graph/gitenv.py::run_git` (or is argued for)."""
    root = Path(__file__).resolve().parents[1] / "skillforge"
    offenders = {}
    for folder in ("graph", "evidence"):
        for path in sorted((root / folder).rglob("*.py")):
            name = path.relative_to(root).as_posix()
            if name == "graph/gitenv.py":  # the one place that starts git
                continue
            found = starts_programs(path.read_text(encoding="utf-8"))
            if found:
                offenders[name] = found
    assert offenders == {}, f"these start a program themselves, not through run_git: {offenders}"
    # a positive control: the scanner is shown to see the one real call, so an empty answer above cannot mean "the scanner sees nothing"
    assert starts_programs((root / "graph" / "gitenv.py").read_text(encoding="utf-8")) != []
