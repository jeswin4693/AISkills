"""A data folder written by NEWER code must be refused with one clear sentence, and left exactly as it was (slice CO, task 3).

The database keeps the version of its tables (Alembic's `alembic_version`). If a newer copy of SkillForge wrote it and the person goes
back to older code, the older code finds a version it has never heard of. Alembic then raises "Can't locate revision identified by ...",
which `serve` used to print as a page of traceback. Now `Database.migrate` says what happened and what to do, changes nothing, and the
command line prints it as a normal one-line `error: ...` with exit code 2.

Offline and side by side safe: every database is a throwaway SQLite file in `tmp_path`; nothing reads the machine's data folder.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.util.exc import CommandError

from skillforge import cli
from skillforge.db import Database
from skillforge.db.users import UserStore

# The exact words (the docs quote them): what happened, that the person's data was not changed (the file IS opened: SQLite's own journal setting runs on connect), and the two ways out.
NEWER_SENTENCE = (
    "This data folder was written by a newer version of SkillForge (its database version is not known to this copy), "
    "so your data was not changed. Update this copy of the code, or point SKILLFORGE_DATA_DIR at another folder."
)
FUTURE = "0000_from_the_future"


def url_of(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


def make_database(path: Path, *, version: str | None = None) -> None:
    """A real database made by the normal migrations, with one person in it, and (when asked) a stored version this code does not know."""
    db = Database(url_of(path))
    try:
        db.migrate()
        UserStore(db).upsert_google("sub-1", "ada@example.com", "Ada")
    finally:
        db.close()
    if version is not None:
        connection = sqlite3.connect(path)
        try:
            connection.execute("UPDATE alembic_version SET version_num = ?", (version,))
            connection.commit()
        finally:
            connection.close()


def dump(path: Path) -> dict[str, object]:
    """Every table's name, its definition and all its rows: what 'unchanged' means."""
    connection = sqlite3.connect(path)
    try:
        tables = sorted(name for (name,) in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'"))
        out: dict[str, object] = {
            "tables": tables,
            "schema": sorted(sql or "" for (sql,) in connection.execute("SELECT sql FROM sqlite_master")),
        }
        for name in tables:
            out[name] = sorted(connection.execute(f'SELECT * FROM "{name}"').fetchall(), key=repr)
        return out
    finally:
        connection.close()


@pytest.fixture
def future_db(tmp_path) -> Path:
    path = tmp_path / "data" / "skillforge.db"
    make_database(path, version=FUTURE)
    return path


def test_a_database_with_a_version_this_code_does_not_know_is_refused_with_the_sentence(future_db):
    db = Database(url_of(future_db))
    try:
        with pytest.raises(ValueError) as caught:
            db.migrate()
    finally:
        db.close()
    assert str(caught.value) == NEWER_SENTENCE


def test_the_refusal_names_no_internal_revision_id_and_no_path(future_db):
    db = Database(url_of(future_db))
    try:
        with pytest.raises(ValueError) as caught:
            db.migrate()
    finally:
        db.close()
    text = str(caught.value)
    assert FUTURE not in text and "Can't locate" not in text and str(future_db.parent) not in text  # nothing a person has to decode


def test_a_refused_database_is_left_exactly_as_it_was(future_db):
    before = dump(future_db)
    assert before["alembic_version"] == [(FUTURE,)] and len(before["users"]) == 1  # the test really holds a person and a version to lose
    db = Database(url_of(future_db))
    try:
        with pytest.raises(ValueError):
            db.migrate()
    finally:
        db.close()
    assert dump(future_db) == before  # same tables, same definitions, same rows, the future version still stored


def test_trying_again_gives_the_same_answer_and_still_changes_nothing(future_db):
    before = dump(future_db)
    for _ in range(2):
        db = Database(url_of(future_db))
        try:
            with pytest.raises(ValueError) as caught:
                db.migrate()
        finally:
            db.close()
        assert str(caught.value) == NEWER_SENTENCE
    assert dump(future_db) == before


def test_the_refusal_keeps_the_original_cause_for_whoever_needs_it(future_db):
    db = Database(url_of(future_db))
    try:
        with pytest.raises(ValueError) as caught:
            db.migrate()
    finally:
        db.close()
    assert isinstance(caught.value.__cause__, CommandError) and FUTURE in str(caught.value.__cause__)  # chained, not swallowed


def test_a_database_this_code_knows_still_opens_and_a_second_start_is_fine(tmp_path):
    path = tmp_path / "data" / "skillforge.db"
    make_database(path)  # migrated once by the helper
    db = Database(url_of(path))
    try:
        db.migrate()  # and again: "safe to run on every start"
        assert db.recover_interrupted() == 0
    finally:
        db.close()
    assert len(dump(path)["users"]) == 1


def test_a_wrong_target_revision_is_not_called_a_newer_database(tmp_path):
    # Alembic uses the SAME wording when the TARGET asked for is unknown, which is a mistake in the caller's code and says nothing about the data folder.
    path = tmp_path / "data" / "skillforge.db"
    make_database(path)
    db = Database(url_of(path))
    try:
        with pytest.raises(CommandError) as caught:
            db.migrate("no_such_revision")
    finally:
        db.close()
    assert not isinstance(caught.value, ValueError) and "no_such_revision" in str(caught.value)


def test_an_unrelated_command_error_is_passed_on_unchanged(tmp_path, monkeypatch):
    # Only the one cause is translated: any other trouble Alembic reports keeps its own type and its own words.
    path = tmp_path / "data" / "skillforge.db"
    make_database(path)
    problem = CommandError("Multiple head revisions are present for given argument 'head'")

    def refuse(*_args, **_kwargs):
        raise problem

    monkeypatch.setattr(command, "upgrade", refuse)
    db = Database(url_of(path))
    try:
        with pytest.raises(CommandError) as caught:
            db.migrate()
    finally:
        db.close()
    assert caught.value is problem


def test_serve_prints_the_sentence_as_one_clean_line_and_exits_2(future_db, monkeypatch, capsys):
    # End to end through the real command: the data folder is the throwaway one, and nothing may start listening.
    import uvicorn

    monkeypatch.setenv("SKILLFORGE_DATA_DIR", str(future_db.parent))
    monkeypatch.delenv("SKILLFORGE_DATABASE_URL", raising=False)
    monkeypatch.delenv("SKILLFORGE_MODE", raising=False)
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: pytest.fail("the server must not start on a database it does not understand"))
    before = dump(future_db)

    assert cli.main(["serve", "--port", "0"]) == 2

    captured = capsys.readouterr()
    assert captured.err == f"error: {NEWER_SENTENCE}\n"
    assert "Traceback" not in captured.err and "alembic" not in captured.err.lower()
    assert dump(future_db) == before
