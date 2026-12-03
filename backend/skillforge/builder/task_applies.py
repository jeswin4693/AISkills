"""Applying a task run's change to the person's own folder (slice AX, Task Conductor step C5, sixth part; docs/apply-change.md).

A run ends with edits kept as diffs and the whole proposed text of each file. After the person has read the change, this is what puts it on disk: `conductor/apply.py` plans and writes, and what is
here is the bookkeeping around it: which runs may be applied, what the last check said about THESE proposals, and (in the write half) the record that keeps the way back.

This first half only READS. `preview` looks at the run, its checks, its plan and the folder as they are now and answers in plain data: asks no model, starts no process, writes nothing and never
returns the folder's path. It lists EVERY reason an apply is refused, not only the first, so a person fixes them in one go.

Whose it is: an apply belongs to one person through its run (another person's run is "no such run", the answer for one that never existed). It is off in the hosted version (the routes say so):
it writes a folder on the server's own disk.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from sqlalchemy import select

from ..conductor.actions import Proposal
from ..conductor.apply import ACK_CODES, LIVE, ApplyRefused, files_from_records, plan_apply
from ..conductor.checks import OUTCOMES, STALE, headline
from ..conductor.loop_check import changed_tests, digest_of
from ..conductor.runner import RunState, verdict
from ..conductor.suite import allowed_files
from ..db import LOCAL_USER_ID, Database, TaskApply, TaskCheck
from . import github
from .errors import BuilderError
from .repository import read_failure
from .task_runs import TaskRuns

ENDED_WELL = ("done", "stopped")  # a run that finished, or that the person stopped: both keep what was proposed
WAY_BACK = ("applied", "interrupted", "restore_failed")  # an apply that holds a way back and is not writing right now: the person may undo it or keep it
_RANKED = tuple(o for o in OUTCOMES if o != STALE)  # worst first; `stale` means the files had moved, so nothing was checked and it describes no change


def worst_outcome(outcomes: Iterable[str]) -> str:
    """The worst of the outcomes that say something about a change, or "" when none does. `stale` (nothing was checked), a model's `not_made` (nothing was compared) and anything this code did not
    write are ignored: they are not a check of the proposals."""
    present = set(outcomes)
    return next((o for o in _RANKED if o in present), "")


def apply_view(row: TaskApply) -> dict[str, Any]:
    """An apply as a page reads it: its status, the files it holds (path, new, lines added and removed) and what to do next. Never a fingerprint and never a path of the folder. A record of files
    that is damaged shows none rather than crashing a page."""
    try:
        files = [{"path": f.path, "new": f.new, "added": f.added, "removed": f.removed} for f in files_from_records(row.files)]
    except ValueError:
        files = []
    return {
        "id": row.id, "status": row.status, "live": row.status in LIVE, "created_at": row.created_at, "updated_at": row.updated_at, "files": files, "error": row.error,
        "can_undo": row.status in WAY_BACK, "can_keep": row.status in WAY_BACK,
    }


def _status_reason(status: str) -> str:
    return f"This run is {status}, and a change can only be applied from a run that finished or that you stopped."


def _live_reason(status: str) -> str:
    if status == "applying":
        return "An apply of this change is writing right now. Wait for it to end."
    if status == "applied":
        return "This change is already applied to your folder. Undo it, or choose Keep this change, before applying again."
    return "An earlier apply of this change did not end cleanly and still holds its backup. Restore the originals, or choose Keep this change, before applying again."


class TaskApplies:
    def __init__(self, db: Database, runs: TaskRuns, root: Path) -> None:
        self.db = db
        self.runs = runs
        self.root = Path(root)  # where the backup of each apply is kept: a folder per apply, named by the apply's id, never by anything in the project

    # ---- what would happen ------------------------------------------------------------------------------------------

    def _checks(self, s, run_id: str) -> list[TaskCheck]:
        return list(s.execute(select(TaskCheck).where(TaskCheck.run_id == run_id).order_by(TaskCheck.created_at.desc(), TaskCheck.id.desc())).scalars().all())

    def _latest(self, s, run_id: str) -> TaskApply | None:
        return s.execute(select(TaskApply).where(TaskApply.run_id == run_id).order_by(TaskApply.created_at.desc(), TaskApply.id.desc()).limit(1)).scalars().first()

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

    def preview(self, rid: str, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """What applying this run's change would do, as of now: every reason it cannot be applied (empty when it can), the files, the fingerprint of exactly this change (the confirmation names
        it), what the checks found about these proposals, which test files the change touches, and the latest apply. Reads the folder each time; asks no model; no path in the answer."""
        with self.db.session() as s:
            row = self.runs._row(s, rid, user)
            manual = self._checks(s, row.id)
            latest = self._latest(s, row.id)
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
        if local:
            try:
                plan, _markdown, folder = self.runs._ready(row)  # the plan is still approved under the same approval, and the folder is still the plan's repository
            except BuilderError as exc:
                reasons.append(str(exc))
            else:
                if proposals:
                    try:
                        plan_apply(folder, proposals, allowed_files(plan)[0])
                    except ApplyRefused as exc:
                        reasons.extend(exc.problems)
                    except OSError as exc:  # a folder that cannot be read is a reason, never a crash of a page that only reads
                        reasons.append(read_failure(exc))
        digest = digest_of(proposals) if proposals else ""
        return {
            "run_id": row.id, "allowed": not reasons, "reasons": reasons,
            "files": [{"path": p.path, "new": p.new, "added": p.added, "removed": p.removed} for p in sorted(proposals, key=lambda p: p.path)],
            "run_status": row.status, "verdict": verdict(row.outcome, state), "digest": digest,
            "check": self._check_of(manual, state, digest) if digest else None,
            "changed_tests": changed_tests(proposals), "apply": applied, "local": local,
        }
