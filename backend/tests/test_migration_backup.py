"""A copy of the database is made before an upgrade (slice CP, item 3).

Before: `Database.migrate()` changed the tables in place, and SQLite does not roll back an `ALTER TABLE ... ADD COLUMN` when a later step fails, so a half-finished upgrade
could leave a database neither the old code nor the new code could read, with no way back. Now, when the file database exists and an upgrade is really PENDING, SQLite's
backup API first makes a consistent copy (it includes what is still in the `-wal` file) named `<database file>.before-<old revision>-<UTC time>.bak` in the same folder.
The newest 3 are kept. If the copy cannot be made the upgrade is not started, and the sentence says nothing was changed.

Offline and side by side safe: every database is a throwaway SQLite file in `tmp_path`.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import text

from skillforge import cli
from skillforge.db import Database, database
from skillforge.db.database import BACKUPS_KEPT, MigrationStopped, NewerDatabaseError

STAMP = re.compile(r"\d{8}T\d{9}Z")
OLD = "0005"


def url_of(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


def old_database(path: Path, revision: str = OLD) -> Database:
    """A real database stopped at an OLD revision, with one row of ours in it, and still open (so what it wrote may still be only in the `-wal` file)."""
    db = Database(url_of(path))
    db.migrate(revision)
    with db.engine.begin() as connection:
        connection.execute(text("CREATE TABLE marker (note TEXT)"))
        connection.execute(text("INSERT INTO marker VALUES ('written before the upgrade')"))
    return db


def copies(folder: Path, name: str = "skillforge.db") -> list[Path]:
    """The files of the exact shape of a copy: `<name>.before-<revision>-<UTC time>.bak`."""
    shape = re.compile(rf"{re.escape(name)}\.before-[A-Za-z0-9_]+-{STAMP.pattern}\.bak")
    return sorted(p for p in folder.iterdir() if p.is_file() and shape.fullmatch(p.name))


def stored_revision(path: Path) -> str:
    connection = sqlite3.connect(path)
    try:
        return connection.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    finally:
        connection.close()


def dump(path: Path) -> dict[str, object]:
    connection = sqlite3.connect(path)
    try:
        tables = sorted(name for (name,) in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'"))
        out: dict[str, object] = {"schema": sorted(sql or "" for (sql,) in connection.execute("SELECT sql FROM sqlite_master"))}
        for name in tables:
            out[name] = sorted(connection.execute(f'SELECT * FROM "{name}"').fetchall(), key=repr)
        return out
    finally:
        connection.close()


@pytest.fixture
def path(tmp_path) -> Path:
    return tmp_path / "data" / "skillforge.db"


# ---- when a copy is made ------------------------------------------------------------------------------------------------------------------------------------


def test_a_pending_upgrade_makes_a_copy_named_with_the_old_revision_and_the_time(path):
    old = old_database(path)
    new = Database(url_of(path))
    try:
        made = new.migrate()
        found = copies(path.parent)
        assert found == [made] and new.migration_backup == made
        assert re.fullmatch(rf"skillforge\.db\.before-{OLD}-{STAMP.pattern}\.bak", made.name), made.name
        assert made.parent == path.parent  # in the same folder as the database
    finally:
        new.close()
        old.close()


def test_the_copy_is_the_database_as_it_was_not_as_it_is_now(path):
    old = old_database(path)
    new = Database(url_of(path))
    try:
        made = new.migrate()
    finally:
        new.close()
        old.close()
    assert stored_revision(made) == OLD and stored_revision(path) != OLD  # the copy holds the OLD version, the database the new one
    connection = sqlite3.connect(made)
    try:
        assert connection.execute("SELECT note FROM marker").fetchall() == [("written before the upgrade",)]
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)  # a whole, readable database, not a half-written file
        tables = {name for (name,) in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert "users" not in tables  # the table migration 0006 adds is not in the old copy
    finally:
        connection.close()


def test_what_is_still_only_in_the_wal_file_is_in_the_copy(path):
    old = old_database(path)  # still open: SQLite has not folded its newest writes into the main file yet
    wal = path.with_name(path.name + "-wal")
    assert wal.exists() and wal.stat().st_size > 0, "the test does not hold anything in the -wal file, so it proves nothing"
    new = Database(url_of(path))
    try:
        made = new.migrate()
    finally:
        new.close()
        old.close()
    connection = sqlite3.connect(made)
    try:
        assert connection.execute("SELECT note FROM marker").fetchall() == [("written before the upgrade",)]
    finally:
        connection.close()


def test_the_copy_is_one_file_with_no_wal_of_its_own(path):
    old = old_database(path)
    new = Database(url_of(path))
    try:
        made = new.migrate()
    finally:
        new.close()
        old.close()
    assert not [p for p in path.parent.iterdir() if p.name.startswith(made.name) and p != made]  # no `.bak-wal`, no `.bak-shm`, no `.bak-journal`


def test_a_step_by_step_upgrade_names_each_copy_by_the_revision_it_started_from(path):
    old = old_database(path)
    try:
        first = old.migrate("0007")
        assert first is not None and "before-0005-" in first.name
        second = old.migrate()
        assert second is not None and "before-0007-" in second.name
    finally:
        old.close()
    assert len(copies(path.parent)) == 2


def test_migrate_returns_the_copy_and_None_when_there_was_none(path):
    db = Database(url_of(path))
    try:
        assert db.migrate() is None and db.migration_backup is None  # brand new: nothing to lose, nothing copied
    finally:
        db.close()


# ---- when none is made --------------------------------------------------------------------------------------------------------------------------------------


def test_no_copy_when_nothing_is_pending(path):
    db = Database(url_of(path))
    try:
        db.migrate()
        assert db.migrate() is None and db.migration_backup is None  # a second start on the same version
    finally:
        db.close()
    assert copies(path.parent) == []


def test_no_copy_for_a_brand_new_database_file_with_no_tables(path):
    path.parent.mkdir(parents=True)
    sqlite3.connect(path).close()  # an empty file: the first start of a new copy of SkillForge
    db = Database(url_of(path))
    try:
        assert db.migrate() is None
    finally:
        db.close()
    assert copies(path.parent) == []
    assert stored_revision(path) != ""  # and it was upgraded normally


def test_no_copy_for_a_database_that_does_not_exist_yet_and_no_empty_file_is_left_by_the_check(path):
    db = Database(url_of(path))
    try:
        assert not path.exists()  # the check for "is there anything to copy" must not be what makes the file
        assert db.migrate() is None
    finally:
        db.close()
    assert copies(path.parent) == []


def test_no_copy_for_a_database_in_memory(tmp_path):
    db = Database("sqlite://")
    try:
        assert db.migrate() is None and db.migration_backup is None
    finally:
        db.close()
    assert list(tmp_path.iterdir()) == []


def test_no_copy_for_a_database_that_is_not_sqlite(path, monkeypatch):
    # A server database (PostgreSQL) is backed up with its own tools. The engine is SQLite underneath, but it says it is another dialect.
    old = old_database(path)
    new = Database(url_of(path))
    monkeypatch.setattr(new.engine.dialect, "name", "postgresql")
    try:
        assert new.migrate() is None
    finally:
        new.close()
        old.close()
    assert copies(path.parent) == []


def test_no_copy_when_the_target_is_not_ahead_of_the_stored_version(path):
    db = Database(url_of(path))
    try:
        db.migrate()
        assert db.migrate(OLD) is None  # asking for an older version is not an upgrade (Alembic does nothing)
    finally:
        db.close()
    assert copies(path.parent) == []


def test_no_copy_when_the_database_is_from_a_newer_version_and_it_is_left_untouched(path):
    db = Database(url_of(path))
    try:
        db.migrate()
    finally:
        db.close()
    connection = sqlite3.connect(path)
    connection.execute("UPDATE alembic_version SET version_num = '0000_from_the_future'")
    connection.commit()
    connection.close()
    before = dump(path)
    new = Database(url_of(path))
    try:
        with pytest.raises(NewerDatabaseError):
            new.migrate()
        assert new.migration_backup is None
    finally:
        new.close()
    assert copies(path.parent) == [] and dump(path) == before


def test_a_wrong_target_revision_makes_no_copy_and_keeps_its_own_error(path):
    old = old_database(path)
    try:
        with pytest.raises(Exception) as caught:
            old.migrate("no_such_revision")
        assert not isinstance(caught.value, ValueError) and "no_such_revision" in str(caught.value)
    finally:
        old.close()
    assert copies(path.parent) == []


# ---- how many are kept --------------------------------------------------------------------------------------------------------------------------------------


def fake_copy(folder: Path, name: str, stamp: str, revision: str = "0001") -> Path:
    made = folder / f"{name}.before-{revision}-{stamp}.bak"
    made.write_bytes(b"an older copy")
    return made


def test_only_the_newest_three_are_kept_and_the_new_one_is_one_of_them(path):
    assert BACKUPS_KEPT == 3
    old = old_database(path)
    older = [fake_copy(path.parent, "skillforge.db", f"2020010{day}T000000000Z") for day in range(1, 6)]  # five copies from long ago
    new = Database(url_of(path))
    try:
        made = new.migrate()
    finally:
        new.close()
        old.close()
    assert copies(path.parent) == sorted([made, older[4], older[3]])  # the new one and the two newest old ones
    assert not older[0].exists() and not older[1].exists() and not older[2].exists()


def test_files_that_only_look_like_a_copy_are_never_deleted(path):
    old = old_database(path)
    folder = path.parent
    bystanders = [
        fake_copy(folder, "other.db", "20200101T000000000Z"),  # another database's copy
        folder / "skillforge.db.before-0001-yesterday.bak", folder / "skillforge.db.bak", folder / "skillforge.db.before-0001-20200101T000000000Z.bak.txt",
        folder / "skillforge.db.before--20200101T000000000Z.bak", folder / "notes.txt",
    ]
    for item in bystanders[1:]:
        item.write_bytes(b"not ours to remove")
    [fake_copy(folder, "skillforge.db", f"2020010{day}T000000000Z") for day in range(1, 6)]
    new = Database(url_of(path))
    try:
        new.migrate()
    finally:
        new.close()
        old.close()
    assert all(item.exists() for item in bystanders)
    assert len(copies(folder)) == BACKUPS_KEPT


def test_the_newest_is_found_by_the_time_in_its_name_not_by_the_file_date(path):
    old = old_database(path)
    older = [fake_copy(path.parent, "skillforge.db", f"2020010{day}T000000000Z") for day in range(1, 5)]
    import os

    for index, item in enumerate(older):  # the file dates say the opposite order: the oldest-named copy looks the newest on disk
        os.utime(item, (2_000_000_000 - index * 1000, 2_000_000_000 - index * 1000))
    new = Database(url_of(path))
    try:
        made = new.migrate()
    finally:
        new.close()
        old.close()
    assert copies(path.parent) == sorted([made, older[3], older[2]])


def test_a_copy_of_a_database_with_another_file_name_is_named_after_that_file_and_pruned_by_it(tmp_path):
    other = tmp_path / "data" / "work.db"
    old = old_database(other)
    keep_me = fake_copy(other.parent, "skillforge.db", "20200101T000000000Z")
    new = Database(url_of(other))
    try:
        made = new.migrate()
    finally:
        new.close()
        old.close()
    assert made is not None and made.name.startswith("work.db.before-0005-") and keep_me.exists()


# ---- when the copy cannot be made ---------------------------------------------------------------------------------------------------------------------------


def test_a_copy_that_cannot_be_made_stops_the_upgrade_and_says_nothing_was_changed(path, monkeypatch):
    old = old_database(path)
    before = dump(path)
    monkeypatch.setattr(database, "_backup_stamp", lambda: "20261221T120000000Z")
    blocked = path.with_name("skillforge.db.before-0005-20261221T120000000Z.bak")
    blocked.mkdir()  # something is in the way of the copy's name: SQLite cannot open it as a file
    new = Database(url_of(path))
    try:
        with pytest.raises(ValueError) as caught:
            new.migrate()
        assert new.migration_backup is None
    finally:
        new.close()
        old.close()
    message = str(caught.value)
    assert message.startswith(database.BACKUP_FAILED) and database.BACKUP_FAILED_ADVICE in message
    assert "nothing was changed" in message and "Traceback" not in message and "sqlite3." not in message and "Error(" not in message
    assert dump(path) == before and stored_revision(path) == OLD  # the database was not upgraded, not even one step
    assert blocked.is_dir() and not blocked.is_file()  # and what was in the way is still there, not removed


def test_a_partial_copy_is_removed_when_the_copy_fails_half_way(path, monkeypatch):
    old = old_database(path)
    new = Database(url_of(path))
    started: list[Path] = []

    def disk_fills_up(source: Path, target: Path) -> None:
        started.append(target)
        target.write_bytes(b"half of a database")  # the copy was begun ...
        raise sqlite3.OperationalError("database or disk is full")  # ... and then the disk filled up

    monkeypatch.setattr(database, "_copy_database", disk_fills_up)
    try:
        with pytest.raises(ValueError) as caught:
            new.migrate()
    finally:
        new.close()
        old.close()
    assert len(started) == 1 and not started[0].exists()  # no half-made file is left to be mistaken for a copy
    message = str(caught.value)
    assert message.startswith(database.BACKUP_FAILED) and "database or disk is full" in message  # the system's own plain words are shown, as the port check does
    assert copies(path.parent) == [] and stored_revision(path) == OLD


def test_a_copy_that_does_not_hold_the_old_version_is_refused(path, monkeypatch):
    # The copy is read back: a file that is not the database as it was must not be trusted as "the way back".
    old = old_database(path)
    new = Database(url_of(path))
    real = database._read_stored_revision
    monkeypatch.setattr(database, "_read_stored_revision", lambda file: "9999" if str(file).endswith(".bak") else real(file))
    try:
        with pytest.raises(ValueError) as caught:
            new.migrate()
    finally:
        new.close()
        old.close()
    assert str(caught.value).startswith(database.BACKUP_FAILED)
    assert copies(path.parent) == [] and stored_revision(path) == OLD


# ---- when the upgrade itself stops after the copy was made -----------------------------------------------------------------------------------------------------


def test_an_upgrade_that_stops_after_the_copy_says_where_the_copy_is_and_deletes_no_old_copy(path, monkeypatch, caplog):
    old = old_database(path)
    older = [fake_copy(path.parent, "skillforge.db", f"2020010{day}T000000000Z") for day in range(1, 4)]  # three copies already: the new one makes four, and nothing may be deleted yet
    new = Database(url_of(path))

    def stops(*_args, **_kwargs):
        raise RuntimeError("duplicate column name: secret_detail")

    monkeypatch.setattr(command, "upgrade", stops)
    try:
        with caplog.at_level(logging.ERROR):
            with pytest.raises(MigrationStopped) as caught:
                new.migrate()
    finally:
        new.close()
        old.close()
    made = [item for item in copies(path.parent) if item not in older]
    assert len(made) == 1 and new.migration_backup == made[0]
    message = str(caught.value)
    assert issubclass(MigrationStopped, ValueError)  # the command line prints a ValueError as one plain line
    assert message.startswith(database.UPGRADE_STOPPED) and str(made[0]) in message and "docs/database.md" in message
    assert "secret_detail" not in message and "RuntimeError" not in message  # no raw error text in the sentence ...
    assert isinstance(caught.value.__cause__, RuntimeError)  # ... but it is chained, and written to the log for whoever has to fix the cause
    assert any("secret_detail" in (record.exc_text or "") or record.exc_info for record in caplog.records)
    assert all(item.exists() for item in older)  # a failed upgrade deletes nothing: only a finished one prunes


def test_the_newer_database_sentence_is_unchanged_and_is_not_the_upgrade_stopped_one(path):
    assert not issubclass(NewerDatabaseError, MigrationStopped) and not issubclass(MigrationStopped, NewerDatabaseError)


# ---- `serve` says it ----------------------------------------------------------------------------------------------------------------------------------------


def run_the_real_start(monkeypatch, folder: Path) -> None:
    """The real `serve` start (lock, folder, database, migration) up to the moment it would listen: the web server and the app are recorders."""
    import uvicorn

    import skillforge.api

    monkeypatch.setenv("SKILLFORGE_DATA_DIR", str(folder))
    monkeypatch.delenv("SKILLFORGE_DATABASE_URL", raising=False)
    for name in ("SKILLFORGE_MODE", "SKILLFORGE_ACCESS_TOKEN", "SKILLFORGE_GOOGLE_CLIENT_ID", "SKILLFORGE_ALLOWED_EMAILS", "SKILLFORGE_SHARED_KEY_CALLS_PER_DAY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: None)
    monkeypatch.setattr(skillforge.api, "create_app", lambda *a, **k: object())


def test_the_start_line_names_the_copy(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "data"
    old = old_database(folder / "skillforge.db")
    old.close()
    run_the_real_start(monkeypatch, folder)
    assert cli.main(["serve", "--port", "0"]) == 0
    out = capsys.readouterr().out
    made = copies(folder)
    assert len(made) == 1
    assert database.backup_note(made[0]) in out and str(made[0]) in out
    assert out.index(database.backup_note(made[0])) < out.index("SkillForge API on")  # said before the "listening" line, where a person is looking


def test_the_start_line_says_nothing_about_a_copy_when_none_was_made(tmp_path, monkeypatch, capsys):
    run_the_real_start(monkeypatch, tmp_path / "data")
    assert cli.main(["serve", "--port", "0"]) == 0
    assert "copy" not in capsys.readouterr().out
    assert cli.main(["serve", "--port", "0"]) == 0  # and a second start on the same version
    assert "copy" not in capsys.readouterr().out


def test_a_copy_that_cannot_be_made_is_one_clean_line_and_exit_2_and_no_server(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "data"
    old_database(folder / "skillforge.db").close()
    monkeypatch.setattr(database, "_backup_stamp", lambda: "20261221T120000000Z")
    (folder / "skillforge.db.before-0005-20261221T120000000Z.bak").mkdir()
    run_the_real_start(monkeypatch, folder)
    import uvicorn

    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: pytest.fail("the server must not start when the database could not be saved first"))
    assert cli.main(["serve", "--port", "0"]) == 2
    captured = capsys.readouterr()
    assert captured.err.startswith(f"error: {database.BACKUP_FAILED}") and captured.err.count("\n") == 1 and "Traceback" not in captured.err
    assert stored_revision(folder / "skillforge.db") == OLD
