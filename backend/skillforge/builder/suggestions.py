"""Suggestion runs: ideas for a repository, asked of a model in the background and polled like a build.

The same code as `skillforge suggest` runs (the graph, a review pass and an ideas pass, grounding that drops what cites nothing real);
what is new is only the bookkeeping: a run is a row in the database, so the result survives a reload and a click cannot spend the
quota twice. The repository's path stays in the row; the pages are shown the folder's name.
"""

from __future__ import annotations

import logging
import re
import threading
import uuid
from collections.abc import Callable

from sqlalchemy import select, update

from ..ai.service import stoppable
from ..cancelled import Cancelled
from ..db import LOCAL_USER_ID, Database, SuggestRun, now_text
from ..graph.build import build_graph
from ..providers import LLMProvider, ProviderError
from ..suggest.pipeline import suggest as run_suggest
from .errors import BadRequest, SessionNotFound, WrongState
from .job_stops import STOPPED_RUN, JobStops, look
from .jobs import JobRunner
from .errors import BuilderError, UpstreamError
from .repository import clean_focus, display_name, read_failure, resolve_repo, source_of
from ..plain import unexpected_error

_ID = re.compile(r"^[0-9a-f]{32}\Z")
_START = threading.Lock()  # one check-then-add at a time: two clicks cannot both start a run for the same folder
log = logging.getLogger(__name__)


def run_view(row: SuggestRun) -> dict:
    return {
        "id": row.id, "status": row.status, "repo": row.repo_name, "focus": row.focus, "with_ideas": row.with_ideas,
        "result": row.result, "error": row.error, "retryable": row.retryable, "created_at": row.created_at, "updated_at": row.updated_at,
    }


class SuggestRuns:
    def __init__(self, db: Database, runner: JobRunner, provider_for: Callable[[str], LLMProvider], stops: JobStops | None = None) -> None:
        self.db = db
        self.runner = runner
        self.provider_for = provider_for  # the model for a person's run, by their id (ModelAccess.provider_for): the owner's, their own, or the shared one
        # The stop signal of every run that is working (slice CK). The Builder hands in its own, so a press that arrives through another service object finds the job; one made without it
        # (a test, a direct caller) has a registry of its own and works as before.
        self.stops = stops if stops is not None else JobStops()

    def _row(self, s, rid: str, user: str | None) -> SuggestRun:
        """A run, if it is `user`'s. Someone else's is "no such run", the very answer for one that never existed. `user` has no default so a caller cannot forget it;
        only the background job passes None (it acts for the run's own owner)."""
        row = s.get(SuggestRun, rid) if _ID.match(rid or "") else None
        if row is None or (user is not None and row.user_id != user):
            raise SessionNotFound("There is no such suggestion run.")
        return row

    def start(self, path: object, focus: object = None, with_ideas: bool = True, user: str = LOCAL_USER_ID) -> dict:
        found = resolve_repo(path)  # before any model is asked (a link is downloaded here)
        stored = source_of(found)
        focus_text = clean_focus(focus)
        rid, stamp = uuid.uuid4().hex, now_text()
        with _START, self.db.session() as s:
            running = s.execute(  # this person's own: a second click gets their run, never somebody else's
                select(SuggestRun).where(
                    SuggestRun.status == "working", SuggestRun.repo == stored, SuggestRun.focus == focus_text, SuggestRun.user_id == user,
                )
            ).scalars().first()
            if running is not None:  # a second click while the model is still being asked gets that run, not another one
                return run_view(running)
            s.add(SuggestRun(
                id=rid, created_at=stamp, updated_at=stamp, status="working", repo=stored, repo_name=display_name(stored),
                focus=focus_text, with_ideas=with_ideas, result=None, error="", retryable=False, user_id=user,
            ))
            stop = self.stops.begin(rid)  # made with the row, before the job is handed over: a press can never find a working run with no signal
        self._submit(rid, stop)
        return self.get(rid, user)

    def seed_for(self, rid: str, idea: object, user: str = LOCAL_USER_ID) -> dict:
        """The seed for a build from one idea of a finished run: the run's own folder and focus, and the places that idea cited.
        Nothing comes from the page, so a build can only ever be about the repository its idea was made for."""
        with self.db.session() as s:
            row = self._row(s, rid, user)
            if row.status != "done" or not row.result:
                raise BadRequest("That suggestion run is not finished (or it failed), so there is nothing to build from.")
            repo, focus, ideas, snapshot = row.repo, row.focus, list(row.result.get("suggestions", [])), row.result.get("snapshot")
        if not isinstance(idea, int) or isinstance(idea, bool) or not 0 <= idea < len(ideas):
            raise BadRequest("Say which idea of the run to build from: idea is its position in the run, counting from 0.")
        item = ideas[idea]
        if item.get("category") not in ("skill", "automation") or not item.get("evidence_nodes"):
            raise BadRequest("Only a skill or automation idea that cites a place can start a build.")
        return {"repo": repo, "focus": focus, "nodes": list(item["evidence_nodes"]), "snapshot": snapshot}

    def get(self, rid: str, user: str = LOCAL_USER_ID) -> dict:
        with self.db.session() as s:
            return run_view(self._row(s, rid, user))

    def list(self, limit: int = 30, user: str = LOCAL_USER_ID) -> list[dict]:
        with self.db.session() as s:
            rows = s.execute(select(SuggestRun).where(SuggestRun.user_id == user).order_by(SuggestRun.created_at.desc()).limit(limit)).scalars().all()
            return [
                {**{k: v for k, v in run_view(r).items() if k != "result"}, "ideas": len((r.result or {}).get("suggestions", []))}
                for r in rows
            ]

    def retry(self, rid: str, user: str = LOCAL_USER_ID) -> dict:
        """Run it again after it failed, or after the person stopped it (slice CK): the same repository and focus."""
        with self.db.session() as s:
            self._row(s, rid, user)
            claimed = s.execute(
                update(SuggestRun).where(SuggestRun.id == rid, SuggestRun.status.in_(("failed", "stopped")))
                .values(status="working", error="", retryable=False, updated_at=now_text())
            ).rowcount == 1
            if claimed:
                stop = self.stops.begin(rid)  # a NEW event: the stopped job may still be ending, holding the old (set) one
        if not claimed:
            raise WrongState("Only a run that failed or was stopped can be run again.")
        self._submit(rid, stop)
        return self.get(rid, user)

    def _submit(self, rid: str, stop: threading.Event) -> None:
        """Hand a job to the runner with its stop signal. A runner that refuses it must not leave a signal nobody will ever end."""
        try:
            self.runner.submit(self._execute, rid, stop)
        except BaseException:
            self.stops.end(rid, stop)
            raise

    def stop(self, rid: str, user: str = LOCAL_USER_ID) -> dict:
        """Ask a working run to stop (slice CK, docs/stop-a-job.md). The run is returned as it is NOW: still `working`, because its own job ends it (a model request already sent is allowed to come
        back, and its answer is thrown away); a page polls until it says `stopped`. 404 for a run that is not this person's, 409 for one that is not working. A working run that no job holds a signal for
        (a worker that died) is ended here, so it is never left `working` for ever."""
        with self.db.session() as s:
            working = self._row(s, rid, user).status == "working"
        if not working:
            raise WrongState("This run is not going, so there is nothing to stop.")
        if not self.stops.request(rid):
            self._finish(rid, "stopped", error=STOPPED_RUN, retryable=True)
        return self.get(rid, user)

    def _finish(self, rid: str, status: str, *, result: dict | None = None, error: str = "", retryable: bool = False) -> None:
        with self.db.session() as s:
            s.execute(
                update(SuggestRun).where(SuggestRun.id == rid, SuggestRun.status == "working")  # only a working run is changed: a stop that comes just after the run ended changes nothing
                .values(status=status, result=result, error=error, retryable=retryable, updated_at=now_text())
            )

    def _execute(self, rid: str, stop: threading.Event | None = None) -> None:
        """Run one suggestion pass and record how it ended. Never raises: a thread pool would swallow it.

        A stop (`Cancelled`, a BaseException on purpose: see `cancelled.py`) is caught here BY NAME and recorded as `stopped` with no result; the signal is ended when the job ends, whichever way. It is
        looked at before the repository is fetched and before its graph is built (no model is asked there), and by the model's own copy before every call."""
        with self.db.session() as s:
            row = self._row(s, rid, None)  # a background job acts for the run's own owner
            repo, focus, with_ideas, owner = row.repo, row.focus, row.with_ideas, row.user_id
        try:
            look(stop)
            provider = self.provider_for(owner)  # whose spending this is: the person the run belongs to
            if stop is not None:
                provider = stoppable(provider, stop)
            try:
                found = resolve_repo(repo)  # a link not used for a while is downloaded again
            except BuilderError as exc:  # the folder is gone, or GitHub could not be reached: said without any path
                self._finish(rid, "failed", error=str(exc), retryable=isinstance(exc, UpstreamError))
                return
            look(stop)
            try:
                g = build_graph(found.folder, focus=focus)
            except (OSError, ValueError) as exc:  # only reading the folder: a ValueError later is not the folder's fault
                self._finish(rid, "failed", error=read_failure(exc))
                return
            result = run_suggest(g, provider, with_ideas=with_ideas).to_dict()
            if found.snapshot is not None:  # the copy these ideas were made from: a build started from one of them records its evidence from that copy
                result["snapshot"] = found.snapshot.stamp
            self._finish(rid, "done", result=result)
        except Cancelled:
            self._finish(rid, "stopped", error=STOPPED_RUN, retryable=True)
        except ProviderError as exc:  # a missing key or an unreachable model: running it again can help
            self._finish(rid, "failed", error=str(exc), retryable=True)
        except Exception as exc:  # noqa: BLE001 - recorded for the person (without text that could hold a path), and logged for whoever runs the server
            log.exception("suggestion run %s failed", rid)
            self._finish(rid, "failed", error=f"{unexpected_error(exc)} The server's log has the details.")
        finally:
            if stop is not None:
                self.stops.end(rid, stop)
