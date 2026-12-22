"""The guarded way to run read-only git (slice CD, docs/guarded-git-reads.md): the switches on every command line, the environment, and the question "does this repository's OWN
settings define a clean filter?" that decides whether `git status` may be run at all.

The tests that use a fake `subprocess.run` start no program. The others start the real `git` in a throwaway repository, call `isolate_git` first (no test reads the machine's real git
settings) and skip themselves with the reason `git is not on this machine`.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest
from gitkit import HAS_GIT, git, isolate_git, make_repo

from skillforge.graph import gitenv
from skillforge.graph.gitenv import HAS_FILTERS, NO_FILTERS, UNKNOWN, UNREADABLE, filter_state, guarded_args, guarded_env, run_git

needs_git = pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")

# the variables that aim git at ANOTHER repository, or at another view of one (slice CG): spelled out here on purpose, so this test pins the list and not the code's own constant.
# It is git's own list (`git rev-parse --local-env-vars`) minus the two that inject settings (INJECTING), plus `GIT_NAMESPACE` and `GIT_QUARANTINE_PATH`.
AIMING = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR", "GIT_PREFIX", "GIT_IMPLICIT_WORK_TREE", "GIT_CONFIG", "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE",
    "GIT_NO_REPLACE_OBJECTS", "GIT_REPLACE_REF_BASE", "GIT_NAMESPACE", "GIT_QUARANTINE_PATH",
)
INJECTING = ("GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT")  # settings from the person's OWN environment: trusted like their global settings (the design's non-goal), so left alone


def _settings(args: list[str]) -> dict[str, str]:
    """The `-c key=value` pairs of a command line, as a dict; fails when the list is anything else."""
    assert len(args) % 2 == 0 and all(args[i] == "-c" for i in range(0, len(args), 2)), args
    return dict(item.split("=", 1) for item in args[1::2])


def _answer(code: int, out: bytes = b"") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(["git"], code, out, b"")


# ---- the command line and the environment ---------------------------------------------------------------------------------------------------------


def test_the_switches_are_on_every_command_line():
    settings = _settings(guarded_args())
    assert settings["core.fsmonitor"] == "false"  # a repository's own `core.fsmonitor` names a program that git starts
    assert settings["log.showSignature"] == "false"  # with it on, `git log` starts the program named by `gpg.program`
    assert settings["core.quotepath"] == "false"  # the graph reads real names, not escaped ones
    assert settings["safe.bareRepository"] == "explicit"  # a folder that merely LOOKS like a bare repository (an embedded one) is not taken for one
    hooks = Path(settings["core.hooksPath"])
    assert hooks.is_dir() and list(hooks.iterdir()) == []  # git looks for hooks there and finds none


def test_git_failures_cover_a_missing_git_and_a_slow_one():
    assert issubclass(FileNotFoundError, gitenv.GIT_FAILURES)  # no git on the machine
    assert issubclass(subprocess.TimeoutExpired, gitenv.GIT_FAILURES)  # git did not answer in time


def test_the_hooks_folder_is_one_folder_for_the_whole_process():
    assert guarded_args() == guarded_args()


def test_the_environment_never_takes_an_optional_lock_and_keeps_the_ceiling(tmp_path, monkeypatch):
    monkeypatch.delenv("GIT_OPTIONAL_LOCKS", raising=False)
    data = tmp_path / "data"
    (data / "github" / "x").mkdir(parents=True)
    monkeypatch.setenv("SKILLFORGE_DATA_DIR", str(data))
    outside, inside = guarded_env(tmp_path / "other"), guarded_env(data / "github" / "x")
    assert outside["GIT_OPTIONAL_LOCKS"] == "0" and inside["GIT_OPTIONAL_LOCKS"] == "0"  # git never refreshes (writes) the person's index
    assert outside["GIT_NO_LAZY_FETCH"] == "1" and inside["GIT_NO_LAZY_FETCH"] == "1"  # a missing object is never fetched from a remote the repository names (that starts its programs)
    assert os.path.realpath(data) in inside["GIT_CEILING_DIRECTORIES"]  # what `git_env` already did, kept
    assert "GIT_OPTIONAL_LOCKS" not in os.environ  # this process's own environment is not touched


@pytest.mark.parametrize("where", ["outside the data folder", "inside the data folder"])
def test_inherited_variables_that_aim_git_at_another_repository_are_removed(where, tmp_path, monkeypatch):
    data = tmp_path / "data"
    (data / "github" / "x").mkdir(parents=True)
    monkeypatch.setenv("SKILLFORGE_DATA_DIR", str(data))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("GIT_CEILING_DIRECTORIES", raising=False)
    for name in AIMING:
        monkeypatch.setenv(name, str(tmp_path / "elsewhere"))
    env = guarded_env(data / "github" / "x" if where.startswith("inside") else tmp_path / "other")
    assert [name for name in AIMING if name in env] == []  # none of the ten reaches git
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"  # control: only the aiming ones go, the isolation variable the tests rely on stays
    assert env["GIT_OPTIONAL_LOCKS"] == "0" and env["GIT_NO_LAZY_FETCH"] == "1"  # the two switches are still set
    assert ("GIT_CEILING_DIRECTORIES" in env) == where.startswith("inside")  # and the ceiling is still only set inside the data folder
    assert all(os.environ[name] for name in AIMING)  # this process's own environment is not touched


def test_run_git_puts_the_switches_before_the_command(tmp_path, monkeypatch):
    seen: dict = {}

    def fake(argv, **kwargs):
        seen["argv"], seen["kwargs"] = list(argv), kwargs
        return _answer(0)

    monkeypatch.setattr(gitenv.subprocess, "run", fake)
    run_git(tmp_path, "rev-parse", "--short=12", "HEAD", timeout=15)
    switches = guarded_args()
    assert seen["argv"][0] == "git"
    assert seen["argv"][1 : 1 + len(switches)] == switches
    assert seen["argv"][1 + len(switches) :] == ["-C", str(tmp_path), "rev-parse", "--short=12", "HEAD"]
    kwargs = seen["kwargs"]
    assert kwargs["timeout"] == 15 and kwargs["capture_output"] is True
    assert kwargs["stdin"] == subprocess.DEVNULL  # a read never waits for input
    assert kwargs["env"]["GIT_OPTIONAL_LOCKS"] == "0"


# ---- does the repository's OWN settings define a filter? (a fake git) -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "out", "expected"),
    [
        (1, b"", NO_FILTERS),  # git's own "nothing matched"
        (0, b"global\tfilter.lfs.clean\nsystem\tfilter.lfs.smudge\n", NO_FILTERS),  # the person's and the machine's own filters are trusted
        (0, b"global\tfilter.lfs.clean\nlocal\tfilter.evil.clean\n", HAS_FILTERS),
        (0, b"worktree\tfilter.evil.process\n", HAS_FILTERS),  # `config.worktree` is the repository's too
        (0, b"local\tlfs.extension.probe.clean\n", HAS_FILTERS),  # a trusted Git LFS filter starts the command a repository names here
        (0, b"worktree\tlfs.extension.probe.smudge\n", HAS_FILTERS),
        (0, b"global\tlfs.extension.probe.clean\nsystem\tlfs.extension.x.priority\n", NO_FILTERS),  # the person's own extension is theirs
        (128, b"", UNREADABLE),  # git could not read the repository's settings: nothing it cannot read can start anything
        (129, b"", UNKNOWN),  # an old git that does not know `--show-scope`
        (2, b"", UNKNOWN),
        (0, b"garbage without a tab\n", UNKNOWN),  # a line this code cannot read is never taken as "no filter"
        (0, b"elsewhere\tfilter.evil.clean\n", UNKNOWN),  # nor a scope it does not know
        (0, b"local\tnot-a-filter.clean\n", UNKNOWN),
    ],
)
def test_filter_state_reads_git_s_answer_and_fails_closed(monkeypatch, tmp_path, code, out, expected):
    monkeypatch.setattr(gitenv, "run_git", lambda root, *args, timeout: _answer(code, out))
    assert filter_state(tmp_path) == expected


@pytest.mark.parametrize("problem", [OSError("no git"), subprocess.TimeoutExpired("git", 30)])
def test_filter_state_is_unknown_when_git_cannot_be_run(monkeypatch, tmp_path, problem):
    def broken(root, *args, timeout):
        raise problem

    monkeypatch.setattr(gitenv, "run_git", broken)
    assert filter_state(tmp_path) == UNKNOWN


def test_filter_state_asks_git_for_names_only_with_the_scope(monkeypatch, tmp_path):
    asked: list = []
    monkeypatch.setattr(gitenv, "run_git", lambda root, *args, timeout: asked.append((args, timeout)) or _answer(1))
    filter_state(tmp_path)
    assert asked == [(("config", "--show-scope", "--name-only", "--get-regexp", r"^(filter\.|lfs\.extension\.)"), 30)]  # names only: a value (a command) is never read


# ---- the same question to a real git ----------------------------------------------------------------------------------------------------------------


@needs_git
def test_a_repository_without_a_filter_has_none(tmp_path, monkeypatch):
    isolate_git(monkeypatch, tmp_path)
    make_repo(tmp_path / "r", {"a.py": b"x = 1\n"})
    assert filter_state(tmp_path / "r") == NO_FILTERS


@needs_git
def test_a_filter_in_the_repository_s_own_settings_is_found(tmp_path, monkeypatch):
    isolate_git(monkeypatch, tmp_path)
    make_repo(tmp_path / "r", {"a.py": b"x = 1\n"})
    git(tmp_path / "r", "config", "filter.x.clean", "cat")
    assert filter_state(tmp_path / "r") == HAS_FILTERS


@needs_git
def test_a_filter_in_the_person_s_own_global_settings_is_trusted(tmp_path, monkeypatch):
    home = isolate_git(monkeypatch, tmp_path)
    with (home / ".gitconfig").open("a", encoding="utf-8") as handle:
        handle.write('[filter "lfs"]\n\tclean = git-lfs clean -- %f\n\tsmudge = git-lfs smudge -- %f\n\trequired = true\n')
    make_repo(tmp_path / "r", {"a.py": b"x = 1\n"})
    assert filter_state(tmp_path / "r") == NO_FILTERS  # Git LFS installed for the person must not make every repository "changed"


@needs_git
def test_a_git_lfs_extension_in_the_repository_is_found_but_the_other_lfs_settings_are_not(tmp_path, monkeypatch):
    """Found by the fresh review: the person's trusted LFS filter starts the command a repository names in `lfs.extension.<name>.clean`. The other keys git-lfs itself writes into `.git/config`
    (`lfs.repositoryformatversion`, `lfs.url`) must NOT make every LFS repository look changed."""
    home = isolate_git(monkeypatch, tmp_path)
    with (home / ".gitconfig").open("a", encoding="utf-8") as handle:
        handle.write('[filter "lfs"]\n\tclean = git-lfs clean -- %f\n\tsmudge = git-lfs smudge -- %f\n\trequired = true\n')
    make_repo(tmp_path / "r", {"a.py": b"x = 1\n"})
    git(tmp_path / "r", "config", "lfs.repositoryformatversion", "0")
    git(tmp_path / "r", "config", "lfs.url", "https://example.invalid/lfs")
    assert filter_state(tmp_path / "r") == NO_FILTERS
    git(tmp_path / "r", "config", "lfs.extension.probe.clean", "cat %f")
    assert filter_state(tmp_path / "r") == HAS_FILTERS


@needs_git
def test_the_list_covers_every_variable_git_itself_calls_local_to_a_repository(tmp_path, monkeypatch):
    """Drift guard: git names the variables that belong to ONE repository (`git rev-parse --local-env-vars`; git itself clears them when it runs git in another repository). A newer git that adds one
    fails here until somebody decides: remove it too (add it to AIMING_VARIABLES and to AIMING above) or leave it (add it to INJECTING with the reason)."""
    isolate_git(monkeypatch, tmp_path)
    done = subprocess.run(["git", "rev-parse", "--local-env-vars"], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    missing = sorted(set(done.stdout.split()) - set(AIMING) - set(INJECTING))
    assert missing == [], f"git calls these local to a repository and the list neither removes nor deliberately leaves them: {missing}"


@needs_git
def test_an_inherited_git_config_file_does_not_hide_the_repository_s_own_filter(tmp_path, monkeypatch):
    """`git config` without `--file` reads the file GIT_CONFIG names INSTEAD of the repository's settings, so an inherited GIT_CONFIG would make `filter_state` say "no filter" for a repository
    that has one, and `git status` would then run that filter's program (the thing slice CD exists to stop)."""
    isolate_git(monkeypatch, tmp_path)
    make_repo(tmp_path / "r", {"a.py": b"x = 1\n"})
    git(tmp_path / "r", "config", "filter.x.clean", "cat")
    elsewhere = tmp_path / "elsewhere.cfg"
    elsewhere.write_text("[core]\n\tbare = false\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG", str(elsewhere))
    control = subprocess.run(["git", "-C", str(tmp_path / "r"), "config", "--get-regexp", r"^filter\."], capture_output=True, text=True, check=False)
    if control.stdout.strip():
        pytest.skip("this git does not take GIT_CONFIG for `git config` here: a pass would prove nothing")
    assert filter_state(tmp_path / "r") == HAS_FILTERS


def parse_git_version(text: str) -> tuple[int, int]:
    """The first two numbers of the first line of `git --version` (`git version 2.53.0.windows.1` is `(2, 53)`). A text with no version in its first line is an error, never a guess."""
    found = re.search(r"(\d+)\.(\d+)", (text.splitlines() or [""])[0])
    if found is None:
        raise ValueError(f"no git version in {text!r}")
    return int(found.group(1)), int(found.group(2))


@pytest.mark.parametrize(
    "text, expected",
    [("git version 2.53.0.windows.1", (2, 53)), ("git version 2.47.3", (2, 47)), ("git version 2.9.5", (2, 9)), ("git version 2.50.1 (Apple Git-155)\nsecond line", (2, 50))],
)
def test_the_git_version_is_read_from_the_first_line(text, expected):
    assert parse_git_version(text) == expected


def test_a_git_version_with_no_numbers_is_an_error_not_a_guess():
    with pytest.raises(ValueError):
        parse_git_version("not git")


@needs_git
def test_a_filter_set_up_through_an_include_in_the_repository_is_found(tmp_path, monkeypatch):
    isolate_git(monkeypatch, tmp_path)
    version = subprocess.run(["git", "--version"], capture_output=True, text=True, check=False).stdout
    if parse_git_version(version) < (2, 28):  # the answer was measured on git 2.47 and 2.53; an older git is not claimed
        pytest.skip(f"this git is {version.strip()}: the question (`config --show-scope --name-only`) was measured on 2.28 and newer only")
    make_repo(tmp_path / "r", {"a.py": b"x = 1\n"})
    extra = tmp_path / "r" / "extra.cfg"
    extra.write_text('[filter "x"]\n\tclean = cat\n', encoding="utf-8")
    git(tmp_path / "r", "config", "include.path", extra.as_posix())
    assert filter_state(tmp_path / "r") == HAS_FILTERS  # found, not merely "not trusted": UNKNOWN would also have kept `git status` from running, but could not tell the two apart


@needs_git
def test_a_repository_whose_settings_git_cannot_read_is_unreadable(tmp_path, monkeypatch):
    isolate_git(monkeypatch, tmp_path)
    make_repo(tmp_path / "r", {"a.py": b"x = 1\n"})
    with (tmp_path / "r" / ".git" / "config").open("a", encoding="utf-8") as handle:
        handle.write("[core\n")  # a broken section line
    assert filter_state(tmp_path / "r") == UNREADABLE


def test_every_place_that_says_which_git_the_lazy_fetch_switch_needs_says_2_45():
    """`GIT_NO_LAZY_FETCH` came with git 2.45; the tested git is 2.47.3 and nothing here claims 2.44 works. The code comment, the guide and the roadmap say the same number."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    places = {"backend/skillforge/graph/gitenv.py": 1, "docs/guarded-git-reads.md": 2, "docs/roadmap.md": 1}
    for name, times in places.items():
        text = (root / name).read_text(encoding="utf-8")
        assert "2.44" not in text, f"{name} still says git 2.44"
        said = re.findall(r"(?:older than|needs) 2\.45\b", text)
        assert len(said) == times, f"{name} should say 2.45 {times} time(s) for the lazy-fetch switch, says it {len(said)}"
