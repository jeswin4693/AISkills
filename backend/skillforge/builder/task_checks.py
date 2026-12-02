"""Checks of a task run's proposed change: kept as a row, polled, never touching the person's folder (slice AU, docs/check-the-change.md).

A run (`task_runs.py`) ends with edits kept as diffs. **Check the change** puts those edits into a throwaway COPY of the project and runs four checks on the copy in the Docker sandbox
(`conductor/checks.py`: the files are as the run read them, the patch applies, the changed files compile, tests before and after). What is here is the bookkeeping, the same shape as a run:
a check is a row, so the result survives a reload; one lock makes "is a check already going?" and "add one" a single step, so two clicks cannot start two; and the background job never
raises (a thread pool would swallow it), it records how it ended.

Everything that can be refused is refused in the caller's own request BEFORE a row is made: the run is still working, it proposed nothing, the folder moved, a test command that the project does
not have, a project too large to copy. No model is asked anywhere: nothing here can send a file's contents out of this computer.

A check belongs to one person through its run (another person's is "no such run"/"no such check", the answer for one that never existed). It is off in the hosted version (the routes say so):
it reads a folder on the server and runs code. The folder is found again from the run's own saved reference and is never returned in any view.
"""

from __future__ import annotations

import logging
import re
import threading
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select

from ..conductor import check_copy
from ..conductor.actions import Proposal
from ..conductor.check_copy import CheckRefused, offered_test_commands, survey
from ..conductor.check_parse import OUTPUT_SHOWN
from ..conductor.checks import OUTCOMES, TEST_CHOICES, TEST_LABELS, TEST_LIMITS, CheckRunner, headline, run_checks
from ..conductor.runner import RunState
from ..db import LOCAL_USER_ID, Database, TaskCheck, TaskRun
from ..library.remove import remove_tree
from .errors import BadRequest, BuilderError, SessionNotFound, WrongState
from .jobs import JobRunner
from .repository import display_name, resolve_repo, source_of
from .task_runs import TaskRuns, _stamp

CHECK_LIST_MAX = 10  # checks one list shows (a run is checked a few times, not hundreds)
_ID = re.compile(r"^[0-9a-f]{32}\Z")
_START = threading.Lock()  # one check-then-add at a time: two clicks cannot both start a check of the same run
log = logging.getLogger(__name__)

SENDS = (
    "Nothing leaves this computer, and no model is asked. A copy of the project is made in this server's data folder and put into a local Docker container that has no network. "
    "The container sees the copy, never your folder, and the copy is deleted when the check ends. The copy leaves out names that look like keys or secrets, the folders of the tool and of "
    "installed packages, links, and very large files. If you choose to run tests, the project's own test code runs inside that container."
)
NOT_RUN = (
    "Installing the project's packages: the sandbox has no network, so tests that need a package that is not built in cannot run.",
    "Tests for any runner other than Python's unittest and Node's test runner (pytest, jest and the like).",
    "Linting, type checking, builds and security scans.",
    "Whether the change is right: a check finds the problems it can see, and a change can pass every check and still be wrong.",
)
_NOUN = {"python-unittest": "Python unittest", "python-pytest": "Python pytest", "node-test": "Node"}  # what to call the tests of a command that the project does not have


def check_view(row: TaskCheck) -> dict[str, Any]:
    """A check as a page reads it. `result` and `headline` only once it is done and its record is a real report: a half-written or empty one is never turned into a sentence about the change."""
    result = row.result if row.status == "done" and isinstance(row.result, dict) and isinstance(row.result.get("did_not_run"), list) else None
    return {
        "id": row.id, "run_id": row.run_id, "status": row.status, "outcome": row.outcome,
        "headline": headline(row.outcome, result["did_not_run"]) if result is not None and row.outcome in OUTCOMES else "",
        "tests_choice": row.tests_choice, "created_at": row.created_at, "updated_at": row.updated_at, "error": row.error, "result": result,
    }


class TaskChecks:
    def __init__(self, db: Database, runner: JobRunner, checks: CheckRunner, runs: TaskRuns, work_root: Path) -> None:
        self.db = db
        self.runner = runner
        self.checks = checks  # the sandbox: the real one, or a scripted one in a test
        self.runs = runs
        self.work_root = Path(work_root)  # where a check's throwaway copy is made; each is its own folder, named by the check's id

    # ---- what would run ---------------------------------------------------------------------------------------------

    def _run(self, rid: str, user: str | None) -> TaskRun:
        with self.db.session() as s:
            return self.runs._row(s, rid, user)

    def _proposals(self, row: TaskRun) -> list[Proposal]:
        """What the run proposed, from its saved state. A damaged record is not read as "no edits"."""
        try:
            found = [Proposal(**p) for p in RunState.parse(row.state).proposals.values()]
        except (ValueError, TypeError) as exc:
            raise BadRequest("The saved record of this run is damaged, so its change cannot be checked.") from exc
        if not found:
            raise BadRequest("This run proposed no edit, so there is nothing to check.")
        return found

    def _folder(self, row: TaskRun) -> Path:
        """The project's folder, found again from what the person gave the run: it must still be there and still be the repository the run was made for."""
        found = resolve_repo(row.repo_ref)  # a folder that moved is a BadRequest in words
        given = display_name(source_of(found))
        if given != row.repo_name:
            raise BadRequest(f'This run was made for "{row.repo_name}", not "{given}". Put the repository back.')
        return found.folder

    def _sandbox(self) -> dict[str, Any]:
        try:
            available, reason = self.checks.status()
        except Exception:  # noqa: BLE001 - a preview that cannot ask the sandbox says so, it does not fail
            log.warning("the sandbox could not be asked", exc_info=True)
            available, reason = False, "The sandbox could not be asked."
        return {"available": bool(available), "reason": str(reason)}

    def preview(self, rid: str, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """What a check of this run's change would do, before anything is made. The folder is read (bounded); no model is asked; the folder's path is not in the answer."""
        row = self._run(rid, user)
        proposals = self._proposals(row)
        folder = self._folder(row)
        plan = survey(folder)
        return {
            "run_id": row.id, "files": sorted(p.path for p in proposals),
            "copy": {"files": plan.files, "bytes": plan.bytes, "skipped": dict(plan.skipped), "refused": plan.refused},
            "sandbox": self._sandbox(),
            "tests": [{"id": t, "label": TEST_LABELS[t]} for t in offered_test_commands(folder)],
            "sends": SENDS,
            "limits": {
                "tests_timeout_s": TEST_LIMITS.timeout_s, "tests_memory": TEST_LIMITS.memory, "copy_max_files": check_copy.COPY_MAX_FILES, "copy_max_bytes": check_copy.COPY_MAX_BYTES,
                "output_chars": OUTPUT_SHOWN,
            },
            "not_run": list(NOT_RUN),
        }

    # ---- checks -----------------------------------------------------------------------------------------------------

    def _check_row(self, s, rid: str, cid: str, user: str | None) -> TaskCheck:
        """A check, found only through its own run and only if it is `user`'s. Anything else is "no such check"."""
        run = self.runs._row(s, rid, user)
        row = s.get(TaskCheck, cid) if _ID.match(cid or "") else None
        if row is None or row.run_id != run.id or (user is not None and row.user_id != user):
            raise SessionNotFound("There is no such check.")
        return row

    def start(self, rid: str, tests: str, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """Make the check and hand it to the background. Every refusal is raised here, in the person's own request, and makes no row."""
        if not isinstance(tests, str) or tests not in TEST_CHOICES:
            raise BadRequest(f"That is not one of the test commands the check knows: {', '.join(TEST_CHOICES)}.")
        run = self._run(rid, user)
        if run.status == "working":
            raise WrongState("This run is still going. Wait for it to pause or end, then check its change.")
        self._proposals(run)
        folder = self._folder(run)
        if tests != "none" and tests not in offered_test_commands(folder):
            raise BadRequest(f'The project has no {_NOUN[tests]} tests that the check could find, so it cannot run them. Choose "{TEST_LABELS["none"]}" or another command.')
        plan = survey(folder)
        if plan.refused:
            raise BadRequest(plan.refused)
        cid, stamp = uuid.uuid4().hex, _stamp()
        with _START, self.db.session() as s:
            if s.execute(select(TaskCheck.id).where(TaskCheck.run_id == run.id, TaskCheck.status == "working")).first() is not None:
                raise WrongState("A check of this run is already going. Wait for it to finish.")
            s.add(TaskCheck(id=cid, created_at=stamp, updated_at=stamp, user_id=run.user_id, run_id=run.id, status="working", outcome="", tests_choice=tests, result={}, error=""))
        self.runner.submit(self._execute, cid)
        return self.get(run.id, cid, user)

    def get(self, rid: str, cid: str, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        with self.db.session() as s:
            return check_view(self._check_row(s, rid, cid, user))

    def list(self, rid: str, user: str = LOCAL_USER_ID) -> list[dict[str, Any]]:
        """This run's checks, newest first, at most `CHECK_LIST_MAX`."""
        with self.db.session() as s:
            run = self.runs._row(s, rid, user)
            query = select(TaskCheck).where(TaskCheck.run_id == run.id).order_by(TaskCheck.created_at.desc(), TaskCheck.id.desc()).limit(CHECK_LIST_MAX)
            return [check_view(r) for r in s.execute(query).scalars().all()]

    def delete(self, rid: str, cid: str, user: str = LOCAL_USER_ID) -> None:
        with self.db.session() as s:
            row = self._check_row(s, rid, cid, user)
            if row.status == "working":
                raise WrongState("This check is still going. Wait for it to finish, then delete it.")
            s.delete(row)

    # ---- the background job -----------------------------------------------------------------------------------------

    def _finish(self, cid: str, report: dict[str, Any]) -> None:
        with self.db.session() as s:
            row = s.get(TaskCheck, cid)
            if row is not None:  # a run deleted while its check worked takes the check with it: nothing to record
                row.status, row.outcome, row.result, row.error, row.updated_at = "done", str(report["outcome"]), report, "", _stamp()

    def _fail(self, cid: str, message: str) -> None:
        with self.db.session() as s:
            row = s.get(TaskCheck, cid)
            if row is not None:
                row.status, row.outcome, row.result, row.error, row.updated_at = "failed", "", {}, message, _stamp()

    def _execute(self, cid: str) -> None:
        """Make the copy, run the four checks, record how it ended. Never raises: a thread pool would swallow it. The copy is removed by `run_checks` whatever happens."""
        try:
            with self.db.session() as s:
                check = s.get(TaskCheck, cid)
                run = s.get(TaskRun, check.run_id) if check is not None else None
            if check is None or run is None:
                return
            report = run_checks(self._folder(run), self._proposals(run), check.tests_choice, self.checks, self.work_root / cid)
            self._finish(cid, report.as_dict())
        except (CheckRefused, BuilderError) as exc:  # said in words: a project too large to copy, a folder that moved since the check was asked for
            self._fail(cid, str(exc))
        except Exception as exc:  # noqa: BLE001 - recorded without its text (it could hold a path), and logged for whoever runs the server
            log.exception("task check %s failed", cid)
            self._fail(cid, f"Unexpected error ({type(exc).__name__}). The server's log has the details.")

    # ---- leftovers --------------------------------------------------------------------------------------------------

    def sweep(self) -> int:
        """Remove what an earlier server left in the work folder (a copy is removed when its check ends, so only a stopped server leaves one). Called once at start, after interrupted work is
        marked. A link is never followed and never removed here: it is not something a check makes. Returns how many entries were removed."""
        try:
            entries = list(self.work_root.iterdir())
        except OSError:
            return 0  # no work folder yet, or one that cannot be read: nothing to sweep
        removed = 0
        for entry in entries:
            try:
                if remove_tree(entry, self.work_root, allow_inner_links=True):
                    removed += 1
            except Exception:  # noqa: BLE001 - a link, or something that will not go: left alone, and the next start tries again
                log.warning("a leftover check folder could not be removed: %s", entry.name, exc_info=True)
        return removed
