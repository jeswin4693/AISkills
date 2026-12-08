"""Putting an applied change on a new branch (slice AZ, Task Conductor step C5, seventh part; docs/branch-commit.md).

Apply (slice AX) wrote the run's files into the person's folder and kept a way back. This is the one step after it: ONE commit holding exactly those files, on a NEW branch, made after the person has read
what would happen and confirmed it. `conductor/commit.py` does the work (reads the files, looks at the repository, builds the commit with git's plumbing); what is here is the bookkeeping around it: which
applies may be committed, what the last check of THIS change said, the record of how the commit ended, and the rules that stop two commits, a check, an undo and a keep from getting in each other's way.

* `preview` only READS: it lists EVERY reason a branch cannot be made (not only the first), asks git read-only questions, writes nothing to the repository and never returns a path or what git printed.
* `commit` needs the person's exact confirmation of exactly this change (its fingerprint), this branch (named by code from two ids) and this subject. The claim is taken under `task_runs.CLAIM`, the lock
  Apply, Undo, Keep and a check's start share, and the git work runs OUTSIDE it: git can take seconds, and nothing else may wait on it. While it runs the apply is `committing`, so it cannot be undone or kept.
* A refusal found after the claim puts the record back as it was. A failure that is certain no branch was made allows a retry. A failure after which the branch MAY exist (git did not answer, or any
  unexpected error) is called what it is: `interrupted`, with words that name the branch and say how to look at it and how to remove it.
* The write that ends a claimed commit happens AFTER git has finished, so if the database refuses it the apply would stay `committing` (nothing can undo, keep or check it) with the person told
  nothing (slice BA, task 5). It is tried three times; if it still fails, `RecordNotSaved` says in words what is true (the branch, the commit, "reload the page"), the ending is kept in memory,
  and the next read of the commit (the page reloading) writes it, only into the row it was made for. A restart's recovery stays the last resort.

A commit belongs to one person through its run (another person's run is "no such run"). It is off in the hosted version (the routes say so): it works in a folder on the server's own disk.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select, update

from ..conductor.apply import PlannedFile
from ..conductor.commit import (
    CommitFailed, CommitRefused, RepoLook, Staged, branch_name, check_subject, default_subject, look_at_repository, make_commit, message_of, read_files,
)
from ..conductor.gitrun import Git
from ..conductor.runner import RunState
from ..db import LOCAL_USER_ID, Database, TaskApply, TaskCheck, TaskRun
from ..library.remove import remove_tree
from . import github
from .errors import BadRequest, BuilderError, RecordNotSaved, WrongState
from .repository import read_failure
from .task_applies import COMMIT_BUSY, REASONS_SHOWN, TaskApplies, apply_view, commit_view
from .task_runs import CLAIM, TaskRuns, _stamp

log = logging.getLogger(__name__)

NOT_YET = "This run's change has not been applied to your folder. Apply it first, then put it on a branch."
CHECK_GOING = "A check of this change is still going. Wait for it to finish."
GITHUB_COPY = "This run read a copy of a public GitHub repository, not a folder on this computer, so there is no repository of yours to put a branch in."
DAMAGED_RUN = "The saved record of this run is damaged, so the checks of its change cannot be read. A branch is not made without them."
DAMAGED_APPLY = "The record of this apply is damaged, so it cannot be put on a branch."
NOT_AS_SEEN = "This change is no longer applied as you saw it. Reload the page and read it again. Nothing was done."
LOST_THE_CLAIM = "A commit of this change is being made, or was already made. Reload the page to see where it stands. Nothing was done."

_STATUS_WORDS = {  # why an apply in this status cannot be committed (an apply is committed only while it is `applied`)
    "applying": "An apply of this change is writing right now. Wait for it to end.",
    "kept": "This change was kept: the apply is over, and a branch is made from a change that is applied and not yet kept or undone.",
    "undone": "This change was undone: your folder is as it was, so there is nothing applied to put on a branch.",
    "interrupted": "The apply of this change was interrupted: some files may not be as Apply wrote them. Restore the originals, or keep the change as it is, before a branch is made.",
    "restore_failed": "An undo of this change did not finish: some files are not as Apply wrote them. Finish the undo, or keep the change, before a branch is made.",
    "failed": "The apply of this change failed and wrote nothing, so there is nothing to put on a branch.",
}
_NO_LOOK = RepoLook([], "", "", None, {}, {})
SAVE_PAUSES = (0.3, 1.0)  # seconds waited before the second and the third try of the write that ends a commit (on top of the database's own 5 s wait for a lock, on each try): three tries in all


def reasons_text(reasons: Sequence[str]) -> str:
    """Every reason a branch was refused as one message (at most `REASONS_SHOWN` of them, and how many more there are)."""
    more = len(reasons) - REASONS_SHOWN
    return "This change cannot be put on a branch, and your repository was not touched. " + " ".join(reasons[:REASONS_SHOWN]) + (f" (and {more} more)" if more > 0 else "")


def interrupted_words(branch: str) -> str:
    """What a person reads when it is not known whether the branch was made. The branch name is one this server made from two ids, so nothing a person or a model wrote is in it."""
    return (
        f"The branch '{branch}' may exist: this stopped while git was making it. Look at it with git log {branch}. If you do not want it, delete it with git branch -D {branch} "
        "and try again, or commit by hand. This change is still applied, and you can undo it or keep it."
    )


def unsaved_words(branch: str, how: str, commit_id: str = "") -> str:
    """What a person reads when git has finished but the database refused to record how. `how` is what happened to the branch: `made` (it exists, and this is its commit), `interrupted` (it may exist) or
    `none` (no branch was made). The branch name is one this server made from two ids and the commit id is hexadecimal, so nothing a person or a model wrote, and nothing the database said, is in it."""
    if how == "made":
        head = f"The branch '{branch}' was made (commit {commit_id[:12]}), but this server could not save the record of it."
    elif how == "interrupted":
        head = f"The branch '{branch}' may exist (git did not finish), and this server could not save that either."
    else:
        head = "No branch was made and your repository was not touched, but this server could not save that."
    return head + " Your change is still applied. Reload the page: the server tries again to save the record then."


class UnsavedEndings:
    """The endings of commits that the database refused to record, kept in memory until it accepts them (slice BA, task 5). There is ONE per `Builder`, handed to every `TaskCommits`: the builder makes a
    new `TaskCommits` for every request, so what one request could not write must be reachable by the next. Memory only on purpose: after a restart the recovery in `Database.recover_interrupted`
    takes over, and its words claim nothing it does not know. Thread-safe: requests run in threads."""

    def __init__(self) -> None:
        self._items: dict[str, tuple[str, dict[str, str]]] = {}  # apply id -> (its branch, the ending that was refused)
        self._lock = threading.Lock()

    def keep(self, aid: str, branch: str, values: dict[str, str]) -> None:
        with self._lock:
            self._items[aid] = (branch, dict(values))

    def waiting(self) -> list[tuple[str, str, dict[str, str]]]:
        with self._lock:
            return [(aid, branch, dict(values)) for aid, (branch, values) in self._items.items()]

    def drop(self, aid: str) -> None:
        with self._lock:
            self._items.pop(aid, None)


@dataclass
class _Seen:
    """Everything one look at a run found in the database, so `preview` and `commit` decide from the same facts. Nothing here reads the folder."""

    run: TaskRun
    apply: TaskApply | None
    working: bool
    check: dict[str, Any] | None
    local: bool
    damaged: bool


class TaskCommits:
    def __init__(self, db: Database, runs: TaskRuns, applies: TaskApplies, work_root: Path, unsaved: UnsavedEndings | None = None) -> None:
        self.db = db
        self.runs = runs
        self.applies = applies
        self.work_root = Path(work_root)  # git's private working places, one folder per call named by a fresh random id (never by the project or by an apply), removed when the call ends
        self.unsaved = unsaved if unsaved is not None else UnsavedEndings()  # the builder hands in its own, because this object is made again for every request

    # ---- what would happen ------------------------------------------------------------------------------------------

    def _see(self, rid: str, user: str) -> _Seen:
        self._settle()  # an ending the database refused earlier is written now if it can be, so everything below (and Undo, Keep and a check) sees the true state
        with self.db.session() as s:
            run = self.runs._row(s, rid, user)
            manual = list(s.execute(select(TaskCheck).where(TaskCheck.run_id == run.id).order_by(TaskCheck.created_at.desc(), TaskCheck.id.desc())).scalars().all())
            latest = s.execute(select(TaskApply).where(TaskApply.run_id == run.id).order_by(TaskApply.created_at.desc(), TaskApply.id.desc()).limit(1)).scalars().first()
        damaged = False
        try:
            state = RunState.parse(run.state)
        except ValueError:
            state, damaged = RunState(), True
        check = TaskApplies._check_of(manual, state, latest.digest) if latest is not None and latest.digest else None  # the same rule Apply uses: only checks of THESE proposals count
        return _Seen(run, latest, any(c.status == "working" for c in manual), check, not github.looks_like_link(run.repo_ref), damaged)

    def _reasons(self, seen: _Seen) -> list[str]:
        """The reasons a branch cannot be made that the database alone tells (no folder is read, no program is started). The claim looks again by itself at the ones a race can change."""
        row, out = seen.apply, []
        if not seen.local:  # a copy of a public repository is kept by this server: there is no repository of the person's to write to (and nothing is downloaded to find that out)
            out.append(GITHUB_COPY)
        if row is None:
            out.append(NOT_YET)
        else:
            if row.status != "applied":
                out.append(_STATUS_WORDS.get(row.status, f"This change's apply is {row.status}, so a branch cannot be made from it."))
            if row.commit_state == "committing":
                out.append(COMMIT_BUSY)
            elif row.commit_state == "committed":
                out.append(f"This change is already put on the branch '{row.commit_branch}'. A second branch is not made from it.")
            if seen.damaged:  # fail closed: a bad check must be seen before a branch is made, and this run's checks cannot be read
                out.append(DAMAGED_RUN)
        if seen.working:
            out.append(CHECK_GOING)
        return out

    def _folder(self, seen: _Seen) -> tuple[Path | None, str | None]:
        """The project's folder, found again from what the person gave the run and required to still be the repository the run was made for; or the reason it is not."""
        try:
            return self.applies._folder(seen.run), None
        except BuilderError as exc:
            return None, str(exc)
        except OSError as exc:
            return None, read_failure(exc)

    @contextmanager
    def _scratch(self) -> Generator[Path]:
        """A private working place for git, removed when the call ends whatever happened (a folder that will not go is left for the sweep at the next start)."""
        path = self.work_root / uuid.uuid4().hex
        try:
            yield path
        finally:
            try:
                remove_tree(path, self.work_root, allow_inner_links=True)
            except Exception:  # noqa: BLE001 - never hides the call's own outcome
                log.warning("a git working folder could not be removed: %s", path.name, exc_info=True)

    def _inspect(self, seen: _Seen, folder: Path, branch: str, scratch: Path) -> tuple[list[PlannedFile], list[Staged], RepoLook, Git, list[str]]:
        """Read the applied files once, then look at the repository (read-only): what was read, what git found, and EVERY problem of both. Writes nothing."""
        row = seen.apply
        assert row is not None
        git = Git(folder, scratch)
        try:
            files, _ = self.applies._record(row)
        except WrongState:
            return [], [], _NO_LOOK, git, [DAMAGED_APPLY]
        staged, problems = read_files(folder, files, self.applies.root / row.id)
        look = look_at_repository(git, staged, branch)
        return files, staged, look, git, problems + look.problems

    def preview(self, rid: str, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """What putting this run's applied change on a new branch would do, as of now: every reason it cannot be done (empty when it can), the branch and subject that would be used, who git would
        say made the commit, the files, the fingerprint of exactly this change (the confirmation names it), what the checks found about it, and how an earlier try ended. Reads the folder and asks git
        read-only questions each time; asks no model; writes nothing; no path in the answer."""
        seen = self._see(rid, user)
        row = seen.apply
        reasons = self._reasons(seen)
        branch = branch_name(seen.run.id, row.id) if row is not None else ""
        author: dict[str, str] | None = None
        if row is not None and seen.local:
            folder, why = self._folder(seen)
            if why is not None:
                reasons.append(why)
            elif folder is not None and row.status == "applied" and row.commit_state not in ("committing", "committed"):
                with self._scratch() as scratch:
                    _, _, look, _, problems = self._inspect(seen, folder, branch, scratch)
                reasons.extend(problems)
                if look.author is not None:
                    author = {"name": look.author[0], "email": look.author[1]}
        return {
            "run_id": seen.run.id, "allowed": not reasons, "reasons": reasons, "branch": branch, "subject": default_subject(seen.run.id), "author": author,
            "files": apply_view(row)["files"] if row is not None else [], "digest": (row.digest or "") if row is not None else "", "check": seen.check,
            "apply_status": row.status if row is not None else "", "commit": commit_view(row) if row is not None else None, "local": seen.local,
        }

    # ---- commit -----------------------------------------------------------------------------------------------------

    def commit(self, rid: str, *, digest: str, confirm_commit: bool, branch: str, subject: str, acknowledge: str = "", user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """Put the applied change on a new branch. Every refusal is raised before anything is done, in words: the confirmation is not exactly `True`; the fingerprint is not the one the apply holds now
        (the person read a different change); the branch is not the one code names for this change; the subject is not a good one; any reason the database tells; or the last check of THESE proposals
        found a problem that was not acknowledged by its own code (as Apply does). Then one claim makes the apply `committing` and the git work goes ahead outside the lock. It returns the apply as
        it ended: `committed`, or the same apply with the commit back to `""` and the words of why (no branch was made), or `interrupted` (the branch may exist)."""
        if confirm_commit is not True:
            raise BadRequest("Confirm that you want this change put on a new branch. Nothing was done.")
        seen = self._see(rid, user)
        row = seen.apply
        if not isinstance(digest, str) or digest != ((row.digest or "") if row is not None else ""):
            raise WrongState("The change you saw is not the change this run holds now. Reload the page and read the change again. Nothing was done.")
        if not isinstance(branch, str) or branch != (branch_name(seen.run.id, row.id) if row is not None else ""):
            raise WrongState("That is not the branch made for this change. Reload the page. Nothing was done.")
        try:
            text = check_subject(subject)
        except CommitRefused as exc:
            raise BadRequest(f"{exc} Nothing was done.") from exc
        reasons = self._reasons(seen)
        if reasons:
            raise WrongState(reasons_text(reasons))
        found = seen.check
        if found is not None and found["needs_acknowledge"] and acknowledge != found["outcome"]:
            raise BadRequest(
                f"The last check of this change found a problem ({found['outcome']}: {found['words']}). To put it on a branch anyway, send a second confirmation that names it "
                f"(acknowledge: \"{found['outcome']}\"). Nothing was done."
            )
        live, earlier = self._claim(seen, rid, user, branch, digest)
        try:
            made = self._make(seen, live, branch, text)
        except CommitRefused as exc:  # found after the claim, by the one step that reads the folder: the record goes back to exactly what it was
            self._finish(live.id, branch, "none", commit_state=earlier[0], commit_branch=earlier[1], commit_error=earlier[2])
            raise WrongState(reasons_text(exc.problems)) from exc
        except CommitFailed as exc:
            if exc.started_ref:
                return self._finish(live.id, branch, "interrupted", commit_state="interrupted", commit_branch=branch, commit_error=interrupted_words(branch))
            return self._finish(live.id, branch, "none", commit_state="", commit_branch="", commit_error=str(exc))  # git said no, and no branch was made: the words are on the apply, and a retry is allowed
        except Exception:  # noqa: BLE001 - recorded without its text (it could hold a path), and logged for whoever runs the server
            log.exception("commit of apply %s failed", live.id)
            return self._finish(live.id, branch, "interrupted", commit_state="interrupted", commit_branch=branch, commit_error=interrupted_words(branch))
        return self._finish(live.id, branch, "made", commit_state="committed", commit_branch=branch, commit_id=made, committed_at=_stamp(), commit_error="")

    def _claim(self, seen: _Seen, rid: str, user: str, branch: str, digest: str) -> tuple[TaskApply, tuple[str, str, str]]:
        """Make the apply `committing` under the lock the other writers share: it must still be the same apply, still `applied`, with the same fingerprint and no check working, and a conditional
        update (not a read and then a write) decides which of two clicks wins. Returns the apply and what its commit fields held before (a refusal puts them back)."""
        stamp = _stamp()
        with CLAIM, self.db.session() as s:
            run = self.runs._row(s, rid, user)
            live = s.execute(select(TaskApply).where(TaskApply.run_id == run.id, TaskApply.status == "applied")).scalars().first()
            if live is None or seen.apply is None or live.id != seen.apply.id or live.digest != digest:
                raise WrongState(NOT_AS_SEEN)
            if s.execute(select(TaskCheck.id).where(TaskCheck.run_id == run.id, TaskCheck.status == "working")).first() is not None:
                raise WrongState(CHECK_GOING)  # a check may have started between the person's look and this click
            earlier = (live.commit_state or "", live.commit_branch or "", live.commit_error or "")
            done = s.execute(
                update(TaskApply).where(TaskApply.id == live.id, TaskApply.status == "applied", TaskApply.commit_state.in_(("", "interrupted"))).values(
                    commit_state="committing", commit_branch=branch, commit_error="", updated_at=stamp,
                )
            )
            if done.rowcount == 0:
                raise WrongState(LOST_THE_CLAIM)
        return live, earlier

    def _make(self, seen: _Seen, row: TaskApply, branch: str, subject: str) -> str:
        """The work after the claim, outside the lock: the folder is found again, the files are read, the repository is looked at and, only if both are clean, the commit is made. Anything that stops
        it before git writes is a `CommitRefused` naming every problem."""
        folder, why = self._folder(seen)
        if why is not None or folder is None:
            raise CommitRefused([why or "The folder could not be found again."])
        with self._scratch() as scratch:
            files, staged, look, git, problems = self._inspect(_Seen(seen.run, row, seen.working, seen.check, seen.local, seen.damaged), folder, branch, scratch)
            message = ""
            try:
                message = message_of(subject, seen.run.id, row.id, files)
            except CommitRefused as exc:
                problems = problems + exc.problems
            if problems:
                raise CommitRefused(problems)
            return make_commit(git, staged, look, message=message, branch=branch)

    # ---- the record, and leftovers ----------------------------------------------------------------------------------

    def _set(self, aid: str, **values: str) -> dict[str, Any]:
        """Change the commit fields of one apply and return it as a page reads it, read in the SAME transaction as the change."""
        with self.db.session() as s:
            s.execute(update(TaskApply).where(TaskApply.id == aid).values(updated_at=_stamp(), **values))
            return apply_view(s.get(TaskApply, aid))

    def _finish(self, aid: str, branch: str, how: str, **values: str) -> dict[str, Any]:
        """`_set` for the write that ENDS a claimed commit. Git has finished by now, so a database that refuses the write would leave the apply `committing` (and the person told nothing). It is tried
        three times (`SAVE_PAUSES` between them, never inside the shared lock: this runs after the claim has been given back). If every try fails the ending is kept in memory for `_settle`, the
        failure is logged for whoever runs the server (the branch and the commit are named there), and `RecordNotSaved` carries words that are true: what happened to the branch, and to reload the page.
        `how` is what happened to the branch: `made`, `interrupted` or `none`."""
        failure: Exception | None = None
        for pause in (0.0, *SAVE_PAUSES):
            if pause:
                time.sleep(pause)
            try:
                return self._set(aid, **values)
            except Exception as exc:  # noqa: BLE001 - whatever the database said, the person is told what is true instead of its words
                failure = exc
        self.unsaved.keep(aid, branch, values)
        log.error("the record of apply %s could not be saved after git finished (branch %s, how it ended: %s, commit %s)", aid, branch, how, values.get("commit_id", ""), exc_info=failure)
        raise RecordNotSaved(unsaved_words(branch, how, values.get("commit_id", ""))) from failure

    def _settle(self) -> None:
        """Write the endings the database refused earlier, if it accepts them now. Called at the start of every read of a commit (a page reloading, a click). A write that fails again changes nothing:
        the ending stays kept, and the read goes on."""
        for aid, branch, values in self.unsaved.waiting():
            try:
                self._write_pending(aid, branch, values)
            except Exception:  # noqa: BLE001 - the database still refuses: the ending stays kept and the next read tries again
                log.warning("the kept record of apply %s could not be saved yet", aid, exc_info=True)
                continue
            self.unsaved.drop(aid)

    def _write_pending(self, aid: str, branch: str, values: dict[str, str]) -> None:
        """Write one kept ending ONLY into the row it was made for: still `committing`, still this branch. A restart's recovery, or anything else, may have moved the row on since, and then the kept words
        are no longer true. A row that no longer matches (or is gone) is simply left alone, and the ending is forgotten by the caller."""
        with self.db.session() as s:
            s.execute(
                update(TaskApply).where(TaskApply.id == aid, TaskApply.commit_state == "committing", TaskApply.commit_branch == branch).values(updated_at=_stamp(), **values)
            )

    def sweep(self) -> int:
        """Remove everything in the working folder. Called once at start, when no commit can be running: whatever is there was left by a call that died, and is nobody's. A link is never followed or
        removed here. Returns how many entries were removed."""
        try:
            entries = list(self.work_root.iterdir())
        except OSError:
            return 0  # no folder yet, or one that cannot be read: nothing to sweep
        removed = 0
        for entry in entries:
            try:
                if remove_tree(entry, self.work_root, allow_inner_links=True):
                    removed += 1
            except Exception:  # noqa: BLE001
                log.warning("a leftover git working folder could not be removed: %s", entry.name, exc_info=True)
        return removed
