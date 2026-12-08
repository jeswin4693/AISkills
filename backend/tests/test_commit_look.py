"""Slice AZ, task 3: the read-only look at the repository before a commit (`conductor/commit.py::look_at_repository`, docs/branch-commit.md).

Real git, in scratch repositories under a temporary home (`isolate_git`). The look must say, in words that name the file, everything that would make a commit unfaithful to the files Apply wrote
(a link, a submodule, a filter such as LFS, an ignored new file, a case-only collision, the person's own earlier edit) and it must WRITE NOTHING: no object, no index, no ref.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from gitkit import HAS_GIT, HOME_CONFIG, git, isolate_git, make_repo, snapshot, split_repository

from skillforge.conductor import commit as commit_module
from skillforge.conductor.commit import NOT_A_REPOSITORY, RepoLook, Staged, look_at_repository, same_repository
from skillforge.conductor.gitrun import Git, GitRefused, GitResult

needs_git = pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")
BRANCH = "skillforge/aaaaaaaa-bbbbbbbb"
SETUP = ("-c", "user.name=Setup", "-c", "user.email=setup@example.com")


def commit_all(repo: Path, message: str = "more") -> None:
    git(repo, "add", "-A")
    git(repo, *SETUP, "commit", "-q", "-m", message)


def look(folder: Path, staged: list[Staged], tmp_path: Path, branch: str = BRANCH) -> RepoLook:
    return look_at_repository(Git(folder, tmp_path / "scratch"), staged, branch)


def edit(root: Path, rel: str, new: bytes, *, original: bytes | None = None, write: bool = True) -> Staged:
    """An edit as Apply leaves it: the file holds `new`, and `original` (default: what the file holds now) is what it held before."""
    if original is None:
        original = (root / rel).read_bytes()
    if write:
        (root / rel).write_bytes(new)
    return Staged(rel, False, new, original, 1, 1)


def added(root: Path, rel: str, data: bytes, *, write: bool = True) -> Staged:
    if write:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    return Staged(rel, True, data, None, data.count(b"\n"), 0)


def only(found: RepoLook, *words: str) -> None:
    assert len(found.problems) == 1, found.problems
    for w in words:
        assert w in found.problems[0], (w, found.problems[0])


def named(found: RepoLook) -> list[str]:
    """The file each problem starts with (the text between the first pair of single quotes), for problems that are about one file."""
    return [p.split("'")[1] for p in found.problems if p.startswith("'")]


@pytest.fixture
def env(tmp_path, monkeypatch):
    isolate_git(monkeypatch, tmp_path)
    return tmp_path


def repo_with(tmp_path: Path, files: dict[str, bytes] | None = None, **kw) -> Path:
    repo = tmp_path / "repo"
    make_repo(repo, files or {"src/util.py": b"a = 1\n", "README.md": b"hi\n"}, **kw)
    return repo


# ---- a good change ---------------------------------------------------------------------------------------------------------------------------


@needs_git
def test_a_good_change_has_no_problems_and_blobs_equal_git_add(env):
    # The repository stores LF (autocrlf = true); the working files are CRLF, as on Windows. The blob must be what `git add` stores, not the bytes on disk.
    repo = repo_with(env, {"src/util.py": b"a = 1\r\nb = 2\r\n"}, config={"core.autocrlf": "true"})
    staged = [edit(repo, "src/util.py", b"a = 1\r\nb = 3\r\n"), added(repo, "src/new.py", b"n = 1\r\nm = 2\r\n")]
    found = look(repo, staged, env)
    assert found.problems == []
    assert found.prefix == ""
    assert found.head == git(repo, "rev-parse", "HEAD")
    assert found.author == ("Pat", "pat@example.com")
    assert found.modes == {"src/util.py": "100644", "src/new.py": "100644"}
    copy = env / "copy"
    shutil.copytree(repo, copy)
    git(copy, "add", "-A")
    expected = {line.split("\t")[1]: line.split()[1] for line in git(copy, "ls-files", "-s").splitlines()}
    assert found.blobs == {"src/util.py": expected["src/util.py"], "src/new.py": expected["src/new.py"]}
    assert found.blobs["src/util.py"] != git(repo, "rev-parse", "HEAD:src/util.py")  # the edit is a different blob


@needs_git
def test_the_look_writes_nothing(env):
    repo = repo_with(env)
    staged = [edit(repo, "src/util.py", b"a = 2\n"), added(repo, "src/new.py", b"n = 1\n")]
    (repo / ".gitignore").write_text("*.tmp\n")
    before = snapshot(repo)
    look(repo, staged, env)  # the answer does not matter here, only that nothing changed
    assert snapshot(repo) == before  # HEAD, index, config, refs, every working file and the number of objects
    assert git(repo, "status", "--porcelain=v1", "--untracked-files=all")  # the person's changes are still there for them to see


@needs_git
def test_an_executable_file_keeps_its_mode(env):
    repo = repo_with(env, {"run.sh": b"echo 1\n"})
    git(repo, "update-index", "--chmod=+x", "run.sh")
    git(repo, *SETUP, "commit", "-q", "-m", "x")
    found = look(repo, [edit(repo, "run.sh", b"echo 2\n")], env)
    assert found.problems == [] and found.modes == {"run.sh": "100755"}


@needs_git
def test_odd_names(env):
    names = ["-n.txt", "--help.txt", "a b.txt", "é.txt", "sub dir/-x.txt"]
    repo = repo_with(env, {n: b"1\n" for n in names})
    staged = [edit(repo, n, b"2\n") for n in names] + [added(repo, "-new.txt", b"n\n"), added(repo, "--version", b"n\n")]
    found = look(repo, staged, env)
    assert found.problems == []  # no name was read as an option
    assert set(found.blobs) == set(names) | {"-new.txt", "--version"}


# ---- the repository itself -------------------------------------------------------------------------------------------------------------------


@needs_git
def test_not_a_repository_bare_or_empty_are_refused(env):
    plain = env / "plain"
    plain.mkdir()
    if git(plain, "rev-parse", "--is-inside-work-tree", check=False) == "true":
        pytest.skip("a repository holds the temporary folder, so there is no plain folder to try")
    found = look(plain, [added(plain, "a.txt", b"x\n")], env)
    only(found, "not inside a git repository")
    assert found.head == "" and found.blobs == {}

    bare = env / "bare.git"
    git(env, "init", "-q", "--bare", str(bare))
    only(look(bare, [added(bare, "a.txt", b"x\n", write=False)], env), "not inside a git repository")

    empty = env / "empty"
    empty.mkdir()
    git(empty, "init", "-q")
    only(look(empty, [added(empty, "a.txt", b"x\n")], env), "no commit yet")


@needs_git
def test_a_detached_head_is_fine(env):
    repo = repo_with(env)
    git(repo, "checkout", "-q", "--detach")
    found = look(repo, [edit(repo, "src/util.py", b"a = 2\n")], env)
    assert found.problems == [] and found.head == git(repo, "rev-parse", "HEAD")


@needs_git
def test_dubious_ownership_is_a_problem(env, monkeypatch):
    repo = repo_with(env)

    def refuse(self, *a, **k):
        raise GitRefused("git does not trust the owner of this folder. Mark the folder as safe in your own git settings, then try again.")

    monkeypatch.setattr(Git, "run", refuse)
    found = look(repo, [edit(repo, "src/util.py", b"a = 2\n")], env)
    only(found, "trust")


@needs_git
def test_no_identity_is_refused(env):
    repo = repo_with(env)
    (env / "home" / ".gitconfig").write_text("[core]\n\tautocrlf = false\n", encoding="utf-8")  # no name, no email
    only(look(repo, [edit(repo, "src/util.py", b"a = 2\n")], env), "user.name", "user.email")
    (env / "home" / ".gitconfig").write_text(HOME_CONFIG.replace("\tname = Pat\n", ""), encoding="utf-8")  # only the name is missing
    found = look(repo, [edit(repo, "src/util.py", b"a = 3\n", original=b"a = 1\n")], env)
    only(found, "user.name")
    assert "user.email" not in found.problems[0]


@needs_git
def test_branch_invalid_or_existing_is_refused(env):
    repo = repo_with(env)
    staged = [edit(repo, "src/util.py", b"a = 2\n")]
    assert look(repo, staged, env).problems == []
    git(repo, "branch", BRANCH)
    only(look(repo, staged, env), BRANCH, "already exists")
    for bad in ("bad..name", "a b", "x.lock", "", "end/"):
        only(look(repo, staged, env, branch=bad), "not a valid branch name")


# ---- the files -------------------------------------------------------------------------------------------------------------------------------


@needs_git
def test_the_persons_own_edit_to_the_same_file_is_refused_naming_it(env):
    repo = repo_with(env, {"a.py": b"a = 1\n", "b.py": b"b = 1\n"})
    # The person edited a.py before the run read it: the original Apply kept is not what the last commit holds.
    (repo / "a.py").write_bytes(b"a = 1\nmine = 1\n")
    found = look(repo, [edit(repo, "a.py", b"a = 1\nmine = 1\nmore = 1\n")], env)
    only(found, "'a.py'", "your own")
    assert named(found) == ["a.py"]
    git(repo, "add", "a.py")  # the same when the person had already staged that edit
    only(look(repo, [edit(repo, "a.py", b"a = 1\nmine = 1\nmore = 2\n", original=b"a = 1\nmine = 1\n")], env), "'a.py'", "your own")
    # an edit to ANOTHER file is none of this change's business
    (repo / "b.py").write_bytes(b"b = 1\nunrelated = 1\n")
    clean = repo_with(env / "second", {"a.py": b"a = 1\n", "b.py": b"b = 1\n"})
    (clean / "b.py").write_bytes(b"b = 1\nunrelated = 1\n")
    assert look(clean, [edit(clean, "a.py", b"a = 2\n")], env).problems == []


@needs_git
def test_a_file_the_repository_does_not_track_is_refused_and_so_is_a_new_one_it_already_has(env):
    repo = repo_with(env)
    (repo / "notes.txt").write_bytes(b"mine\n")  # exists on disk, never committed
    found = look(repo, [edit(repo, "notes.txt", b"mine\nmore\n"), added(repo, "README.md", b"other\n", write=False)], env)
    assert named(found) == ["notes.txt", "README.md"]
    assert "does not track" in found.problems[0] and "already" in found.problems[1]


@needs_git
def test_a_link_a_submodule_and_a_case_collision_are_refused_naming_the_file(env):
    repo = repo_with(env, {"docs/x.md": b"x\n", "docs/Guide.md": b"g\n", "Src/a.py": b"a\n", "plain": b"p\n"})
    target = git(repo, "hash-object", "-w", "--stdin", input=b"docs")
    head = git(repo, "rev-parse", "HEAD")
    git(repo, "update-index", "--add", "--cacheinfo", f"120000,{target},link.txt")  # a link, as a Linux checkout holds it
    git(repo, "update-index", "--add", "--cacheinfo", f"120000,{target},linked")  # a link to a folder
    git(repo, "update-index", "--add", "--cacheinfo", f"160000,{head},vendor")  # a submodule
    git(repo, *SETUP, "commit", "-q", "-m", "entries")
    staged = [
        edit(repo, "link.txt", b"x\n", original=b"docs"),  # an existing link
        added(repo, "linked/new.py", b"n\n", write=False),  # inside a link
        added(repo, "vendor/new.py", b"n\n", write=False),  # inside a submodule
        added(repo, "plain/new.py", b"n\n", write=False),  # inside what the repository holds as a file
        added(repo, "docs/guide.md", b"n\n", write=False),  # differs from a tracked name only by case
        added(repo, "src/b.py", b"n\n", write=False),  # the folder differs only by case
    ]
    found = look(repo, staged, env)
    assert named(found) == ["link.txt", "linked/new.py", "vendor/new.py", "plain/new.py", "docs/guide.md", "src/b.py"]
    assert "link" in found.problems[0] and "link" in found.problems[1] and "submodule" in found.problems[2]
    assert "case" in found.problems[4] and "case" in found.problems[5]


@needs_git
def test_a_filter_attribute_is_refused(env):
    repo = repo_with(env, {".gitattributes": b"*.bin filter=lfs diff=lfs\n*.dat -text\n*.txt eol=crlf\n", "a.bin": b"1\n", "b.dat": b"1\n", "c.txt": b"1\r\n"})
    staged = [edit(repo, "a.bin", b"2\n"), edit(repo, "b.dat", b"2\n"), edit(repo, "c.txt", b"2\r\n")]
    found = look(repo, staged, env)
    only(found, "'a.bin'", "filter")  # `-text` and `eol=crlf` change how text is stored, not which program stores it, and are accepted
    assert set(found.blobs) >= {"b.dat", "c.txt"}


@needs_git
def test_a_new_ignored_file_is_refused_but_a_tracked_one_that_matches_a_pattern_is_not(env):
    repo = repo_with(env, {".gitignore": b"*.log\nbuild/\n", "a.py": b"a\n"})
    (repo / "kept.log").write_bytes(b"1\n")
    git(repo, "add", "-f", "kept.log")
    git(repo, *SETUP, "commit", "-q", "-m", "force")
    staged = [edit(repo, "kept.log", b"2\n"), added(repo, "x.log", b"n\n"), added(repo, "build/out.txt", b"n\n"), added(repo, "fine.txt", b"n\n")]
    found = look(repo, staged, env)
    assert named(found) == ["x.log", "build/out.txt"]
    assert all("ignore" in p for p in found.problems)
    assert "kept.log" in found.blobs and "fine.txt" in found.blobs


# ---- the person's own ignore file, outside the repository (slice BA, task 2; review item M1 of slice AZ; docs/superpowers/specs/2026-12-08-global-ignore-design.md) ------
# Git reads ONE ignore file that is not in the repository: `core.excludesFile`, or when that is not set `$XDG_CONFIG_HOME/git/ignore` (else `$HOME/.config/git/ignore`). The commit step runs git with
# an empty "home" so that none of the person's own programs start, and that used to hide this file too: a new file that only those rules exclude could have been committed.


def global_ignore(home: Path, where: str, rules: str = "*.secret\n") -> Path:
    path = home / where
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(rules, encoding="utf-8")
    return path


def settings_file(home: Path, extra: str) -> None:
    (home / ".gitconfig").write_text(HOME_CONFIG + extra, encoding="utf-8")


def new_secret(repo: Path) -> list[Staged]:
    return [added(repo, "x.secret", b"n\n"), added(repo, "fine.txt", b"n\n")]


def refused_only_the_secret(found: RepoLook) -> None:
    assert named(found) == ["x.secret"] and "ignore" in found.problems[0], found.problems
    assert "fine.txt" in found.blobs and "x.secret" not in found.blobs


@needs_git
def test_a_global_ignore_file_written_with_a_tilde_is_read(env):
    home = env / "home"
    settings_file(home, "[core]\n\texcludesFile = ~/.gitignore_global\n")
    global_ignore(home, ".gitignore_global")
    repo = repo_with(env)
    assert git(repo, "check-ignore", "x.secret") == "x.secret", "plain git, with the same settings, ignores it: this is the rule the look must honour"
    refused_only_the_secret(look(repo, new_secret(repo), env))


@needs_git
def test_a_global_ignore_file_written_as_a_full_path_is_read(env):
    home = env / "home"
    rules = global_ignore(env, "rules/ignore-rules.txt")
    settings_file(home, f"[core]\n\texcludesFile = {rules.as_posix()}\n")
    repo = repo_with(env)
    assert git(repo, "check-ignore", "x.secret") == "x.secret"
    refused_only_the_secret(look(repo, new_secret(repo), env))


@needs_git
def test_gits_default_global_ignore_file_is_read_when_no_setting_names_one(env):
    home = env / "home"  # `isolate_git` makes the home folder XDG_CONFIG_HOME too, so the default file is <home>/git/ignore
    global_ignore(home, "git/ignore")
    repo = repo_with(env)
    assert git(repo, "check-ignore", "x.secret") == "x.secret"
    refused_only_the_secret(look(repo, new_secret(repo), env))


@needs_git
def test_the_default_global_ignore_file_under_the_home_folder_is_read_when_there_is_no_xdg_folder(env, monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME")
    home = env / "home"
    global_ignore(home, ".config/git/ignore")
    repo = repo_with(env)
    assert git(repo, "check-ignore", "x.secret") == "x.secret"
    refused_only_the_secret(look(repo, new_secret(repo), env))


@needs_git
def test_the_default_file_is_not_read_when_a_setting_names_another_file_as_git_does_not_either(env):
    home = env / "home"
    elsewhere = global_ignore(env, "rules/other.txt", rules="*.nothing\n")
    settings_file(home, f"[core]\n\texcludesFile = {elsewhere.as_posix()}\n")
    global_ignore(home, "git/ignore")  # the default file has the rule, but the setting replaces it
    repo = repo_with(env)
    assert git(repo, "check-ignore", "x.secret", check=False) == "", "plain git does not ignore it either"
    found = look(repo, new_secret(repo), env)
    assert found.problems == [] and {"x.secret", "fine.txt"} <= set(found.blobs)


@needs_git
def test_a_global_ignore_setting_git_cannot_expand_is_refused_in_words_as_git_itself_stops(env):
    home = env / "home"
    repo = repo_with(env)  # made first: with the setting below, plain git stops on every command
    settings_file(home, "[core]\n\texcludesFile = ~nosuchuserzz/ignore\n")
    found = look(repo, new_secret(repo), env)
    only(found, "could not read its settings")
    assert "nosuchuserzz" not in found.problems[0]


@needs_git
def test_the_look_still_starts_none_of_the_persons_own_programs_while_it_reads_their_ignore_file(env):
    home = env / "home"
    marker = env / "marker.txt"
    marker.write_text("")
    lure = env / "lure.sh"
    lure.write_text(f'#!/bin/sh\necho lure >> "{marker.as_posix()}"\nprintf "\\0"\n', encoding="utf-8", newline="\n")
    settings_file(home, f"[core]\n\texcludesFile = ~/.gitignore_global\n\tfsmonitor = '{lure.as_posix()}'\n")
    global_ignore(home, ".gitignore_global")
    repo = repo_with(env)
    marker.write_text("")  # the set-up above may have used the person's settings; only what the look starts is counted
    refused_only_the_secret(look(repo, new_secret(repo), env))
    assert marker.read_text() == "", "the look started a program named in the person's own settings"


# ---- a folder and the top of its working tree that belong to different repositories (slice BA, task 4; review item M3 of slice AZ; docs/superpowers/specs/2026-12-08-two-repositories-design.md) ----
# The look finds the top of the working tree and then runs git again FROM there. With a `core.worktree` setting that names a folder which is itself another repository, that second run finds the
# OTHER repository's own `.git`, and everything after it (the last commit, the branches, the files) would be read from a repository the project folder does not belong to.


@needs_git
def test_a_folder_whose_working_tree_top_belongs_to_a_different_repository_is_refused_in_words(env):
    project, other, gitdir = split_repository(env)
    assert git(project, "rev-parse", "--absolute-git-dir") != git(other, "rev-parse", "--absolute-git-dir"), "the layout: two repositories, the same last commit"
    assert git(project, "rev-parse", "HEAD") == git(other, "rev-parse", "HEAD")
    found = look(project, [edit(project, "a.py", b"a = 2\n")], env)
    only(found, "different git repositories")
    assert str(env) not in found.problems[0] and "g.git" not in found.problems[0], "the words name no path"
    assert found.head == "" and found.blobs == {} and found.modes == {} and found.author is None, "nothing was read from either repository"


class FakeGit:
    """A stand-in for `Git` that answers every `run` with one canned answer: for the rule that compares two views of a repository (`same_repository`), which is pure once git has answered."""

    def __init__(self, code: int, out: bytes) -> None:
        self.answer = GitResult(code, out, "")

    def run(self, *args, **kwargs) -> GitResult:
        return self.answer


def test_two_views_that_name_the_same_git_folder_are_the_same_repository():
    assert same_repository(FakeGit(0, b"/r/.git\n"), FakeGit(0, b"/r/.git\n")) is True


def test_two_views_that_name_different_git_folders_are_not():
    assert same_repository(FakeGit(0, b"/r/.git\n"), FakeGit(0, b"/s/.git\n")) is False


@pytest.mark.parametrize(
    "here, there",
    [
        (FakeGit(128, b"/r/.git\n"), FakeGit(0, b"/r/.git\n")),
        (FakeGit(0, b"/r/.git\n"), FakeGit(128, b"/r/.git\n")),
        (FakeGit(128, b"/r/.git\n"), FakeGit(128, b"/r/.git\n")),
        (FakeGit(0, b""), FakeGit(0, b"")),
        (FakeGit(0, b"\n"), FakeGit(0, b"\n")),
    ],
    ids=["project folder failed", "top failed", "both failed", "no answer", "empty answer"],
)
def test_an_answer_that_is_missing_or_not_understood_is_not_the_same_repository(here, there):
    assert same_repository(here, there) is False


@pytest.mark.skipif(os.name != "nt", reason="letter case and slash direction are only not a difference on Windows")
def test_on_windows_letter_case_and_slash_direction_are_not_a_difference():
    assert same_repository(FakeGit(0, b"C:/Users/Pat/r/.git\n"), FakeGit(0, b"c:/users/pat/R/.git\n")) is True
    assert same_repository(FakeGit(0, b"C:/Users/Pat/r/.git\n"), FakeGit(0, b"C:\\Users\\Pat\\r\\.git\n")) is True


@needs_git
@pytest.mark.parametrize("where, rel", [("", "src/util.py"), ("src", "util.py")], ids=["project at the top", "project in a sub-folder"])
def test_an_ordinary_repository_is_one_repository_from_its_top_and_from_a_sub_folder(env, where, rel):
    # Git spells its folder `.git` (relative) from the top of an ordinary repository and by a full path from a sub-folder. The comparison must ask for the FULL path on both sides.
    repo = repo_with(env)
    folder = repo / where if where else repo
    found = look(folder, [edit(folder, rel, b"a = 2\n")], env)
    assert found.problems == [], found.problems
    assert found.head == git(repo, "rev-parse", "HEAD")


@needs_git
def test_a_linked_worktree_is_not_taken_for_two_repositories(env):
    repo = repo_with(env)
    wt = env / "wt"
    git(repo, "worktree", "add", "-q", str(wt), "-b", "side")
    found = look(wt, [edit(wt, "src/util.py", b"a = 2\n")], env)
    assert found.problems == [], found.problems
    assert found.head == git(wt, "rev-parse", "HEAD")


@needs_git
def test_a_repository_whose_git_folder_is_kept_elsewhere_is_not_taken_for_two_repositories(env):
    sep = env / "sep"
    sep.mkdir()
    git(sep, "init", "-q", "-b", "main", "--separate-git-dir", str(env / "sep.git"))
    (sep / "sub").mkdir()
    (sep / "sub" / "a.py").write_bytes(b"a = 1\n")
    git(sep, "add", "-A")
    git(sep, *SETUP, "commit", "-q", "-m", "first")
    found = look(sep / "sub", [edit(sep / "sub", "a.py", b"a = 2\n")], env)  # from a sub-folder too: the top is found and git is run again from there
    assert found.problems == [], found.problems
    assert found.head == git(sep, "rev-parse", "HEAD") and found.prefix == "sub/"


@needs_git
def test_head_already_holding_the_change_is_refused(env):
    repo = repo_with(env)
    (repo / "src" / "util.py").write_bytes(b"a = 2\n")
    commit_all(repo, "the person committed the same change themselves")
    found = look(repo, [edit(repo, "src/util.py", b"a = 2\n", original=b"a = 1\n")], env)
    only(found, "already holds")  # and NOT also "your own edit": HEAD's file differs from the original only because it already has the change


# ---- a project in a sub-folder of the repository ---------------------------------------------------------------------------------------------


@needs_git
def test_a_subfolder_of_a_repository(env):
    repo = repo_with(env, {"top.txt": b"t\n", "sub/a.py": b"a = 1\r\n", "sub/data.bin": b"1\n", "sub/.gitattributes": b"*.bin filter=lfs\n", "sub/.gitignore": b"*.out\n"},
                     config={"core.autocrlf": "true"})
    project = repo / "sub"
    staged = [edit(project, "a.py", b"a = 2\r\n"), added(project, "b.py", b"b = 1\r\n")]
    found = look(project, staged, env)
    assert found.problems == []
    assert found.prefix == "sub/"
    assert set(found.blobs) == {"a.py", "b.py"}  # keyed by the path in the project, not in the repository
    copy = env / "copy"
    shutil.copytree(repo, copy)
    git(copy, "add", "-A")
    assert found.blobs["b.py"] == git(copy, "rev-parse", ":sub/b.py")
    assert found.blobs["a.py"] == git(copy, "rev-parse", ":sub/a.py")
    # the rules of the SUB-folder apply to its files, and a file is named as the project knows it
    bad = [edit(project, "data.bin", b"2\n"), added(project, "x.out", b"n\n")]
    both = look(project, bad, env)
    assert named(both) == ["data.bin", "x.out"]
    assert "filter" in both.problems[0] and "ignore" in both.problems[1]


# ---- where the folder is (the two answers that decide "a repository with a working folder") ---------------------------------------------------------


@needs_git
def test_a_git_folder_outside_its_work_tree_is_not_a_place_to_commit_from(env):
    # A repository whose git folder lies OUTSIDE its work tree and names it with core.worktree: plain git, run from the git folder, says it is NOT inside the work tree and yet names a top level that
    # works (seen with real git). A project folder that is the git folder must be refused, not treated as the top of the repository. In the product's own settings it is git itself that refuses it first
    # (`safe.bareRepository=explicit`: "cannot use bare repository"); the next test pins our own check, which that refusal hides.
    repo = repo_with(env)
    gitdir = env / "gitdir"
    shutil.move(str(repo / ".git"), str(gitdir))
    (repo / ".git").write_text(f"gitdir: {gitdir.as_posix()}\n", encoding="utf-8")  # the work folder now holds only a pointer to its git folder
    git(gitdir, "config", "core.worktree", repo.as_posix())
    staged = [edit(repo, "src/util.py", b"a = 2\n")]
    assert look(repo, staged, env).problems == []  # the same repository, asked from its work folder, is fine
    assert look(gitdir, staged, env).problems == [NOT_A_REPOSITORY]


@needs_git
def test_a_bare_answer_is_refused_even_if_git_also_called_the_folder_a_work_tree(env, monkeypatch):
    # Real git never says both (seven layouts were tried: a bare repository, core.bare on a normal one, a gitfile, a linked work tree of a bare one, ...), so this pins the rule in the code itself:
    # a bare repository has no working folder to commit from.
    repo = repo_with(env)
    staged = [edit(repo, "src/util.py", b"a = 2\n")]
    real = Git.run

    def odd(self, sub, *args, **kw):
        if sub == "rev-parse" and "--is-bare-repository" in args:
            return GitResult(0, b"true\ntrue\n\n", "")
        return real(self, sub, *args, **kw)

    monkeypatch.setattr(Git, "run", odd)
    assert look(repo, staged, env).problems == [NOT_A_REPOSITORY]


@needs_git
def test_an_answer_that_says_not_inside_a_work_tree_is_refused_even_if_git_can_name_a_top_level(env, monkeypatch):
    # Under the product's settings real git refuses a git folder before this check is reached (see the test above), so real git cannot show this rule alone. It is pinned with a faked answer:
    # "not bare, not inside a work tree" is refused, although every other question is answered by real git (the top level and the last commit are found).
    repo = repo_with(env)
    staged = [edit(repo, "src/util.py", b"a = 2\n")]
    real = Git.run

    def odd(self, sub, *args, **kw):
        if sub == "rev-parse" and "--is-bare-repository" in args:
            return GitResult(0, b"false\nfalse\n\n", "")
        return real(self, sub, *args, **kw)

    monkeypatch.setattr(Git, "run", odd)
    assert look(repo, staged, env).problems == [NOT_A_REPOSITORY]


# ---- reading git's answer about attributes by position (an empty value is a real, empty field) -------------------------------------------------


@needs_git
def test_an_empty_filter_setting_does_not_hide_the_next_files_filter(env):
    # `a.txt filter=` makes git print an EMPTY value for it. Reading the answer by dropping empty fields shifted every later file by one place, so b.txt looked "unspecified", passed the
    # check, and its own filter program was then started by the look. The look must read the answer by position, refuse b.txt by name and never start the program.
    repo = repo_with(env, {".gitattributes": b"a.txt filter=\nb.txt filter=mark\n", "a.txt": b"a\n", "b.txt": b"b\n"})
    marker = env / "clean-marker.txt"
    marker.write_text("")
    script = env / "clean.sh"
    script.write_text(f'#!/bin/sh\necho clean >> "{marker.as_posix()}"\ncat\n', encoding="utf-8", newline="\n")
    git(repo, "config", "filter.mark.clean", f"sh '{script.as_posix()}'")
    found = look(repo, [edit(repo, "a.txt", b"a2\n"), edit(repo, "b.txt", b"b2\n")], env)
    assert marker.read_text() == "", "the repository's own filter program was started by the look"
    assert named(found) == ["a.txt", "b.txt"]  # both by name: a filter setting of ANY value (even an empty one) is refused, the doc says so
    assert found.blobs == {}


def _two_files_with_an_answer(env, monkeypatch, answer: bytes) -> RepoLook:
    repo = repo_with(env, {"a.txt": b"a\n", "b.txt": b"b\n"})
    staged = [edit(repo, "a.txt", b"a2\n"), edit(repo, "b.txt", b"b2\n")]
    real = Git.run

    def odd(self, sub, *args, **kw):
        if sub == "check-attr":
            return GitResult(0, answer, "")
        return real(self, sub, *args, **kw)

    monkeypatch.setattr(Git, "run", odd)
    return look(repo, staged, env)


@needs_git
def test_an_attribute_answer_that_matches_the_question_is_accepted(env, monkeypatch):
    found = _two_files_with_an_answer(env, monkeypatch, b"a.txt\0filter\0unspecified\0b.txt\0filter\0unspecified\0")
    assert found.problems == []  # the control for the refusals below: a faked answer of the right shape changes nothing
    assert set(found.blobs) == {"a.txt", "b.txt"}


@needs_git
@pytest.mark.parametrize(
    "answer",
    [
        b"a.txt\0filter\0unspecified\0",  # one of the two files has no answer
        b"a.txt\0filter\0unspecified\0b.txt\0filter\0",  # the last field is missing
        b"a.txt\0filter\0unspecified\0b.txt\0filter\0unspecified\0c.txt\0filter\0unspecified\0",  # an answer about a file nobody asked about
        b"b.txt\0filter\0unspecified\0a.txt\0filter\0unspecified\0",  # the right files in another order
        b"a.txt\0diff\0unspecified\0b.txt\0diff\0unspecified\0",  # another attribute than the one asked for
        b"a.txt\0filter\0unspecified\0b.txt\0filter\0unspecified",  # no final separator: the answer was cut off
        b"a.txt\0filter\0unspecified\0b.txt\0filter\0unspecified\0junk",  # something after the last separator
        b"",  # no answer at all
    ],
)
def test_an_attribute_answer_that_does_not_match_the_question_is_refused_for_every_file(env, monkeypatch, answer):
    found = _two_files_with_an_answer(env, monkeypatch, answer)
    only(found, "attributes", "could not be understood")
    assert found.blobs == {}


# ---- the true reason when the repository stores a file's line endings as they are but git would now convert them -------------------------------


@needs_git
def test_a_file_stored_with_crlf_while_git_would_now_convert_it_is_refused_for_the_true_reason(env):
    # Committed with `autocrlf = false`, so the last commit holds the CRLF bytes as they are. The person's setting is now `autocrlf = true`: `git add` would store LF, a different blob, so a commit
    # made here would rewrite every line ending. That was reported as "changes of your own that are not committed", which is not what happened: the person made no edit before the change.
    repo = repo_with(env, {"a.txt": b"one\r\ntwo\r\n"})
    (env / "home" / ".gitconfig").write_text(HOME_CONFIG.replace("autocrlf = false", "autocrlf = true"), encoding="utf-8")
    found = look(repo, [edit(repo, "a.txt", b"one\r\ntwo\r\nthree\r\n")], env)
    only(found, "'a.txt'", "line endings", "core.autocrlf")
    assert "changes of your own" not in found.problems[0]
    assert found.blobs == {}


@needs_git
def test_the_persons_own_edit_is_still_named_as_such_when_line_endings_are_also_converted(env):
    # The same repository and settings, but the file ALSO held an edit that was never committed before the change was applied: that is the person's own edit, and it is what gets named.
    repo = repo_with(env, {"a.txt": b"one\r\ntwo\r\n"})
    (env / "home" / ".gitconfig").write_text(HOME_CONFIG.replace("autocrlf = false", "autocrlf = true"), encoding="utf-8")
    found = look(repo, [edit(repo, "a.txt", b"one\r\ntwo\r\nthree\r\n", original=b"one\r\nmine\r\n")], env)
    only(found, "'a.txt'", "changes of your own")


# ---- the true reason when git could not prepare a file's ORIGINAL (slice BA, task 6; review item M5 of slice AZ; docs/superpowers/specs/2026-12-08-unhashable-original-design.md) ----------------
# The look hashes a file's original (what it held before the change) to compare it with the last commit. If git REFUSED that hash, the old code compared "nothing" with the last commit's blob, found
# them different, and said "had changes of your own that are not committed": nothing says the person edited anything. Real git (2.53, checked) never refuses the look's read-only hash: `core.safecrlf`
# refuses only when git WRITES an object (`hash-object -w`), and a failed encoding is a warning with exit 0. So a refused answer is faked here, the way the attribute answers are above.


def refusing_hash_of(monkeypatch, original: bytes, *, also_as_is: bool = False, new: bytes | None = None) -> None:
    """Make git refuse to hash `original` the way it would store it (and, with `also_as_is`, as it is), and optionally the `new` content too."""
    real = Git.run

    def refuse(self, sub, *args, stdin=None, **kw):
        as_is = "--no-filters" in args
        if sub == "hash-object" and ((stdin == original and (also_as_is or not as_is)) or (new is not None and stdin == new)):
            return GitResult(128, b"", "fatal: refused for this test")
        return real(self, sub, *args, stdin=stdin, **kw)

    monkeypatch.setattr(Git, "run", refuse)


@needs_git
def test_an_original_that_git_refused_to_prepare_is_not_called_an_edit_of_the_persons(env, monkeypatch):
    repo = repo_with(env, {"a.py": b"a = 1\n"})  # the last commit holds LF; the file was CRLF on disk before the change
    staged = [edit(repo, "a.py", b"a = 2\n", original=b"a = 1\r\n")]
    refusing_hash_of(monkeypatch, b"a = 1\r\n")
    found = look(repo, staged, env)
    only(found, "'a.py'", "could not be prepared", "before this change")
    assert "changes of your own" not in found.problems[0] and "edited" in found.problems[0]
    assert found.blobs == {}, "nothing is passed on for a file that cannot be compared"


@needs_git
def test_the_words_about_an_original_that_cannot_be_prepared_name_no_path_and_say_what_to_do(env, monkeypatch):
    repo = repo_with(env, {"a.py": b"a = 1\n"})
    staged = [edit(repo, "a.py", b"a = 2\n", original=b"a = 1\r\n")]
    refusing_hash_of(monkeypatch, b"a = 1\r\n")
    words = look(repo, staged, env).problems[0]
    assert str(env) not in words and "refused for this test" not in words and "Commit it with git itself" in words


@needs_git
def test_an_original_refused_both_ways_is_still_not_called_an_edit_of_the_persons(env, monkeypatch):
    repo = repo_with(env, {"a.py": b"a = 1\n"})
    staged = [edit(repo, "a.py", b"a = 2\n", original=b"a = 1\r\n")]
    refusing_hash_of(monkeypatch, b"a = 1\r\n", also_as_is=True)  # even the hash with no conversion at all was refused: nothing can be compared
    only(look(repo, staged, env), "'a.py'", "could not be prepared")


@needs_git
def test_an_original_refused_but_held_by_the_last_commit_as_it_is_keeps_the_line_ending_reason(env, monkeypatch):
    repo = repo_with(env, {"a.py": b"a = 1\r\n"})  # committed with `autocrlf = false`: the last commit holds the CRLF bytes exactly as they are on disk
    staged = [edit(repo, "a.py", b"a = 2\n", original=b"a = 1\r\n")]
    refusing_hash_of(monkeypatch, b"a = 1\r\n")  # the converted hash is refused, the as-is hash answers and equals the last commit
    found = look(repo, staged, env)
    only(found, "'a.py'", "line endings", "core.autocrlf")
    assert "could not be prepared" not in found.problems[0] and "changes of your own" not in found.problems[0]


@needs_git
def test_a_new_content_that_git_refused_to_prepare_is_refused_in_words(env, monkeypatch):
    repo = repo_with(env, {"a.py": b"a = 1\n"})
    staged = [edit(repo, "a.py", b"a = 2\n", original=b"a = 1\n")]
    refusing_hash_of(monkeypatch, b"never", new=b"a = 2\n")
    found = look(repo, staged, env)
    only(found, "'a.py'", "could not be prepared the way git would store it")
    assert "before this change" not in found.problems[0], "this is the NEW content: the other sentence is about the original"


@needs_git
def test_an_original_that_hashes_but_differs_is_still_the_persons_own_edit(env, monkeypatch):
    repo = repo_with(env, {"a.py": b"a = 1\n"})
    staged = [edit(repo, "a.py", b"a = 3\n", original=b"a = 2\n")]  # nothing refuses it, and it is not what the last commit holds
    refusing_hash_of(monkeypatch, b"some other bytes")  # the fake is on, and does not touch this file
    found = look(repo, staged, env)
    only(found, "'a.py'", "changes of your own")
    assert "could not be prepared" not in found.problems[0]


@needs_git
def test_the_words_that_say_git_refused_are_never_said_when_git_was_not_asked(env):
    # An edit with NO original is not something Apply makes (an added file has none, and is refused earlier when the last commit holds it), but if one ever reached the look, git was never asked to hash an
    # original, so "git refused" would be false. It is still refused (nothing is passed on), in the older words, which claim nothing about git.
    repo = repo_with(env, {"a.py": b"a = 1\n"})
    (repo / "a.py").write_bytes(b"a = 2\n")
    found = look(repo, [Staged("a.py", False, b"a = 2\n", None, 1, 1)], env)
    only(found, "'a.py'", "changes of your own")
    assert "could not be prepared" not in found.problems[0]
    assert found.blobs == {}


# ---- a project in a sub-folder: the OTHER path in a sentence is named the way the project knows it (slice BA, task 7; review item M6 of slice AZ; docs/superpowers/specs/2026-12-08-subfolder-wording-design.md) ----
# A file is named from the project's folder ("guide.md"), but the sentences about a case-only clash and about a link named the other path from the TOP of the repository ("sub/Guide.md"): two spellings
# in one sentence, and the second is not a name the person's project uses. Inside the project both are now named alike; a place above the project keeps the repository's spelling and says so.

WHERES = ["sub", "a/b"]  # one level and two levels deep: the prefix is "sub/" and "a/b/"


def hold(repo: Path, mode: str, name: str, content: bytes = b"docs") -> None:
    """Make the last commit hold `name` with a special mode (a link as a Linux checkout holds it), the way the test above does."""
    target = git(repo, "hash-object", "-w", "--stdin", input=content)
    git(repo, "update-index", "--add", "--cacheinfo", f"{mode},{target},{name}")
    git(repo, *SETUP, "commit", "-q", "-m", "entry")


@needs_git
@pytest.mark.parametrize("where", WHERES)
def test_a_case_clash_in_a_subfolder_project_names_the_other_file_as_the_project_does(env, where):
    repo = repo_with(env, {f"{where}/Guide.md": b"g\n", f"{where}/Docs/x.md": b"x\n"})
    project = repo / where
    found = look(project, [added(project, "guide.md", b"n\n", write=False), added(project, "docs/new.md", b"n\n", write=False)], env)
    assert found.prefix == where + "/" and len(found.problems) == 2, found.problems
    assert found.problems[0].startswith("'guide.md' differs only by upper and lower case from 'Guide.md', which the repository already holds"), found.problems[0]
    assert found.problems[1].startswith("'docs/new.md' differs only by upper and lower case from 'Docs', which the repository already holds"), found.problems[1]
    assert all(where + "/" not in p and str(env) not in p for p in found.problems), "the repository's top is not a place the project names"
    assert all(p.endswith("so a commit could not tell them apart on every computer. Rename it by hand.") for p in found.problems), "the sentence is still one sentence"


@needs_git
@pytest.mark.parametrize("where", WHERES)
def test_a_link_in_a_subfolder_project_names_the_link_as_the_project_does(env, where):
    repo = repo_with(env, {f"{where}/a.py": b"a = 1\n"})
    hold(repo, "120000", f"{where}/linked")
    project = repo / where
    found = look(project, [added(project, "linked/new.py", b"n\n", write=False)], env)
    only(found, "'linked/new.py' is inside 'linked', which the repository holds as a link")
    assert where + "/" not in found.problems[0] and str(env) not in found.problems[0]
    assert found.problems[0].endswith("so git would not treat it as a normal file. Make this change by hand.")


@needs_git
def test_the_words_of_an_ordinary_repository_are_unchanged(env):
    # The control: with nothing in front of the project's paths (prefix "") the other path is the same in both spellings, and the words are exactly what they were.
    repo = repo_with(env, {"docs/Guide.md": b"g\n"})
    hold(repo, "120000", "linked")
    found = look(repo, [added(repo, "docs/guide.md", b"n\n", write=False), added(repo, "linked/new.py", b"n\n", write=False)], env)
    assert found.prefix == ""
    assert found.problems[0].startswith("'docs/guide.md' differs only by upper and lower case from 'docs/Guide.md', which the repository already holds"), found.problems[0]
    assert found.problems[1].startswith("'linked/new.py' is inside 'linked', which the repository holds as a link"), found.problems[1]


@needs_git
def test_a_place_above_the_project_keeps_the_repositorys_spelling_and_says_so(env):
    # The last commit holds a FILE named `sub`; on disk `sub` is the project's folder. The file in the way is not inside the project, so there is no project name for it: it is named as the repository
    # holds it, with a note that says from where it is counted, and it is not an absolute path.
    repo = repo_with(env, {"sub": b"i am a file\n", "top.txt": b"t\n"})
    (repo / "sub").unlink()
    project = repo / "sub"
    found = look(project, [added(project, "a.py", b"n\n")], env)
    only(found, "'a.py' is inside 'sub' (counted from the top of the repository), which the repository holds as a file")
    assert str(env) not in found.problems[0]


def test_the_rule_that_names_a_path_the_way_the_project_does():
    name = commit_module._as_the_project_names_it
    assert name("docs/Guide.md", "") == "'docs/Guide.md'", "no prefix: the project IS the repository"
    assert name("sub/docs/Guide.md", "sub/") == "'docs/Guide.md'"
    assert name("a/b/Guide.md", "a/b/") == "'Guide.md'"
    assert name("sub", "sub/") == "'sub' (counted from the top of the repository)", "the project's own folder is not inside the project"
    assert name("a", "a/b/") == "'a' (counted from the top of the repository)"
    assert name("subway/x.md", "sub/") == "'subway/x.md' (counted from the top of the repository)", "a folder that only starts with the same letters is not the project"
    assert name("Sub/x.md", "sub/") == "'Sub/x.md' (counted from the top of the repository)", "the prefix is matched exactly, case included"


# ---- a project folder with a space in its name, and git's answers read exactly (slice BA, task 8; review item M8 of slice AZ; docs/superpowers/specs/2026-12-08-spaced-folder-design.md) ----
# git prints where the project sits (`--show-prefix`) and where the top of the repository is (`--show-toplevel`) one name after another, spaces and all. The look used to `.strip()` both answers. The review said
# a name that begins or ends with a space "is not possible on Windows"; that is true of a trailing space only. A leading space IS allowed (reproduced here), and it was cut off: a project in ` sub` was looked at
# as if it were in `sub`, so the look came back CLEAN for a new file that the commit would then have put in the wrong folder.


@needs_git
@pytest.mark.parametrize("name", [" sub", " a/b", "a/ b"], ids=["leading space", "leading space, two levels", "space inside (control)"])
def test_a_project_folder_with_a_space_in_its_name_keeps_the_prefix_exactly(env, name):
    repo = repo_with(env, {f"{name}/a.py": b"a = 1\n", "top.txt": b"t\n"})
    project = repo / name
    found = look(project, [edit(project, "a.py", b"a = 2\n"), added(project, "new.py", b"n = 1\n")], env)
    assert found.problems == [], found.problems
    assert found.prefix == name + "/"
    assert found.blobs == {"a.py": git(repo, "hash-object", "--stdin", input=b"a = 2\n"), "new.py": git(repo, "hash-object", "--stdin", input=b"n = 1\n")}


def fake_prefix_answer(monkeypatch, answer: bytes) -> None:
    """Make `rev-parse --show-prefix` (asked together with two other things) print `answer`, whatever the folder is."""
    real = Git.run

    def fake(self, sub, *args, **kw):
        if sub == "rev-parse" and "--show-prefix" in args:
            return GitResult(0, answer, "")
        return real(self, sub, *args, **kw)

    monkeypatch.setattr(Git, "run", fake)


@needs_git
@pytest.mark.parametrize(
    "answer",
    [b"false\ntrue\nx/\ny/\n", b"false\ntrue\nsub\n", b"false\ntrue\nsub/\nextra\n", b"false\ntrue\nsub/", b"false\ntrue\nsub/\nextra", b"false\ntrue\nx/\n\nz/\n"],
    ids=["a line break inside a folder name", "no slash at the end", "an extra line", "no final line break", "an extra line with no final line break", "a folder name that starts with a line break"],
)
def test_an_answer_about_where_the_folder_sits_that_is_not_understood_is_refused_in_words(env, monkeypatch, answer):
    repo = repo_with(env)
    fake_prefix_answer(monkeypatch, answer)
    found = look(repo, [edit(repo, "README.md", b"hello\n")], env)
    assert found.problems == [commit_module.PLACE_NOT_UNDERSTOOD], found.problems
    assert "could not be understood" in found.problems[0] and "Commit with git itself" in found.problems[0] and str(env) not in found.problems[0]
    assert found.blobs == {} and found.head == "" and found.prefix == "", "nothing is passed on when the place is not understood"


@needs_git
def test_the_top_of_the_repository_is_read_exactly_as_git_printed_it(env, monkeypatch):
    # A repository folder that ENDS in a space exists on Linux: trimming the answer would name a folder that is not there (or a different one).
    repo = repo_with(env)
    real = Git.run

    class Stop(Exception):
        pass

    seen: list[Path] = []

    def fake(self, sub, *args, **kw):
        if sub == "rev-parse" and args == ("--show-toplevel",):
            return GitResult(0, b"/some/top \n", "")
        return real(self, sub, *args, **kw)

    def at(self, folder):
        seen.append(folder)
        raise Stop

    monkeypatch.setattr(Git, "run", fake)
    monkeypatch.setattr(Git, "at", at)
    with pytest.raises(Stop):
        look(repo, [], env)
    assert len(seen) == 1 and str(seen[0]).endswith("top "), seen
