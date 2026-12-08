"""Slice AZ, task 1: the one place git is started (`conductor/gitrun.py`, docs/branch-commit.md).

The commit step of a task run is the first thing in this product that starts a program on the person's own repository. These tests pin what makes that acceptable: only a short list of git
sub-commands can be asked for, every call runs under the same overrides and a cleaned environment, and **none of the repository's own programs starts** (a hook, a `core.fsmonitor` command, a
signing program, an editor). The last one is proved against real git, with a control that shows plain git DOES start three of them, so an empty marker file means something.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from gitkit import HAS_GIT, HOME_CONFIG, git, install_markers, isolate_git, make_repo

from skillforge.conductor import gitrun
from skillforge.conductor.gitrun import ALLOWED, OUTPUT_CAP, Git, GitRefused, git_environment

needs_git = pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")

PAT = ("Pat", "pat@example.com")


def test_the_allowed_list_is_exactly_the_eleven_subcommands():
    assert set(ALLOWED) == {
        "rev-parse", "check-attr", "check-ignore", "ls-tree", "read-tree", "hash-object", "update-index", "write-tree", "commit-tree", "update-ref", "check-ref-format",
    }
    assert len(ALLOWED) == 11


def test_only_the_listed_subcommands_are_started(tmp_path, monkeypatch):
    def started(*a, **k):
        raise AssertionError("a process was started")

    monkeypatch.setattr(subprocess, "run", started)
    monkeypatch.setattr(subprocess, "Popen", started)
    g = Git(tmp_path, tmp_path / "scratch", exe="git")
    for sub, args in (("status", ()), ("commit", ("-m", "x")), ("config", ("--get", "user.name")), ("push", ()), ("add", ("-A",)), ("", ())):
        with pytest.raises(GitRefused):
            g.run(sub, *args)


def test_the_environment_is_cleaned(tmp_path, monkeypatch):
    dirty = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_EXTERNAL_DIFF", "GIT_CONFIG_COUNT")
    for var in dirty:
        monkeypatch.setenv(var, "x")
    env = git_environment(tmp_path)
    for var in dirty:
        assert var not in env
    assert env["GIT_CONFIG_GLOBAL"] == os.devnull
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GIT_OPTIONAL_LOCKS"] == "0"
    assert env["GIT_NO_LAZY_FETCH"] == "1"  # a partial clone must never fetch a missing object from a program its own settings name
    assert env["HOME"] == str(tmp_path) and env["USERPROFILE"] == str(tmp_path) and env["XDG_CONFIG_HOME"] == str(tmp_path)
    reading = git_environment(tmp_path, read_config=True)
    for var in dirty + ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM"):
        assert var not in reading
    assert reading["GIT_TERMINAL_PROMPT"] == "0" and reading["GIT_OPTIONAL_LOCKS"] == "0" and reading["GIT_NO_LAZY_FETCH"] == "1"
    assert reading.get("HOME") == os.environ.get("HOME")  # a read of the person's own settings looks where they are


def by_hand(call, branch: str) -> str:
    """The whole by-hand commit, as the commit step will make it, plus the read calls that come before it. `call(sub, *args, stdin=None, ok=(0,))` returns the output as text."""
    head = call("rev-parse", "--verify", "HEAD^{commit}")
    call("rev-parse", "--show-toplevel")
    call("check-attr", "filter", "--", "a.txt")
    call("check-ignore", "-q", "--", "a.txt", ok=(0, 1))
    call("ls-tree", "-z", "HEAD", "--", "a.txt")
    call("read-tree", "HEAD")
    blob = call("hash-object", "-w", "--stdin", "--path=a.txt", stdin=b"b\n")
    call("update-index", "--add", "--cacheinfo", f"100644,{blob},a.txt")
    tree = call("write-tree")
    commit = call("commit-tree", tree, "-p", head, stdin=b"msg\n")
    call("update-ref", f"refs/heads/{branch}", commit, "0" * 40)
    return commit


@needs_git
def test_a_program_of_the_repository_never_starts(tmp_path, monkeypatch):
    isolate_git(monkeypatch, tmp_path)
    repo = tmp_path / "repo"
    make_repo(repo, {"a.txt": b"a\n"})
    marker = tmp_path / "marker.txt"
    marker.write_text("")
    install_markers(repo, marker)

    g = Git(repo, tmp_path / "scratch").with_index(tmp_path / "scratch" / "index")

    def isolated(sub, *args, stdin=None, ok=(0,)):
        done = g.run(sub, *args, stdin=stdin, author=PAT if sub == "commit-tree" else None)
        assert done.code in ok, done.err
        return done.out.decode().strip()

    by_hand(isolated, "sf/isolated")
    assert marker.read_text() == "", "a program of the repository was started by the isolated calls"
    assert git(repo, "rev-parse", "--verify", "refs/heads/sf/isolated")  # and the work really was done

    # The control: the same calls through plain git, with the repository's settings in force.
    env = {**os.environ, "GIT_INDEX_FILE": str(tmp_path / "plain-index")}

    def plain(sub, *args, stdin=None, ok=(0,)):
        done = subprocess.run(["git", "-C", str(repo), sub, *args], input=stdin, capture_output=True, env=env)
        assert done.returncode in ok, done.stderr
        return done.stdout.decode().strip()

    by_hand(plain, "sf/plain")
    started = set(marker.read_text().split())
    assert {"fsmonitor", "post-index-change", "reference-transaction"} <= started, f"the markers do not work, so an empty file proves nothing (started: {started})"


@needs_git
def test_config_reads_see_the_persons_global_settings(tmp_path, monkeypatch):
    isolate_git(monkeypatch, tmp_path)
    g = Git(tmp_path, tmp_path / "scratch")
    assert g.config_value("user.name") == "Pat"
    assert g.config_value("user.email") == "pat@example.com"
    assert g.config_value("no.such.key") is None


@needs_git
def test_the_stored_text_settings_are_passed_to_the_isolated_calls(tmp_path, monkeypatch):
    home = isolate_git(monkeypatch, tmp_path)
    (home / ".gitconfig").write_text(HOME_CONFIG + "[core]\n\tautocrlf = true\n[safe]\n\tdirectory = *\n", encoding="utf-8")
    repo = tmp_path / "repo"
    make_repo(repo, {"a.txt": b"a\n"})
    real, calls = subprocess.run, []

    def record(argv, *a, **k):
        calls.append(list(argv))
        return real(argv, *a, **k)

    monkeypatch.setattr(subprocess, "run", record)
    Git(repo, tmp_path / "scratch").run("hash-object", "--stdin", stdin=b"x\n")
    hashed = next(c for c in calls if "hash-object" in c)
    assert any(a == "-c" and b == "core.autocrlf=true" for a, b in zip(hashed, hashed[1:]))
    assert not any("safe.directory" in part for part in hashed)


def test_git_missing_is_a_refusal_in_words(tmp_path, monkeypatch):
    monkeypatch.setattr(gitrun.shutil, "which", lambda *_a, **_k: None)
    g = Git(tmp_path, tmp_path / "scratch")
    with pytest.raises(GitRefused, match="git was not found"):
        g.run("rev-parse", "--show-toplevel")


def test_dubious_ownership_is_refused_in_words(tmp_path, monkeypatch):
    def fake(argv, *a, **k):
        return subprocess.CompletedProcess(argv, 128, b"", b"fatal: detected dubious ownership in repository at 'C:/secret/place'\n")

    monkeypatch.setattr(subprocess, "run", fake)
    with pytest.raises(GitRefused) as seen:
        Git(tmp_path, tmp_path / "scratch", exe="git").run("rev-parse", "--show-toplevel")
    assert "trust" in str(seen.value)
    assert "secret" not in str(seen.value) and "place" not in str(seen.value)


def test_a_hung_git_and_too_much_output_are_refused(tmp_path, monkeypatch):
    def hung(argv, *a, **k):
        raise subprocess.TimeoutExpired(argv, 30)

    monkeypatch.setattr(subprocess, "run", hung)
    with pytest.raises(GitRefused, match="did not answer"):
        Git(tmp_path, tmp_path / "scratch", exe="git").run("rev-parse", "--show-toplevel")

    def huge(argv, *a, **k):
        return subprocess.CompletedProcess(argv, 0, b"x" * (OUTPUT_CAP + 1), b"")

    monkeypatch.setattr(subprocess, "run", huge)
    with pytest.raises(GitRefused, match="too much"):
        Git(tmp_path, tmp_path / "scratch", exe="git").run("rev-parse", "--show-toplevel")


# ---- HOW git is started: a spy records every call's arguments, environment and keyword options ----------------------------------------------------
# (the tests above prove what git DOES, or fake a whole `subprocess.run`; neither shows that a time limit, an English message or an override was actually ASKED for.)


def spy_on_run(monkeypatch, answer=lambda argv: b""):
    """Replace `subprocess.run` with a recorder that returns exit 0 and `answer(argv)` as output. Returns the list of `(argv, keyword options)` it saw."""
    seen: list[tuple[list[str], dict]] = []

    def record(argv, *a, **k):
        seen.append((list(argv), k))
        return subprocess.CompletedProcess(argv, 0, answer(argv), b"")

    monkeypatch.setattr(subprocess, "run", record)
    return seen


def test_every_call_has_a_time_limit_and_one_without_input_never_reads_this_processs_input(tmp_path, monkeypatch):
    seen = spy_on_run(monkeypatch)
    g = Git(tmp_path, tmp_path / "scratch", exe="git")
    g.run("rev-parse", "--show-toplevel")  # no input
    g.run("hash-object", "--stdin", stdin=b"x\n")  # with input
    g.config_value("user.name")  # a read of the person's own settings
    assert any("input" in k for _, k in seen) and any("input" not in k for _, k in seen), "the test must see both kinds of call"
    for argv, k in seen:
        assert k.get("timeout") == gitrun.TIMEOUT_S, f"no time limit on: {argv[-3:]}"
        if "input" in k:
            assert k["input"] == b"x\n"
        else:
            assert k.get("stdin") is subprocess.DEVNULL, "a call without input must not read this process's own standard input"


def test_every_call_carries_all_five_overrides_before_its_subcommand_and_asks_for_english(tmp_path, monkeypatch):
    seen = spy_on_run(monkeypatch)
    scratch = tmp_path / "scratch"
    g = Git(tmp_path, scratch, exe="git")
    for sub in ALLOWED:
        g.run(sub, "--probe")
    g.config_value("user.name")
    assert len(seen) > len(ALLOWED), "the settings read and the config read are calls too"
    for argv, k in seen:
        settings = [value for flag, value in zip(argv, argv[1:]) if flag == "-c"]
        for override in (f"core.hooksPath={scratch / 'nohooks'}", "core.fsmonitor=false", "commit.gpgsign=false", "safe.bareRepository=explicit", "core.splitIndex=false"):
            assert override in settings, f"{override} is missing from {argv[-3:]}"
        last_c = max(i for i, part in enumerate(argv) if part == "-c")
        assert argv[last_c + 2] in {*ALLOWED, "config"}, "every -c pair comes BEFORE the sub-command, where git reads it"
        assert k["env"]["LC_ALL"] == "C" and k["env"]["LANGUAGE"] == "C", "git's one refusal that is recognised is read from its English message"
    assert (scratch / "nohooks").is_dir() and not any((scratch / "nohooks").iterdir()), "the hooks folder git is pointed at is empty"


def test_a_failed_read_of_the_settings_is_a_refusal_in_words_not_an_empty_answer(tmp_path, monkeypatch):
    def broken(argv, *a, **k):
        return subprocess.CompletedProcess(argv, 128, b"", b"fatal: bad config line 3 in file C:/secret/place\n")

    monkeypatch.setattr(subprocess, "run", broken)
    with pytest.raises(GitRefused, match="could not read its settings") as seen:
        Git(tmp_path, tmp_path / "scratch", exe="git").run("rev-parse", "--show-toplevel")  # the stored-text settings are read first
    assert "secret" not in str(seen.value) and "place" not in str(seen.value)
    with pytest.raises(GitRefused, match="could not read its settings"):
        Git(tmp_path, tmp_path / "scratch", exe="git").config_value("user.name")


def test_only_the_five_stored_text_settings_are_ever_passed_on(tmp_path, monkeypatch):
    # What git printed for the settings read: the five that decide stored text, and four more that must never be passed on (one starts a program, one switches off git's protection).
    printed = b"core.autocrlf\ntrue\0core.eol\nlf\0core.safecrlf\nwarn\0core.excludesfile\n~/ignore\0core.longpaths\ntrue\0core.fsmonitor\nevil\0core.hookspath\n/evil\0core.editor\nevil\0safe.directory\n*\0"
    # the ignore file is written with a `~` here, and git's own expansion of it (the `--type=path` read) is what is passed on
    seen = spy_on_run(monkeypatch, answer=lambda argv: b"/x/ignore\n" if "--type=path" in argv else printed if "config" in argv else b"")
    Git(tmp_path, tmp_path / "scratch", exe="git").run("rev-parse", "--show-toplevel")
    argv = next(a for a, _ in reversed(seen) if "rev-parse" in a)
    pairs = [value for flag, value in zip(argv, argv[1:]) if flag == "-c"][5:]  # after the five overrides every call carries
    assert pairs == ["core.autocrlf=true", "core.eol=lf", "core.safecrlf=warn", "core.excludesFile=/x/ignore", "core.longpaths=true"]


# ---- the person's own ignore file (slice BA, task 2; review item M1 of slice AZ; docs/superpowers/specs/2026-12-08-global-ignore-design.md) ---------------------------
# Every call runs with an empty "home", so a `~` in `core.excludesFile` would point nowhere and git's default ignore file would not be found. The one setting is expanded by git itself
# (`config --type=path`, read where the person's settings really are) and passed as a full path; with no setting, git's default location is looked for and passed only if the file exists.


@pytest.fixture(autouse=True)
def _a_home_with_no_ignore_file(tmp_path, monkeypatch):
    """The step looks for git's default ignore file under the real home. These tests must not read the machine's own, so the home is an empty temporary folder."""
    home = tmp_path / "nohome"
    home.mkdir()
    for var in ("HOME", "USERPROFILE", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(var, str(home))


def spy_with_settings(monkeypatch, printed=b"", path_answer=b"", path_code=0):
    """A recorder for `subprocess.run`: the settings read prints `printed`, the `--type=path` read prints `path_answer` and exits `path_code`, every other call prints nothing."""
    seen: list[tuple[list[str], dict]] = []

    def record(argv, *a, **k):
        seen.append((list(argv), k))
        if "--type=path" in argv:
            return subprocess.CompletedProcess(argv, path_code, path_answer, b"")
        return subprocess.CompletedProcess(argv, 0, printed if "config" in argv else b"", b"")

    monkeypatch.setattr(subprocess, "run", record)
    return seen


def passed_on(seen) -> list[str]:
    """The `-c` pairs the last `rev-parse` call carried after the five overrides every call has."""
    argv = next(a for a, _ in reversed(seen) if "rev-parse" in a)
    return [value for flag, value in zip(argv, argv[1:]) if flag == "-c"][5:]


def ask(tmp_path):
    Git(tmp_path, tmp_path / "scratch", exe="git").run("rev-parse", "--show-toplevel")


def test_an_ignore_file_written_with_a_tilde_is_passed_on_as_the_full_path_git_expanded(tmp_path, monkeypatch):
    seen = spy_with_settings(monkeypatch, printed=b"core.excludesfile\n~/.gitignore_global\0", path_answer=b"/real/home/.gitignore_global\n")
    ask(tmp_path)
    reads = [(argv, k) for argv, k in seen if "--type=path" in argv]
    assert len(reads) == 1, "one read, however many calls follow"
    argv, k = reads[0]
    assert argv[argv.index("--type=path") + 1 :] == ["--get", "core.excludesFile"]
    assert "GIT_CONFIG_GLOBAL" not in k["env"] and "GIT_CONFIG_NOSYSTEM" not in k["env"], "git expands it under the person's real settings and home, where `~` means something"
    assert "core.fsmonitor=false" in [value for flag, value in zip(argv, argv[1:]) if flag == "-c"], "and with the same overrides as every call"
    assert passed_on(seen) == ["core.excludesFile=/real/home/.gitignore_global"], "git's own answer is passed on, never the raw `~` text"


def test_an_ignore_setting_git_cannot_expand_is_a_refusal_in_words_and_nothing_else_is_asked(tmp_path, monkeypatch):
    seen = spy_with_settings(monkeypatch, printed=b"core.excludesfile\n~nosuchuserzz/ignore\0", path_code=128)
    with pytest.raises(GitRefused, match="could not read its settings") as refused:
        ask(tmp_path)
    assert "nosuchuserzz" not in str(refused.value)
    assert not any("rev-parse" in argv for argv, _ in seen), "the call was never made"


def test_with_no_setting_and_no_default_file_nothing_is_added_and_no_path_read_is_made(tmp_path, monkeypatch):
    seen = spy_with_settings(monkeypatch)
    ask(tmp_path)
    assert passed_on(seen) == []
    assert not any("--type=path" in argv for argv, _ in seen)


def test_gits_default_ignore_file_is_passed_on_when_it_exists_under_the_xdg_folder(tmp_path, monkeypatch):
    xdg = tmp_path / "xdg"
    (xdg / "git").mkdir(parents=True)
    (xdg / "git" / "ignore").write_text("*.secret\n")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    seen = spy_with_settings(monkeypatch)
    ask(tmp_path)
    assert passed_on(seen) == [f"core.excludesFile={(xdg / 'git' / 'ignore').as_posix()}"]
    assert not any("--type=path" in argv for argv, _ in seen), "nothing was written, so there is nothing for git to expand"


def test_without_an_xdg_folder_the_default_ignore_file_is_looked_for_under_dot_config_in_the_home_folder(tmp_path, monkeypatch):
    home = tmp_path / "somehome"
    (home / ".config" / "git").mkdir(parents=True)
    (home / ".config" / "git" / "ignore").write_text("*.secret\n")
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.setenv("HOME", str(home))
    seen = spy_with_settings(monkeypatch)
    ask(tmp_path)
    assert passed_on(seen) == [f"core.excludesFile={(home / '.config' / 'git' / 'ignore').as_posix()}"]


def test_the_xdg_folder_wins_over_the_home_folder_as_in_git(tmp_path, monkeypatch):
    xdg, home = tmp_path / "xdg", tmp_path / "somehome"
    for base in (xdg / "git", home / ".config" / "git"):
        base.mkdir(parents=True)
        (base / "ignore").write_text("*.secret\n")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    monkeypatch.setenv("HOME", str(home))
    seen = spy_with_settings(monkeypatch)
    ask(tmp_path)
    assert passed_on(seen) == [f"core.excludesFile={(xdg / 'git' / 'ignore').as_posix()}"]


def test_a_default_location_that_is_a_folder_is_not_passed_on(tmp_path, monkeypatch):
    xdg = tmp_path / "xdg"
    (xdg / "git" / "ignore").mkdir(parents=True)  # a folder named `ignore`: git would find no rules in it
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    seen = spy_with_settings(monkeypatch)
    ask(tmp_path)
    assert passed_on(seen) == []


def test_a_default_location_git_cannot_look_at_is_not_an_error(tmp_path, monkeypatch):
    def cannot(self):
        raise OSError("no access")

    monkeypatch.setattr(Path, "is_file", cannot)
    seen = spy_with_settings(monkeypatch)
    ask(tmp_path)
    assert passed_on(seen) == []


def test_a_setting_replaces_the_default_file_as_it_does_in_git(tmp_path, monkeypatch):
    xdg = tmp_path / "xdg"
    (xdg / "git").mkdir(parents=True)
    (xdg / "git" / "ignore").write_text("*.secret\n")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    seen = spy_with_settings(monkeypatch, printed=b"core.excludesfile\n/mine/ignore\0", path_answer=b"/mine/ignore\n")
    ask(tmp_path)
    assert passed_on(seen) == ["core.excludesFile=/mine/ignore"], "one ignore file, the one the setting names: never both"


@needs_git
def test_a_folder_that_looks_like_a_repository_starts_nothing(tmp_path, monkeypatch):
    isolate_git(monkeypatch, tmp_path)
    repo = tmp_path / "repo"
    make_repo(repo, {"sub/keep.txt": b"x\n"})
    marker = tmp_path / "marker.txt"
    marker.write_text("")
    lure = tmp_path / "lure.sh"
    lure.write_text(f'#!/bin/sh\necho lure >> "{marker.as_posix()}"\nprintf "\\0"\n', encoding="utf-8", newline="\n")
    sub = repo / "sub"
    (sub / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (sub / "objects").mkdir()
    (sub / "refs").mkdir()
    (sub / "config").write_text(f"[core]\n\trepositoryformatversion = 0\n\tbare = true\n\tfsmonitor = '{lure.as_posix()}'\n", encoding="utf-8")

    plain = git(sub, "rev-parse", "--is-bare-repository", check=False)  # what plain git makes of the look-alike folder
    done = Git(sub, tmp_path / "scratch").run("rev-parse", "--is-bare-repository")
    assert done.out.decode().strip() != "true", "the project's own files were taken for a repository"
    assert marker.read_text() == ""
    if plain != "true":
        pytest.skip("this git does not take the look-alike folder for a repository, so there was nothing to guard against")


def test_at_is_the_same_git_in_another_folder(tmp_path):
    g = Git(tmp_path / "a", tmp_path / "s", index=tmp_path / "i", exe="git")
    h = g.at(tmp_path / "b")
    assert h.folder == tmp_path / "b" and h.scratch == g.scratch and h.index == g.index
    assert g.folder == tmp_path / "a"  # the original is not moved


@needs_git
def test_a_call_from_the_top_reads_paths_from_the_top(tmp_path, monkeypatch):
    """Why `at` exists: in a sub-folder git reads `--path` and `check-attr` names from the CURRENT folder, but `update-index --cacheinfo` names from the top. Every call of the commit step runs from the top."""
    isolate_git(monkeypatch, tmp_path)
    repo = tmp_path / "repo"
    make_repo(repo, {"sub/a.txt": b"a\n", ".gitattributes": b"sub/a.txt -text\nsub/b.txt text\n"})
    top = Git(repo / "sub", tmp_path / "scratch").at(repo)
    done = top.run("check-attr", "-z", "--stdin", "text", stdin=b"sub/a.txt\0")
    assert done.out.split(b"\0")[:3] == [b"sub/a.txt", b"text", b"unset"]


# ---- a git that is a script wrapper (slice BA, task 1; review item M7 of slice AZ; docs/superpowers/specs/2026-12-08-git-wrapper-design.md) --------------------
# Windows starts `cmd.exe` to run a `.cmd` or `.bat` file, and `cmd.exe` reads the arguments as shell text, so a project file named `a&calc.py` would be a command and not a name.
# `shutil.which` follows PATHEXT, so it can return such a file ahead of the real `git.exe`. The wrapper is refused before a process exists. The rule is about the NAME, so one test proves it on
# every system; a bare `git` is NOT refused (Windows resolves it by adding `.exe` only, so it cannot be a wrapper, and the tests above pass it).

WRAPPERS = ("git.cmd", "git.bat", "git.CMD", "Git.BAT", "git.Cmd", "C:/Program Files/Git/cmd/git.cmd", r"C:\tools\wrappers\git.bat", "./git.cmd", "/opt/secretplace/git.bat")
REAL_NAMES = ("git", "git.exe", "GIT.EXE", "/usr/bin/git", r"C:\Program Files\Git\cmd\git.exe", "git.cmd.exe", "git.bat.exe", "gitbat", "git.command", "git.cmdx")


def no_process(monkeypatch):
    def started(*a, **k):
        raise AssertionError("a process was started")

    monkeypatch.setattr(subprocess, "run", started)
    monkeypatch.setattr(subprocess, "Popen", started)


@pytest.mark.parametrize("exe", WRAPPERS)
def test_a_cmd_or_bat_git_is_refused_before_any_process_exists(tmp_path, monkeypatch, exe):
    no_process(monkeypatch)
    g = Git(tmp_path, tmp_path / "scratch", exe=exe)
    asks = (
        lambda: g.run("rev-parse", "--show-toplevel"),
        lambda: g.config_value("user.name"),
        lambda: g.at(tmp_path / "top").run("rev-parse", "--show-toplevel"),
        lambda: g.with_index(tmp_path / "index").run("write-tree"),
    )
    for ask in asks:
        with pytest.raises(GitRefused, match=r"\.cmd or \.bat") as seen:
            ask()
        words = str(seen.value)
        assert "secretplace" not in words and "wrappers" not in words and "Program Files" not in words, "the refusal names no path"
        assert "git.exe" in words and "PATH" in words, "and it says what to do"
    assert not (tmp_path / "scratch").exists(), "refused before anything was prepared"


@pytest.mark.parametrize("exe", REAL_NAMES)
def test_a_real_git_name_is_not_refused(tmp_path, monkeypatch, exe):
    seen = spy_on_run(monkeypatch)
    Git(tmp_path, tmp_path / "scratch", exe=exe).run("rev-parse", "--show-toplevel")
    assert seen and all(argv[0] == exe for argv, _ in seen), "the call was made, with exactly the program asked for"


def test_a_wrapper_found_on_the_path_is_refused_and_a_real_git_found_there_is_used(tmp_path, monkeypatch):
    no_process(monkeypatch)
    # A real git.exe IS on the PATH, later than the wrapper. The wrapper is what `which("git")` finds, and it is refused: the product never quietly runs a different program than the one the PATH names.
    monkeypatch.setattr(gitrun.shutil, "which", lambda name: r"C:\later\on\the\path\git.exe" if name == "git.exe" else r"C:\early\on\the\path\git.CMD")
    with pytest.raises(GitRefused, match=r"\.cmd or \.bat"):
        Git(tmp_path, tmp_path / "scratch").run("rev-parse", "--show-toplevel")
    seen = spy_on_run(monkeypatch)
    monkeypatch.setattr(gitrun.shutil, "which", lambda name: r"C:\later\on\the\path\git.exe")
    Git(tmp_path, tmp_path / "scratch").run("rev-parse", "--show-toplevel")
    assert seen and seen[0][0][0] == r"C:\later\on\the\path\git.exe"


def test_the_commit_look_shows_the_wrapper_refusal_as_a_problem_in_words(tmp_path, monkeypatch):
    from skillforge.conductor.commit import look_at_repository

    no_process(monkeypatch)
    look = look_at_repository(Git(tmp_path, tmp_path / "scratch", exe="git.cmd"), [], "skillforge/abc")
    assert len(look.problems) == 1 and ".cmd or .bat" in look.problems[0] and "PATH" in look.problems[0]
    assert look.head == ""
