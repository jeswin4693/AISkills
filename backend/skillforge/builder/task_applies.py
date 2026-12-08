"""Applying a task run's change to the person's own folder (slice AX, Task Conductor step C5, sixth part; docs/apply-change.md).

A run ends with edits kept as diffs and the whole proposed text of each file. After the person has read the change and confirmed it, this is what puts it on disk. `conductor/apply.py` plans and
writes (all or nothing, with a backup of every original, no git and no process); what is here is the bookkeeping around it: which runs may be applied, what the last check said about THESE proposals,
the record that keeps the way back, and the rules that stop two applies, a check and a delete from getting in each other's way.

`preview` only READS: it looks at the run, its checks, its plan and the folder as they are now and lists EVERY reason an apply is refused, not only the first. It asks no model, starts no process,
writes nothing and never returns the folder's path. `apply`, `undo` and `keep` are the only writers, each needs its own deliberate confirmation, and each ends in a status a person can read: a write
that could not be completed says exactly which files are not as they were and where the way back is kept.

An apply belongs to one person through its run (another person's run is "no such run", the answer for one that never existed). It is off in the hosted version (the routes say so): it writes a
folder on the server's own disk.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from ..conductor.actions import Proposal, Refused, plain_relative
from ..conductor.apply import ACK_CODES, LIVE, ApplyFailed, ApplyRefused, PlannedFile, UndoRefused, files_from_records, missing_dirs, plan_apply, undo_all, write_all
from ..conductor.checks import OUTCOMES, STALE, headline
from ..conductor.loop_check import changed_tests, digest_of
from ..conductor.runner import RunState, verdict
from ..conductor.suite import allowed_files
from ..db import LOCAL_USER_ID, Database, TaskApply, TaskCheck, TaskRun
from ..library.remove import remove_tree
from . import github
from .errors import BadRequest, BuilderError, WrongState
from .repository import display_name, read_failure, resolve_repo, source_of
from .task_runs import CLAIM, TaskRuns, _stamp

log = logging.getLogger(__name__)

ENDED_WELL = ("done", "stopped")  # a run that finished, or that the person stopped: both keep what was proposed
WAY_BACK = ("applied", "interrupted", "restore_failed")  # an apply that holds a way back and is not writing right now: the person may undo it or keep it
REASONS_SHOWN = 10  # reasons one refusal lists (the rest are counted)
_RANKED = tuple(o for o in OUTCOMES if o != STALE)  # worst first; `stale` means the files had moved, so nothing was checked and it describes no change


def worst_outcome(outcomes: Iterable[str]) -> str:
    """The worst of the outcomes that say something about a change, or "" when none does. `stale` (nothing was checked), a model's `not_made` (nothing was compared) and anything this code did not
    write are ignored: they are not a check of the proposals."""
    present = set(outcomes)
    return next((o for o in _RANKED if o in present), "")


COMMIT_BUSY = "A commit of this change is being made right now. Wait for it to end."


def commit_view(row: TaskApply) -> dict[str, Any] | None:
    """The commit made from an apply, as a page reads it: None when there is nothing to say (no commit was tried and none failed), else its state, the branch, the first twelve characters of the
    commit's id (never the whole id), when it was made and its error in words. Never a path."""
    if not row.commit_state and not row.commit_error:
        return None
    return {"state": row.commit_state or "", "branch": row.commit_branch or "", "commit_id": (row.commit_id or "")[:12], "committed_at": row.committed_at or "", "error": row.commit_error or ""}


def apply_view(row: TaskApply) -> dict[str, Any]:
    """An apply as a page reads it: its status, the files it holds (path, new, lines added and removed), its commit and what to do next. Never a fingerprint and never a path of the folder. A record
    of files that is damaged shows none rather than crashing a page. While a commit is being made nothing can be undone or kept (the branch is being made from exactly these files)."""
    try:
        files = [{"path": f.path, "new": f.new, "added": f.added, "removed": f.removed} for f in files_from_records(row.files)]
    except ValueError:
        files = []
    free = row.status in WAY_BACK and row.commit_state != "committing"
    return {
        "id": row.id, "status": row.status, "live": row.status in LIVE, "created_at": row.created_at, "updated_at": row.updated_at, "files": files, "error": row.error,
        "can_undo": free, "can_keep": free, "commit": commit_view(row),
    }


def reasons_text(reasons: Sequence[str]) -> str:
    """Every reason an apply was refused as one message (at most `REASONS_SHOWN` of them, and how many more there are)."""
    more = len(reasons) - REASONS_SHOWN
    return "This change cannot be applied, and nothing was written. " + " ".join(reasons[:REASONS_SHOWN]) + (f" (and {more} more)" if more > 0 else "")


def _status_reason(status: str) -> str:
    return f"This run is {status}, and a change can only be applied from a run that finished or that you stopped."


def _live_reason(status: str) -> str:
    if status == "applying":
        return "An apply of this change is writing right now. Wait for it to end."
    if status == "applied":
        return "This change is already applied to your folder. Undo it, or choose Keep this change, before applying again."
    return "An earlier apply of this change did not end cleanly and still holds its backup. Restore the originals, or choose Keep this change, before applying again."


@dataclass
class _Look:
    """Everything one look at a run found, so `preview` and `apply` decide from the same facts. `planned` and `folder` are only set when the plan could be made."""

    row: TaskRun
    state: RunState
    proposals: list[Proposal]
    local: bool
    reasons: list[str]
    digest: str
    check: dict[str, Any] | None
    applied: dict[str, Any] | None
    planned: list[PlannedFile] = field(default_factory=list)
    folder: Path | None = None


class TaskApplies:
    def __init__(self, db: Database, runs: TaskRuns, root: Path) -> None:
        self.db = db
        self.runs = runs
        self.root = Path(root)  # where the backup of each apply is kept: a folder per apply, named by the apply's id, never by anything in the project

    # ---- what would happen ------------------------------------------------------------------------------------------

    @staticmethod
    def _check_of(manual: list[TaskCheck], state: RunState, digest: str) -> dict[str, Any] | None:
        """What the checks found about THESE proposals: the worst outcome among the manual checks made for this fingerprint and the model's own records for it. A check of another change, one from
        before checks named their change, a `stale` one and one that could not be made are not about this change and are not counted. The words are the newest candidate with that outcome."""
        candidates: list[tuple[str, str]] = []
        for c in manual:
            if c.status == "done" and c.proposals_digest == digest and c.outcome in OUTCOMES:
                done = c.result.get("did_not_run") if isinstance(c.result, dict) else None
                candidates.append((c.outcome, headline(c.outcome, [str(x) for x in done] if isinstance(done, list) else [])))
        for rec in sorted(state.checks, key=lambda r: r["n"], reverse=True):
            if rec["digest"] == digest and rec["outcome"] in OUTCOMES:
                candidates.append((rec["outcome"], rec["headline"]))
        worst = worst_outcome(o for o, _ in candidates)
        if not worst:
            return None
        return {"outcome": worst, "words": next(w for o, w in candidates if o == worst), "needs_acknowledge": worst in ACK_CODES}

    def _look(self, rid: str, user: str | None) -> _Look:
        with self.db.session() as s:
            row = self.runs._row(s, rid, user)
            manual = list(s.execute(select(TaskCheck).where(TaskCheck.run_id == row.id).order_by(TaskCheck.created_at.desc(), TaskCheck.id.desc())).scalars().all())
            # The live apply if there is one (a unique rule allows one), else the newest by time: a clock that stepped back can sort a history row above the live one (slice BB task 3).
            latest = s.execute(select(TaskApply).where(TaskApply.run_id == row.id, TaskApply.status.in_(LIVE)).limit(1)).scalars().first()
            if latest is None:
                latest = s.execute(select(TaskApply).where(TaskApply.run_id == row.id).order_by(TaskApply.created_at.desc(), TaskApply.id.desc()).limit(1)).scalars().first()
            applied = apply_view(latest) if latest is not None else None
            live_status = latest.status if latest is not None and latest.status in LIVE else ""
        reasons: list[str] = []
        damaged = False
        try:
            state = RunState.parse(row.state)
        except ValueError:
            state, damaged = RunState(), True
            reasons.append("The saved record of this run is damaged, so its change cannot be applied.")
        proposals = [Proposal(**p) for p in state.proposals.values()]
        local = not github.looks_like_link(row.repo_ref)
        if not local:  # a copy of a public repository is kept by this server, not a folder of the person's: there is nothing to write to (and nothing is downloaded to find that out)
            reasons.append("This run read a copy of a public GitHub repository, not a folder on this computer, so there is no folder to apply the change to. Use the patch and apply it in your own copy.")
        if row.status not in ENDED_WELL:
            reasons.append(_status_reason(row.status))
        if not proposals and not damaged:
            reasons.append("This run proposed no edit, so there is nothing to apply.")
        if any(c.status == "working" for c in manual):
            reasons.append("A check of this change is still going. Wait for it to finish.")
        if live_status:
            reasons.append(_live_reason(live_status))
        look = _Look(row, state, proposals, local, reasons, digest_of(proposals) if proposals else "", None, applied)
        look.check = self._check_of(manual, state, look.digest) if look.digest else None
        if local:
            try:
                plan, _markdown, folder = self.runs._ready(row)  # the plan is still approved under the same approval, and the folder is still the plan's repository
            except BuilderError as exc:
                reasons.append(str(exc))
            else:
                if proposals:
                    try:
                        look.planned, look.folder = plan_apply(folder, proposals, allowed_files(plan)[0]), folder
                    except ApplyRefused as exc:
                        reasons.extend(exc.problems)
                    except OSError as exc:  # a folder that cannot be read is a reason, never a crash of a page that only reads
                        reasons.append(read_failure(exc))
        return look

    @staticmethod
    def _verdict_now(look: _Look) -> str:
        """The run's own sentence ("Nothing was applied to your folder ...") was true when the run ended. While an apply is live or was kept the folder holds the change, so another reader of this
        answer would be told something untrue: the sentence says so (slice BB task 3). An undone apply put every file back and a failed one wrote nothing: the sentence is true again."""
        said = verdict(look.row.outcome, look.state)
        if look.applied is not None and look.applied["status"] in (*LIVE, "kept"):
            return f"{said} That was so when the run ended: the change has since been applied to your folder (see the apply record)."
        return said

    def preview(self, rid: str, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """What applying this run's change would do, as of now: every reason it cannot be applied (empty when it can), the files, the fingerprint of exactly this change (the confirmation names
        it), what the checks found about these proposals, which test files the change touches, and the latest apply. Reads the folder each time; asks no model; no path in the answer."""
        look = self._look(rid, user)
        return {
            "run_id": look.row.id, "allowed": not look.reasons, "reasons": look.reasons,
            "files": [{"path": p.path, "new": p.new, "added": p.added, "removed": p.removed} for p in sorted(look.proposals, key=lambda p: p.path)],
            "run_status": look.row.status, "verdict": self._verdict_now(look), "digest": look.digest, "check": look.check,
            "changed_tests": changed_tests(look.proposals), "apply": look.applied, "local": look.local,
        }

    # ---- apply ------------------------------------------------------------------------------------------------------

    def apply(self, rid: str, *, digest: str, confirm_apply: bool, acknowledge: str = "", user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """Write the run's change to the person's folder. Every refusal is raised before anything is written, in words: the confirmation is not exactly `True`; the fingerprint is not the one the run
        holds now (the person read a different change); any reason `preview` lists; or the last check of THESE proposals found a problem that was not acknowledged by its own code. Then one claim
        (a lock and a conditional insert, with the database's unique index as the backstop) makes the `applying` record and the write goes ahead. It returns the apply as it ended: `applied`, or `failed`
        with the folder exactly as it was, or `restore_failed` (some files could not be put back: the way back is kept), or `interrupted` after an unexpected error."""
        if confirm_apply is not True:
            raise BadRequest("Confirm that you want this change written to your folder. Nothing was written.")
        look = self._look(rid, user)
        if not isinstance(digest, str) or digest != look.digest:
            raise WrongState("The change you saw is not the change this run holds now. Reload the page and read the change again. Nothing was written.")
        if look.reasons:
            raise WrongState(reasons_text(look.reasons))
        found = look.check
        if found is not None and found["needs_acknowledge"] and acknowledge != found["outcome"]:
            raise BadRequest(
                f"The last check of this change found a problem ({found['outcome']}: {found['words']}). To apply it anyway, send a second confirmation that names it "
                f"(acknowledge: \"{found['outcome']}\"). Nothing was written."
            )
        assert look.folder is not None  # no reason means the plan was made, and a plan has its folder
        planned, folder = look.planned, look.folder
        dirs, aid, stamp = missing_dirs(folder, planned), uuid.uuid4().hex, _stamp()
        try:
            with CLAIM, self.db.session() as s:  # the lock the checks use too: a check cannot start between this look and the insert, and two clicks cannot both insert
                run = self.runs._row(s, rid, user)
                if s.execute(select(TaskApply.id).where(TaskApply.run_id == run.id, TaskApply.status.in_(LIVE))).first() is not None:
                    raise WrongState("Another apply of this change is going, or still holds its backup. Reload the page.")
                if s.execute(select(TaskCheck.id).where(TaskCheck.run_id == run.id, TaskCheck.status == "working")).first() is not None:
                    raise WrongState("A check of this change is still going. Wait for it to finish.")
                s.add(TaskApply(
                    id=aid, created_at=stamp, updated_at=stamp, user_id=run.user_id, run_id=run.id, status="applying", files=[f.as_record() for f in planned], dirs=dirs, digest=look.digest, error="",
                ))
        except IntegrityError as exc:  # the backstop: the database refuses a second live apply for one run whatever the code above did
            raise WrongState("Another apply of this change is going. Reload the page.") from exc
        backup = self.root / aid
        try:
            write_all(folder, planned, dirs, backup)
        except ApplyFailed as exc:
            if exc.restored:
                view = self._end(aid, "failed", str(exc))
                self._drop(backup)  # nothing changed, so there is nothing to go back to
            else:
                view = self._end(aid, "restore_failed", str(exc))  # the backup stays: it is the only way back
        except Exception:  # noqa: BLE001 - recorded without its text (it could hold a path), and logged for whoever runs the server
            log.exception("apply %s failed", aid)
            view = self._end(aid, "interrupted", "An unexpected error stopped the write. Some files may already be changed. Use Restore the originals.")
        else:
            view = self._end(aid, "applied", "")
        return view

    # ---- undo and keep ----------------------------------------------------------------------------------------------

    def _live(self, rid: str, user: str, verb: str) -> tuple[TaskRun, TaskApply]:
        """The run and its one apply that holds a way back and is not writing, or a `WrongState` saying why there is none."""
        with self.db.session() as s:
            run = self.runs._row(s, rid, user)
            row = s.execute(select(TaskApply).where(TaskApply.run_id == run.id, TaskApply.status.in_(LIVE))).scalars().first()
        if row is None:
            raise WrongState(f"There is nothing to {verb}: this run's change is not applied to your folder.")
        if row.status == "applying":
            raise WrongState("An apply of this change is writing right now. Wait for it to end.")
        if row.commit_state == "committing":
            raise WrongState(COMMIT_BUSY)  # the branch is being made from exactly these files: undoing or keeping now would change them or end the record under it
        return run, row

    def _folder(self, run: TaskRun) -> Path:
        """The project's folder, found again from what the person gave the run. It must still be there and still be the repository the run was made for: a way back is never aimed at a folder that
        has become another project. (The plan is not asked: a plan that was reopened or deleted does not stop a person putting their folder back.)"""
        found = resolve_repo(run.repo_ref)
        given = display_name(source_of(found))
        if given != run.repo_name:
            raise BadRequest(f'This run was made for "{run.repo_name}", not "{given}". Put the repository back, then try again.')
        return found.folder

    @staticmethod
    def _record(row: TaskApply) -> tuple[list[PlannedFile], list[str]]:
        """What the database holds of an apply, read strictly: a damaged record, or a path that is not a plain path inside the folder, is refused and nothing is touched."""
        try:
            files = files_from_records(row.files)
            dirs = row.dirs
            if not isinstance(dirs, list) or not all(isinstance(d, str) for d in dirs):
                raise ValueError("dirs")
            for path in [f.path for f in files] + dirs:
                if plain_relative(path) != path:
                    raise ValueError("path")
        except (ValueError, Refused) as exc:
            raise WrongState("The record of this apply is damaged, so nothing was changed. Put the files back by hand, or choose Keep this change.") from exc
        return files, dirs

    def undo(self, rid: str, *, confirm_undo: bool, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """Put the folder back as it was. Only for an apply that holds a way back, and never over a later edit: a file that is neither what the apply wrote nor what it was refuses the whole undo
        before anything changes, and the message names it. When a file cannot be put back the apply becomes `restore_failed` (the backup is kept) and this returns it."""
        if confirm_undo is not True:
            raise BadRequest("Confirm that you want your folder put back as it was. Nothing was changed.")
        with CLAIM:  # one undo or keep at a time: two of them would write the same temporary file names
            run, row = self._live(rid, user, "undo")
            folder = self._folder(run)
            files, dirs = self._record(row)
            backup = self.root / row.id
            try:
                undo_all(folder, files, dirs, backup)
            except UndoRefused as exc:
                raise WrongState(str(exc)) from exc
            except ApplyFailed as exc:
                return self._end(row.id, "restore_failed", str(exc))
            view = self._end(row.id, "undone", "")
            self._drop(backup)
            return view

    def keep(self, rid: str, *, confirm_keep: bool, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """Accept the change as it is on disk: the apply becomes history and its backup is removed. The way back is gone after this."""
        if confirm_keep is not True:
            raise BadRequest("Confirm that you want to keep this change. Nothing was changed.")
        with CLAIM:
            _, row = self._live(rid, user, "keep")
            view = self._end(row.id, "kept", "")
            self._drop(self.root / row.id)
            return view

    # ---- the record, and leftovers ----------------------------------------------------------------------------------

    def _end(self, aid: str, status: str, error: str) -> dict[str, Any]:
        """Record how an apply ended and return it as a page reads it. The answer is read in the SAME transaction that ends the apply: a run whose apply ended `failed` (not a live status) can be
        deleted a moment later, and an answer read afterwards would be `apply_view(None)`, a crash after the action had happened (review of slice AX)."""
        with self.db.session() as s:
            s.execute(update(TaskApply).where(TaskApply.id == aid).values(status=status, error=error, updated_at=_stamp()))
            return apply_view(s.get(TaskApply, aid))

    def _drop(self, backup: Path) -> bool:
        """Remove one apply's backup folder; True when nothing of it is left. One that will not go (a program holds a file) is left for the sweep at the next start."""
        try:
            return remove_tree(backup, self.root, allow_inner_links=True)
        except Exception:  # noqa: BLE001 - a link, or something that will not go: left alone, and the next start tries again
            log.warning("an apply backup could not be removed: %s", backup.name, exc_info=True)
            return False

    def sweep(self) -> int:
        """Remove the backup folders that no apply holding a way back owns: what an earlier server left after an apply ended (a folder that would not go then) or lost. A folder named by a live
        apply is never touched, and a link is never followed or removed here. Called once at start, after interrupted work is marked. Returns how many entries were removed."""
        try:
            entries = list(self.root.iterdir())
        except OSError:
            return 0  # no folder yet, or one that cannot be read: nothing to sweep
        with self.db.session() as s:
            live = set(s.execute(select(TaskApply.id).where(TaskApply.status.in_(LIVE))).scalars())
        removed = 0
        for entry in entries:
            if entry.name in live:
                continue
            try:
                if remove_tree(entry, self.root, allow_inner_links=True):
                    removed += 1
            except Exception:  # noqa: BLE001
                log.warning("a leftover apply folder could not be removed: %s", entry.name, exc_info=True)
        return removed
