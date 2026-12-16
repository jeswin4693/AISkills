"""Runs of an approved Task Plan over HTTP (slice AS, docs/runner.md): read-only, a model answers one action at a time and code judges each, every edit is kept as a diff and never applied.

A run reads a folder on the machine the server runs on, sends the text of the files it reads to that machine's model, and keeps the folder the person gave so a paused run can resume. So it is
off in the hosted version, like every route that reads a folder. The person's own folder path is never sent back: a run names the folder by its name, and a GitHub link as `owner/repo`.

The same file also holds the routes of a run's **checks** (slice AU, docs/check-the-change.md): the proposed change is put into a throwaway copy of the project and four checks run on the copy in the
Docker sandbox. They are off in the hosted version for the same reason and act for the person the request names.

The last four routes (slice AX, docs/apply-change.md) are the only ones that WRITE to the person's folder: preview, apply, undo and keep of a finished run's change. Each needs a real `true` confirmation,
apply needs the fingerprint of the change the person read, and none of them runs a model, a command or any code from the project.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from ..builder.task_runs import MAX_MODEL_CAP, MIN_MODEL_CAP
from ..conductor.checks import plain_test_folder
from .builds import get_builder
from .scope import user_id

HOSTED_OFF = (
    "Task runs are turned off in the hosted version: a run reads a folder on the server, not on your computer, and it would use the server's model. "
    "Use the local app on your own computer."
)


class StartChecksBody(BaseModel):
    """What a person chose when they let the run's model check its own change (slice AW, docs/check-loop.md). The model never chooses any of it. `tests` pins its list to
    `conductor.checks.TEST_CHOICES` (a test holds the two together); `folder` is where in the project the tests start; every tick is a real true or false and starts cleared, so nothing a client
    sends as a word or a number is taken for consent: `confirm_test_output_sent` is the tick that the project's test output goes to the model and that the proposed code runs unseen in the sandbox,
    `confirm_packages_sent` the tick that package names go to the public registry (only needed for an install whose packages are not already saved)."""

    model_config = ConfigDict(extra="forbid")

    tests: Literal["none", "python-unittest", "python-pytest", "node-test", "node-jest", "node-vitest"]
    folder: str = Field(default="", max_length=200)
    install: StrictBool = False
    confirm_packages_sent: StrictBool = False
    confirm_test_output_sent: StrictBool = False

    @field_validator("folder")
    @classmethod
    def _plain(cls, value: str) -> str:
        return plain_test_folder(value)  # a name the sandbox would not accept as a place to start is a 422, in one plain form otherwise


class StartBody(BaseModel):
    """Starting a run. A body with a field that is not listed is refused, not ignored."""

    model_config = ConfigDict(extra="forbid")

    plan_id: str = Field(max_length=64)  # a kept plan that is approved
    repo: str = Field(max_length=4096)  # the folder, or public GitHub link, the plan was made for: a plan never keeps one
    max_model_tokens: int | None = Field(default=None, ge=MIN_MODEL_CAP, le=MAX_MODEL_CAP)  # none: the default, shown by the preview
    confirm_contents_sent: bool = False  # must be true: the page sends it only after the person ticked that file contents are sent to the model
    checks: StartChecksBody | None = None  # slice AW: none means the run's model may not ask for checks, exactly as before


class CheckOptionsBody(BaseModel):
    """Asking what the project offers for checks. A POST because it carries the folder, which belongs in a body and never in an address that a log keeps."""

    model_config = ConfigDict(extra="forbid")

    plan_id: str = Field(max_length=64)
    repo: str = Field(max_length=4096)


class AnswerBody(BaseModel):
    """The person's answer to the model's question. What an answer may be is decided (and said in words) by the service; the limit here only keeps a request small."""

    model_config = ConfigDict(extra="forbid")

    rev: int = Field(ge=0, le=1_000_000)  # the state the person was looking at
    text: Annotated[str, Field(max_length=20_000)]


class RevBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rev: int = Field(ge=0, le=1_000_000)


class StartCheckBody(BaseModel):
    """Starting a check of a run's change (slice AU). Which test command to run, or none; a command the project has no tests for is refused in words by the service. A test pins this list
    to `conductor.checks.TEST_CHOICES`, so the two cannot drift apart."""

    model_config = ConfigDict(extra="forbid")

    tests: Literal["none", "python-unittest", "python-pytest", "node-test", "node-jest", "node-vitest"]
    # Slice AV (docs/install-packages.md). `folder` is where in the project the tests start ("" is the project itself; the service says which folders the project offers). `install` asks for the
    # project's own packages to be installed first, and `confirm_packages_sent` is the person's tick that their names and versions go to the public registry: both must be a real true or false, so
    # nothing a client sends as a word or a number is taken for consent.
    folder: str = Field(default="", max_length=200)
    install: StrictBool = False
    confirm_packages_sent: StrictBool = False
    # Slice CB (docs/check-this-repo.md): "all" runs every test the command finds, "changed" only the test files named for the changed files (for the commands that take file names: the service
    # says in words when the command does not).
    scope: Literal["all", "changed"] = "all"

    @field_validator("folder")
    @classmethod
    def _plain(cls, value: str) -> str:
        return plain_test_folder(value)  # a name the sandbox would not accept as a place to start is a 422, in one plain form otherwise


class ApplyBody(BaseModel):
    """Writing a run's change into the person's folder (slice AX, docs/apply-change.md). Three things must be said, none of them has a default a client could rely on: `digest` is the fingerprint of the
    change the person READ (a change that moved since is a 409, nothing is written), `confirm_apply` is a real true (a word or a number is a 422, never taken for consent), and `acknowledge` names the
    problem the last check found when there was one (a second confirmation: `""` when there was none). A test pins the list to `conductor.apply.ACK_CODES`."""

    model_config = ConfigDict(extra="forbid")

    digest: str = Field(pattern=r"^[0-9a-f]{16}$")
    confirm_apply: StrictBool
    acknowledge: Literal["", "syntax_errors", "tests_regressed", "patch_fails"] = ""


class UndoBody(BaseModel):
    """Putting the originals back. A real true, or nothing is touched."""

    model_config = ConfigDict(extra="forbid")

    confirm_undo: StrictBool


class KeepBody(BaseModel):
    """Giving up the way back: the saved originals are deleted. A real true, or nothing is touched."""

    model_config = ConfigDict(extra="forbid")

    confirm_keep: StrictBool


class CommitBody(BaseModel):
    """Putting an applied change on a new git branch (slice AZ, docs/branch-commit.md). Four things must be said, none of them has a default a client could rely on: `digest` is the fingerprint of the
    change the person READ, `confirm_commit` is a real true (a word or a number is a 422, never taken for consent), `branch` is the branch name the page showed (code names it; a different one is a 409)
    and `subject` is the first line of the commit message (the only words a person writes; the service checks it again). `acknowledge` names the problem the last check found when there was one, as for
    Apply (`""` when there was none). A test pins the list to `conductor.apply.ACK_CODES`."""

    model_config = ConfigDict(extra="forbid")

    digest: str = Field(pattern=r"^[0-9a-f]{16}$")
    confirm_commit: StrictBool
    branch: str = Field(max_length=120)
    subject: str = Field(max_length=300)
    acknowledge: Literal["", "syntax_errors", "tests_regressed", "patch_fails"] = ""


def _off(request: Request) -> None:
    if request.app.state.hosted is not None:
        raise HTTPException(403, HOSTED_OFF)


def task_runs_router() -> APIRouter:
    r = APIRouter()

    # The static paths are registered before /task-runs/{rid}, or "preview" would be read as a run id.
    @r.get("/task-runs/preview")
    def preview(request: Request, plan: str = Query(max_length=64)) -> dict:
        """What a run of this approved plan would use and what it would send. No model is asked and no folder is read."""
        _off(request)
        return get_builder(request.app).task_runs.preview(plan, user=user_id(request))

    @r.post("/task-runs/check-options")
    def check_options(body: CheckOptionsBody, request: Request) -> dict:
        """What a person may choose about letting the model check its own change, before they start: whether the sandbox is ready, the test commands the project offers (with what an install of
        its packages would do), what turning checks on would send, and the limits. The folder must be the plan's. No model is asked, no container is used and no path is returned."""
        _off(request)
        return get_builder(request.app).task_runs.check_options(body.plan_id, body.repo, user=user_id(request))

    @r.post("/task-runs", status_code=201)
    def start(body: StartBody, request: Request) -> dict:
        """Begin a run. Refused before anything is sent unless the plan is approved and intact, the consent is given and the folder is the plan's own repository. The model is asked in the
        background: poll the run. A second start of the same plan while one is going or paused returns that run. With `checks` the model may ask for a check of its own change (refused with 400,
        and no run made, unless the output consent is true, the test command is one the project offers and the sandbox is ready)."""
        _off(request)
        return get_builder(request.app).task_runs.start(
            body.plan_id, body.repo, max_model_tokens=body.max_model_tokens, confirm_contents_sent=body.confirm_contents_sent,
            checks=body.checks.model_dump() if body.checks is not None else None, user=user_id(request),
        )

    @r.get("/task-runs")
    def list_runs(request: Request, plan: str | None = Query(default=None, max_length=64)) -> list[dict]:
        """This person's runs, newest first, each without its steps and diffs. `plan` keeps the runs of one plan."""
        _off(request)
        return get_builder(request.app).task_runs.list(plan, user=user_id(request))

    @r.get("/task-runs/{rid}")
    def get_run(rid: str, request: Request) -> dict:
        _off(request)
        return get_builder(request.app).task_runs.get(rid, user=user_id(request))

    @r.post("/task-runs/{rid}/answer")
    def answer(rid: str, body: AnswerBody, request: Request) -> dict:
        """Answer the model's question in your own words and let the run go on. `rev` is the state you saw; 409 if it moved, or if the plan was reopened or the folder moved."""
        _off(request)
        return get_builder(request.app).task_runs.answer(rid, body.rev, body.text, user=user_id(request))

    @r.post("/task-runs/{rid}/continue")
    def proceed(rid: str, body: RevBody, request: Request) -> dict:
        """Let a run that is 80% through a budget go on up to its limit."""
        _off(request)
        return get_builder(request.app).task_runs.proceed(rid, body.rev, user=user_id(request))

    @r.post("/task-runs/{rid}/stop")
    def stop(rid: str, body: RevBody, request: Request) -> dict:
        """End a run that waits. What it proposed so far is kept."""
        _off(request)
        return get_builder(request.app).task_runs.stop(rid, body.rev, user=user_id(request))

    @r.post("/task-runs/{rid}/retry")
    def retry(rid: str, request: Request) -> dict:
        """Go on from the saved steps after the model could not be asked or the server stopped."""
        _off(request)
        return get_builder(request.app).task_runs.retry(rid, user=user_id(request))

    @r.get("/task-runs/{rid}/patch")
    def patch(rid: str, request: Request) -> Response:
        """Every proposed edit as one patch file, for `git apply`. Nothing is applied by this route. 400 when the run proposed no edit."""
        _off(request)
        text = get_builder(request.app).task_runs.patch(rid, user=user_id(request))
        return Response(text.encode("utf-8"), media_type="text/x-diff; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="task-run-{rid[:8]}.patch"'})

    @r.delete("/task-runs/{rid}")
    def delete(rid: str, request: Request) -> dict:
        _off(request)
        get_builder(request.app).task_runs.delete(rid, user=user_id(request))
        return {"deleted": True}

    # ---- checks of a run's proposed change (slice AU) -----------------------------------------------------------------
    # The static path is registered before /checks/{cid}, or "preview" would be read as a check id.

    @r.get("/task-runs/{rid}/checks/preview")
    def check_preview(rid: str, request: Request) -> dict:
        """What a check of this run's change would do: the files, what the copy would hold, which test commands the project offers, whether the sandbox is there. No model is asked; 400 when the
        run proposed no edit or the folder moved."""
        _off(request)
        return get_builder(request.app).task_checks.preview(rid, user=user_id(request))

    @r.post("/task-runs/{rid}/checks", status_code=201)
    def start_check(rid: str, body: StartCheckBody, request: Request) -> dict:
        """Check the change on a throwaway copy, in the background: poll the check. Refused (and nothing made) with 400 for no edit, a moved folder, a test command the project has no tests for or
        a project too large to copy, and with 409 for a run that is still going or a check of it already going. Your folder is only read. `install` also needs `confirm_packages_sent` unless the
        packages are already saved: the preview says which."""
        _off(request)
        return get_builder(request.app).task_checks.start(
            rid, body.tests, user=user_id(request), folder=body.folder, install=body.install, confirm_packages_sent=body.confirm_packages_sent, scope=body.scope,
        )

    @r.get("/task-runs/{rid}/checks")
    def list_checks(rid: str, request: Request) -> list[dict]:
        """This run's checks, newest first, at most ten."""
        _off(request)
        return get_builder(request.app).task_checks.list(rid, user=user_id(request))

    @r.get("/task-runs/{rid}/checks/{cid}")
    def get_check(rid: str, cid: str, request: Request) -> dict:
        _off(request)
        return get_builder(request.app).task_checks.get(rid, cid, user=user_id(request))

    @r.delete("/task-runs/{rid}/checks/{cid}")
    def delete_check(rid: str, cid: str, request: Request) -> dict:
        """Delete a finished check. 409 while it is still going: stop it first (below) or wait."""
        _off(request)
        get_builder(request.app).task_checks.delete(rid, cid, user=user_id(request))
        return {"deleted": True}

    @r.post("/task-runs/{rid}/checks/{cid}/stop")
    def stop_check(rid: str, cid: str, request: Request) -> dict:
        """Ask a working check to stop (slice BT, docs/stop-a-check.md). The running sandbox call is ended and no other starts; the check is returned as it is now, still `working`, and ends as
        `stopped` (no verdict, no report) within a couple of seconds: poll it. 409 when it is not working, 404 when it is not this person's."""
        _off(request)
        return get_builder(request.app).task_checks.stop(rid, cid, user=user_id(request))

    # ---- writing a run's change into the folder, and taking it back (slice AX, docs/apply-change.md) -----------------------
    # These are the only routes of a run that write to the person's own folder. They ask for a typed confirmation of exactly the change that was read, never run a model, a command or the
    # project's code, and (like every route here) act for the person the request names. `/apply` has no `{id}` after it, so these static paths cannot be read as a check id.

    @r.get("/task-runs/{rid}/apply")
    def apply_preview(rid: str, request: Request) -> dict:
        """What applying this run's change would do, and whether it is allowed now, in words: every file, a fingerprint of the change, what the last check of THIS change found and every reason
        it is refused. A read: nothing is written and no model is asked."""
        _off(request)
        return get_builder(request.app).task_applies.preview(rid, user=user_id(request))

    @r.post("/task-runs/{rid}/apply", status_code=201)
    def apply_change(rid: str, body: ApplyBody, request: Request) -> dict:
        """Write exactly the proposed files into the folder, all or none, keeping a copy of every original. 400 without the confirmation (or without the second one a failed check asks for), 409
        when the change is not the one that was read, when it is no longer allowed, or when an apply or a check is going. The answer is the apply as it ended, whether it was written or not."""
        _off(request)
        return get_builder(request.app).task_applies.apply(
            rid, digest=body.digest, confirm_apply=body.confirm_apply, acknowledge=body.acknowledge, user=user_id(request),
        )

    @r.post("/task-runs/{rid}/apply/undo")
    def undo_apply(rid: str, body: UndoBody, request: Request) -> dict:
        """Put the originals back. Refused with 409, and nothing changed, if any file was edited after the apply: a later edit is never overwritten."""
        _off(request)
        return get_builder(request.app).task_applies.undo(rid, confirm_undo=body.confirm_undo, user=user_id(request))

    @r.post("/task-runs/{rid}/apply/keep")
    def keep_apply(rid: str, body: KeepBody, request: Request) -> dict:
        """Keep the change and delete the saved originals. After this there is no undo."""
        _off(request)
        return get_builder(request.app).task_applies.keep(rid, confirm_keep=body.confirm_keep, user=user_id(request))

    # ---- putting the applied change on a new git branch (slice AZ, docs/branch-commit.md) -----------------------------------
    # One commit holding exactly the applied files, on a NEW branch, made with git's plumbing: the person's branch, index, working files and settings are not touched, and nothing is pushed. The only
    # program started is git. Static paths again (`/apply/commit`), so they cannot be read as a check id.

    @r.get("/task-runs/{rid}/apply/commit")
    def commit_preview(rid: str, request: Request) -> dict:
        """What putting this run's applied change on a new branch would do, and whether it is allowed now, in words: the branch and subject, who git would say made the commit, the files, a fingerprint
        and every reason it is refused. A read: nothing is written to the repository, no model is asked."""
        _off(request)
        return get_builder(request.app).task_commits.preview(rid, user=user_id(request))

    @r.post("/task-runs/{rid}/apply/commit", status_code=201)
    def commit_applied_change(rid: str, body: CommitBody, request: Request) -> dict:
        """Make the branch and its one commit. 400 without the confirmation, with a bad subject, or without the second confirmation a failed check asks for; 409 when the change is not the one that
        was read, when it is not allowed now (every reason is listed), or when a commit, an apply or a check is going. The answer is the apply as it ended: committed, or not, with the words why."""
        _off(request)
        return get_builder(request.app).task_commits.commit(
            rid, digest=body.digest, confirm_commit=body.confirm_commit, branch=body.branch, subject=body.subject, acknowledge=body.acknowledge, user=user_id(request),
        )

    return r
