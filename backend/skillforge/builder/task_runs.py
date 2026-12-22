"""Task runs: an approved Task Plan carried out read-only, kept as a row, polled, paused for a person and resumed (slice AS, docs/runner.md).

The loop and every rule about what a model may do are in `conductor/runner.py` and `conductor/actions.py`: a model answers one action at a time, code judges each, an edit is only ever kept as a
diff. What is new here is the bookkeeping, the same shape as the behaviour scans (`scans.py`): a run is a row, so the result survives a reload and a second click cannot start a second run of the same
plan; one request thread checks (the plan is still approved and intact, the folder is still there and is the repository the plan was made for) BEFORE a pause is resumed, so a refusal reaches the person
who clicked and the run stays paused; and the background job never raises.

A run belongs to one person (another person's is "no such run"). It is off in the hosted version (the routes say so): it reads a folder on the server and spends the server's model. The folder the person
gave is kept in the row only so a paused run can find it again, and no view ever returns it.

Slice AW (docs/check-loop.md): a person may turn on **checks** when they start a run, and then the model may ask for `check_change`. What they chose is validated in their own request (consent that
test output goes to the model and that the proposed code runs unseen in the sandbox, a test command the project offers, a sandbox that is ready, packages confirmed if they are to be sent) and
KEPT in the row (`check_plan`); the job reads it back from the row every time it goes on, so a run that waited or was restarted asks for exactly what was agreed. `loop_checker.py` makes the
checker; the loop (`conductor/runner.py`) judges every request for one.
"""

from __future__ import annotations

import logging
import re
import threading
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select, update

from ..conductor import TaskPlan
from ..conductor import loop_check as lc
from ..conductor.actions import MAX_PROPOSALS, Proposal, patch_text
from ..conductor.apply import LIVE
from ..conductor.checks import TEST_CHOICES, CheckRunner
from ..conductor.install import PackageInstaller
from ..conductor.runner import (
    ANSWER_MAX, CHANGE, MAX_REFUSALS, MAX_STEPS, MODEL, NOT_RUN, READING, WARN, Ending, RunSetup, RunState, change_cap, meters, not_run_for, run_until_pause, verdict,
)
from ..conductor.suite import allowed_files
from ..db import LOCAL_USER_ID, Database, TaskApply, TaskCheck, TaskRun
from ..providers import LLMProvider, ProviderError
from .check_request import SENDS_PACKAGES, offers, request_for, sandbox_state
from .errors import BadRequest, BuilderError, SessionNotFound, WrongState
from .evals import can_try_again
from .jobs import JobRunner
from .loop_checker import CONFIRM_OUTPUT, SENDS_OUTPUT, make_checker, plan_view, read_plan
from .plan_sessions import PlanSessions
from .repository import display_name, resolve_repo, source_of
from ..plain import unexpected_error

MIN_MODEL_CAP = 10_000  # the fewest model tokens a run may be given
MAX_MODEL_CAP = 2_000_000
CAP_FACTOR = 3  # the default cap is this many times the plan's reading budget: each step sends the history again, so the model costs more than the reading does
CAP_FLOOR = 120_000  # a real run on a plan that lists 73 files cost about 8,000 tokens a call whatever little it read (the plan and the allowed list go with every call): 120,000 is about fifteen calls
LIST_MAX = 50  # runs one list shows
ALLOWED_SHOWN = 200
TASK_SHOWN = 300
_ID = re.compile(r"^[0-9a-f]{32}\Z")
_START = threading.Lock()  # one check-then-add at a time: two clicks cannot both start a run of the same plan
CLAIM = threading.Lock()  # one lock for everything that decides whether a run's change may be applied, checked or lost: an apply's claim, a check's start, Undo, Keep and Delete of the run. Two of
# them arriving together then have exactly one winner. It lives here because `task_checks` imports this module, so this module could not import it (review of slice AX: Delete did not take it)
log = logging.getLogger(__name__)

CHANGED = "This run was changed in another window. Reload it to see where it stands."
SENDS = (
    "File text leaves this computer. Every file the model asks to read (a few hundred lines at a time) is sent to your model provider, together with the approved plan and any answer you give. "
    "Names that look like keys or secrets, the folders of the tool and of installed packages, links, binary files and very large files are not read, but a secret inside a file with an ordinary name "
    "would be sent."
)
REFUSES = (
    "Files and folders outside the project folder, and anything reached through a link or a junction.",
    "Names that look like keys or secrets (.env, *.pem, *.key, id_rsa, credentials and secrets data files) and the folders .git, node_modules, .venv and similar.",
    "Binary files, files that are not UTF-8 text, files over 1,000,000 bytes, and files with more than one name on disk (a hard link may be a file from outside the folder).",
    "An edit to any file that the plan's allowed list does not name exactly (the list the plan's rules show).",
)


def _stamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")  # to the microsecond, so two runs started together still sort in the order they started


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def default_cap(reading_budget: int) -> int:
    """The model-token cap a run gets when the person sets none: a guess, shown before a run starts and measured on real runs (docs/runner.md)."""
    return max(CAP_FLOOR, min(MAX_MODEL_CAP, CAP_FACTOR * reading_budget))


def _setup_for_meters(row: TaskRun) -> RunSetup:
    return RunSetup(root=Path("."), plan_markdown="", allowed=(), reading_budget=row.reading_budget, max_model_tokens=row.max_model_tokens, max_changed_lines=change_cap(row.tier, row.max_changed_lines))


def run_view(row: TaskRun, *, full: bool = True) -> dict[str, Any]:
    """A run as a page reads it. Never the folder's path and never a file's text (only the model's own proposals, as diffs, and the start of each step's result). The one project text it may hold
    is what a check showed the model: the cleaned, clipped tail of a failing run's output, in `checks.items[*].shown` (a page shows it as plain text)."""
    state = RunState.from_json(row.state)
    try:
        chosen = read_plan(row.check_plan)
    except ValueError:  # a damaged record: the run fails in words when it goes on, and the view does not pretend to show a plan it could not read
        chosen = None
    view: dict[str, Any] = {
        "id": row.id, "plan_id": row.plan_id, "status": row.status, "outcome": row.outcome, "verdict": verdict(row.outcome, state), "rev": row.rev, "repo": row.repo_name,
        "task": _cut(row.task, TASK_SHOWN if not full else 2000), "tier": row.tier, "created_at": row.created_at, "updated_at": row.updated_at,
        "meters": meters(_setup_for_meters(row), state), "pause": row.pause, "error": row.error, "retryable": row.retryable, "summary": state.summary,
        "proposed": len(state.proposals), "step_count": len(state.steps), "stopping": bool(row.stop_requested and row.status == "working"),
        "check_plan": plan_view(chosen) if chosen is not None else None,
    }
    if full:
        view["steps"] = [{k: v for k, v in step.items() if k != "key"} for step in state.steps]
        view["proposals"] = [{k: v for k, v in state.proposals[path].items() if k not in ("text", "base")} for path in sorted(state.proposals)]  # the proposed text stays in the row: it can be big
        view["answers"] = state.answers
        view["refusals"] = state.refusals
        made = sum(1 for c in state.checks if c["outcome"] != lc.NOT_MADE)  # a check that could not be made ran nothing, so it does not change what "did not run" says
        view["checks"] = {"made": made, "used": len(state.checks), "max": lc.MAX_CHECKS, "items": state.checks}  # `used` counts toward the limit, `made` is what actually ran
        view["not_run"] = list(not_run_for(made))
        view["limits"] = {"max_steps": MAX_STEPS, "max_refusals": MAX_REFUSALS, "max_proposals": MAX_PROPOSALS, "warn_percent": int(WARN * 100)}
    return view


class TaskRuns:
    def __init__(
        self, db: Database, runner: JobRunner, provider_for: Callable[[str], LLMProvider], plans: PlanSessions, check_runner: CheckRunner | None = None,
        installer: PackageInstaller | None = None, work_root: Path | None = None,
    ) -> None:
        self.db = db
        self.runner = runner
        self.provider_for = provider_for  # the model for a person's run, by their id (ModelAccess.provider_for)
        self.plans = plans
        # Slice AW: what a run needs to check its own change. With none of them, checks cannot be turned on and Start says so in words.
        self.check_runner = check_runner  # the sandbox: the real one, or a scripted one in a test
        self.installer = installer  # the project's packages (slice AV)
        self.work_root = Path(work_root) if work_root is not None else None  # where a check's throwaway copy is made, named by the run and the check's number

    # ---- what would run ---------------------------------------------------------------------------------------------

    def preview(self, plan_id: str, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """What a run of this plan would use and what it would send, before anything is sent. No model is asked and no folder is read."""
        plan, _, _ = self.plans.run_source(plan_id, user=user)
        allowed, left_out = allowed_files(plan)
        budget = plan.token_plan.budget
        return {
            "plan_id": plan_id, "repo": plan.repo, "tier": plan.tier.tier, "reading_budget": budget, "max_model_tokens": default_cap(budget), "max_changed_lines": change_cap(plan.tier.tier),
            "allowed": allowed[:ALLOWED_SHOWN], "allowed_count": len(allowed), "left_out": left_out,
            "limits": {"min_model_tokens": MIN_MODEL_CAP, "max_model_tokens": MAX_MODEL_CAP, "max_steps": MAX_STEPS, "max_refusals": MAX_REFUSALS, "max_proposals": MAX_PROPOSALS, "warn_percent": int(WARN * 100)},
            "sends": SENDS, "refuses": list(REFUSES), "not_run": list(NOT_RUN),
        }

    # ---- runs -------------------------------------------------------------------------------------------------------

    def _row(self, s, rid: str, user: str | None) -> TaskRun:
        """A run, if it is `user`'s. Someone else's is "no such run", the very answer for one that never existed. `user` has no default so a caller cannot forget it; only the
        background job passes None (it acts for the run's own owner)."""
        row = s.get(TaskRun, rid) if _ID.match(rid or "") else None
        if row is None or (user is not None and row.user_id != user):
            raise SessionNotFound("There is no such run.")
        return row

    def _folder(self, repo_ref: str, plan: TaskPlan) -> Path:
        """The folder a run reads, found again from what the person gave: it must still be there and still be the repository the plan was made for."""
        found = resolve_repo(repo_ref)  # a folder that moved is a BadRequest in words; a link not used for a while is downloaded again
        given = display_name(source_of(found))
        if given != plan.repo:
            raise BadRequest(f'This plan was made for "{plan.repo}", not "{given}". Put the repository back, or make a new plan.')
        return found.folder

    def _ready(self, row: TaskRun) -> tuple[TaskPlan, str, Path]:
        """Everything a run needs before it goes on: its plan is still approved and intact, and its folder is still there. Raised in the caller's own request, so a refusal reaches them."""
        try:
            plan, markdown, approval = self.plans.run_source(row.plan_id, user=row.user_id)
        except SessionNotFound as exc:
            raise WrongState("The plan this run was made from has been deleted, so the run cannot go on.") from exc
        if approval["fingerprint"] != row.plan_fingerprint:  # approved, but not the approval this run began under (found by the independent review): reopening and approving again must not let it go on
            raise WrongState("The plan was approved again after this run started (its approval is a different one), so this run cannot go on. Stop it and start a new run.")
        return plan, markdown, self._folder(row.repo_ref, plan)

    def _state_of(self, row: TaskRun) -> RunState:
        """The saved state to go on from. A damaged record is not read as an empty one: a run that began again from nothing, with both meters at zero, would be a different run in the same row."""
        try:
            return RunState.parse(row.state)
        except ValueError as exc:
            raise WrongState("The saved record of this run is damaged, so it cannot go on from where it was. Stop it or delete it, and start a new run.") from exc

    def _given(self, plan: TaskPlan, repo: str):
        """The folder (or public GitHub link) a person gave for this plan, found, and checked to be the repository the plan was made for. `start` and `check_options` ask the same question the
        same way: a bad path is a BadRequest in words, and a link is downloaded here, before any model is asked."""
        if not plan.repo:
            raise BadRequest("This plan was made without a repository, so there is nothing to run it on. Make a plan with the repository.")
        text = repo.strip() if isinstance(repo, str) else ""
        if not text:
            raise BadRequest("Give the folder (or the public GitHub link) the plan was made for.")
        found = resolve_repo(text)
        given = display_name(source_of(found))
        if given != plan.repo:
            raise BadRequest(f'This plan was made for "{plan.repo}", not "{given}". Give the same repository, or make a new plan.')
        return found

    def check_options(self, plan_id: str, repo: str, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """What a person may choose about checks before they start a run, and what turning them on would send: whether the sandbox is ready, the test commands the project offers (with what an
        install of their packages would do), the sentences about what leaves the computer, and the limits. The repository must be the plan's, exactly as for `start`. No model is asked and no
        container is used, and the folder's path is not in the answer; the one use of the network is the download of a public GitHub link, which `start` makes too."""
        plan, _, _ = self.plans.run_source(plan_id, user=user)
        found = self._given(plan, repo)
        offered, not_offered = offers(self.installer, found.folder) if self.installer is not None else ([], [])
        return {
            "sandbox": sandbox_state(self.check_runner), "tests": offered, "not_offered": not_offered, "sends_output": SENDS_OUTPUT, "sends_packages": SENDS_PACKAGES,
            "limits": {"max_checks": lc.MAX_CHECKS, "output_chars": lc.OUTPUT_TO_MODEL, "answer_chars": lc.ANSWER_MAX},
        }

    def _check_plan(self, checks: Any, root: Path) -> dict[str, Any] | None:
        """What the person chose for checks, validated, as the row keeps it; `None` when they did not turn checks on. Every refusal is in words and makes no row: the consent (output goes to the
        model, the proposed code runs unseen in the sandbox) is asked FIRST, then the test command, then whether the sandbox is ready, then what `check_request.request_for` decides for the
        folder and the packages (the one place the manual check asks the same). The consent is kept in the record, so a row without it is damaged and never runs."""
        if checks is None:
            return None
        if not isinstance(checks, dict):
            raise BadRequest("The choice about checks was not understood.")
        if checks.get("confirm_test_output_sent") is not True:
            raise BadRequest(CONFIRM_OUTPUT)
        if self.check_runner is None or self.installer is None or self.work_root is None:  # after the consent, as the docstring says (slice BB task 3): the same order as a sandbox that is down
            raise BadRequest("This server has no sandbox to check a change in, so checks cannot be turned on.")
        tests, folder, install, confirm = checks.get("tests", "none"), checks.get("folder", ""), checks.get("install", False), checks.get("confirm_packages_sent", False)
        if not isinstance(tests, str) or tests not in TEST_CHOICES:
            raise BadRequest(f"That is not one of the test commands the check knows: {', '.join(TEST_CHOICES)}.")
        if not isinstance(folder, str):
            raise BadRequest("The folder the tests start in must be text.")
        if not isinstance(install, bool) or not isinstance(confirm, bool):
            raise BadRequest("Whether to install the packages, and whether you confirm that their names are sent, must each be true or false.")
        state = sandbox_state(self.check_runner)
        if not state["available"]:
            raise BadRequest(f"Checks need the sandbox, and it is not ready: {state['reason']}")
        request = request_for(self.installer, root, tests, folder, install, confirm)
        return {"tests": tests, **request, "output_confirmed": True}

    def start(
        self, plan_id: str, repo: str, *, max_model_tokens: int | None = None, confirm_contents_sent: bool = False, checks: dict[str, Any] | None = None, user: str = LOCAL_USER_ID,
    ) -> dict[str, Any]:
        """Make the run and hand it to the background. Every refusal is raised here, in the person's own request, and makes no row. `checks` is what the person chose about letting the model
        check its own change: `{"tests", "folder", "install", "confirm_packages_sent", "confirm_test_output_sent"}`, or `None` (the run is what it always was)."""
        if confirm_contents_sent is not True:
            raise BadRequest("Confirm that the contents of the files the model reads will be sent to your model provider. Nothing is sent until you do.")
        plan, _, approval = self.plans.run_source(plan_id, user=user)
        found = self._given(plan, repo)
        budget = plan.token_plan.budget
        if max_model_tokens is None:
            cap = default_cap(budget)
        elif isinstance(max_model_tokens, int) and not isinstance(max_model_tokens, bool) and MIN_MODEL_CAP <= max_model_tokens <= MAX_MODEL_CAP:
            cap = max_model_tokens
        else:
            raise BadRequest(f"The model-token limit must be a whole number of tokens between {MIN_MODEL_CAP:,} and {MAX_MODEL_CAP:,}.")
        check_plan = self._check_plan(checks, found.folder)
        rid, stamp = uuid.uuid4().hex, _stamp()
        with _START, self.db.session() as s:
            going = s.execute(  # this person's own run of this plan: a second click gets that run, not another
                select(TaskRun).where(TaskRun.plan_id == plan_id, TaskRun.user_id == user, TaskRun.status.in_(("working", "paused"))).order_by(TaskRun.created_at.desc())
            ).scalars().first()
            if going is not None:
                if going.plan_fingerprint != approval["fingerprint"]:  # waiting under an approval that was withdrawn: it is not this approval's run, and it cannot be handed out as one
                    raise WrongState("A run of this plan is still waiting under an earlier approval of it. Stop it (or delete it), then start again.")
                return run_view(going)
            s.add(TaskRun(
                id=rid, created_at=stamp, updated_at=stamp, user_id=user, plan_id=plan_id, plan_fingerprint=approval["fingerprint"], tier=plan.tier.tier, task=plan.prompt,
                repo_name=plan.repo, repo_ref=source_of(found), status="working", outcome="", rev=0, reading_budget=budget, max_model_tokens=cap, max_changed_lines=change_cap(plan.tier.tier), state=RunState().as_json(),
                pause=None, error="", retryable=False, check_plan=check_plan,
            ))
        self.runner.submit(self._execute, rid)
        return self.get(rid, user)

    def get(self, rid: str, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        with self.db.session() as s:
            return run_view(self._row(s, rid, user))

    def list(self, plan_id: str | None = None, user: str = LOCAL_USER_ID) -> list[dict[str, Any]]:
        """This person's runs, newest first, each without its steps and diffs. With `plan_id`, the runs of that plan."""
        query = select(TaskRun).where(TaskRun.user_id == user).order_by(TaskRun.created_at.desc(), TaskRun.id.desc()).limit(LIST_MAX)
        if plan_id is not None:
            query = query.where(TaskRun.plan_id == plan_id)
        with self.db.session() as s:
            return [run_view(r, full=False) for r in s.execute(query).scalars().all()]

    def patch(self, rid: str, user: str = LOCAL_USER_ID) -> str:
        """Every proposed edit as one patch file. Nothing is applied by this: the person (or `git apply`) does that."""
        with self.db.session() as s:
            state = RunState.from_json(self._row(s, rid, user).state)
        if not state.proposals:
            raise BadRequest("This run proposed no edit, so there is no patch.")
        return patch_text(Proposal(**p) for p in state.proposals.values())

    def delete(self, rid: str, user: str = LOCAL_USER_ID) -> None:
        with CLAIM, self.db.session() as s:  # the same lock as an apply's claim: an apply that lands between these looks and the delete would write the folder and lose its record
            row = self._row(s, rid, user)
            if row.status == "working":
                raise WrongState("This run is still going. Stop it first, or wait for it to pause or end, then delete it.")
            if s.execute(select(func.count()).select_from(TaskCheck).where(TaskCheck.run_id == rid, TaskCheck.status == "working")).scalar_one():
                raise WrongState("A check of this run's change is still going. Wait for it to finish, then delete the run (the check goes with it).")
            if s.execute(select(func.count()).select_from(TaskApply).where(TaskApply.run_id == rid, TaskApply.status.in_(LIVE))).scalar_one():
                # deleting the run would delete the record that knows where the originals are: the person would be left with a changed folder and no way back
                raise WrongState("This run's change is applied to your folder, or an apply of it did not end cleanly. Undo it, or choose Keep this change, first, then delete the run.")
            s.delete(row)

    # ---- what a person can do to a run that waits --------------------------------------------------------------------

    def _waiting(self, rid: str, rev: int, user: str, kind: str | None) -> TaskRun:
        """The run, if it is waiting for exactly this kind of answer and the person saw its current state. `kind` None: either kind (a person may stop a run at any pause)."""
        with self.db.session() as s:
            row = self._row(s, rid, user)
        if row.status != "paused" or not row.pause:
            raise WrongState("This run is not waiting for you.")
        if kind is not None and row.pause.get("kind") != kind:
            raise WrongState("This run is waiting for a question to be answered." if row.pause.get("kind") == "question" else "This run is waiting for a decision about its budget.")
        if rev != row.rev:
            raise WrongState(CHANGED)
        return row

    def _resume(self, rid: str, rev: int, state: RunState, user: str, stamp: str) -> None:
        """Hand the run back to the background: only if it is still the state the person saw, so a double click starts one step and not two."""
        with self.db.session() as s:
            claimed = s.execute(
                update(TaskRun).where(TaskRun.id == rid, TaskRun.rev == rev, TaskRun.status == "paused", TaskRun.user_id == user)
                .values(status="working", outcome="", state=state.as_json(), pause=None, error="", retryable=False, rev=rev + 1, updated_at=stamp)
            ).rowcount == 1
        if not claimed:
            raise WrongState(CHANGED)
        self.runner.submit(self._execute, rid)

    def answer(self, rid: str, rev: int, text: str, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """Answer the model's question, in the person's own words (kept word for word), and let the run go on."""
        words = text.strip() if isinstance(text, str) else ""
        if not words:
            raise BadRequest("Write your answer first.")
        if len(words) > ANSWER_MAX:
            raise BadRequest(f"An answer may be at most {ANSWER_MAX:,} characters.")
        row = self._waiting(rid, rev, user, "question")
        self._ready(row)
        stamp = _stamp()
        state = self._state_of(row)
        state.answers.append({"at": stamp, "question": str((row.pause or {}).get("text", "")), "answer": words})
        state.pending_answer = words
        self._resume(rid, rev, state, user, stamp)
        return self.get(rid, user)

    def proceed(self, rid: str, rev: int, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """Let a run that is 80% through a budget go on, up to the limit. That budget does not pause the run again."""
        row = self._waiting(rid, rev, user, "budget")
        self._ready(row)
        state = self._state_of(row)
        meter = str((row.pause or {}).get("meter", ""))
        if meter in (READING, MODEL, CHANGE) and meter not in state.acked:
            state.acked.append(meter)
        self._resume(rid, rev, state, user, _stamp())
        return self.get(rid, user)

    def stop(self, rid: str, rev: int, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """End a run that waits, or ask one that is WORKING to stop: it ends at the next step boundary (at most one model call later) and nothing the model last asked for is carried out.
        What it proposed so far is kept. Asking twice changes nothing."""
        with self.db.session() as s:
            status = self._row(s, rid, user).status
        if status == "working":
            with self.db.session() as s:
                asked = s.execute(
                    update(TaskRun).where(TaskRun.id == rid, TaskRun.status == "working", TaskRun.user_id == user).values(stop_requested=True, updated_at=_stamp())
                ).rowcount == 1
            if asked:
                return self.get(rid, user)
            with self.db.session() as s:  # the run changed under us (it paused or ended between the look and the update): look again and stop it the way its new state needs (found by the review)
                status = self._row(s, rid, user).status
        if status != "paused":
            raise WrongState("This run is not going or waiting, so there is nothing to stop.")
        self._waiting(rid, rev, user, None)
        with self.db.session() as s:
            claimed = s.execute(
                update(TaskRun).where(TaskRun.id == rid, TaskRun.rev == rev, TaskRun.status == "paused", TaskRun.user_id == user)
                .values(status="stopped", outcome="stopped_by_person", pause=None, rev=rev + 1, updated_at=_stamp())
            ).rowcount == 1
        if not claimed:
            raise WrongState(CHANGED)
        return self.get(rid, user)

    def retry(self, rid: str, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """Go on from the saved steps after the model could not be asked or the server stopped. The steps already taken are not asked for again."""
        with self.db.session() as s:
            row = self._row(s, rid, user)
        if row.status != "failed":
            raise WrongState("Only a run that failed can be tried again.")
        self._ready(row)
        self._state_of(row)
        with _START, self.db.session() as s:  # the same lock as start(): a retry is a run too, and one plan has one live run at a time
            other = s.execute(
                select(TaskRun).where(TaskRun.plan_id == row.plan_id, TaskRun.user_id == user, TaskRun.id != rid, TaskRun.status.in_(("working", "paused")))
            ).scalars().first()
            if other is not None:
                raise WrongState("Another run of this plan is already going or waiting for you. Finish or stop it first.")
            claimed = s.execute(
                update(TaskRun).where(TaskRun.id == rid, TaskRun.status == "failed", TaskRun.user_id == user)
                .values(status="working", outcome="", error="", retryable=False, rev=TaskRun.rev + 1, updated_at=_stamp(), stop_requested=False)
            ).rowcount == 1
        if not claimed:
            raise WrongState("Only a run that failed can be tried again.")
        self.runner.submit(self._execute, rid)
        return self.get(rid, user)

    # ---- the background run ----------------------------------------------------------------------------------------

    def _save(self, rid: str, state: RunState) -> None:
        with self.db.session() as s:
            s.execute(update(TaskRun).where(TaskRun.id == rid).values(state=state.as_json(), updated_at=_stamp()))

    def _stop_requested(self, rid: str) -> bool:
        """Whether a person asked this run to stop. The loop asks between steps, so a stop is seen within one model call."""
        with self.db.session() as s:
            return bool(s.execute(select(TaskRun.stop_requested).where(TaskRun.id == rid)).scalar_one_or_none())

    def _settle(self, rid: str, state: RunState, ending: Ending) -> None:
        status = {"paused": "paused", "finished": "done", "stopped": "stopped"}[ending.status]
        values: dict[str, Any] = {
            "status": status, "outcome": ending.outcome, "state": state.as_json(), "pause": ending.pause, "error": "", "retryable": False, "updated_at": _stamp(), "stop_requested": False,
        }
        with self.db.session() as s:
            if status == "paused":
                # ONE statement that pauses the run only if no stop has been asked: a stop that lands between a separate look and a separate update would be lost (found by the review).
                pausing = {**values, "rev": TaskRun.rev + 1}  # a new pause is a new state for the person to have seen
                if s.execute(update(TaskRun).where(TaskRun.id == rid, TaskRun.stop_requested.is_(False)).values(**pausing)).rowcount == 1:
                    return
                # a stop was asked, so it wins: the person asked for the run to end, not to wait
                values.update(status="stopped", outcome="stopped_by_person", pause=None)
            s.execute(update(TaskRun).where(TaskRun.id == rid).values(**values))

    def _fail(self, rid: str, message: str, retryable: bool) -> None:
        with self.db.session() as s:
            s.execute(
                update(TaskRun).where(TaskRun.id == rid).values(status="failed", outcome="failed", pause=None, error=message, retryable=retryable, updated_at=_stamp(), stop_requested=False)
            )

    def _execute(self, rid: str) -> None:
        """Run from the saved state until the next pause or the end, and record how it ended. Never raises: a thread pool would swallow it."""
        try:
            with self.db.session() as s:
                row = self._row(s, rid, None)  # a background job acts for the run's own owner
            plan, markdown, root = self._ready(row)
            allowed, _ = allowed_files(plan)
            setup = RunSetup(
                root=root, plan_markdown=markdown, allowed=tuple(allowed), reading_budget=row.reading_budget, max_model_tokens=row.max_model_tokens,
                max_changed_lines=change_cap(row.tier, row.max_changed_lines),
            )
            try:
                state = RunState.parse(row.state)  # never an empty run made from a damaged record
            except ValueError:  # trying again cannot help
                self._fail(rid, "The saved record of this run is damaged, so it cannot go on. Delete it and start a new run.", retryable=False)
                return
            try:
                chosen = read_plan(row.check_plan)  # read back from the row every time: what was agreed, not what this process remembers
            except ValueError as exc:  # a settings record that is not a usable plan is never read as "checks off" and never as consent nobody gave
                self._fail(rid, str(exc), retryable=False)
                return
            if chosen is not None:
                if self.check_runner is None or self.installer is None or self.work_root is None:
                    self._fail(rid, "This run was started with checks, but this server has no sandbox to make them in.", retryable=False)
                    return
                setup = replace(setup, checker=make_checker(root, chosen, chosen["tests"], self.check_runner, self.installer, self.work_root, rid))
            provider = self.provider_for(row.user_id)  # whose spending this is: the person the run belongs to
            ending = run_until_pause(provider, setup, state, save=lambda st: self._save(rid, st), should_stop=lambda: self._stop_requested(rid))
            self._settle(rid, state, ending)
        except ProviderError as exc:  # no model set up, a bad key, a busy or unreachable model: fixing that and trying again can help; a refusal cannot
            self._fail(rid, str(exc), retryable=can_try_again(exc))
        except BuilderError as exc:  # the plan was reopened or deleted, or the folder moved, while a step was going on: said in words, and trying again after fixing it can help
            self._fail(rid, str(exc), retryable=True)
        except Exception as exc:  # noqa: BLE001 - recorded without its text (it could hold a path), and logged for whoever runs the server
            log.exception("task run %s failed", rid)
            self._fail(rid, f"{unexpected_error(exc)} The server's log has the details.", retryable=False)

    def drop_runs_of(self, user: str) -> int:
        """Delete every run of a person (erasing them)."""
        with self.db.session() as s:
            return s.execute(delete(TaskRun).where(TaskRun.user_id == user)).rowcount
