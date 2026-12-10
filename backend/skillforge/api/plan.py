"""The Task Plan over HTTP: a request planned before any work, as `python -m skillforge plan` does it (slice AM), and kept, answered and approved (slice AN).

It can read a folder on the machine the server runs on (and it asks that machine's model), so it is off in the hosted version like every route that
reads a folder. The person's own folder path is never sent back: a plan names the folder by its name, and a GitHub link as `owner/repo`.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ..builder.errors import BadRequest
from ..builder.plans import plan_task
from ..conductor.suite import Suite, SuiteError, build_suite, check_suite, describe, suite_zip
from ..conductor.trace_view import TraceRefused, trace_project
from ..library import SkillSource, import_source
from .builds import get_builder
from .scope import user_id, user_library
from .views import import_view

SAVED_NOTE = "saved from an approved task plan"  # fixed text: a version's note never holds a word a person or a model wrote
HOSTED_OFF = (
    "The task plan is turned off in the hosted version: it can read a folder on the server, not on your computer, and it would use the server's model. "
    "Use the local app or the command line on your own computer."
)
TRACE_HOSTED_OFF = (
    "Checking the task files is turned off in the hosted version: it reads a folder on the server, not on your computer. "
    "Use the local app or the command line (`skillforge trace`) on your own computer."
)


class PlanOptions(BaseModel):
    """What a plan is made with besides the request: shared by making a plan and by making one again."""

    repo: str | None = Field(default=None, max_length=4096)  # a folder on this computer or a public GitHub link; none or blank: no repository
    no_ai: bool = False  # send nothing to a model: only what the code can measure is planned
    kind: Literal["feature", "bugfix", "refactor", "migration", "docs", "investigation", "other"] | None = None  # replaces the model's guess
    tier: int | None = Field(default=None, ge=0, le=3)  # a tier can only be raised here: lowering one is a deliberate act of the command line
    budget: int | None = Field(default=None, ge=1, le=10_000_000)  # tokens the reading may cost
    sensitive: list[Annotated[str, Field(max_length=200)]] = Field(default_factory=list, max_length=10)  # path patterns that make a task tier 3


class PlanBody(PlanOptions):
    task: str = Field(min_length=1, max_length=8000)  # the request, in the person's own words


class ReplanBody(PlanOptions):
    """Making a plan again: the options only. The request is the earlier plan's own, word for word, so a body that carries a `task` is refused, not ignored."""

    model_config = ConfigDict(extra="forbid")


class AnswersBody(BaseModel):
    """The answers and decisions of a plan, all of them: what is left out is removed. Positions are those the plan's own `questions` and `assumptions` list. The limits here only
    keep a request small; what an answer may be is decided (and said in words) by `conductor/approval.py`."""

    rev: int = Field(ge=0, le=1_000_000)  # the state the person was looking at
    questions: dict[Annotated[str, Field(max_length=12)], Annotated[str, Field(max_length=20_000)]] = Field(default_factory=dict, max_length=100)
    assumptions: dict[Annotated[str, Field(max_length=12)], Annotated[str | None, Field(max_length=16)]] = Field(default_factory=dict, max_length=100)


class ApproveBody(BaseModel):
    rev: int = Field(ge=0, le=1_000_000)  # the state the person was looking at: an approval is of what they saw


class TraceBody(BaseModel):
    """The folder of the project the agent worked in, and nothing else: the task folder's name and the allowed files come from the approved plan, so a body that tries to give them is refused."""

    model_config = ConfigDict(extra="forbid")

    folder: str = Field(min_length=1, max_length=4096)


class SaveSuiteBody(BaseModel):
    """Whether the suite carries the enforcement hook, and nothing else: the name and the files are the approved plan's own, so a body that tries to give them is refused."""

    model_config = ConfigDict(extra="forbid")

    hooks: StrictBool = False  # a real boolean: "yes" and 1 are refused, because the hook runs on the machine where the suite is loaded


def _off(request: Request, why: str = HOSTED_OFF) -> None:
    if request.app.state.hosted is not None:
        raise HTTPException(403, why)


def plan_router() -> APIRouter:
    r = APIRouter()

    @r.post("/plan")
    async def plan(body: PlanBody, request: Request) -> dict:
        """Plan a task before doing it: what the request contains and does not say, its size from the code graph, the process, the rules and a token plan.
        One or two model calls unless `no_ai`; nothing is saved and nothing in the repository is changed or run."""
        _off(request)
        return await run_in_threadpool(
            plan_task, body.task, body.repo, no_ai=body.no_ai, kind=body.kind, tier=body.tier, budget=body.budget, sensitive=body.sensitive,
            provider_factory=get_builder(request.app).provider_factory,
        )

    return r


def _suite_of(request: Request, pid: str, hooks: bool = False) -> Suite:
    """The suite for a plan that is approved and intact (otherwise the service refuses in words). Made again every time: nothing is stored, and the bytes are the same.
    `hooks` adds the enforcement hook (slice AQ): only when the request asks for it, because the hook runs on the person's machine."""
    plan, markdown, approval = get_builder(request.app).plans.suite_source(pid, user=user_id(request))
    try:
        return build_suite(plan, markdown, approval, hooks=hooks)
    except SuiteError as exc:
        raise BadRequest(str(exc)) from exc


def _failed_checks(suite: Suite) -> str:
    """The suite's failed checks as one piece of a sentence, or an empty string when none failed: the zip and the save refuse with the same list."""
    failed = [c for c in check_suite(suite) if c.status == "failed"]
    return "; ".join(f"{c.name} ({c.detail})" if c.detail else c.name for c in failed)


def plans_router() -> APIRouter:
    """Plans that are kept: made, listed, answered, approved, reopened and deleted. Nothing here asks a model except making the plan."""
    r = APIRouter()

    @r.post("/plans", status_code=201)
    async def keep(body: PlanBody, request: Request) -> dict:
        """Make a plan as `POST /api/plan` does and keep it. It is refused before the model is asked when the person already keeps the most plans."""
        _off(request)
        builder, user = get_builder(request.app), user_id(request)

        def work() -> dict:
            builder.plans.check_room(user)
            made = plan_task(
                body.task, body.repo, no_ai=body.no_ai, kind=body.kind, tier=body.tier, budget=body.budget, sensitive=body.sensitive,
                provider_factory=builder.provider_factory,
            )
            return builder.plans.keep(made, user)

        return await run_in_threadpool(work)

    @r.post("/plans/{pid}/replan", status_code=201)
    async def replan(pid: str, body: ReplanBody, request: Request) -> dict:
        """Make the plan again from the same request and the answers saved so far, and keep it as a new plan (slice AO, docs/plan-approval.md). The earlier plan, its answers and its
        approval are not touched. Refused before a model is asked: no such plan, no saved answer, the most plans kept, a repository that is not the one the plan was made for."""
        _off(request)
        builder, user = get_builder(request.app), user_id(request)

        def work() -> dict:
            source = builder.plans.replan_source(pid, user=user)
            builder.plans.check_room(user)
            made = plan_task(
                source.task, body.repo, no_ai=body.no_ai, kind=body.kind, tier=body.tier, budget=body.budget, sensitive=body.sensitive,
                provider_factory=builder.provider_factory, earlier=source.pairs, expect_repo=source.repo_name,
            )
            return builder.plans.keep(made, user, source=source)

        return await run_in_threadpool(work)

    @r.get("/plans/{pid}/suite")
    def suite_preview(pid: str, request: Request, hooks: bool = False) -> dict:
        """The suite of an approved plan, to look at (slice AP, docs/suite.md): each file with its size and token estimate, the phases, and every check, those that ran and those that did not.
        409 while the plan is not approved; 400 when its record changed after the approval. No model is asked, nothing is installed and nothing is stored.
        `hooks=1` adds the enforcement hook (slice AQ, docs/enforcement.md): a guard of the file tools that runs on the machine where the suite is loaded."""
        _off(request)
        suite = _suite_of(request, pid, hooks)
        return describe(suite, check_suite(suite))

    @r.get("/plans/{pid}/suite.zip")
    def suite_download(pid: str, request: Request, hooks: bool = False) -> Response:
        """The same suite as a zip, with or without the hook as the preview was. Not handed over when a check failed: the preview shows which."""
        _off(request)
        suite = _suite_of(request, pid, hooks)
        failed = _failed_checks(suite)
        if failed:
            raise BadRequest("The suite did not pass its checks, so it is not handed over: " + failed)
        return Response(suite_zip(suite), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{suite.name}.zip"'})

    @r.post("/plans/{pid}/suite/save")
    def suite_save(pid: str, body: SaveSuiteBody, request: Request) -> JSONResponse:
        """Keep the suite of an approved plan in this person's plugin library (slice BH, docs/suite-to-library.md): the server makes the same suite the zip holds and imports it through the
        library's own checked import, so what is kept is byte for byte the zip. 409 while the plan is not approved; 400 when its record changed or a suite check failed (nothing is kept);
        422 when the library refuses it. The same suite saved again is not a second version; with the hook it is the next one, with a risk diff. No model is asked and nothing in the
        project is touched. The note on the version is fixed text: nothing the person or a model wrote goes into it."""
        _off(request)
        suite = _suite_of(request, pid, body.hooks)
        failed = _failed_checks(suite)
        if failed:
            raise BadRequest("The suite did not pass its checks, so it is not saved: " + failed)
        library = user_library(request).for_kind("plugin")
        report = import_source(SkillSource(suite.files, [], "saved", suite.name, suite.name), library, note=SAVED_NOTE)
        return JSONResponse({**import_view(report), "suite": suite.name, "hooks": suite.hooks, "approvals": suite.approvals}, status_code=422 if report.refused else 200)

    @r.post("/plans/{pid}/trace")
    async def trace(pid: str, body: TraceBody, request: Request) -> dict:
        """Do the task files an agent wrote line up? (slice BF, docs/trace-page.md) For an approved plan and the folder of the project it was worked in: the checker of slice AR, given the
        plan's allowed files and the project as the repository, and what it says, unchanged. A small fix (tier 1) has no requirements phase and gets the checker's results check on its
        `test-results.md` instead (slice BL, docs/trace-page.md); the PLAN'S TIER chooses, the answer's `mode` says which. 409 while the plan is not approved; 400 when its record
        changed, its tier has neither a requirements phase nor a test phase, or the folder cannot be read (the words never carry the path). A POST because a path does not belong in a URL.
        Reads only: no model, nothing run, stored or written. Off in the hosted version: it reads a folder on the server."""
        _off(request, TRACE_HOSTED_OFF)
        builder, user = get_builder(request.app), user_id(request)

        def work() -> dict:
            plan, markdown, approval = builder.plans.suite_source(pid, user=user)
            try:
                return trace_project(plan, markdown, approval, body.folder)
            except TraceRefused as exc:
                raise BadRequest(str(exc)) from exc

        return await run_in_threadpool(work)

    @r.get("/plans")
    def list_plans(request: Request) -> list[dict]:
        """This person's kept plans, newest first: a short summary of each, without the plan."""
        _off(request)
        return get_builder(request.app).plans.list(user=user_id(request))

    @r.get("/plans/{pid}")
    def get_plan(pid: str, request: Request) -> dict:
        _off(request)
        return get_builder(request.app).plans.get(pid, user=user_id(request))

    @r.post("/plans/{pid}/answers")
    def save_answers(pid: str, body: AnswersBody, request: Request) -> dict:
        """Replace the answers and decisions (a POST, not a PUT: the CORS policy allows GET, POST and DELETE). `rev` is the state the person saw; 409 if it moved."""
        _off(request)
        return get_builder(request.app).plans.save_answers(pid, body.rev, body.questions, body.assumptions, user=user_id(request))

    @r.post("/plans/{pid}/approve")
    def approve(pid: str, body: ApproveBody, request: Request) -> dict:
        """Approve the state `rev` names. 409 with `missing` while a blocking question has no answer or an assumption has no decision."""
        _off(request)
        return get_builder(request.app).plans.approve(pid, body.rev, user=user_id(request))

    @r.post("/plans/{pid}/reopen")
    def reopen(pid: str, request: Request) -> dict:
        """Withdraw an approval so the answers can be changed. The answers stay; the log records it."""
        _off(request)
        return get_builder(request.app).plans.reopen(pid, user=user_id(request))

    @r.delete("/plans/{pid}")
    def delete(pid: str, request: Request) -> dict:
        _off(request)
        get_builder(request.app).plans.delete(pid, user=user_id(request))
        return {"deleted": True}

    return r
