"""A branch and one commit from an apply (slice AZ, Task Conductor step C5, seventh part; docs/branch-commit.md).

This first half holds the parts that start no program: the branch's name, the commit message and the reading of the applied files.

* **The branch name and the message are made by code** from two ids and a list of counts. Nothing a model wrote and nothing from the project reaches them except the subject line, which a
  person may edit and which is checked here (one line, 1 to 100 characters, no control or invisible character). A file name is shown in the message only after it was refused if it holds
  anything that is not plain printable text, so a name cannot forge a line of the message.
* **Reading the files proves the folder still holds exactly what Apply wrote** and that the copy of each original Apply kept is still the original it was made from. A commit is made only from
  files read here, once: the bytes that are read are the bytes that are hashed and the bytes that are committed.
* **The look at the repository writes nothing.** It asks git read-only questions (no `-w`, no scratch index) and lists EVERY reason a commit would not be faithful to the files Apply wrote, each
  naming its file. Every call runs from the top of the repository, so one spelling of a path (`prefix + path`) is right for all of them.
"""

from __future__ import annotations

import contextlib
import os
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .apply import PlannedFile, _state, _target, sha256_hex
from .gitrun import Git, GitRefused, GitResult

BRANCH_PREFIX = "skillforge/"
SUBJECT_MAX = 100  # characters; a longer line is cut off by most tools that show a history


class CommitRefused(Exception):
    """The commit cannot be made as asked. `problems` is every reason in plain words (a file is named in single quotes at the start of its own reason); the message is the first and a count."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = list(problems)
        first = self.problems[0] if self.problems else "The commit cannot be made."
        more = len(self.problems) - 1
        super().__init__(first + (f" (and {more} more)" if more > 0 else ""))


# ---- names and the message --------------------------------------------------------------------------------------------------------------------


def branch_name(run_id: str, apply_id: str) -> str:
    """`skillforge/<first 8 of the run id>-<first 8 of the apply id>`: both ids are random hex this server made, so the name holds nothing a person or a model chose."""
    return f"{BRANCH_PREFIX}{run_id[:8]}-{apply_id[:8]}"


def default_subject(run_id: str) -> str:
    return f"SkillForge: apply task run {run_id[:8]}"


def check_subject(subject: object) -> str:
    """The subject line, trimmed, or `CommitRefused`. It must be text, hold 1 to `SUBJECT_MAX` characters, and hold no line break and no control, format or invisible character (a bidi control
    could make a line read differently from what it says, a zero-width character makes two subjects that look the same differ)."""
    if not isinstance(subject, str):
        raise CommitRefused(["The subject must be text."])
    text = subject.strip()
    if not text:
        raise CommitRefused(["Write a subject for the commit."])
    if len(text) > SUBJECT_MAX:
        raise CommitRefused([f"The subject may be at most {SUBJECT_MAX} characters (this one has {len(text)})."])
    # category C* is control, format (bidi marks, zero-width), surrogate, private-use and unassigned; Zl and Zp are the two Unicode line separators, which a plain `isprintable` check also refuses
    if any(unicodedata.category(c).startswith("C") or unicodedata.category(c) in ("Zl", "Zp") for c in text):
        raise CommitRefused(["The subject may not hold a line break or a control or invisible character."])
    return text


def message_of(subject: str, run_id: str, apply_id: str, files: Sequence[PlannedFile]) -> str:
    """The whole commit message, made here and nowhere else: the checked subject, where it came from, every file with its line counts, and what was not done. Files are listed in the order given."""
    lines = []
    for f in files:
        if not f.path.isprintable():  # a path reaches a line of text git keeps for good
            raise CommitRefused(["A file name holds a control or invisible character, so the commit message cannot be made."])
        lines.append(f"  {f.path} ({'new file, ' if f.new else ''}+{f.added} -{f.removed})")
    return (
        f"{check_subject(subject)}\n\n"
        f"Made by SkillForge from task run {run_id[:8]}, apply {apply_id[:8]}.\n\n"
        "Files:\n" + "\n".join(lines) + "\n\n"
        "Made without the project's hooks and not signed. Nothing was run or tested.\n"
    )


# ---- reading the applied files ----------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Staged:
    """One file of the commit, read once: the bytes the folder holds (which are what Apply wrote), and the bytes it held before (None for a new file)."""

    path: str
    new: bool
    after: bytes
    original: bytes | None
    added: int
    removed: int


def _read_one(root: Path, f: PlannedFile, index: int, backup: Path) -> tuple[Staged | None, str | None]:
    """One file, or the reason it cannot be committed. The state check also refuses a path that goes through a link."""
    if _state(root, f) != "applied":
        return None, f"'{f.path}' is not what Apply wrote any more (it was changed, moved or deleted since), so it cannot be committed."
    try:
        after = _target(root, f.path).read_bytes()
    except OSError:
        return None, f"'{f.path}' could not be read, so it cannot be committed."
    if sha256_hex(after) != f.after_sha:  # changed between the check and the read: the bytes held here must be the bytes Apply wrote
        return None, f"'{f.path}' changed while it was being read, so it cannot be committed."
    original: bytes | None = None
    if not f.new:
        try:
            original = (backup / str(index)).read_bytes()
        except OSError:
            return None, f"'{f.path}': the copy of the original that Apply kept is missing, so the commit cannot be checked against it."
        if sha256_hex(original) != f.before_sha:
            return None, f"'{f.path}': the copy of the original that Apply kept is damaged, so the commit cannot be checked against it."
    return Staged(f.path, f.new, after, original, f.added, f.removed), None


def read_files(root: Path, files: Sequence[PlannedFile], backup: Path) -> tuple[list[Staged], list[str]]:
    """Every file of the apply, read once: `(the files that are good, every problem)`, both in path order. A file is good only if the folder holds exactly what Apply wrote and, for an existing
    file, the backup `backup/<place in path order>` still has the bytes whose fingerprint was recorded as the original. Reads only: nothing is written and no program is started."""
    staged: list[Staged] = []
    problems: list[str] = []
    for i, f in enumerate(files):
        one, why = _read_one(root, f, i, backup)
        if one is not None:
            staged.append(one)
        elif why is not None:
            problems.append(why)
    return staged, problems


# ---- the read-only look at the repository -----------------------------------------------------------------------------------------------------

_FILE_MODES = ("100644", "100755")  # an ordinary file and an executable one: the only entries a commit of this kind may change
_KINDS = {"120000": "a link", "160000": "a submodule", "040000": "a folder"}
NOT_A_REPOSITORY = "This folder is not inside a git repository (or the repository is bare, with no working folder), so there is nothing to commit to."
NO_COMMIT = "This repository has no commit yet, so there is nothing to put a branch on."
PLACE_NOT_UNDERSTOOD = (
    "git's answer about where this folder sits inside the repository could not be understood (an unusual character in a folder name can cause this), so no commit can be made from here. "
    "Commit with git itself."
)
DIFFERENT_REPOSITORIES = (
    "This folder and the top of its working tree belong to different git repositories (a `core.worktree` setting or a `.git` file points from one to the other), "
    "so this step cannot tell which one a commit belongs in, and nothing was changed. Commit with git itself."
)


@dataclass(frozen=True)
class RepoLook:
    """What a read-only look found. `problems` is every reason a commit cannot be made (empty: it can); a problem about one file starts with the file's name in single quotes, as the project knows
    it. `head` is the commit the branch would start from, `prefix` is where the project sits inside the repository (`""` or `"sub/"`), `author` is the name and email git would use, and `blobs`
    and `modes` are, keyed by the path in the PROJECT, the id the new file would have in git's object store (not stored: this look writes nothing) and the mode it would be committed with."""

    problems: list[str]
    head: str
    prefix: str
    author: tuple[str, str] | None
    blobs: dict[str, str]
    modes: dict[str, str]


def _tree(git: Git, folder: str, cache: dict[str, dict[str, tuple[str, str]] | None]) -> dict[str, tuple[str, str]] | None:
    """What the last commit holds directly inside `folder` (a path from the top, `""` for the top): name -> (mode, id). None when `folder` is not a folder there. Listed by tree, not by pattern,
    so a name with `*` or `[` in it is only ever itself."""
    if folder not in cache:
        done = git.run("ls-tree", "-z", f"HEAD:{folder}" if folder else "HEAD")
        entries: dict[str, tuple[str, str]] | None = None
        if done.code == 0:
            entries = {}
            for record in done.out.split(b"\0"):
                meta, _, name = record.partition(b"\t")
                parts = meta.decode("ascii", "replace").split(" ")
                if name and len(parts) == 3:
                    entries[name.decode("utf-8", "replace")] = (parts[0], parts[2])
        cache[folder] = entries
    return cache[folder]


def _locate(git: Git, rel: str, cache: dict[str, dict[str, tuple[str, str]] | None]) -> tuple[str, tuple[str, str] | None, str]:
    """Where `rel` (from the top) stands in the last commit, walking its folders from the top. Returns (verdict, entry, detail): `ok` with the entry (None: nothing is held at that name, so
    nothing deeper is either), `case` (a name that differs only by case is held; detail is its path), `through` (a folder on the way is a link, a submodule or a file; detail is its path) or
    `unreadable`."""
    parts = rel.split("/")
    folder = ""
    for i, part in enumerate(parts):
        listing = _tree(git, folder, cache)
        if listing is None:
            return "unreadable", None, folder
        entry = listing.get(part)
        if entry is None:
            clash = next((n for n in listing if n.casefold() == part.casefold()), None)
            if clash is not None:
                return "case", None, "/".join([*parts[:i], clash])
            return "ok", None, ""
        if i == len(parts) - 1:
            return "ok", entry, ""
        if entry[0] != "040000":
            return "through", entry, "/".join(parts[: i + 1])
        folder = "/".join(parts[: i + 1])
    return "ok", None, ""


def _nul_list(out: bytes) -> list[str]:
    return [t.decode("utf-8", "replace") for t in out.split(b"\0") if t]


def _as_the_project_names_it(path: str, prefix: str) -> str:
    """`path` is counted from the top of the repository (that is how `_locate` walks), but the file a sentence is about is counted from the PROJECT's folder, so a sentence named two spellings of one place
    when the project sits in a sub-folder (slice BA, task 7). Inside the project the other path is named the project's way, quoted. A place that is not inside it (the folder the project sits in, or one
    above it) has no project name: it keeps the repository's spelling and the sentence says from where it is counted. Matched exactly, case included, and never an absolute path. With no prefix (the
    project IS the repository) every path starts with it, so nothing is cut and nothing is added."""
    if path.startswith(prefix):
        return f"'{path[len(prefix):]}'"
    return f"'{path}' (counted from the top of the repository)"


def same_repository(git: Git, top: Git) -> bool:
    """Do `git` (run from the project's folder) and `top` (run again from the top of the working tree that git reported) belong to the SAME repository? They need not: a `core.worktree` setting can
    name the working tree of ANOTHER repository, and git run from there finds that repository's own `.git`. Everything done from that top would then be read from, and written to, a repository
    the project's folder does not belong to (slice BA, task 4). Each is asked for its own absolute git folder. git resolves the real path itself, so one repository is spelled the same way from both places; `normcase` below is a second net
    for Windows, where a letter case and the direction of a slash are not a difference. An answer that is missing or not understood means "not the same"."""
    here = git.run("rev-parse", "--absolute-git-dir")
    there = top.run("rev-parse", "--absolute-git-dir")
    if here.code != 0 or there.code != 0:
        return False
    a, b = (os.path.normcase(r.out.decode("utf-8", "replace").strip()) for r in (here, there))  # `normcase`: on Windows, letter case and the direction of a slash are not a difference
    return a != "" and a == b


def look_at_repository(git: Git, staged: Sequence[Staged], branch: str) -> RepoLook:
    """Ask git, read-only, whether a commit of exactly these files can be made on a new branch, and list EVERY reason it cannot. Writes nothing: no `-w`, no scratch index, nothing in `.git`.
    A `GitRefused` (git missing, a timeout, a folder git does not trust) becomes a problem in its own plain words."""
    problems: list[str] = []
    head = prefix = ""
    author: tuple[str, str] | None = None
    blobs: dict[str, str] = {}
    modes: dict[str, str] = {}
    try:
        where = git.run("rev-parse", "--is-bare-repository", "--is-inside-work-tree", "--show-prefix")
        lines = where.out.decode("utf-8", "replace").split("\n")
        if where.code != 0 or len(lines) < 3 or lines[0].strip() != "false" or lines[1].strip() != "true":
            return RepoLook([NOT_A_REPOSITORY], "", "", None, {}, {})
        # The prefix is a NAME (the folders the project sits in), so it is read exactly: a space at the start of a folder name is part of it (Windows allows one; a trim cut it off and the project was looked at
        # as if it sat in another folder, slice BA task 8). git always prints exactly these three lines and a final line break, and a prefix is empty or ends with a slash; anything else (a line break inside a
        # folder name, an answer cut short) is not understood, and a name that cannot be read exactly is refused, never guessed.
        if len(lines) != 4 or lines[3] != "" or (lines[2] != "" and not lines[2].endswith("/")):
            return RepoLook([PLACE_NOT_UNDERSTOOD], "", "", None, {}, {})
        prefix = lines[2]
        top_done = git.run("rev-parse", "--show-toplevel")
        if top_done.code != 0:
            return RepoLook([NOT_A_REPOSITORY], "", "", None, {}, {})
        top = git.at(Path(top_done.out.decode("utf-8", "replace").rstrip("\n")))  # only the line break: a repository folder may end in a space on Linux
        if not same_repository(git, top):
            return RepoLook([DIFFERENT_REPOSITORIES], "", prefix, None, {}, {})
        tip = top.run("rev-parse", "--verify", "--quiet", "HEAD^{commit}")
        if tip.code != 0:
            return RepoLook([NO_COMMIT], "", prefix, None, {}, {})
        head = tip.out.decode("ascii", "replace").strip()
        who: list[tuple[str, str]] = []
        _identity(git, problems, who)
        author = who[0] if who else None
        _branch(top, branch, problems)
        _files(top, staged, prefix, problems, blobs, modes)
    except GitRefused as exc:
        problems.append(str(exc))
    return RepoLook(problems, head, prefix, author, blobs, modes)


def _identity(git: Git, problems: list[str], out: list[tuple[str, str]]) -> None:
    name = (git.config_value("user.name") or "").strip()
    email = (git.config_value("user.email") or "").strip()
    missing = [key for key, value in (("user.name", name), ("user.email", email)) if not value]
    if missing:
        problems.append(
            f"Git has no {' and no '.join(missing)} set, so the commit cannot say who made it. "
            'Set it once with git config --global (for example: git config --global user.name "Your Name"), then try again.'
        )
    else:
        out.append((name, email))


def _branch(top: Git, branch: str, problems: list[str]) -> None:
    if top.run("check-ref-format", "--branch", branch).code != 0:
        problems.append(f"'{branch}' is not a valid branch name.")
    elif top.run("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}").code == 0:
        problems.append(f"A branch named '{branch}' already exists, so it is not made again. Undo this apply and run the change again, or delete that branch yourself.")


def _files(top: Git, staged: Sequence[Staged], prefix: str, problems: list[str], blobs: dict[str, str], modes: dict[str, str]) -> None:
    cache: dict[str, dict[str, tuple[str, str]] | None] = {}
    live: list[tuple[Staged, str, tuple[str, str] | None]] = []
    for s in staged:
        rel = prefix + s.path
        verdict, entry, detail = _locate(top, rel, cache)
        if verdict == "case":
            problems.append(
                f"'{s.path}' differs only by upper and lower case from {_as_the_project_names_it(detail, prefix)}, which the repository already holds, so a commit could not tell them apart on every computer. "
                "Rename it by hand."
            )
        elif verdict == "through":
            kind = _KINDS.get(entry[0] if entry else "", "a file")
            problems.append(f"'{s.path}' is inside {_as_the_project_names_it(detail, prefix)}, which the repository holds as {kind}, so git would not treat it as a normal file. Make this change by hand.")
        elif verdict == "unreadable":
            problems.append(f"'{s.path}': git could not read the repository's last commit for its folder, so it cannot be checked.")
        elif entry is not None and s.new:
            problems.append(f"'{s.path}' is already in the repository's last commit, so it cannot be committed as a new file.")
        elif entry is None and not s.new:
            problems.append(f"'{s.path}' is not in the repository's last commit (git does not track it), so a change to it cannot be committed as an edit.")
        elif entry is not None and entry[0] not in _FILE_MODES:
            problems.append(f"'{s.path}' is {_KINDS.get(entry[0], 'not an ordinary file')} in the repository, not an ordinary file, so a commit of it is not made here.")
        else:
            live.append((s, rel, entry))
    if not live:
        return

    stdin = b"".join(rel.encode("utf-8") + b"\0" for _, rel, _ in live)
    attrs = top.run("check-attr", "-z", "--stdin", "filter", stdin=stdin)
    if attrs.code != 0:
        problems.append("git could not read the repository's attributes, so the files cannot be checked.")
        return
    # The answer is `<path> NUL filter NUL <value> NUL` once for every file asked about, in the order asked, and a value can be EMPTY (`filter=`): an empty field is a real field, so the answer is
    # read by position and must match the question exactly. Anything else means git's answer is not understood, and no file is passed (a file with no answer is never "unspecified").
    fields = attrs.out.split(b"\0")
    if fields.pop() != b"" or len(fields) != 3 * len(live) or any(
        fields[3 * i] != live[i][1].encode("utf-8") or fields[3 * i + 1] != b"filter" for i in range(len(live))
    ):
        problems.append("git's answer about the repository's attributes could not be understood, so the files cannot be checked.")
        return
    still: list[tuple[Staged, str, tuple[str, str] | None]] = []
    for i, (s, rel, entry) in enumerate(live):
        if fields[3 * i + 2] != b"unspecified":
            problems.append(f"'{s.path}' has a git filter setting (for example git LFS), and this step does not run filters, so it cannot be committed here. Commit it with git itself.")
        else:
            still.append((s, rel, entry))
    live = still

    fresh = [(s, rel) for s, rel, _ in live if s.new]
    ignored: set[str] = set()
    if fresh:
        asked = top.run("check-ignore", "-z", "--stdin", stdin=b"".join(rel.encode("utf-8") + b"\0" for _, rel in fresh))
        if asked.code not in (0, 1):
            problems.append("git could not read the repository's ignore rules, so the new files cannot be checked.")
            return
        ignored = set(_nul_list(asked.out))
    still = []
    for s, rel, entry in live:
        if s.new and rel in ignored:
            problems.append(f"'{s.path}' is ignored by the repository's ignore rules, so git would not add it. Change the ignore rule, or add the file by hand.")
        else:
            still.append((s, rel, entry))
    live = still

    def blob_of(data: bytes, rel: str, *, as_is: bool = False) -> str | None:
        # no `-w`: this look stores nothing. `as_is` hashes the bytes with no conversion at all (not even line endings), which is how a commit made with other settings may hold them. git refuses
        # `--no-filters` together with `--path` (the path only exists to pick the attribute rules), so an as-is hash is asked for without it.
        args = ("--no-filters", "--stdin") if as_is else ("--stdin", f"--path={rel}")
        done = top.run("hash-object", *args, stdin=data)
        return done.out.decode("ascii", "replace").strip() if done.code == 0 else None

    equal = 0
    for s, rel, entry in live:
        new_id = blob_of(s.after, rel)
        if new_id is None:
            problems.append(f"'{s.path}' could not be prepared the way git would store it (for example a line-ending setting refused it), so it cannot be committed.")
            continue
        if entry is not None:
            if new_id == entry[1]:
                equal += 1  # the last commit already holds this file's new content
            else:
                original = blob_of(s.original, rel) if s.original is not None else None
                if original != entry[1]:
                    if s.original is not None and blob_of(s.original, rel, as_is=True) == entry[1]:
                        # Not an edit of the person's: the last commit holds this file's bytes exactly as they are on disk, but their settings would store them converted.
                        problems.append(
                            f"'{s.path}' is held by the repository's last commit with its line endings exactly as they are on disk, but your git settings (core.autocrlf or core.eol) would store "
                            "them converted, so a commit made here would change every line ending of the file as well. Commit it with git itself, or change the setting."
                        )
                    elif s.original is not None and original is None:
                        # git REFUSED to hash the original, so there is nothing to compare with the last commit: "different" would be a guess, and "your own edit" a claim nobody made.
                        problems.append(
                            f"'{s.path}' as it was before this change could not be prepared the way git would store it (for example a line-ending setting refused it), so it cannot be compared "
                            "with the repository's last commit and this step cannot tell whether you edited it. Commit it with git itself, or undo this apply."
                        )
                    else:
                        problems.append(
                            f"'{s.path}' had changes of your own that are not committed (it was edited before this change was applied), so a commit of it would carry your edit as well. "
                            "Commit your own edit with git first, or undo this apply."
                        )
                    continue
        blobs[s.path] = new_id
        modes[s.path] = entry[0] if entry is not None else "100644"
    if staged and equal == len(staged):
        problems.append("The repository's last commit already holds this change, so there is nothing to commit.")


# ---- making the commit by hand ----------------------------------------------------------------------------------------------------------------

REFLOG_MESSAGE = "SkillForge: branch made from an apply"  # fixed words: the branch's own history says where it came from
_ID = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")  # a SHA-1 or a SHA-256 object id


class CommitFailed(Exception):
    """The commit was not made. The message is plain words (what git printed is never shown: it can hold a path). `started_ref` is True ONLY when the outcome of the call that creates the branch is
    unknown (it timed out or died): a clean "no" from git means no branch was made and is False, and so is every failure before that call."""

    def __init__(self, message: str, *, started_ref: bool = False) -> None:
        super().__init__(message)
        self.started_ref = started_ref


def _ok(done: GitResult, what: str) -> None:
    if done.code != 0:
        raise CommitFailed(f"git could not {what}, so no branch was made.")


def _object(done: GitResult, what: str, hint: str = "") -> str:
    """The one object id a successful call printed; anything else is a failure. `hint` is a likely cause that the failing call can name (what git printed is never shown, so it cannot say it itself)."""
    out = done.out.decode("ascii", "replace").strip()
    if done.code != 0 or not _ID.match(out):
        raise CommitFailed(f"git could not {what}{hint}, so no branch was made.")
    return out


def make_commit(git: Git, staged: Sequence[Staged], look: RepoLook, *, message: str, branch: str) -> str:
    """Make ONE commit holding exactly `staged` on a NEW branch, and return its id. It is built with git's plumbing in a scratch index kept in the server's own folder, never inside the
    repository: the person's HEAD, index, working files, stash, config and other branches are not touched, and the branch is created only if it does not exist (the old value must be "nothing").
    Only a clean look is committed. Every call after the first uses the commit id that was checked, not the word HEAD, so a HEAD that moves cannot change what the commit is built from."""
    if look.problems or not look.head or look.author is None:
        raise CommitFailed("The repository was not checked clean, so no commit was made.")
    for s in staged:
        if s.path not in look.blobs or s.path not in look.modes:
            raise CommitFailed(f"'{s.path}' was not approved by the check of the repository, so no commit was made.")
    try:
        body = message.encode("utf-8")
    except UnicodeEncodeError:
        raise CommitFailed("The commit message holds a character that cannot be stored, so no commit was made.") from None
    try:
        return _build(git, staged, look, body, branch)
    except GitRefused as exc:
        raise CommitFailed(str(exc)) from None
    finally:
        for name in ("index", "index.lock"):
            with contextlib.suppress(OSError):
                (git.scratch / name).unlink()


def _build(git: Git, staged: Sequence[Staged], look: RepoLook, message: bytes, branch: str) -> str:
    where = git.run("rev-parse", "--show-toplevel", "HEAD^{commit}", "HEAD^{tree}")
    lines = where.out.decode("utf-8", "replace").split("\n")
    if where.code != 0 or len(lines) < 3:
        raise CommitFailed("git could not read the repository, so no branch was made.")
    top_path, head, head_tree = lines[0], lines[1].strip(), lines[2].strip()  # the top is a NAME, read exactly (no trim of a space); the other two are object ids
    if head != look.head:
        raise CommitFailed("The repository's last commit changed after it was checked (HEAD moved), so nothing was written. Look again, then try once more.")
    top = git.at(Path(top_path))
    if not same_repository(git, top):  # the look refuses this layout; checked again here because a branch must never be made in a repository the project's folder does not belong to
        raise CommitFailed(DIFFERENT_REPOSITORIES)
    index = git.scratch / "index"
    for name in ("index", "index.lock"):  # a leftover of a call that died
        with contextlib.suppress(OSError):
            (git.scratch / name).unlink()
    scratch = top.with_index(index)
    _ok(scratch.run("read-tree", head), "read the last commit")
    for s in staged:
        rel = look.prefix + s.path
        blob = _object(  # `core.safecrlf = true` refuses a file only when git WRITES it, which the look (it writes nothing) cannot do: so this is where that setting says no, and the words name it
            scratch.run("hash-object", "-w", "--stdin", f"--path={rel}", stdin=s.after), f"store '{s.path}'",
            " (for example a line-ending setting such as core.safecrlf refused it; commit it with git itself)",
        )
        if blob != look.blobs[s.path]:
            raise CommitFailed(f"'{s.path}' was stored differently from how it was checked, so no branch was made.")
        _ok(scratch.run("update-index", "--add", "--cacheinfo", f"{look.modes[s.path]},{blob},{rel}"), f"stage '{s.path}'")
    # `--missing-ok`: in a partial clone the last commit's tree names files this computer never downloaded, and plain `write-tree` would look for each one (and, with lazy fetching on, ask the other
    # side for it through a program the repository's own settings name). Nothing new is trusted: every object it names came from the checked commit (a file it does not hold here is on the
    # other side) or was just stored by this call. The environment's GIT_NO_LAZY_FETCH (git 2.45 and newer) is what stops the fetch in every other call.
    tree = _object(scratch.run("write-tree", "--missing-ok"), "write the files' tree")
    if tree == head_tree:
        raise CommitFailed("This change makes no difference to the repository's last commit, so there is nothing to commit.")
    commit = _object(top.run("commit-tree", tree, "-p", head, stdin=message, author=look.author), "make the commit")
    try:
        done = top.run("update-ref", "-m", REFLOG_MESSAGE, f"refs/heads/{branch}", commit, "0" * len(commit))
    except GitRefused:
        raise CommitFailed(
            "git did not finish making the branch, so it is not known whether the branch exists. Check with git branch before trying again.", started_ref=True,
        ) from None
    if done.code != 0:
        raise CommitFailed(f"git could not make the branch '{branch}' (a branch of that name, or one that clashes with it, may already exist), so none was made.")
    return commit
