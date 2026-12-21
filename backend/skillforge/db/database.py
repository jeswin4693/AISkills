"""Engine, sessions and migrations. SQLite in the per-user data folder by default; any SQLAlchemy URL works.

Set SKILLFORGE_DATABASE_URL to use another database (for example PostgreSQL, with its driver installed). The tables
are created by Alembic migrations that run when the app starts, never by `create_all`, so the schema has one history.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.script.revision import RevisionError
from alembic.util import CommandError
from sqlalchemy import Engine, create_engine, event, select, update
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, sessionmaker

from ..graph.store import data_dir
from .models import BuildSession, EvalRun, Job, ScanRun, SuggestRun, TaskApply, TaskCheck, TaskRun

log = logging.getLogger(__name__)

MIGRATIONS = Path(__file__).parent / "migrations"

# What a person reads when the data folder holds a database version this copy of the code does not know (docs quote these words).
NEWER_DATABASE = (
    "This data folder was written by a newer version of SkillForge (its database version is not known to this copy), "
    "so your data was not changed. Update this copy of the code, or point SKILLFORGE_DATA_DIR at another folder."
)
_UNKNOWN_REVISION = re.compile(r"Can't locate revision identified by '(.*)'")  # Alembic's own words for a version it has no migration for


class NewerDatabaseError(ValueError):
    """The database's stored version is one this code has no migration for: a newer copy wrote it. No table or row was changed. A ValueError, so the command line prints it as one line."""


# A copy of the database is made before an upgrade (slice CP, docs/database.md "Back up, restore, move"). The docs quote these words, the name's shape and the number kept.
BACKUPS_KEPT = 3  # the newest copies kept; older ones are deleted only after an upgrade FINISHED
BACKUP_FAILED = "SkillForge could not save a copy of your database before upgrading it, so the database was not upgraded and nothing was changed."
BACKUP_FAILED_ADVICE = "Make room in the data folder or check that you may write there, then start it again."
UPGRADE_STOPPED = "The upgrade of your database stopped before it was finished, so the database may be half upgraded."
RESTORE_HEADING = "Restore a copy made before an upgrade"  # the heading in docs/database.md that says how to go back


class MigrationBackupError(ValueError):
    """The copy that must come before an upgrade could not be made, so the upgrade was not started and nothing was changed. A ValueError: the command line prints it as one line."""


class MigrationStopped(ValueError):
    """An upgrade stopped part of the way, AFTER its copy was made: the database may be half upgraded, and the sentence says where the copy is. The cause is chained (and logged)."""


def backup_note(copy: Path) -> str:
    """The line `serve` prints when an upgrade made a copy."""
    return f"Your database was upgraded to this version. A copy of it from before the upgrade is saved as {copy} (the newest {BACKUPS_KEPT} such copies are kept)."


def backup_failed_sentence(reason: str) -> str:
    said = f" What happened: {reason.strip().rstrip('.')}." if reason.strip() else ""
    return f"{BACKUP_FAILED}{said} {BACKUP_FAILED_ADVICE}"


def upgrade_stopped_sentence(copy: Path) -> str:
    return f'{UPGRADE_STOPPED} A copy of it from before the upgrade is saved as {copy}. To go back to it, stop the server and follow "{RESTORE_HEADING}" in docs/database.md.'


def _backup_stamp() -> str:
    """UTC, to the millisecond, so the names sort by time: 20261221T120000123Z."""
    now = datetime.now(timezone.utc)
    return now.strftime("%Y%m%dT%H%M%S") + f"{now.microsecond // 1000:03d}Z"


def _copy_database(source: Path, target: Path) -> None:
    """SQLite's own backup: a consistent copy of the database as the file and its `-wal` hold it together, made while others may be using it."""
    reader = sqlite3.connect(source, timeout=10)
    try:
        writer = sqlite3.connect(target)
        try:
            reader.backup(writer)
        finally:
            writer.close()
    finally:
        reader.close()


def _read_stored_revision(file: Path) -> str | None:
    """The version a database file says it is at (read with plain SQLite, not the engine), or None when it does not say."""
    try:
        connection = sqlite3.connect(file)
        try:
            row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        finally:
            connection.close()
    except sqlite3.Error:
        return None
    return row[0] if row else None


def _remove_partial_copy(copy: Path) -> None:
    """After a copy that failed half way: the half-made file (and the files SQLite makes beside one) go. A name that is not a file (something else is in its way) is never touched."""
    for name in (copy.name, copy.name + "-journal", copy.name + "-wal", copy.name + "-shm"):
        part = copy.with_name(name)
        try:
            if part.is_file():
                part.unlink()
        except OSError:
            pass


def _prune_copies(file: Path, keep: int) -> None:
    """Keep the newest `keep` copies of this database file, found by the time in their NAME (a file's date can be changed by a sync program). Only a name of exactly our shape is ever deleted."""
    shape = re.compile(rf"^{re.escape(file.name)}\.before-[A-Za-z0-9_]+-(\d{{8}}T\d{{9}}Z)\.bak$")
    try:
        found = sorted((found.group(1), item) for item in file.parent.iterdir() if item.is_file() and (found := shape.match(item.name)))
    except OSError:
        return
    for _, item in found[:-keep] if keep > 0 else found:
        try:
            item.unlink()
        except OSError:
            pass  # a copy that cannot be deleted now is only a spare file: it never stops a start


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
        self.migration_backup: Path | None = None  # the copy the last `migrate` made before an upgrade, or None (`serve` prints it)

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

    def migrate(self, revision: str = "head") -> Path | None:
        """Bring the schema to the latest version (or to `revision`). Safe to run on every start.

        When an upgrade is really pending on a SQLite file that already holds tables, a consistent copy of the file is made first (`<file>.before-<old version>-<UTC time>.bak`, the newest
        `BACKUPS_KEPT` are kept) and returned (also in `self.migration_backup`); with no copy to make, None. If the copy cannot be made, `MigrationBackupError` is raised and nothing was changed."""
        config = Config()
        config.set_main_option("script_location", str(MIGRATIONS))
        self.migration_backup = None
        copy = self._back_up_before_upgrade(config, revision)
        self.migration_backup = copy
        try:
            self._upgrade(config, revision)
        except NewerDatabaseError:
            raise
        except Exception as exc:
            if copy is None:
                raise
            log.exception("The upgrade of the database stopped part of the way; the copy made before it is %s", copy)
            raise MigrationStopped(upgrade_stopped_sentence(copy)) from exc
        file = self._sqlite_file()
        if copy is not None and file is not None:
            _prune_copies(file, BACKUPS_KEPT)  # only now, after a FINISHED upgrade: a failing one must never push the pristine copy out
        return copy

    def _upgrade(self, config: Config, revision: str) -> None:
        try:
            with self.engine.begin() as connection:  # Alembic fails at the lookup of the stored version, before it writes anything (a test compares every table and row); the transaction is only a safety net
                config.attributes["connection"] = connection
                command.upgrade(config, revision)
        except CommandError as exc:
            unknown = _UNKNOWN_REVISION.fullmatch(str(exc))
            if unknown is None or unknown.group(1) == revision:  # any other trouble, or a TARGET that does not exist (a mistake in the caller, not a newer data folder), keeps its own words
                raise
            raise NewerDatabaseError(NEWER_DATABASE) from exc

    def _sqlite_file(self) -> Path | None:
        """The database file when this is a SQLite database kept in a file; None for memory or any other database (those are backed up with their own tools)."""
        if self.engine.dialect.name != "sqlite":
            return None
        name = self.engine.url.database
        return None if name in (None, "", ":memory:") else Path(name)

    def _back_up_before_upgrade(self, config: Config, revision: str) -> Path | None:
        """The copy an upgrade to `revision` needs first, or None when no copy is needed: no file yet, no tables yet (a brand new database), nothing pending, a target that is not ahead of the
        stored version, or a stored version this code does not know (a newer database: `_upgrade` says so, and nothing is changed)."""
        file = self._sqlite_file()
        if file is None or not file.is_file():
            return None
        with self.engine.connect() as connection:
            stored = MigrationContext.configure(connection).get_current_revision()
        if stored is None:
            return None
        script = ScriptDirectory.from_config(config)
        try:
            target = script.get_revision(revision)
            if target is None or not list(script.iterate_revisions(target.revision, stored)):
                return None
        except (CommandError, RevisionError):
            return None
        copy = file.with_name(f"{file.name}.before-{re.sub(r'[^A-Za-z0-9_]', '_', stored)}-{_backup_stamp()}.bak")
        try:
            _copy_database(file, copy)
            if _read_stored_revision(copy) != stored:  # read back: a copy that is not the database as it was is no way back
                raise sqlite3.DatabaseError("the copy does not hold the database as it was")
        except (sqlite3.Error, OSError) as exc:
            _remove_partial_copy(copy)
            reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
            raise MigrationBackupError(backup_failed_sentence(reason)) from exc
        return copy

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
