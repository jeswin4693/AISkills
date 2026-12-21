"""Engine, sessions and migrations. SQLite in the per-user data folder by default; any SQLAlchemy URL works.

Set SKILLFORGE_DATABASE_URL to use another database (for example PostgreSQL, with its driver installed). The tables
are created by Alembic migrations that run when the app starts, never by `create_all`, so the schema has one history.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.util import CommandError
from sqlalchemy import Engine, create_engine, event, select, update
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, sessionmaker

from ..graph.store import data_dir
from .models import BuildSession, EvalRun, Job, ScanRun, SuggestRun, TaskApply, TaskCheck, TaskRun

MIGRATIONS = Path(__file__).parent / "migrations"

# What a person reads when the data folder holds a database version this copy of the code does not know (docs quote these words).
NEWER_DATABASE = (
    "This data folder was written by a newer version of SkillForge (its database version is not known to this copy), "
    "so your data was not changed. Update this copy of the code, or point SKILLFORGE_DATA_DIR at another folder."
)
_UNKNOWN_REVISION = re.compile(r"Can't locate revision identified by '(.*)'")  # Alembic's own words for a version it has no migration for


class NewerDatabaseError(ValueError):
    """The database's stored version is one this code has no migration for: a newer copy wrote it. No table or row was changed. A ValueError, so the command line prints it as one line."""


def default_url() -> str | URL:
    env = os.environ.get("SKILLFORGE_DATABASE_URL", "").strip()
    if env:
        return env
    return URL.create("sqlite", database=str(data_dir() / "skillforge.db"))


def now_text() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Database:
    def __init__(self, url: str | URL | None = None) -> None:
        url = url or default_url()
        self.engine: Engine = create_engine(url)
        if self.engine.dialect.name == "sqlite":
            if self.engine.url.database not in (None, "", ":memory:"):
                Path(self.engine.url.database).parent.mkdir(parents=True, exist_ok=True)
            event.listen(self.engine, "connect", _sqlite_settings)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Session]:
        """One short transaction: committed when the block ends, rolled back if it raises."""
        s = self._sessions()
        try:
            yield s
            s.commit()
        except BaseException:
            s.rollback()
            raise
        finally:
            s.close()

    def migrate(self, revision: str = "head") -> None:
        """Bring the schema to the latest version (or to `revision`). Safe to run on every start."""
        config = Config()
        config.set_main_option("script_location", str(MIGRATIONS))
        try:
            with self.engine.begin() as connection:  # Alembic fails at the lookup of the stored version, before it writes anything (a test compares every table and row); the transaction is only a safety net
                config.attributes["connection"] = connection
                command.upgrade(config, revision)
        except CommandError as exc:
            unknown = _UNKNOWN_REVISION.fullmatch(str(exc))
            if unknown is None or unknown.group(1) == revision:  # any other trouble, or a TARGET that does not exist (a mistake in the caller, not a newer data folder), keeps its own words
                raise
            raise NewerDatabaseError(NEWER_DATABASE) from exc

    def recover_interrupted(self) -> int:
        """After a restart nothing is really running: mark the work that was, so the person can retry it."""
        stamp = now_text()
        with self.session() as s:
            jobs = s.execute(select(Job).where(Job.status.in_(("queued", "running")))).scalars().all()
            for job in jobs:
                job.status, job.finished_at = "failed", stamp
                job.error = "The server stopped while this was running."
            s.execute(
                update(BuildSession).where(BuildSession.status == "working").values(
                    status="failed", retryable=True, updated_at=stamp,
                    error="The server stopped while this was running. Retry to run that step again.",
                )
            )
            runs = s.execute(
                update(SuggestRun).where(SuggestRun.status == "working").values(
                    status="failed", retryable=True, updated_at=stamp,
                    error="The server stopped while this was running. Retry to run it again.",
                )
            )
            tests = s.execute(
                update(EvalRun).where(EvalRun.status == "working").values(
                    status="failed", retryable=True, updated_at=stamp,
                    error="The server stopped while this was running. Retry to run it again.",
                )
            )
            scans = s.execute(
                update(ScanRun).where(ScanRun.status == "working").values(
                    status="failed", retryable=True, updated_at=stamp,
                    error="The server stopped while this was running. Retry to run it again.",
                )
            )
            task_runs = s.execute(  # a run that was WAITING for a person (paused) is still waiting: only one that was in the middle of a step is lost, and its saved steps stay
                update(TaskRun).where(TaskRun.status == "working").values(
                    status="failed", retryable=True, updated_at=stamp, stop_requested=False,  # a stop asked before the restart must not silently cancel the retry
                    error="The server stopped while this was running. Retry to go on from the saved steps.",
                )
            )
            task_checks = s.execute(  # a check's copy was being made or run in the sandbox: nothing is waiting for a person here, so it is simply lost, and pressing Check again makes a new one
                update(TaskCheck).where(TaskCheck.status == "working").values(
                    status="failed", updated_at=stamp, error="The server stopped while this was running. Press Check the change again.",
                )
            )
            applies = s.execute(  # an apply that was writing when the server stopped: SOME files may already be changed, so it is not failed and not forgotten; it becomes `interrupted`, which still holds its backup and is the state Undo accepts any mix of old and new files in
                update(TaskApply).where(TaskApply.status == "applying").values(
                    status="interrupted", updated_at=stamp,
                    error="The server stopped while this was writing. Some files may already be changed. Use Restore the originals.",
                )
            )
            commits = s.execute(  # a commit that was being made: the branch may or may not exist now. The apply itself is untouched (its way back is intact), only the commit's own state changes, and the words name the branch without claiming either
                update(TaskApply).where(TaskApply.commit_state == "committing").values(
                    commit_state="interrupted", updated_at=stamp,
                    commit_error="The server stopped while the branch '" + TaskApply.commit_branch + "' was being made. It may or may not exist: check with git branch. "
                    "This change is still applied, and you can undo it or keep it.",
                )
            )
            return len(jobs) + runs.rowcount + tests.rowcount + scans.rowcount + task_runs.rowcount + task_checks.rowcount + applies.rowcount + commits.rowcount

    def close(self) -> None:
        self.engine.dispose()


def _sqlite_settings(dbapi_connection, _record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")  # SQLite ignores foreign keys unless asked
    cursor.execute("PRAGMA busy_timeout=5000")  # wait for a short lock instead of failing at once
    cursor.execute("PRAGMA journal_mode=WAL")  # readers do not block the one writer
    cursor.close()
