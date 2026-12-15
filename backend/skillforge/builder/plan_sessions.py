"""Kept Task Plans (slice AN, docs/plan-approval.md): a plan is kept as it was made, a person answers its questions and decides on its assumptions, and approves it.

The bookkeeping is the same shape as the other kept runs (`scans.py`): a row, one place that finds a row for a person, and a revision that every save and every approval
has to name, so a person can only approve what was on their screen and a second window cannot silently overwrite the first. What is DECIDED is all in
`conductor/approval.py`: what counts as an answer, what stops an approval, the fingerprint and the text. No model is asked anything here.

A kept plan is the request and the plan, never a file's contents and never the repository's folder (only its name). An approved plan is locked until it is reopened, and
reopening is recorded. Another person's plan is "no such plan", the very answer for one that never existed.
"""

from __future__ import annotations

import re
import threading
import uuid
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select, update

from ..conductor import TaskPlan, process
from ..conductor.approval import Answers, ApprovalError, answered_pairs, blocked_message, carry, earlier_pairs, fingerprint, missing, read_answers, render_approved, unanswered
from ..db import LOCAL_USER_ID, Database, PlanSession, now_text
from .errors import ApprovalBlocked, BadRequest, SessionNotFound, WrongState
from .limits import LimitReached

MAX_KEPT = 200  # plans a person may keep; deleting one makes room
MAX_EVENTS = 200  # the log keeps the newest of these
TASK_SHOWN = 200  # characters of a request the list shows
_ID = re.compile(r"^[0-9a-f]{32}\Z")
_KEEP = threading.Lock()  # one check-then-add at a time, so two plans made together cannot both take the last place
READ_TIME_ONLY = frozenset({"markdown", "stop_cover", "phases_note"})  # in the dict `plan_task` returns, worked out each time a plan is read: never kept, so an approval's fingerprint (over the kept plan) cannot depend on them

CHANGED = "This plan was changed in another window. Reload it to see where it stands."
UNREADABLE = "This plan was made by an older version of the app and cannot be shown. Delete it and make the plan again."


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _plan_of(row: PlanSession) -> TaskPlan:
    try:
        return TaskPlan.model_validate(row.plan)
    except ValidationError as exc:
        raise BadRequest(UNREADABLE) from exc


def _events(old: list, what: str, at: str) -> list[dict[str, str]]:
    return [*old, {"at": at, "what": what}][-MAX_EVENTS:]


def _approval_view(row: PlanSession, answers: Answers) -> dict[str, Any] | None:
    """The approval as shown: when, the tier, the fingerprint, and whether the kept plan and answers still make that fingerprint (a check that ran: it fails if the
    stored record was changed by hand, or by a bug, after the approval)."""
    if not row.approval:
        return None
    a = row.approval
    return {
        "approved_at": a["approved_at"], "fingerprint": a["fingerprint"], "tier": a["tier"],
        "intact": fingerprint(row.plan, answers) == a["fingerprint"],
    }


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _carried_note(questions: int, assumptions: int) -> str:
    """What the history says about a plan made again: how many answers and decisions were carried over from the earlier plan."""
    parts = [p for p in (_plural(questions, "answer", "answers") if questions else "", _plural(assumptions, "decision", "decisions") if assumptions else "") if p]
    if not parts:
        return "Nothing was carried over from the earlier plan"
    return f"{' and '.join(parts)} {'was' if questions + assumptions == 1 else 'were'} carried over from the earlier plan"


def _carried_now(row: PlanSession, answers: Answers) -> Answers:
    """The answers and decisions that were carried over from the earlier plan and are STILL as they were carried: one the person has changed is theirs, on this plan."""
    held = (row.origin or {}).get("carried") or {}
    questions = {int(k): v for k, v in (held.get("questions") or {}).items() if answers.questions.get(int(k)) == v}
    assumptions = {int(k): v for k, v in (held.get("assumptions") or {}).items() if answers.assumptions.get(int(k)) == v}
    return Answers(questions, assumptions)


def _origin_view(row: PlanSession, kept: bool) -> dict[str, Any] | None:
    """Where a plan made again came from: the earlier plan's id, how many answers it was made from, how many answers and decisions were carried over, and whether the earlier
    plan is still kept (it can be deleted: this one stays whole). None for a plan made from the request alone."""
    if not row.origin:
        return None
    o = row.origin
    return {
        "from": o["from"], "from_kept": kept, "answers_used": o.get("answers_used", 0),
        "carried_questions": o.get("carried_questions", 0), "carried_assumptions": o.get("carried_assumptions", 0),
    }


def _view(row: PlanSession, kept: bool = False) -> dict[str, Any]:
    """The whole plan session as a page reads it. `plan` has the same fields as the answer of `POST /api/plan`, and its `markdown` holds the answers and the approval.
    `kept` says whether the plan this one was made again from is still kept."""
    plan = _plan_of(row)
    answers = Answers.from_json(row.answers)
    approval = _approval_view(row, answers)
    stops = missing(plan, answers)
    carried = _carried_now(row, answers)
    return {
        "id": row.id, "status": row.status, "created_at": row.created_at, "updated_at": row.updated_at, "rev": row.rev,
        "plan": {**row.plan, "markdown": render_approved(plan, answers, approval, carried), "stop_cover": process.stop_cover(plan.stop_triggers), "phases_note": process.PHASES_NOTE},
        "questions": [
            {"index": i, "question": g.question, "why": g.why, "blocking": g.blocking, "source": g.source, "answer": answers.questions.get(i), "carried": i in carried.questions}
            for i, g in enumerate(plan.reading.gaps)
        ],
        "assumptions": [
            {"index": i, "text": x.text, "why": x.why, "decision": answers.assumptions.get(i), "carried": i in carried.assumptions}
            for i, x in enumerate(plan.reading.assumptions)
        ],
        "missing": stops, "unanswered": unanswered(plan, answers), "can_approve": row.status == "open" and not stops,
        "approval": approval, "events": row.events, "origin": _origin_view(row, kept),
    }


def _summary(row: PlanSession, kept_ids: frozenset[str] = frozenset()) -> dict[str, Any]:
    """What the list shows: enough to tell the plans apart and see where each stands, without the plan."""
    head = {
        "id": row.id, "status": row.status, "created_at": row.created_at, "updated_at": row.updated_at, "approved_at": row.approved_at,
        "task": _cut(row.task, TASK_SHOWN), "repo": row.repo_name, "mode": row.mode,
        "origin": (lambda o: {"from": o["from"], "from_kept": o["from"] in kept_ids} if o else None)(row.origin),
    }
    try:
        plan = _plan_of(row)
    except BadRequest:
        return {**head, "readable": False}
    answers = Answers.from_json(row.answers)
    gaps, held = plan.reading.gaps, plan.reading.assumptions
    return {
        **head, "readable": True, "tier": plan.tier.tier, "tier_name": process.TIER_NAMES[plan.tier.tier],
        "questions": {
            "total": len(gaps), "blocking": sum(1 for g in gaps if g.blocking), "answered": sum(1 for i in answers.questions if i < len(gaps)),
            "blocking_answered": sum(1 for i, g in enumerate(gaps) if g.blocking and i in answers.questions),
        },
        "assumptions": {"total": len(held), "decided": sum(1 for i in answers.assumptions if i < len(held))},
    }


@dataclass(frozen=True)
class ReplanSource:
    """What a plan made again starts from: the earlier plan's request (never changed), the name of its repository, the plan itself with its answers (for carrying over), and the
    (question, answer) pairs the new reading is made from."""

    id: str
    task: str
    repo_name: str
    plan: TaskPlan
    answers: Answers
    pairs: list[tuple[str, str]]


class PlanSessions:
    def __init__(self, db: Database) -> None:
        self.db = db

    def _parent_kept(self, s, row: PlanSession) -> bool:
        """Whether the plan a plan was made again from is still kept, and still this person's."""
        if not row.origin:
            return False
        found = s.execute(select(func.count()).select_from(PlanSession).where(PlanSession.id == row.origin["from"], PlanSession.user_id == row.user_id)).scalar_one()
        return found == 1

    def _row(self, s, pid: str, user: str) -> PlanSession:
        """A plan, if it is `user`'s. Someone else's is "no such plan", the very answer for one that never existed. `user` has no default here so a caller cannot forget it."""
        row = s.get(PlanSession, pid) if _ID.match(pid or "") else None
        if row is None or row.user_id != user:
            raise SessionNotFound("There is no such plan.")
        return row

    def _room(self, s, user: str) -> None:
        kept = s.execute(select(func.count()).select_from(PlanSession).where(PlanSession.user_id == user)).scalar_one()
        if kept >= MAX_KEPT:
            raise LimitReached("plans", f"You have {kept} kept plans, the most that are kept. Delete some you no longer need, then make the plan again.")

    def check_room(self, user: str = LOCAL_USER_ID) -> None:
        """Refuse before a plan is made (which can ask a model) when it could not be kept."""
        with self.db.session() as s:
            self._room(s, user)

    def replan_source(self, pid: str, user: str = LOCAL_USER_ID) -> ReplanSource:
        """What a plan made again from `pid` starts from. Somebody else's plan is "no such plan"; a plan with no saved answer has nothing to plan again from."""
        with self.db.session() as s:
            row = self._row(s, pid, user)
            plan = _plan_of(row)
            answers = Answers.from_json(row.answers)
            if not answered_pairs(plan, answers):  # at least one answer to THIS plan's own questions: the answers it was made from are not new
                raise BadRequest("Answer at least one question first: there is nothing to plan again from.")
            return ReplanSource(id=row.id, task=row.task, repo_name=row.repo_name, plan=plan, answers=answers, pairs=earlier_pairs(plan, answers))

    def _approved(self, pid: str, user: str, not_approved: str, changed: str, *, cover: bool = True) -> tuple[TaskPlan, str, dict[str, Any]]:
        """The plan, its approved Markdown (with the answers and the approval) and the approval, only for an APPROVED plan whose record is still INTACT: a plan that is not approved has
        nothing a person has agreed to, and a record that no longer makes its fingerprint cannot be trusted. The two sentences say what could not be done, for whoever asked."""
        with self.db.session() as s:
            row = self._row(s, pid, user)
            plan = _plan_of(row)
            if row.status != "approved":
                raise WrongState(not_approved)
            answers = Answers.from_json(row.answers)
            approval = _approval_view(row, answers)
            if approval is None or not approval["intact"]:
                raise BadRequest(changed)
            return plan, render_approved(plan, answers, approval, _carried_now(row, answers), cover=cover), approval

    def suite_source(self, pid: str, user: str = LOCAL_USER_ID) -> tuple[TaskPlan, str, dict[str, Any]]:
        """What a suite is made from (slice AP): an approved plan whose record is intact (see `_approved`)."""
        return self._approved(
            pid, user, "Approve the plan first: a suite is made from a plan a person approved.",
            "This plan's record changed after it was approved (it no longer makes the fingerprint that was approved), so no suite is made from it. Make the plan again.",
        )

    def run_source(self, pid: str, user: str = LOCAL_USER_ID) -> tuple[TaskPlan, str, dict[str, Any]]:
        """What a run is made from (slice AS): an approved plan whose record is intact, checked again at every start, resume and retry, so reopening a plan stops a run that waits for it."""
        return self._approved(
            pid, user, "Approve the plan first: a run only goes on while the plan is approved (it may have been reopened).",
            "This plan's record changed after it was approved (it no longer makes the fingerprint that was approved), so it cannot be run. Make the plan again.",
            cover=False,  # the run's model is shown the plan cut at PLAN_CHARS, and has no use for the table about what a Claude Code suite does (slice BZ)
        )

    def keep(self, plan: dict[str, Any], user: str = LOCAL_USER_ID, source: ReplanSource | None = None) -> dict[str, Any]:
        """Keep a plan as `plan_task` made it (its Markdown is left out: it is written again whenever the plan is read, with the answers). With `source`, the plan was made again
        from that earlier plan's answers: it starts with the answers and decisions the new reading asks word for word again, and says where it came from."""
        stored = {k: v for k, v in plan.items() if k not in READ_TIME_ONLY}
        made = TaskPlan.model_validate(stored)  # what is kept can be read again
        pid, stamp = uuid.uuid4().hex, now_text()
        answers, origin, event = Answers({}, {}), None, {"at": stamp, "what": "made"}
        if source is not None:
            answers, carried_questions, carried_assumptions = carry(source.plan, source.answers, made)
            origin = {
                "from": source.id, "answers_used": len(made.earlier), "carried_questions": carried_questions, "carried_assumptions": carried_assumptions,
                "carried": answers.as_json(),  # what was carried, so it can be shown as carried for as long as the person has not changed it
            }
            event = {"at": stamp, "what": "made again", "note": _carried_note(carried_questions, carried_assumptions)}
        with _KEEP, self.db.session() as s:
            self._room(s, user)
            row = PlanSession(
                id=pid, created_at=stamp, updated_at=stamp, status="open", task=stored["prompt"], repo_name=stored.get("repo") or "", mode=stored["mode"],
                plan=stored, answers=answers.as_json(), rev=0, approved_at=None, approval=None, events=[event], origin=origin, user_id=user,
            )
            s.add(row)
            return _view(row, source is not None)

    def get(self, pid: str, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        with self.db.session() as s:
            row = self._row(s, pid, user)
            return _view(row, self._parent_kept(s, row))

    def list(self, user: str = LOCAL_USER_ID) -> list[dict[str, Any]]:
        """Every plan this person keeps, newest first. Never fewer than are kept: a person at the most is told to delete some, so each must be on the list they delete from."""
        query = select(PlanSession).where(PlanSession.user_id == user).order_by(PlanSession.created_at.desc(), PlanSession.id.desc()).limit(MAX_KEPT)
        with self.db.session() as s:
            rows = s.execute(query).scalars().all()
            kept = frozenset(r.id for r in rows)  # every plan the person keeps is in `rows` (at most MAX_KEPT): so "is the earlier plan still kept" needs no more queries
            return [_summary(r, kept) for r in rows]

    def save_answers(self, pid: str, rev: int, questions: dict[str, Any], assumptions: dict[str, Any], user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """Replace the answers and decisions with these (a blank one is none). `rev` is the state the person was looking at; the same answers again change nothing."""
        with self.db.session() as s:
            row = self._row(s, pid, user)
            plan = _plan_of(row)
            if row.status == "approved":
                raise WrongState("This plan is approved, so its answers are locked. Reopen it to change them.")
            if rev != row.rev:
                raise WrongState(CHANGED)
            try:
                new = read_answers(plan, questions, assumptions)
            except ApprovalError as exc:
                raise BadRequest(str(exc)) from exc
            if new.as_json() == row.answers:
                return _view(row, self._parent_kept(s, row))
            stamp = now_text()
            claimed = s.execute(
                update(PlanSession).where(PlanSession.id == pid, PlanSession.rev == rev, PlanSession.status == "open")
                .values(answers=new.as_json(), rev=rev + 1, updated_at=stamp, events=_events(row.events, "answers saved", stamp))
            ).rowcount == 1
            if not claimed:
                raise WrongState(CHANGED)
            s.refresh(row)
            return _view(row, self._parent_kept(s, row))

    def approve(self, pid: str, rev: int, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """Approve exactly the state `rev` names, if code's checklist is met: every blocking question answered and every assumption decided."""
        with self.db.session() as s:
            row = self._row(s, pid, user)
            plan = _plan_of(row)
            if row.status == "approved":
                raise WrongState("This plan is already approved.")
            if rev != row.rev:
                raise WrongState(CHANGED)
            answers = Answers.from_json(row.answers)
            stops = missing(plan, answers)
            if stops:
                raise ApprovalBlocked(blocked_message(stops), stops)
            stamp = now_text()
            approval = {"approved_at": stamp, "fingerprint": fingerprint(row.plan, answers), "tier": plan.tier.tier, "rev": row.rev}
            claimed = s.execute(
                update(PlanSession).where(PlanSession.id == pid, PlanSession.rev == rev, PlanSession.status == "open")
                .values(status="approved", approved_at=stamp, approval=approval, updated_at=stamp, events=_events(row.events, "approved", stamp))
            ).rowcount == 1
            if not claimed:  # another request approved or changed it between the read and the write
                raise WrongState(CHANGED)
            s.refresh(row)
            return _view(row, self._parent_kept(s, row))

    def reopen(self, pid: str, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """Withdraw an approval. The answers stay and the log says it happened; nothing is lost, and the plan can be changed and approved again."""
        with self.db.session() as s:
            row = self._row(s, pid, user)
            if row.status != "approved":
                raise WrongState("This plan is not approved, so there is nothing to reopen.")
            stamp = now_text()
            claimed = s.execute(
                update(PlanSession).where(PlanSession.id == pid, PlanSession.status == "approved")
                .values(status="open", approved_at=None, approval=None, updated_at=stamp, events=_events(row.events, "reopened", stamp))
            ).rowcount == 1
            if not claimed:
                raise WrongState(CHANGED)
            s.refresh(row)
            return _view(row, self._parent_kept(s, row))

    def delete(self, pid: str, user: str = LOCAL_USER_ID) -> None:
        with self.db.session() as s:
            s.delete(self._row(s, pid, user))
