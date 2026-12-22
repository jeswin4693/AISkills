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

from sqlalchemy import select, update

from ..conductor import check_copy
from ..conductor.actions import Proposal
from ..conductor.check_copy import CheckRefused, survey
from ..conductor.check_parse import OUTPUT_SHOWN
from ..conductor.checks import OUTCOMES, TEST_CHOICES, TEST_LIMITS, CheckRunner, FolderRefused, headline, plain_test_folder, run_checks, selection_info
from ..conductor.install import PackageInstaller
from ..conductor.loop_check import digest_of
from ..conductor.runner import RunState
from ..db import LOCAL_USER_ID, Database, TaskApply, TaskCheck, TaskRun
from ..library.remove import remove_tree
from ..sandbox import INSTALL_LIMITS, Cancelled
from .check_request import SENDS_PACKAGES, Bound, offers, request_for, sandbox_state
from .errors import BadRequest, BuilderError, SessionNotFound, WrongState
from .jobs import JobRunner
from .repository import display_name, resolve_repo, source_of
from .task_runs import CLAIM, TaskRuns, _stamp
from ..plain import unexpected_error

CHECK_LIST_MAX = 10  # checks one list shows (a run is checked a few times, not hundreds)
_ID = re.compile(r"^[0-9a-f]{32}\Z")
_START = CLAIM  # one check-then-add at a time, and the very lock an apply's claim, Undo, Keep and Delete of a run take (it is made in `task_runs`): a check cannot start between an apply's look and its insert, nor an apply between a check's look and its insert
log = logging.getLogger(__name__)

SENDS = (
    "Nothing leaves this computer, and no model is asked, unless you ask to install the project's packages (see the box below, which says what that sends). A copy of the project is made in this "
    "server's data folder and put into a local Docker container that has no network. The container sees the copy, never your folder, and the copy is deleted when the check ends. The copy "
    "leaves out names that look like keys or secrets, the folders of the tool and of installed packages, links, and very large files. If you choose to run tests, the project's own test code "
    "runs inside that container."
)
NOT_RUN = (
    "Tests for any other runner (jest, vitest and the like).",
    "Packages that need compiling or another setup step, that come from a private index, a URL or git, or that a list does not pin to the public registry: they are refused with the reason, "
    "and the tests are then not run.",
    "Linting, type checking, builds and security scans.",
    "Whether the change is right: a check finds the problems it can see, and a change can pass every check and still be wrong.",
)
_NO_REQUEST = {"folder": "", "install": False, "confirmed": False}  # what a record without a usable request is run as: exactly the check that existed before packages could be installed
STOPPED_WORDS = "You stopped this check before it finished. Nothing it found is shown, because part of a check is not a check."  # the whole record of a stopped check: no verdict, no report


class CheckStops:
    """The stop signal of every check that is working in this server (slice BT, docs/stop-a-check.md): one `threading.Event` for each, by the check's id.

    It is a plain in-memory registry and not a database column on purpose: a check lives only in this server's job runner (a restart fails every working check, `Database.recover_interrupted`), so
    the signal needs to live no longer than the process. It is kept on the `Builder`, because `Builder.task_checks` makes a new `TaskChecks` for every request, and the press that stops a check
    comes in a different request from the one that started it. An event is made when a check is started (so a press can never miss it, even before a worker picks the job up) and dropped when
    the job ends."""

    def __init__(self) -> None:
        self._events: dict[str, threading.Event] = {}
        self._lock = threading.Lock()

    def event(self, cid: str) -> threading.Event:
        """The signal of this check: made if there is none yet."""
        with self._lock:
            return self._events.setdefault(cid, threading.Event())

    def request(self, cid: str) -> bool:
        """Set the signal of this check. False when no job holds one (nobody is working on it)."""
        with self._lock:
            found = self._events.get(cid)
        if found is None:
            return False
        found.set()
        return True

    def request_all(self) -> int:
        """Set the signal of EVERY check that is working (the server is being stopped). How many were set."""
        with self._lock:
            found = list(self._events.values())
        for event in found:
            event.set()
        return len(found)

    def drop(self, cid: str) -> None:
        with self._lock:
            self._events.pop(cid, None)

    def __len__(self) -> int:
        with self._lock:
            return len(self._events)


def request_of(row: TaskCheck) -> dict[str, Any]:
    """What the check was asked for: the folder the tests start in, whether to install the project's packages, whether the person confirmed that their names are sent, and (slice CB, only when it
    is "changed") that only the test files named for the changed files were to run. It is kept in the
    row's `result` while the check works (no column of its own) and written into the report when it ends. A record that does not have all three in the right form, or whose folder is not a plain
    one, is read as the plain check with no install: a damaged record never becomes a check with consent nobody gave."""
    raw = row.result.get("request") if isinstance(row.result, dict) else None
    if not (isinstance(raw, dict) and isinstance(raw.get("folder"), str) and isinstance(raw.get("install"), bool) and isinstance(raw.get("confirmed"), bool)):
        return dict(_NO_REQUEST)
    try:
        folder = plain_test_folder(raw["folder"])
    except FolderRefused:
        return dict(_NO_REQUEST)
    request: dict[str, Any] = {"folder": folder, "install": raw["install"], "confirmed": raw["install"] and raw["confirmed"]}
    if raw.get("scope") == "changed":  # slice CB: anything else, a missing word included, is "all": a damaged word is not a choice somebody made
        request["scope"] = "changed"
    return request


def check_view(row: TaskCheck) -> dict[str, Any]:
    """A check as a page reads it. `result` and `headline` only once it is done and its record is a real report: a half-written or empty one is never turned into a sentence about the change."""
    result = row.result if row.status == "done" and isinstance(row.result, dict) and isinstance(row.result.get("did_not_run"), list) else None
    asked = request_of(row)
    return {
        "id": row.id, "run_id": row.run_id, "status": row.status, "outcome": row.outcome,
        "headline": headline(row.outcome, result["did_not_run"]) if result is not None and row.outcome in OUTCOMES else "",
        "tests_choice": row.tests_choice, "request": {k: v for k, v in asked.items() if k != "confirmed"},
        "created_at": row.created_at, "updated_at": row.updated_at, "error": row.error, "result": result,
    }


class TaskChecks:
    def __init__(
        self, db: Database, runner: JobRunner, checks: CheckRunner, runs: TaskRuns, work_root: Path, installer: PackageInstaller, stops: CheckStops | None = None,
    ) -> None:
        self.db = db
        self.runner = runner
        self.checks = checks  # the sandbox: the real one, or a scripted one in a test
        self.runs = runs
        self.work_root = Path(work_root)  # where a check's throwaway copy is made; each is its own folder, named by the check's id
        self.installer = installer  # the project's packages (slice AV): read, installed into a saved folder, and handed to the tests
        self.stops = stops if stops is not None else CheckStops()  # the Builder's, so a press in one request reaches a check started in another (slice BT)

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
        return sandbox_state(self.checks)

    def _offers(self, root: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Every (folder, test command) the project offers and the ones that are not, with the reason: `check_request.offers`, which a run that checks its own change asks too."""
        return offers(self.installer, root)

    def preview(self, rid: str, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """What a check of this run's change would do, before anything is made. The folder is read (bounded); no model is asked, no network is used and no container is started; the folder's path
        is not in the answer."""
        row = self._run(rid, user)
        proposals = self._proposals(row)
        folder = self._folder(row)
        plan = survey(folder)
        offered, not_offered = self._offers(folder)
        paths = sorted(p.path for p in proposals)
        for item in offered:  # what "only the tests named for the changed files" would run, for the commands that take file names (names only: no file is opened)
            item["selection"] = selection_info(check_copy.select_tests(item["id"], folder, item["folder"], paths)) if item["id"] in check_copy.SCOPED_COMMANDS else None
        return {
            "run_id": row.id, "files": sorted(p.path for p in proposals),
            "copy": {"files": plan.files, "bytes": plan.bytes, "skipped": dict(plan.skipped), "refused": plan.refused},
            "sandbox": self._sandbox(),
            "tests": offered, "not_offered": not_offered,
            "sends": SENDS, "sends_packages": SENDS_PACKAGES,
            "limits": {
                "tests_timeout_s": TEST_LIMITS.timeout_s, "tests_memory": TEST_LIMITS.memory, "install_timeout_s": INSTALL_LIMITS.timeout_s,
                "copy_max_files": check_copy.COPY_MAX_FILES, "copy_max_bytes": check_copy.COPY_MAX_BYTES, "output_chars": OUTPUT_SHOWN,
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

    def _request_for(self, root: Path, tests: str, folder: str, install: bool, confirm_packages_sent: bool, scope: str = "all") -> dict[str, Any]:
        """What this start asks for, or a `BadRequest` in words (nothing is made for a refusal): `check_request.request_for`, the one place that decides it."""
        return request_for(self.installer, root, tests, folder, install, confirm_packages_sent, scope)

    def start(
        self, rid: str, tests: str, user: str = LOCAL_USER_ID, *, folder: str = "", install: bool = False, confirm_packages_sent: bool = False, scope: str = "all",
    ) -> dict[str, Any]:
        """Make the check and hand it to the background. Every refusal is raised here, in the person's own request, and makes no row."""
        if not isinstance(tests, str) or tests not in TEST_CHOICES:
            raise BadRequest(f"That is not one of the test commands the check knows: {', '.join(TEST_CHOICES)}.")
        run = self._run(rid, user)
        if run.status == "working":
            raise WrongState("This run is still going. Wait for it to pause or end, then check its change.")
        proposals = self._proposals(run)
        root = self._folder(run)
        request = self._request_for(root, tests, folder, install, confirm_packages_sent, scope)
        plan = survey(root)
        if plan.refused:
            raise BadRequest(plan.refused)
        cid, stamp = uuid.uuid4().hex, _stamp()
        with _START, self.db.session() as s:
            if s.execute(select(TaskCheck.id).where(TaskCheck.run_id == run.id, TaskCheck.status == "working")).first() is not None:
                raise WrongState("A check of this run is already going. Wait for it to finish.")
            if s.execute(select(TaskApply.id).where(TaskApply.run_id == run.id, TaskApply.status == "applying")).first() is not None:
                raise WrongState("This change is being applied right now. Wait for it to end, then check it.")  # a copy made while files are being replaced would be a mix of old and new
            if s.execute(select(TaskApply.id).where(TaskApply.run_id == run.id, TaskApply.commit_state == "committing")).first() is not None:
                raise WrongState("A commit of this change is being made right now. Wait for it to end, then check it.")
            s.add(TaskCheck(
                id=cid, created_at=stamp, updated_at=stamp, user_id=run.user_id, run_id=run.id, status="working", outcome="", tests_choice=tests, result={"request": request}, error="",
                proposals_digest=digest_of(proposals),  # which change this check is about: the apply step shows what the last check found about THESE proposals and nothing else
            ))
            self.stops.event(cid)  # its stop signal exists from the moment the row does, so a press can never find a working check with none
        try:
            self.runner.submit(self._execute, cid)
        except BaseException:
            self.stops.drop(cid)
            raise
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
                raise WrongState("This check is still going. Stop it or wait for it to finish, then delete it.")
            s.delete(row)

    def stop(self, rid: str, cid: str, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """Ask a working check to stop (slice BT, docs/stop-a-check.md). The check is returned as it is NOW: still `working`, because its own job ends it (the sandbox call in progress is killed and
        no other starts, normally within a couple of seconds); a page polls until it says `stopped`. 404 for a check that is not this person's, 409 for one that is not working. A working check that no
        job holds a signal for (a worker that died) is ended here, so it is never left `working` for ever."""
        with self.db.session() as s:
            row = self._check_row(s, rid, cid, user)
            working = row.status == "working"
        if not working:
            raise WrongState("This check is not going, so there is nothing to stop.")
        if not self.stops.request(cid):
            self._stopped(cid)
        return self.get(rid, cid, user)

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
                # what the check was asked for stays on the failed row too, so the page can still say "Install: yes, in backend"
                row.status, row.outcome, row.result, row.error, row.updated_at = "failed", "", {"request": request_of(row)}, message, _stamp()

    def _stopped(self, cid: str) -> None:
        """Record that the person stopped this check: `stopped`, with no outcome and no report (what it was asked for stays, as on a failed one). Only a check that is still `working` is changed, in
        one statement: a stop that comes just after the check finished must not turn its report into a stop."""
        with self.db.session() as s:
            row = s.get(TaskCheck, cid)
            if row is None:  # a run deleted while its check worked takes the check with it
                return
            asked = request_of(row)
            s.execute(
                update(TaskCheck).where(TaskCheck.id == cid, TaskCheck.status == "working").values(
                    status="stopped", outcome="", result={"request": asked}, error=STOPPED_WORDS, updated_at=_stamp(),
                )
            )

    def _execute(self, cid: str) -> None:
        """Make the copy, run the checks, record how it ended. Never raises: a thread pool would swallow it. The copy is removed by `run_checks` whatever happens.

        A stop (`Cancelled`, a `BaseException` on purpose: see `sandbox.docker.Cancelled`) is caught here by name and recorded as `stopped`; the signal is dropped when the job ends, whichever way.

        The request (folder, install, confirmation, scope) is read back from the saved row, not carried in memory, so a check that a restart re-runs asks for exactly what the person asked for. When
        the person did not confirm that package names are sent, the installer is bound to `allow_network=False`: a saved copy that has gone by now is a plain "could not install", never a
        silent download."""
        stop = self.stops.event(cid)
        try:
            with self.db.session() as s:
                check = s.get(TaskCheck, cid)
                run = s.get(TaskRun, check.run_id) if check is not None else None
                request = request_of(check) if check is not None else dict(_NO_REQUEST)
            if check is None or run is None:
                return
            installer = Bound(self.installer, request["confirmed"]) if request["install"] else None
            report = run_checks(
                self._folder(run), self._proposals(run), check.tests_choice, self.checks, self.work_root / cid, folder=request["folder"], installer=installer, stop=stop,
                scope=request.get("scope", "all"),
            )
            self._finish(cid, {**report.as_dict(), "request": request})
        except Cancelled:
            self._stopped(cid)
        except (CheckRefused, BuilderError, FolderRefused) as exc:  # said in words: a project too large to copy, a folder that moved, a test folder that is not in the project
            self._fail(cid, str(exc))
        except Exception as exc:  # noqa: BLE001 - recorded without its text (it could hold a path), and logged for whoever runs the server
            log.exception("task check %s failed", cid)
            self._fail(cid, f"{unexpected_error(exc)} The server's log has the details.")
        finally:
            self.stops.drop(cid)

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
