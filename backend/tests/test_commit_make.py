"""Slice AZ, task 4: making the commit by hand (`conductor/commit.py::make_commit`, docs/branch-commit.md).

The commit is built with git's plumbing in a scratch index and a new branch is pointed at it, so the person's index, HEAD, working files, stash, config and other branches are not touched. These
tests run real git and check exactly that, next to what the commit DOES hold: only the files Apply wrote, stored the way `git add` would store them, with the parent that was looked at.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from gitkit import HAS_GIT, HOME_CONFIG, git, install_markers, isolate_git, make_repo, snapshot, split_repository
from test_commit_look import BRANCH, SETUP, added, edit, repo_with

from skillforge.conductor import apply as ap
from skillforge.conductor import commit as commit_module
from skillforge.conductor.commit import CommitFailed, RepoLook, Staged, look_at_repository, make_commit, message_of
from skillforge.conductor.gitrun import ALLOWED, Git, GitRefused, GitResult

needs_git = pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")
RUN, APPLY = "a" * 32, "b" * 32
NEW_REFS = (".git/refs/heads/skillforge/",)  # the one thing a commit adds to the snapshot of a repository


@pytest.fixture
def env(tmp_path, monkeypatch):
    isolate_git(monkeypatch, tmp_path)
    return tmp_path


def planned(staged: list[Staged]) -> list[ap.PlannedFile]:
    return [ap.PlannedFile(s.path, s.new, s.original, s.after, "" if s.original is None else ap.sha256_hex(s.original), ap.sha256_hex(s.after), s.added, s.removed) for s in staged]


def commit(folder: Path, staged: list[Staged], tmp_path: Path, *, branch: str = BRANCH) -> str:
    """The real flow, as the service will run it: look, then make."""
    g = Git(folder, tmp_path / "scratch")
    found = look_at_repository(g, staged, branch)
    assert found.problems == [], found.problems
    return make_commit(g, staged, found, message=message_of("Add it", RUN, APPLY, planned(staged)), branch=branch)


def objects(repo: Path) -> int:
    return int(snapshot(repo)["objects"])


# ---- a folder and the top of its working tree that belong to different repositories (slice BA, task 4; review item M3 of slice AZ) ---------------------------------
# The look refuses this layout (test_commit_look.py). `make_commit` repeats the "go to the top" step, so it must refuse it too: the layout could change between the look and the commit, and a
# branch must never be made in a repository the project folder does not belong to.


@needs_git
def test_a_branch_is_never_made_in_a_different_repository_than_the_folders_own(env):
    project, other, gitdir = split_repository(env)
    head = git(project, "rev-parse", "HEAD")
    new = b"a = 2\n"
    blob = git(project, "hash-object", "--stdin", input=new)  # no `-w`
    staged = [Staged("a.py", False, new, b"a = 1\n", 1, 1)]
    clean = RepoLook([], head, "proj/", ("Pat", "pat@example.com"), {"a.py": blob}, {"a.py": "100644"})  # a look that was clean, as if the layout had changed only after it
    with pytest.raises(CommitFailed, match="different git repositories") as refused:
        make_commit(Git(project, env / "scratch"), staged, clean, message="m", branch=BRANCH)
    assert str(env) not in str(refused.value)
    assert git(other, "for-each-ref", "refs/heads/skillforge") == "", "a branch was made in the OTHER repository"
    assert git(gitdir, "for-each-ref", "refs/heads/skillforge") == "", "and none in the project's own"


# ---- a file that git refuses to STORE under a strict line-ending setting (slice BA, task 6; review item M5 of slice AZ; docs/superpowers/specs/2026-12-08-unhashable-original-design.md) ----------
# `core.safecrlf = true` makes git refuse a file only when it WRITES the object (`hash-object -w`), never in the look's read-only hash (checked with real git 2.53). So the look is clean and the commit
# then says no. It says it safely (no branch, nothing changed), but the old words ("git could not store 'a.py'") did not say why.


@needs_git
@pytest.mark.parametrize(
    "config",
    [{"core.autocrlf": "true", "core.safecrlf": "true"}, {"core.autocrlf": "input", "core.safecrlf": "true"}],
    ids=["autocrlf true", "autocrlf input"],
)
def test_a_file_that_a_strict_line_ending_setting_refuses_to_store_is_refused_with_the_cause_and_nothing_changes(env, config):
    new = b"a = 2\n" if config["core.autocrlf"] == "true" else b"a = 2\r\n"  # `true` refuses a file that holds a bare LF, `input` one that holds CRLF
    repo = repo_with(env, {"a.py": b"a = 1\n"})
    for key, value in config.items():
        git(repo, "config", key, value)
    staged = [edit(repo, "a.py", new, original=b"a = 1\n")]
    before = snapshot(repo)
    with pytest.raises(CommitFailed) as refused:
        commit(repo, staged, env)  # the look is clean (the helper asserts it): only the write says no
    words = str(refused.value)
    assert "'a.py'" in words and "line-ending setting" in words and "core.safecrlf" in words and "no branch was made" in words, words
    assert "commit it with git itself" in words, "the words say what to do, not only why"
    assert str(env) not in words and refused.value.started_ref is False
    assert snapshot(repo) == before and git(repo, "for-each-ref", "refs/heads/skillforge") == "", "nothing was written anywhere in the repository"


def test_an_object_failure_without_a_hint_has_exactly_the_plain_words():
    with pytest.raises(CommitFailed) as refused:
        commit_module._object(GitResult(1, b"", ""), "make the commit")
    assert str(refused.value) == "git could not make the commit, so no branch was made.", "only the store step names a likely cause"


def test_an_object_failure_with_a_hint_puts_it_between_the_action_and_the_ending():
    with pytest.raises(CommitFailed) as refused:
        commit_module._object(GitResult(1, b"", ""), "store 'a.py'", " (a hint)")
    assert str(refused.value) == "git could not store 'a.py' (a hint), so no branch was made."


# ---- a project folder that begins with a space, and the top of the repository read exactly (slice BA, task 8; review item M8 of slice AZ; docs/superpowers/specs/2026-12-08-spaced-folder-design.md) ----


@needs_git
def test_a_commit_from_a_project_whose_folder_begins_with_a_space_holds_the_files_in_that_folder(env):
    # Windows allows a leading space in a folder name. The look used to cut it off, so a new file was looked at as if it were in `sub` and then committed THERE.
    repo = repo_with(env, {" sub/a.py": b"a = 1\n", "top.txt": b"t\n"})
    project = repo / " sub"
    staged = [edit(project, "a.py", b"a = 2\n"), added(project, "new.py", b"n = 1\n")]
    sha = commit(project, staged, env)
    names = sorted(n for n in git(repo, "ls-tree", "-r", "--name-only", "-z", sha).split("\0") if n)
    assert names == [" sub/a.py", " sub/new.py", "top.txt"], names
    assert git(repo, "show", f"{sha}: sub/new.py") == "n = 1" and git(repo, "show", f"{sha}: sub/a.py") == "a = 2"


@needs_git
def test_the_top_of_the_repository_is_read_exactly_when_the_commit_is_made(env, monkeypatch):
    repo = repo_with(env)
    head, tree = git(repo, "rev-parse", "HEAD"), git(repo, "rev-parse", "HEAD^{tree}")
    blob = git(repo, "hash-object", "--stdin", input=b"x\n")
    clean = RepoLook([], head, "", ("Pat", "pat@example.com"), {"README.md": blob}, {"README.md": "100644"})
    real = Git.run

    class Stop(Exception):
        pass

    seen: list[Path] = []

    def fake(self, sub, *args, **kw):
        if sub == "rev-parse" and "--show-toplevel" in args and "HEAD^{commit}" in args:
            return GitResult(0, f"/some/top \n{head}\n{tree}\n".encode(), "")
        return real(self, sub, *args, **kw)

    def at(self, folder):
        seen.append(folder)
        raise Stop

    monkeypatch.setattr(Git, "run", fake)
    monkeypatch.setattr(Git, "at", at)
    with pytest.raises(Stop):
        make_commit(Git(repo, env / "scratch"), [Staged("README.md", False, b"x\n", b"hi\n", 1, 1)], clean, message="m", branch=BRANCH)
    assert len(seen) == 1 and str(seen[0]).endswith("top "), seen


# ---- a repository that asks for a split index (slice BA, task 3; review item M2 of slice AZ; docs/superpowers/specs/2026-12-08-split-index-design.md) ---------------
# With `core.splitIndex = true`, git writes a shared index file `.git/sharedindex.<id>` every time it writes an index, even a scratch one named by GIT_INDEX_FILE: it is kept in the git
# folder, not next to the index. The commit step builds its commit in a scratch index, so it must not leave one behind in the person's `.git`.


def shared_indexes(repo: Path) -> list[str]:
    return sorted(p.name for p in (repo / ".git").glob("sharedindex.*"))


@needs_git
def test_a_repository_that_asks_for_a_split_index_gets_no_shared_index_file_from_the_look_or_the_commit(env):
    repo = repo_with(env, {"a.py": b"a = 1\n", "b.py": b"b = 1\n"})
    git(repo, "config", "core.splitIndex", "true")  # AFTER the set-up, so the person's own index is not split yet and any shared index below was written by the step
    assert shared_indexes(repo) == []
    staged = [edit(repo, "a.py", b"a = 2\n"), added(repo, "pkg/new.py", b"n = 1\n")]
    g = Git(repo, env / "scratch")
    found = look_at_repository(g, staged, BRANCH)
    assert found.problems == [], found.problems
    assert shared_indexes(repo) == [], "the read-only look wrote a shared index file"
    make_commit(g, staged, found, message=message_of("Add it", RUN, APPLY, planned(staged)), branch=BRANCH)
    assert shared_indexes(repo) == [], "building the commit in a scratch index wrote a shared index file into the person's .git"
    assert git(repo, "show", f"{BRANCH}:a.py") == "a = 2" and git(repo, "show", f"{BRANCH}:pkg/new.py") == "n = 1", "and the commit holds the files, as it does without a split index"


# ---- what the commit holds -------------------------------------------------------------------------------------------------------------------


@needs_git
def test_the_commit_holds_exactly_the_files_and_nothing_else(env):
    repo = repo_with(env, {"a.py": b"a = 1\n", "b.py": b"b = 1\n", "c.py": b"c = 1\n"})
    (repo / "c.py").write_bytes(b"c = 1\ndirty = 1\n")  # the person's own, unrelated, uncommitted edit
    old = git(repo, "rev-parse", "HEAD")
    staged = [edit(repo, "a.py", b"a = 2\n"), added(repo, "pkg/new.py", b"n = 1\nm = 2\n")]
    g = Git(repo, env / "scratch")
    found = look_at_repository(g, staged, BRANCH)
    assert found.problems == []
    message = message_of("Add it", RUN, APPLY, planned(staged))
    commit_id = make_commit(g, staged, found, message=message, branch=BRANCH)
    assert git(repo, "rev-parse", f"refs/heads/{BRANCH}") == commit_id
    assert git(repo, "diff-tree", "--no-commit-id", "--name-status", "-r", commit_id).splitlines() == ["M\ta.py", "A\tpkg/new.py"]
    assert git(repo, "rev-parse", f"{commit_id}^") == old
    assert git(repo, "rev-list", "--parents", "-n1", commit_id).split() == [commit_id, old]  # exactly one parent
    assert git(repo, "cat-file", "commit", commit_id).split("\n\n", 1)[1] == message.rstrip("\n")
    assert git(repo, "log", "-1", "--format=%an <%ae>|%cn <%ce>", commit_id) == "Pat <pat@example.com>|Pat <pat@example.com>"
    assert git(repo, "show", f"{commit_id}:a.py") == "a = 2"
    assert git(repo, "show", f"{commit_id}:c.py") == "c = 1"  # the person's dirty file is not in it


@needs_git
def test_the_persons_checkout_is_untouched(env):
    repo = repo_with(env, {"a.py": b"a = 1\n", "b.py": b"b = 1\n", "c.py": b"c = 1\n"})
    (repo / "b.py").write_bytes(b"b = 1\nstaged = 1\n")
    git(repo, "add", "b.py")  # a staged change to another file
    (repo / "c.py").write_bytes(b"c = 1\ndirty = 1\n")  # and an unstaged one
    git(repo, "stash", "list")
    staged = [edit(repo, "a.py", b"a = 2\n"), added(repo, "new.py", b"n\n")]
    before = snapshot(repo)
    cached, branch_before = git(repo, "diff", "--cached", "--name-only"), git(repo, "branch", "--show-current")
    commit(repo, staged, env)
    after = snapshot(repo, ignore=NEW_REFS)
    assert int(after.pop("objects")) > int(before.pop("objects"))  # the commit's objects were written
    assert after == before  # HEAD, the index, the config, packed refs, every other ref and every working file
    assert git(repo, "diff", "--cached", "--name-only") == cached == "b.py"
    assert git(repo, "branch", "--show-current") == branch_before == "main"
    assert git(repo, "stash", "list") == ""


CONTENTS = {
    "lf": (b"a\nb\n", b"a\nb\nc\n"),
    "crlf": (b"a\r\nb\r\n", b"a\r\nb\r\nc\r\n"),
    "mixed": (b"a\r\nb\nc\r\n", b"a\r\nb\nc\r\nd\n"),
    "no final newline": (b"a\nb", b"a\nb\nc"),
    "byte-order mark": (b"\xef\xbb\xbfa\r\nb\r\n", b"\xef\xbb\xbfa\r\nb\r\nc\r\n"),
}


@needs_git
@pytest.mark.parametrize("scope", ["global", "repo"])
@pytest.mark.parametrize("autocrlf", ["true", "false", "input"])
@pytest.mark.parametrize("kind", list(CONTENTS))
def test_stored_text_equals_git_add(env, kind, autocrlf, scope):
    old, new = CONTENTS[kind]
    files = {"f.txt": old, "g.txt": b"g\n"}
    if scope == "global":  # the setting lives only in the person's own git file
        (env / "home" / ".gitconfig").write_text(HOME_CONFIG.replace("autocrlf = false", f"autocrlf = {autocrlf}"), encoding="utf-8")
        repo = repo_with(env, files)
    else:  # and now only in the repository's own settings
        repo = repo_with(env, files, config={"core.autocrlf": autocrlf})
    staged = [edit(repo, "f.txt", new), added(repo, "n.txt", new)]
    commit_id = commit(repo, staged, env)
    copy = env / "copy"
    shutil.copytree(repo, copy)
    git(copy, "add", "-A")
    for name in ("f.txt", "n.txt"):
        assert git(repo, "rev-parse", f"{commit_id}:{name}") == git(copy, "rev-parse", f":{name}"), name


@needs_git
def test_modes(env):
    repo = repo_with(env, {"run.sh": b"echo 1\n", "plain.txt": b"p\n"})
    git(repo, "update-index", "--chmod=+x", "run.sh")
    git(repo, *SETUP, "commit", "-q", "-m", "x")
    commit_id = commit(repo, [edit(repo, "run.sh", b"echo 2\n"), edit(repo, "plain.txt", b"q\n"), added(repo, "new.sh", b"n\n")], env)
    modes = {line.split("\t")[1]: line.split()[0] for line in git(repo, "ls-tree", commit_id).splitlines()}
    assert modes == {"run.sh": "100755", "plain.txt": "100644", "new.sh": "100644"}


@needs_git
def test_the_bytes_committed_are_the_bytes_that_were_checked(env):
    repo = repo_with(env, {"a.py": b"a = 1\n"})
    staged = [edit(repo, "a.py", b"a = 2\n")]
    g = Git(repo, env / "scratch")
    found = look_at_repository(g, staged, BRANCH)
    (repo / "a.py").write_bytes(b"a = 'changed on disk after the check'\n")
    commit_id = make_commit(g, staged, found, message="x\n", branch=BRANCH)
    assert git(repo, "show", f"{commit_id}:a.py") == "a = 2"


@needs_git
def test_a_subfolder_project_and_odd_names_commit_correctly(env):
    names = ["-n.txt", "a b.txt", "é.txt", "a,b.txt", "[x].txt", "#h.txt", "%41.txt", "a'b.txt", "--help.txt"]
    repo = repo_with(env, {"top.txt": b"t\n", **{f"sub/{n}": b"1\n" for n in names}})
    project = repo / "sub"
    staged = [edit(project, n, b"2\n") for n in names] + [added(project, "-new.txt", b"n\n"), added(project, "deep/er/new.txt", b"n\n")]
    commit_id = commit(project, staged, env)
    listing = git(repo, "-c", "core.quotepath=off", "diff-tree", "--no-commit-id", "--name-only", "-r", commit_id).splitlines()
    assert sorted(listing) == sorted([f"sub/{n}" for n in names] + ["sub/-new.txt", "sub/deep/er/new.txt"])
    assert git(repo, "show", f"{commit_id}:sub/a,b.txt") == "2"
    assert git(repo, "show", f"{commit_id}:top.txt") == "t"


@needs_git
def test_a_subfolders_own_attributes_apply_to_its_files(env):
    """`sub/.gitattributes` decides how `sub/a.txt` is stored. Asked from the project folder, git reads `--path=sub/a.txt` as `sub/sub/a.txt` (checked with real git: `--path` is relative to the folder
    git runs in), so the rule must be ANCHORED (`/a.txt`, a loose `*.txt` would match at any depth and hide the mistake) to tell the two apart."""
    repo = repo_with(env, {"sub/.gitattributes": b"/a.txt text\n/n.txt text\n", "sub/a.txt": b"a\nb\n"})
    project = repo / "sub"
    commit_id = commit(project, [edit(project, "a.txt", b"a\r\nb\r\nc\r\n"), added(project, "n.txt", b"x\r\ny\r\n")], env)
    copy = env / "copy"
    shutil.copytree(repo, copy)
    git(copy, "add", "-A")
    for name in ("a.txt", "n.txt"):
        assert git(repo, "rev-parse", f"{commit_id}:sub/{name}") == git(copy, "rev-parse", f":sub/{name}"), name
    assert git(repo, "cat-file", "blob", f"{commit_id}:sub/n.txt") == "x\ny"  # normalised to LF by the sub-folder's rule, so the blob is not the bytes on disk


@needs_git
def test_a_head_that_moves_during_the_commit_cannot_change_what_it_is_built_from(env, monkeypatch):
    repo = repo_with(env)
    staged = [edit(repo, "src/util.py", b"a = 2\n")]
    g = Git(repo, env / "scratch")
    found = look_at_repository(g, staged, BRANCH)
    real = Git.run

    def run(self, sub, *a, **k):
        if sub == "read-tree":  # the person commits something else just after the commit's parent was checked
            (repo / "late.txt").write_bytes(b"late\n")
            git(repo, "add", "late.txt")
            git(repo, *SETUP, "commit", "-q", "-m", "late")
        return real(self, sub, *a, **k)

    monkeypatch.setattr(Git, "run", run)
    commit_id = make_commit(g, staged, found, message="x\n", branch=BRANCH)
    assert git(repo, "rev-parse", f"{commit_id}^") == found.head  # built on the commit that was checked
    assert git(repo, "ls-tree", "--name-only", commit_id).split() == ["README.md", "src"]  # and from its files: the late file is not in it


@needs_git
def test_a_detached_head_commits_on_the_detached_commit(env):
    repo = repo_with(env)
    git(repo, "checkout", "-q", "--detach")
    detached = git(repo, "rev-parse", "HEAD")
    commit_id = commit(repo, [edit(repo, "src/util.py", b"a = 2\n")], env)
    assert git(repo, "rev-parse", f"{commit_id}^") == detached
    assert git(repo, "rev-parse", "HEAD") == detached  # still where it was
    assert git(repo, "symbolic-ref", "-q", "HEAD", check=False) == ""  # and still detached


@needs_git
def test_a_linked_work_tree_commits(env):
    repo = repo_with(env, {"a.py": b"a = 1\n"})
    wt = env / "wt"
    git(repo, "worktree", "add", "-q", "-b", "other", str(wt))
    main_before = snapshot(repo)
    tree_head, tree_status = git(wt, "rev-parse", "HEAD"), git(wt, "status", "--porcelain=v1")
    commit_id = commit(wt, [edit(wt, "a.py", b"a = 2\n")], env)
    assert git(repo, "rev-parse", f"refs/heads/{BRANCH}") == commit_id  # the branch is in the shared refs
    assert git(repo, "rev-parse", f"{commit_id}^") == tree_head
    after = snapshot(repo, ignore=NEW_REFS)
    assert int(after.pop("objects")) > int(main_before.pop("objects")) and after == main_before  # the main work tree is untouched
    assert git(wt, "rev-parse", "HEAD") == tree_head and git(wt, "branch", "--show-current") == "other"
    assert git(wt, "status", "--porcelain=v1") != tree_status  # the edit is still there as the person's change


@needs_git
def test_a_path_over_259_characters_commits(env):
    deep = "/".join(["d" * 30] * 9)  # nine folders of 30 characters: a path over 270
    rel = f"{deep}/file.txt"
    repo = env / "repo"
    long = (lambda p: "\\\\?\\" + str(p).replace("/", "\\")) if os.name == "nt" else str
    try:
        repo.mkdir()
        git(repo, "-c", "init.defaultBranch=main", "init", "-q")
        git(repo, "config", "core.longpaths", "true")
        os.makedirs(long(repo / deep))
        Path(long(repo / rel)).write_bytes(b"1\n")
        git(repo, "add", "-A")
        git(repo, *SETUP, "commit", "-q", "-m", "first")
    except (OSError, AssertionError):
        pytest.skip("a path this long cannot be made here")
    Path(long(repo / rel)).write_bytes(b"2\n")
    commit_id = commit(repo, [Staged(rel, False, b"2\n", b"1\n", 1, 1)], env)
    assert git(repo, "show", f"{commit_id}:{rel}") == "2"


@needs_git
def test_nothing_of_the_repository_starts(env):
    repo = repo_with(env)
    marker = env / "marker.txt"
    marker.write_text("")
    install_markers(repo, marker)
    commit(repo, [edit(repo, "src/util.py", b"a = 2\n"), added(repo, "src/new.py", b"n\n")], env)
    assert marker.read_text() == "", "a program of the repository was started"
    assert git(repo, "rev-parse", f"refs/heads/{BRANCH}")  # and the work really was done


@needs_git
def test_only_allowed_git_calls_are_started(env, monkeypatch):
    repo = repo_with(env)
    staged = [edit(repo, "src/util.py", b"a = 2\n"), added(repo, "src/new.py", b"n\n")]
    real, calls, indexes = subprocess.run, [], []

    def record(argv, *a, **k):
        calls.append(list(argv))
        indexes.append(k["env"].get("GIT_INDEX_FILE"))
        return real(argv, *a, **k)

    monkeypatch.setattr(subprocess, "run", record)
    commit(repo, staged, env)
    assert calls
    assert {i for i in indexes if i} == {str(env / "scratch" / "index")}  # the only index git is ever pointed at is the scratch one, outside the repository
    for argv in calls:
        assert Path(argv[0]).stem.lower() == "git"
        i = 1
        while argv[i] in ("-C", "-c"):
            i += 2
        sub = argv[i]
        assert sub in ALLOWED or (sub == "config" and argv[i + 1] in ("--get", "--get-regexp")), argv  # settings are only ever READ


# ---- what it refuses and how it fails --------------------------------------------------------------------------------------------------------


@needs_git
def test_a_branch_that_exists_is_never_moved(env):
    repo = repo_with(env)
    staged = [edit(repo, "src/util.py", b"a = 2\n")]
    g = Git(repo, env / "scratch")
    found = look_at_repository(g, staged, BRANCH)
    assert found.problems == []
    git(repo, "branch", BRANCH)  # made by somebody after the look
    there = git(repo, "rev-parse", f"refs/heads/{BRANCH}")
    with pytest.raises(CommitFailed) as seen:
        make_commit(g, staged, found, message="x\n", branch=BRANCH)
    assert seen.value.started_ref is False  # a clean "no": no branch was made
    assert git(repo, "rev-parse", f"refs/heads/{BRANCH}") == there


@needs_git
def test_head_moving_after_the_look_is_refused_and_nothing_is_written(env):
    repo = repo_with(env)
    staged = [edit(repo, "src/util.py", b"a = 2\n")]
    g = Git(repo, env / "scratch")
    found = look_at_repository(g, staged, BRANCH)
    git(repo, *SETUP, "commit", "-q", "--allow-empty", "-m", "the person committed in between")
    count = objects(repo)
    with pytest.raises(CommitFailed, match="changed") as seen:
        make_commit(g, staged, found, message="x\n", branch=BRANCH)
    assert seen.value.started_ref is False
    assert objects(repo) == count
    assert git(repo, "branch", "--list", BRANCH) == ""


@needs_git
def test_a_look_with_problems_is_never_committed(env):
    repo = repo_with(env)
    staged = [edit(repo, "src/util.py", b"a = 2\n")]
    g = Git(repo, env / "scratch")
    found = look_at_repository(g, staged, "bad..name")
    assert found.problems
    count = objects(repo)
    with pytest.raises(CommitFailed):
        make_commit(g, staged, found, message="x\n", branch=BRANCH)
    assert objects(repo) == count and git(repo, "branch", "--list", BRANCH) == ""


@needs_git
def test_a_failure_before_update_ref_leaves_no_branch_and_a_timeout_at_it_is_unknown(env, monkeypatch):
    repo = repo_with(env)
    staged = [edit(repo, "src/util.py", b"a = 2\n")]
    g = Git(repo, env / "scratch")
    found = look_at_repository(g, staged, BRANCH)
    real = Git.run

    def failing(at: str, why: str):
        def run(self, sub, *a, **k):
            if sub == at:
                raise GitRefused(why)
            return real(self, sub, *a, **k)

        return run

    monkeypatch.setattr(Git, "run", failing("commit-tree", "git did not answer in time, so nothing was done."))
    with pytest.raises(CommitFailed) as before:
        make_commit(g, staged, found, message="x\n", branch=BRANCH)
    assert before.value.started_ref is False
    assert git(repo, "branch", "--list", BRANCH) == ""

    monkeypatch.setattr(Git, "run", failing("update-ref", "git did not answer in time, so nothing was done."))
    with pytest.raises(CommitFailed) as at:
        make_commit(g, staged, found, message="x\n", branch=BRANCH)
    assert at.value.started_ref is True  # the outcome of THIS call is not known
    assert "nothing was done" not in str(at.value)  # so it must not claim that
    assert "git branch" in str(at.value)


@needs_git
def test_a_change_that_makes_no_difference_is_not_committed(env):
    repo = repo_with(env, {"a.py": b"a = 1\n"})
    g = Git(repo, env / "scratch")
    same = Staged("a.py", False, b"a = 1\n", b"a = 1\n", 0, 0)  # the file as it already is
    found = look_at_repository(g, [Staged("a.py", False, b"a = 2\n", b"a = 1\n", 1, 1)], BRANCH)
    hand_made = RepoLook([], found.head, "", found.author, {"a.py": git(repo, "rev-parse", "HEAD:a.py")}, {"a.py": "100644"})  # a look that approved it (the real one would refuse)
    count = objects(repo)
    with pytest.raises(CommitFailed, match="no difference"):
        make_commit(g, [same], hand_made, message="x\n", branch=BRANCH)
    assert git(repo, "branch", "--list", BRANCH) == "" and objects(repo) == count


@needs_git
def test_a_file_the_look_never_approved_and_bytes_it_did_not_check_are_refused(env):
    repo = repo_with(env, {"a.py": b"a = 1\n", "b.py": b"b = 1\n"})
    g = Git(repo, env / "scratch")
    checked = [edit(repo, "a.py", b"a = 2\n")]
    found = look_at_repository(g, checked, BRANCH)
    with pytest.raises(CommitFailed, match="b.py"):  # a second file the look knows nothing about
        make_commit(g, checked + [added(repo, "b.py", b"x\n", write=False)], found, message="x\n", branch=BRANCH)
    with pytest.raises(CommitFailed, match="differently"):  # the same file with other bytes than were checked
        make_commit(g, [Staged("a.py", False, b"a = 3\n", b"a = 1\n", 1, 1)], found, message="x\n", branch=BRANCH)
    assert git(repo, "branch", "--list", BRANCH) == ""  # no branch either way (the second refusal may have stored one loose blob before it noticed: harmless, nothing points at it)
    assert git(repo, "log", "--oneline", "main").count("\n") == 0  # and main still has its one commit


@needs_git
def test_the_scratch_index_is_removed_and_the_persons_index_is_not_touched(env):
    repo = repo_with(env)
    before = (repo / ".git" / "index").read_bytes()
    commit(repo, [edit(repo, "src/util.py", b"a = 2\n")], env)
    assert not (env / "scratch" / "index").exists()  # removed when done
    assert not (repo / ".git" / "index.lock").exists()
    assert (repo / ".git" / "index").read_bytes() == before


# ---- what git prints is checked, a failed call ends the commit, and the branch says where it came from -------------------------------------------------


def test_an_object_id_must_have_the_shape_of_one():
    sha1, sha256 = "a" * 40, "b" * 64
    assert commit_module._object(GitResult(0, sha1.encode() + b"\n", ""), "x") == sha1
    assert commit_module._object(GitResult(0, sha256.encode(), ""), "x") == sha256
    for bad in (b"", b"\n", b"not an id\n", b"a" * 39, b"a" * 41, b"A" * 40, b"a" * 40 + b" extra", b"a" * 40 + b"\n" + b"b" * 40):
        with pytest.raises(CommitFailed):
            commit_module._object(GitResult(0, bad, ""), "make the commit")
    with pytest.raises(CommitFailed):
        commit_module._object(GitResult(1, sha1.encode(), ""), "make the commit")  # a failed call is a failure whatever it printed


def test_a_failed_git_call_ends_the_commit_in_plain_words():
    assert commit_module._ok(GitResult(0, b"", ""), "stage it") is None
    with pytest.raises(CommitFailed, match="git could not stage it, so no branch was made") as seen:
        commit_module._ok(GitResult(128, b"", "fatal: C:/secret/place"), "stage it")
    assert "secret" not in str(seen.value)


@needs_git
def test_a_failed_staging_call_makes_no_branch(env, monkeypatch):
    repo = repo_with(env)
    staged = [edit(repo, "src/util.py", b"a = 2\n")]
    g = Git(repo, env / "scratch")
    found = look_at_repository(g, staged, BRANCH)
    assert found.problems == []
    real = Git.run

    def failing(self, sub, *args, **kw):
        if sub == "update-index":
            return GitResult(1, b"", "fatal: boom")
        return real(self, sub, *args, **kw)

    monkeypatch.setattr(Git, "run", failing)
    with pytest.raises(CommitFailed, match="stage"):
        make_commit(g, staged, found, message="Add it\n", branch=BRANCH)
    assert git(repo, "branch", "--list", "skillforge/*") == ""


@needs_git
def test_a_scratch_index_left_by_a_call_that_died_does_not_stop_the_commit(env):
    repo = repo_with(env)
    scratch = env / "scratch"
    scratch.mkdir()
    (scratch / "index").write_bytes(b"left behind by a call that died")
    (scratch / "index.lock").write_bytes(b"")  # a lock file git would refuse to go past
    commit_id = commit(repo, [edit(repo, "src/util.py", b"a = 2\n")], env)
    assert git(repo, "rev-parse", f"refs/heads/{BRANCH}") == commit_id
    assert git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", commit_id) == "src/util.py"


@needs_git
def test_the_branchs_own_history_says_where_it_came_from(env):
    repo = repo_with(env)
    commit(repo, [edit(repo, "src/util.py", b"a = 2\n")], env)
    assert git(repo, "reflog", "show", "--format=%gs", BRANCH) == "SkillForge: branch made from an apply"


# ---- a partial clone: a missing file must never make git fetch (a program named by the repository's own settings) ----------------------------


def _git_version() -> tuple[int, ...]:
    out = subprocess.run(["git", "--version"], capture_output=True, text=True, check=False).stdout
    digits = [p for p in out.split() if p[:1].isdigit()]
    return tuple(int(x) for x in digits[0].split(".")[:2]) if digits else (0, 0)


needs_lazy_fetch_switch = pytest.mark.skipif(not HAS_GIT or _git_version() < (2, 45), reason="GIT_NO_LAZY_FETCH needs git 2.45 or newer")


def _partial_clone(env: Path) -> tuple[Path, Path]:
    """A real partial clone (`--filter=blob:none`: file contents are left on the other side and fetched only when asked for) of a repository with a folder outside the sparse cone, and a marker that its own settings' fetch program writes to."""
    origin = env / "origin"
    make_repo(origin, {"keep/a.txt": b"a\n", "other/deep/b.txt": b"bbbb\n", "other/c.txt": b"cccc\n", "top.txt": b"t\n"})
    git(origin, "config", "uploadpack.allowFilter", "true")
    git(origin, "config", "uploadpack.allowAnySHA1InWant", "true")
    clone = env / "clone"
    subprocess.run(["git", "-c", "protocol.file.allow=always", "clone", "-q", "--filter=blob:none", "--sparse", origin.as_uri(), str(clone)], check=True, capture_output=True)
    git(clone, "sparse-checkout", "set", "keep")
    marker = env / "fetch-marker.txt"
    marker.write_text("")
    script = env / "uploadpack.sh"
    script.write_text(f'#!/bin/sh\necho uploadpack-started >> "{marker.as_posix()}"\nexec git-upload-pack "$@"\n', encoding="utf-8", newline="\n")
    script.chmod(script.stat().st_mode | 0o111)
    git(clone, "config", "remote.origin.uploadpack", f"sh '{script.as_posix()}'")
    git(clone, "config", "protocol.file.allow", "always")
    return clone, marker


@needs_git
@needs_lazy_fetch_switch
def test_a_partial_clone_never_makes_git_fetch_a_missing_file(env):
    clone, marker = _partial_clone(env)
    staged = [edit(clone, "keep/a.txt", b"a2\n")]
    commit(clone, staged, env)  # look, then make: the folder outside the sparse cone has files this computer never downloaded
    assert marker.read_text() == "", "git started the fetch program of the repository's own settings"
    assert git(clone, "rev-parse", f"refs/heads/{BRANCH}")  # and the work really was done
    assert git(clone, "show", f"{BRANCH}:keep/a.txt") == "a2"


# ---- folder names that only Linux allows (slice BB, task 2: the git-branch tests were run on Linux git; review item M8 of slice AZ said these cannot be made on Windows; docs/superpowers/specs/2026-12-08-linux-git-design.md) ----

only_on_linux = pytest.mark.skipif(os.name == "nt", reason="Windows file names cannot hold a trailing space, a tab, a quote, a backslash or a line break")


@needs_git
@only_on_linux
@pytest.mark.parametrize(
    "name",
    ["sub ", "trail  ", "sub /deep ", "t\tab", 'q"uote', "back\\slash", "x/ y /z"],
    ids=["trailing space", "two trailing spaces", "trailing space in a parent folder", "tab", "quote", "backslash", "spaces around a folder"],
)
def test_a_commit_from_a_project_with_an_awkward_folder_name_holds_the_files_in_that_folder(env, name):
    # The look used to trim git's answer about where the project sits, so a trailing space would have named a folder that is not there. Real Linux git: the look is clean, the prefix is exact, the files land in that folder.
    repo = repo_with(env, {f"{name}/a.py": b"a = 1\n", "top.txt": b"t\n"})
    project = repo / name
    staged = [edit(project, "a.py", b"a = 2\n"), added(project, "new.py", b"n = 1\n")]
    sha = commit(project, staged, env)
    names = sorted(n for n in git(repo, "ls-tree", "-r", "--name-only", "-z", sha).split("\0") if n)
    assert names == sorted([f"{name}/a.py", f"{name}/new.py", "top.txt"]), names
    assert git(repo, "show", f"{sha}:{name}/a.py") == "a = 2" and git(repo, "show", f"{sha}:{name}/new.py") == "n = 1" and git(repo, "show", f"{sha}:top.txt") == "t"


@needs_git
@only_on_linux
def test_a_repository_whose_own_folder_ends_in_a_space_is_read_exactly(env):
    top = env / "top "
    make_repo(top, {"proj/a.py": b"a = 1\n", "top.txt": b"t\n"})
    project = top / "proj"
    staged = [edit(project, "a.py", b"a = 2\n"), added(project, "new.py", b"n = 1\n")]
    sha = commit(project, staged, env)
    names = sorted(n for n in git(top, "ls-tree", "-r", "--name-only", "-z", sha).split("\0") if n)
    assert names == ["proj/a.py", "proj/new.py", "top.txt"], names


@needs_git
@only_on_linux
@pytest.mark.parametrize("name", ["a\nb", "a\nb/c d"], ids=["a line break in the folder name", "a line break in a parent folder"])
def test_a_project_whose_folder_name_holds_a_line_break_is_refused_in_words_and_nothing_is_made(env, name):
    # git prints the place of such a folder with the line break inside it, which cannot be told from a wrong answer, so the look refuses instead of guessing (real git, not a faked answer).
    repo = repo_with(env, {f"{name}/a.py": b"a = 1\n", "top.txt": b"t\n"})
    project = repo / name
    found = look_at_repository(Git(project, env / "scratch"), [edit(project, "a.py", b"a = 2\n")], BRANCH)
    assert found.problems == [commit_module.PLACE_NOT_UNDERSTOOD], found.problems
    assert str(env) not in found.problems[0], "the words never hold a path"
    assert found.blobs == {} and found.head == "" and found.prefix == ""
    assert git(repo, "for-each-ref", "refs/heads/skillforge") == "", "no branch was made"
