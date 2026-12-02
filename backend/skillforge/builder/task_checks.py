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
from ..conductor.check_copy import CheckRefused, offered_tests, survey
from ..conductor.check_parse import OUTPUT_SHOWN
from ..conductor.checks import OUTCOMES, SUITES, TEST_CHOICES, TEST_LABELS, TEST_LIMITS, CheckRunner, FolderRefused, headline, plain_test_folder, run_checks
from ..conductor.install import InstallPlan, InstallResult, PackageInstaller
from ..conductor.runner import RunState
from ..db import LOCAL_USER_ID, Database, TaskCheck, TaskRun
from ..library.remove import remove_tree
from ..sandbox import INSTALL_LIMITS
from .errors import BadRequest, BuilderError, SessionNotFound, WrongState
from .jobs import JobRunner
from .repository import display_name, resolve_repo, source_of
from .task_runs import TaskRuns, _stamp

CHECK_LIST_MAX = 10  # checks one list shows (a run is checked a few times, not hundreds)
_ID = re.compile(r"^[0-9a-f]{32}\Z")
_START = threading.Lock()  # one check-then-add at a time: two clicks cannot both start a check of the same run
log = logging.getLogger(__name__)

SENDS = (
    "Nothing leaves this computer, and no model is asked, unless you ask to install the project's packages (see the box below, which says what that sends). A copy of the project is made in this "
    "server's data folder and put into a local Docker container that has no network. The container sees the copy, never your folder, and the copy is deleted when the check ends. The copy "
    "leaves out names that look like keys or secrets, the folders of the tool and of installed packages, links, and very large files. If you choose to run tests, the project's own test code "
    "runs inside that container."
)
SENDS_PACKAGES = (
    "Installing sends the names and versions of the packages the project lists to the public registry (pypi.org for Python, registry.npmjs.org for Node). No file contents leave, and no "
    "package's setup code is run: only prebuilt Python wheels, and npm with its install scripts switched off. The packages are saved on this computer, so the same list is not sent again. "
    "The tests then run with no network."
)
CONFIRM_PACKAGES = (
    "Installing these packages sends their names and versions to the public package registry. Nothing has been sent: tick the box that confirms it, then start the check again."
)
NOT_RUN = (
    "Tests for any other runner (jest, vitest and the like).",
    "Packages that need compiling or another setup step, that come from a private index, a URL or git, or that a list does not pin to the public registry: they are refused with the reason, "
    "and the tests are then not run.",
    "Linting, type checking, builds and security scans.",
    "Whether the change is right: a check finds the problems it can see, and a change can pass every check and still be wrong.",
)
_NOUN = {"python-unittest": "Python unittest", "python-pytest": "Python pytest", "node-test": "Node"}  # what to call the tests of a command that the project does not have
_NO_REQUEST = {"folder": "", "install": False, "confirmed": False}  # what a record without a usable request is run as: exactly the check that existed before packages could be installed


def request_of(row: TaskCheck) -> dict[str, Any]:
    """What the check was asked for: the folder the tests start in, whether to install the project's packages, and whether the person confirmed that their names are sent. It is kept in the
    row's `result` while the check works (no column of its own) and written into the report when it ends. A record that does not have all three in the right form, or whose folder is not a plain
    one, is read as the plain check with no install: a damaged record never becomes a check with consent nobody gave."""
    raw = row.result.get("request") if isinstance(row.result, dict) else None
    if not (isinstance(raw, dict) and isinstance(raw.get("folder"), str) and isinstance(raw.get("install"), bool) and isinstance(raw.get("confirmed"), bool)):
        return dict(_NO_REQUEST)
    try:
        folder = plain_test_folder(raw["folder"])
    except FolderRefused:
        return dict(_NO_REQUEST)
    return {"folder": folder, "install": raw["install"], "confirmed": raw["install"] and raw["confirmed"]}


def check_view(row: TaskCheck) -> dict[str, Any]:
    """A check as a page reads it. `result` and `headline` only once it is done and its record is a real report: a half-written or empty one is never turned into a sentence about the change."""
    result = row.result if row.status == "done" and isinstance(row.result, dict) and isinstance(row.result.get("did_not_run"), list) else None
    asked = request_of(row)
    return {
        "id": row.id, "run_id": row.run_id, "status": row.status, "outcome": row.outcome,
        "headline": headline(row.outcome, result["did_not_run"]) if result is not None and row.outcome in OUTCOMES else "",
        "tests_choice": row.tests_choice, "request": {"folder": asked["folder"], "install": asked["install"]},
        "created_at": row.created_at, "updated_at": row.updated_at, "error": row.error, "result": result,
    }


class _Bound:
    """The installer as `run_checks` uses it (`install(kind, root, folder)`), with the one thing the person decided fixed in it: whether the network may be used. A check asked for without the
    confirmation that package names are sent (the packages were saved then) gets `allow_network=False`, so if they are gone by the time it runs nothing is sent."""

    def __init__(self, installer: PackageInstaller, allow_network: bool) -> None:
        self._installer = installer
        self._allow_network = allow_network

    def install(self, kind: str, root: Path, folder: str = "") -> InstallResult:
        return self._installer.install(kind, root, folder, allow_network=self._allow_network)


def _install_view(plan: InstallPlan) -> dict[str, Any]:
    """What an install of this list would do, as the page reads it: what was read, how many packages, the reasons a list is refused (fixed words, line numbers and strict tokens only), the
    date of the saved copy (never where it is kept) and whether starting would use the network."""
    return {
        "kind": plan.kind, "files": list(plan.files), "packages": plan.packages, "install_scripts": plan.install_scripts, "floating": plan.floating, "refused": list(plan.refused),
        "cached": {"installed_at": plan.cached.installed_at, "floating": plan.cached.floating} if plan.cached is not None else None,
        "needs_network": not plan.refused and plan.cached is None,
    }


class TaskChecks:
    def __init__(self, db: Database, runner: JobRunner, checks: CheckRunner, runs: TaskRuns, work_root: Path, installer: PackageInstaller) -> None:
        self.db = db
        self.runner = runner
        self.checks = checks  # the sandbox: the real one, or a scripted one in a test
        self.runs = runs
        self.work_root = Path(work_root)  # where a check's throwaway copy is made; each is its own folder, named by the check's id
        self.installer = installer  # the project's packages (slice AV): read, installed into a saved folder, and handed to the tests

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

    def _offers(self, root: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Every (folder, test command) the project offers, each with what an install of its packages would do, and the ones that are NOT offered with the reason. The packages are read once for
        each (kind, folder). `python-pytest` is offered only where `pytest` is among the project's own packages: the check never adds a package the project did not list. Nothing here uses
        the network or a container."""
        plans: dict[tuple[str, str], InstallPlan] = {}
        offered: list[dict[str, Any]] = []
        not_offered: list[dict[str, Any]] = []
        for offer in offered_tests(root):
            kind = SUITES[offer.command].kind
            plan = plans.setdefault((kind, offer.folder), self.installer.plan(kind, root, offer.folder))
            item = {"id": offer.command, "folder": offer.folder, "label": TEST_LABELS[offer.command]}
            if offer.command == "python-pytest" and not plan.has_pytest:
                reason = "The project's packages cannot be read, so it is not known whether pytest is among them." if plan.refused else "pytest is not among the project's packages."
                not_offered.append({**item, "reason": reason})
            else:
                offered.append({**item, "install": _install_view(plan)})
        return offered, not_offered

    def preview(self, rid: str, user: str = LOCAL_USER_ID) -> dict[str, Any]:
        """What a check of this run's change would do, before anything is made. The folder is read (bounded); no model is asked, no network is used and no container is started; the folder's path
        is not in the answer."""
        row = self._run(rid, user)
        proposals = self._proposals(row)
        folder = self._folder(row)
        plan = survey(folder)
        offered, not_offered = self._offers(folder)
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

    def _request_for(self, root: Path, tests: str, folder: str, install: bool, confirm_packages_sent: bool) -> dict[str, Any]:
        """What this start asks for, or a `BadRequest` in words (nothing is made for a refusal). The test command must be one the project offers in that folder; an install must be possible
        (the readers accept the list, pytest is among the packages for the pytest command) and, unless the packages are already saved, the person must have confirmed that their names are sent."""
        try:
            where = plain_test_folder(folder)
        except FolderRefused as exc:
            raise BadRequest(str(exc)) from exc
        if tests == "none":
            if install:
                raise BadRequest("Installing packages is for running tests. Choose a test command, or leave Install unticked.")
            if where:
                raise BadRequest("A folder is for running tests. Choose a test command, or leave the folder empty.")
            return {"folder": "", "install": False, "confirmed": False}
        if not any(o.command == tests and o.folder == where for o in offered_tests(root)):
            place = f' in "{where}"' if where else ""
            raise BadRequest(f'The project has no {_NOUN[tests]} tests{place} that the check could find, so it cannot run them. Choose "{TEST_LABELS["none"]}" or another command.')
        if not install:  # the confirmation belongs to an install: without one it is ignored, not stored
            if tests == "python-pytest":
                raise BadRequest("pytest has to be among the project's packages, so Install must be ticked for it.")
            return {"folder": where, "install": False, "confirmed": False}
        plan = self.installer.plan(SUITES[tests].kind, root, where)
        if plan.refused:
            raise BadRequest(f"These packages cannot be installed: {'; '.join(plan.refused)}")
        if tests == "python-pytest" and not plan.has_pytest:
            raise BadRequest("pytest is not among the project's packages.")
        if plan.cached is None and not confirm_packages_sent:
            raise BadRequest(CONFIRM_PACKAGES)
        return {"folder": where, "install": True, "confirmed": bool(confirm_packages_sent)}

    def start(
        self, rid: str, tests: str, user: str = LOCAL_USER_ID, *, folder: str = "", install: bool = False, confirm_packages_sent: bool = False,
    ) -> dict[str, Any]:
        """Make the check and hand it to the background. Every refusal is raised here, in the person's own request, and makes no row."""
        if not isinstance(tests, str) or tests not in TEST_CHOICES:
            raise BadRequest(f"That is not one of the test commands the check knows: {', '.join(TEST_CHOICES)}.")
        run = self._run(rid, user)
        if run.status == "working":
            raise WrongState("This run is still going. Wait for it to pause or end, then check its change.")
        self._proposals(run)
        root = self._folder(run)
        request = self._request_for(root, tests, folder, install, confirm_packages_sent)
        plan = survey(root)
        if plan.refused:
            raise BadRequest(plan.refused)
        cid, stamp = uuid.uuid4().hex, _stamp()
        with _START, self.db.session() as s:
            if s.execute(select(TaskCheck.id).where(TaskCheck.run_id == run.id, TaskCheck.status == "working")).first() is not None:
                raise WrongState("A check of this run is already going. Wait for it to finish.")
            s.add(TaskCheck(id=cid, created_at=stamp, updated_at=stamp, user_id=run.user_id, run_id=run.id, status="working", outcome="", tests_choice=tests, result={"request": request}, error=""))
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
                # what the check was asked for stays on the failed row too, so the page can still say "Install: yes, in backend"
                row.status, row.outcome, row.result, row.error, row.updated_at = "failed", "", {"request": request_of(row)}, message, _stamp()

    def _execute(self, cid: str) -> None:
        """Make the copy, run the checks, record how it ended. Never raises: a thread pool would swallow it. The copy is removed by `run_checks` whatever happens.

        The request (folder, install, confirmation) is read back from the saved row, not carried in memory, so a check that a restart re-runs asks for exactly what the person asked for. When
        the person did not confirm that package names are sent, the installer is bound to `allow_network=False`: a saved copy that has gone by now is a plain "could not install", never a
        silent download."""
        try:
            with self.db.session() as s:
                check = s.get(TaskCheck, cid)
                run = s.get(TaskRun, check.run_id) if check is not None else None
                request = request_of(check) if check is not None else dict(_NO_REQUEST)
            if check is None or run is None:
                return
            installer = _Bound(self.installer, request["confirmed"]) if request["install"] else None
            report = run_checks(
                self._folder(run), self._proposals(run), check.tests_choice, self.checks, self.work_root / cid, folder=request["folder"], installer=installer,
            )
            self._finish(cid, {**report.as_dict(), "request": request})
        except (CheckRefused, BuilderError, FolderRefused) as exc:  # said in words: a project too large to copy, a folder that moved, a test folder that is not in the project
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
