"""The one place git is started (slice AZ, Task Conductor step C5, seventh part; docs/branch-commit.md).

Applying a run's change (slice AX) starts no program at all. Putting that change on a new branch needs git, and a repository can make git start programs of its OWN: a hook, a `core.fsmonitor`
command, a signing program, an editor. This module is the only code that starts git for that step, and it is deliberately narrow:

* **Only a short list of sub-commands** (`ALLOWED`) can be asked for. Anything else is refused before a process exists. `config` is reachable only through `Git.config_value`, which reads.
* **Only a real program**: a `git` whose name ends in `.cmd` or `.bat` is refused before a process exists (slice BA), because Windows would start `cmd.exe` and every file name would be shell text.
* **Every call carries the same five overrides** (`-c core.hooksPath=<an empty folder>`, `-c core.fsmonitor=false`, `-c commit.gpgsign=false`, `-c safe.bareRepository=explicit`, and since slice BA
  `-c core.splitIndex=false`, which starts nothing but keeps git from leaving a shared index file in the person's `.git`) and a **cleaned environment**: this process's own `GIT_*` variables are removed, and the system and global settings files are not read, so a program named there is never started either. A real test with a
  marker script for each way a repository can start something proves it, next to a control that shows plain git DOES start three of them (`tests/test_gitrun.py`).
* The few settings that decide how text is STORED and which files are ignored (`core.autocrlf`, `core.eol`, `core.safecrlf`, `core.excludesFile`, `core.longpaths`) are read once, with the person's
  real settings, and passed explicitly: they start nothing, and without them a commit would store a Windows file differently from `git add`. The ignore file is passed as the FULL path git would
  use (git expands a `~` itself, and git's default file is looked for where git looks), because under the empty "home" a `~` would point nowhere. `safe.directory` is NEVER passed on: that would
  switch off git's own protection against a folder somebody else owns.

The overrides are a **net**, not a proof: they name the settings known to start a program in these calls. This is not a security boundary (docs/branch-commit.md says so).

What git printed is never shown to a person: it can hold a path. Every `GitRefused` message is plain words made here.
"""

from __future__ import annotations

import copy
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

ALLOWED: tuple[str, ...] = (
    "rev-parse", "check-attr", "check-ignore", "ls-tree", "read-tree", "hash-object", "update-index", "write-tree", "commit-tree", "update-ref", "check-ref-format",
)
TIMEOUT_S = 30  # one git call; a repository on a slow or remote disk that does not answer in this time is refused, not waited for
OUTPUT_CAP = 1_000_000  # bytes of output kept from one call
STORED_TEXT_SETTINGS = ("core.autocrlf", "core.eol", "core.safecrlf", "core.excludesFile", "core.longpaths")
WRAPPER_SUFFIXES = (".cmd", ".bat")  # Windows runs these through `cmd.exe`, which reads every argument as shell text, so a file named `a&calc.py` would be a command: such a git is refused (`_need_exe`)


class GitRefused(Exception):
    """git could not be run or did not answer. The message is plain words and never holds a path."""


@dataclass(frozen=True)
class GitResult:
    """One call's answer. `err` is what git printed on its error channel: for the code's own use (it can hold a path), never for a person to read."""

    code: int
    out: bytes
    err: str


def git_environment(scratch: Path, *, read_config: bool = False) -> dict[str, str]:
    """What git runs with. This process's `GIT_*` variables are removed first (an inherited `GIT_DIR` or `GIT_EXTERNAL_DIFF` would aim git elsewhere), then git is told not to ask a person anything,
    not to take optional locks and to speak English (the one refusal this module recognises is read from git's message). Unless `read_config`, the system and global settings files are not read
    and "home" is the scratch folder, so a program named in the person's own git settings is never started; a read of those settings (`read_config=True`) looks where they really are."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", LC_ALL="C", LANGUAGE="C")
    if not read_config:
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, HOME=str(scratch), USERPROFILE=str(scratch), XDG_CONFIG_HOME=str(scratch))
    return env


class Git:
    """git, asked for one allowed sub-command at a time, in `folder` (the project's folder, which may be a sub-folder of the repository), with `scratch` as its private working place. `index` (when
    given) is the scratch index file a by-hand commit is built in: the person's own index is never touched."""

    def __init__(self, folder: Path, scratch: Path, *, index: Path | None = None, exe: str | None = None) -> None:
        self.folder = Path(folder)
        self.scratch = Path(scratch)
        self.index = Path(index) if index is not None else None
        self._exe = exe if exe is not None else shutil.which("git")
        self._settings: list[str] | None = None  # the stored-text settings as `-c key=value` pairs, read once

    def with_index(self, index: Path) -> Git:
        """The same git, working in another scratch index (the read settings are kept, not read again)."""
        other = copy.copy(self)
        other.index = Path(index)
        return other

    def at(self, folder: Path) -> Git:
        """The same git, working from another folder (the top of the repository). Git reads some names relative to the folder it runs in (`hash-object --path`, `check-attr`, `ls-tree`) and others
        relative to the top (`update-index --cacheinfo`), so a project in a sub-folder would need two spellings of every path; running every call from the top needs one."""
        other = copy.copy(self)
        other.folder = Path(folder)
        return other

    # ---- starting git -------------------------------------------------------------------------------------------------

    def _need_exe(self) -> str:
        if self._exe is None:
            raise GitRefused("git was not found on this computer.")
        if str(self._exe).lower().endswith(WRAPPER_SUFFIXES):
            raise GitRefused("The git found on this computer is a .cmd or .bat script, which this step does not start. Put git.exe first on your PATH, then try again.")
        return self._exe

    def _overrides(self) -> list[str]:
        """The settings every call is given on its command line, which a repository's own settings cannot undo."""
        nohooks = self.scratch / "nohooks"
        try:
            nohooks.mkdir(parents=True, exist_ok=True)  # an empty folder: git looks for hooks there and finds none
        except OSError:
            raise GitRefused("A private working folder for git could not be made.") from None
        # `core.splitIndex=false`: with it on, git writes a shared index file `.git/sharedindex.<id>` for every index it writes, even the scratch one, and that file would be left in the person's `.git`
        pairs = (f"core.hooksPath={nohooks}", "core.fsmonitor=false", "commit.gpgsign=false", "safe.bareRepository=explicit", "core.splitIndex=false")
        return [part for pair in pairs for part in ("-c", pair)]

    @staticmethod
    def _start(argv: list[str], env: dict[str, str], stdin: bytes | None) -> GitResult:
        """The one place a process is started. A timeout, a failure to start, too much output and a folder git does not trust are each refused in plain words."""
        try:
            if stdin is None:  # never inherit this process's own input: a server's stdin is not git's to read
                done = subprocess.run(argv, capture_output=True, timeout=TIMEOUT_S, env=env, stdin=subprocess.DEVNULL)
            else:
                done = subprocess.run(argv, capture_output=True, timeout=TIMEOUT_S, env=env, input=stdin)
        except subprocess.TimeoutExpired:
            raise GitRefused("git did not answer in time, so nothing was done.") from None
        except OSError:
            raise GitRefused("git could not be started on this computer.") from None
        if len(done.stdout) > OUTPUT_CAP or len(done.stderr) > OUTPUT_CAP:
            raise GitRefused("git gave too much output, so nothing was done.")
        err = done.stderr.decode("utf-8", "replace")
        if "dubious ownership" in err:
            raise GitRefused("git does not trust the owner of this folder. Mark the folder as safe in your own git settings, then try again.")
        return GitResult(done.returncode, done.stdout, err)

    def _read(self, *args: str) -> GitResult:
        """A read of the person's own settings: the same overrides, but git is left to find the settings files where they are."""
        argv = [self._need_exe(), "-C", str(self.folder), *self._overrides(), "config", *args]
        return self._start(argv, git_environment(self.scratch, read_config=True), None)

    def config_value(self, key: str) -> str | None:
        """The value git would use for `key` (the repository's settings first, then the person's global ones), or None when it is not set. Reading starts no program of the repository."""
        done = self._read("--get", key)
        if done.code == 0:
            return done.out.decode("utf-8", "replace").rstrip("\r\n")
        if done.code == 1:
            return None
        raise GitRefused("git could not read its settings.")

    def _stored_text_settings(self) -> list[str]:
        """The settings that decide how text is stored and which files are ignored, as `-c key=value` pairs, read once. Only these five are ever passed on."""
        if self._settings is None:
            done = self._read("--get-regexp", "-z", r"^core\.(autocrlf|eol|safecrlf|excludesfile|longpaths)$")
            if done.code not in (0, 1):
                raise GitRefused("git could not read its settings.")
            wanted = {key.lower(): key for key in STORED_TEXT_SETTINGS}
            found: dict[str, str] = {}
            for entry in done.out.decode("utf-8", "replace").split("\0"):
                name, _, value = entry.partition("\n")
                if name.lower() in wanted:
                    found[wanted[name.lower()]] = value  # the last one wins, as in git
            ignore_file = self._global_ignore_file("core.excludesFile" in found)
            if ignore_file is not None:
                found["core.excludesFile"] = ignore_file
            self._settings = [part for key, value in found.items() for part in ("-c", f"{key}={value}")]
        return self._settings

    def _global_ignore_file(self, written: bool) -> str | None:
        """The one ignore file outside the repository that git reads, as a FULL path, or None when there is none. Every call here runs with an empty "home", and git expands a `~` and looks for its
        default file under that home, so without this the person's own ignore rules would be silently missing (a new file only they exclude could be committed).
        * `core.excludesFile` is set: git itself expands it (`config --type=path`, read where the person's settings really are). If git cannot (`~someone` it does not know), plain git stops on every
          command too, so this is refused in words and never guessed.
        * not set: git's default, `$XDG_CONFIG_HOME/git/ignore`, else `$HOME/.config/git/ignore`, used only when the file exists (so every other call stays exactly as it was)."""
        if written:
            done = self._read("--type=path", "--get", "core.excludesFile")
            if done.code != 0:
                raise GitRefused("git could not read its settings.")
            return done.out.decode("utf-8", "replace").rstrip("\r\n")
        xdg = os.environ.get("XDG_CONFIG_HOME")
        base = Path(xdg) if xdg else Path(os.environ.get("HOME") or os.path.expanduser("~")) / ".config"
        default = base / "git" / "ignore"
        try:
            return default.as_posix() if default.is_file() else None
        except OSError:
            return None

    def run(self, sub: str, *args: str, stdin: bytes | None = None, author: tuple[str, str] | None = None) -> GitResult:
        """Ask git for one allowed sub-command. A non-zero exit is returned, not raised (`check-ignore` says "no" with 1); a sub-command that is not on the list, a missing git, a timeout, too much
        output and a folder git does not trust raise `GitRefused`. Every project file name given in `args` must come after `--` or inside a `name=value` argument: it is data, never an option.
        `author` is the name and email for BOTH the author and the committer of a `commit-tree` call."""
        if sub not in ALLOWED:
            raise GitRefused("That git command is not one this step may use.")
        argv = [self._need_exe(), "-C", str(self.folder), *self._overrides(), *self._stored_text_settings(), sub, *args]
        env = git_environment(self.scratch)
        if self.index is not None:
            env["GIT_INDEX_FILE"] = str(self.index)
        if author is not None:
            name, email = author
            env.update(GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=email, GIT_COMMITTER_NAME=name, GIT_COMMITTER_EMAIL=email)
        return self._start(argv, env, stdin)
