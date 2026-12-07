"""Slice AX, task 3: the table of applies, its migration and what a restart does (`db/models.py::TaskApply`, migration 0017, docs/apply-change.md).

An apply is the record of one run's change being written to a person's folder. The database is what keeps the way back after a restart, so its one hard rule lives IN the database: a run has at
most one apply that still holds a way back (`applying`, `applied`, `interrupted`, `restore_failed`), whatever the code above does.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine, delete, inspect, select, text
from sqlalchemy.exc import IntegrityError
from test_task_checks import database, raw_check
from test_task_runs import raw_row

from skillforge.conductor.apply import HISTORY, LIVE
from skillforge.db import Base, Database, TaskApply, TaskCheck, TaskRun

STAMP = "2026-12-03T00:00:00.000+00:00"
INTERRUPTED = "The server stopped while this was writing. Some files may already be changed. Use Restore the originals."


def raw_apply(run_id: str, **over) -> TaskApply:
    base = dict(id=uuid.uuid4().hex, created_at=STAMP, updated_at=STAMP, user_id="local", run_id=run_id, status="applied", files=[], dirs=[], digest="d" * 16, error="")
    return TaskApply(**{**base, **over})


def a_run(db: Database, run_id: str | None = None) -> str:
    run_id = run_id or uuid.uuid4().hex
    with db.session() as s:
        s.add(raw_row(id=run_id, status="done"))
    return run_id


def downgrade(db: Database, revision: str) -> None:
    """`migrate` only goes up: a real downgrade, as the check's own test does it."""
    from alembic import command
    from alembic.config import Config

    from skillforge.db.database import MIGRATIONS

    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    with db.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, revision)


# ---- the table and the migration -------------------------------------------------------------------------------------------------------------


def test_a_database_from_before_this_slice_upgrades_with_an_empty_task_applies_table_and_a_null_digest_column(tmp_path):
    db = Database(f"sqlite:///{(tmp_path / 'm.db').as_posix()}")
    db.migrate("0016")
    run = a_run(db)
    with db.engine.begin() as c:  # plain SQL: the ORM would ask for the column this migration adds
        c.execute(
            text("INSERT INTO task_checks (id, created_at, updated_at, user_id, run_id, status, outcome, tests_choice, result, error) VALUES (:id, 'x', 'x', 'local', :run, 'done', 'nothing_found', 'none', '{}', '')"),
            {"id": "c" * 32, "run": run},
        )
    with db.engine.connect() as c:
        assert "task_applies" not in inspect(c).get_table_names()
        assert "proposals_digest" not in {col["name"] for col in inspect(c).get_columns("task_checks")}
    db.migrate()
    with db.engine.connect() as c:
        assert {col["name"] for col in inspect(c).get_columns("task_applies")} == {
            "id", "created_at", "updated_at", "user_id", "run_id", "status", "files", "dirs", "digest", "error",
            "commit_state", "commit_branch", "commit_id", "committed_at", "commit_error",  # added by 0018 (slice AZ): the upgrade runs every migration to the head
        }
        assert "proposals_digest" in {col["name"] for col in inspect(c).get_columns("task_checks")}
        indexed = {tuple(i["column_names"]) for i in inspect(c).get_indexes("task_applies")}
        assert {("user_id",), ("run_id",), ("status",)} <= indexed
    with db.session() as s:
        assert s.execute(select(TaskApply)).first() is None
        assert s.get(TaskCheck, "c" * 32).proposals_digest is None  # a check made before this slice names no change, and says so
        assert s.get(TaskRun, run) is not None


def test_the_migration_goes_back_down_without_touching_runs_or_checks(tmp_path):
    db = database(tmp_path)
    run = a_run(db)
    with db.session() as s:
        s.add(raw_check(run, id="c" * 32))
        s.flush()
        s.add(raw_apply(run))
    downgrade(db, "0016")
    with db.engine.connect() as c:
        assert "task_applies" not in inspect(c).get_table_names()
        assert "proposals_digest" not in {col["name"] for col in inspect(c).get_columns("task_checks")}
    with db.engine.connect() as c:  # plain SQL again: the ORM would ask for the column that is gone
        assert c.execute(text("SELECT count(*) FROM task_runs WHERE id = :id"), {"id": run}).scalar_one() == 1
        assert c.execute(text("SELECT count(*) FROM task_checks WHERE id = :id"), {"id": "c" * 32}).scalar_one() == 1


# ---- one live apply per run, enforced by the database ----------------------------------------------------------------------------------------


def test_two_live_rows_for_one_run_are_refused_by_the_database(tmp_path):
    db = database(tmp_path)
    assert LIVE == ("applying", "applied", "interrupted", "restore_failed")
    for first in LIVE:
        for second in LIVE:
            run = a_run(db)
            with db.session() as s:
                s.add(raw_apply(run, status=first))
            with pytest.raises(IntegrityError):
                with db.session() as s:
                    s.add(raw_apply(run, status=second))
            with db.session() as s:
                assert len(s.execute(select(TaskApply).where(TaskApply.run_id == run)).all()) == 1, (first, second)


def test_many_history_rows_for_one_run_are_fine(tmp_path):
    db = database(tmp_path)
    assert HISTORY == ("undone", "failed", "kept")
    run = a_run(db)
    with db.session() as s:
        s.add_all([raw_apply(run, status=status) for status in HISTORY for _ in range(2)])
        s.flush()
        s.add(raw_apply(run, status="applied"))  # and one live row beside them
    with db.session() as s:
        assert len(s.execute(select(TaskApply).where(TaskApply.run_id == run)).all()) == 7


def test_a_second_live_row_is_fine_for_another_run(tmp_path):
    db = database(tmp_path)
    a, b = a_run(db), a_run(db)
    with db.session() as s:
        s.add_all([raw_apply(a, status="applied"), raw_apply(b, status="applied")])
    with db.session() as s:
        assert len(s.execute(select(TaskApply)).all()) == 2


def test_a_row_that_stops_being_live_makes_room_for_the_next(tmp_path):
    db = database(tmp_path)
    run = a_run(db)
    first = raw_apply(run, status="applied")
    with db.session() as s:
        s.add(first)
    with db.session() as s:
        s.get(TaskApply, first.id).status = "undone"
    with db.session() as s:
        s.add(raw_apply(run, status="applying"))  # the one before is history now


def test_the_model_alone_also_says_it(tmp_path):
    """The rule is in the model too (a database made from the models, not from the migrations, has it): drop it from either and a test fails."""
    engine = create_engine(f"sqlite:///{(tmp_path / 'models.db').as_posix()}")
    Base.metadata.create_all(engine)
    with engine.begin() as c:
        c.execute(text("PRAGMA foreign_keys=OFF"))
        for status in ("applied", "undone"):
            c.execute(
                text("INSERT INTO task_applies (id, created_at, updated_at, user_id, run_id, status, files, dirs, digest, error) VALUES (:id, 'x', 'x', 'local', 'r', :s, '[]', '[]', 'd', '')"),
                {"id": uuid.uuid4().hex, "s": status},
            )
    with pytest.raises(IntegrityError):
        with engine.begin() as c:
            c.execute(
                text("INSERT INTO task_applies (id, created_at, updated_at, user_id, run_id, status, files, dirs, digest, error) VALUES (:id, 'x', 'x', 'local', 'r', 'interrupted', '[]', '[]', 'd', '')"),
                {"id": uuid.uuid4().hex},
            )


# ---- a run takes its applies with it ---------------------------------------------------------------------------------------------------------


def test_deleting_a_run_deletes_its_applies_and_only_its_own(tmp_path):
    db = database(tmp_path)
    a, b = a_run(db), a_run(db)
    with db.session() as s:
        s.add_all([raw_apply(a, status="undone"), raw_apply(a, status="applied"), raw_apply(b, status="applied")])
    with db.session() as s:
        s.delete(s.get(TaskRun, a))
    with db.session() as s:
        assert [x.run_id for x in s.execute(select(TaskApply)).scalars()] == [b]


def test_a_bulk_delete_of_runs_deletes_their_applies_too(tmp_path):
    """The erase and `drop_runs_of` use a bulk delete, which skips the ORM: the database's own cascade has to do it."""
    db = database(tmp_path)
    run = a_run(db)
    with db.session() as s:
        s.add(raw_apply(run))
    with db.session() as s:
        s.execute(delete(TaskRun).where(TaskRun.user_id == "local"))
    with db.session() as s:
        assert s.execute(select(TaskApply)).first() is None


# ---- a restart -------------------------------------------------------------------------------------------------------------------------------


def test_a_restart_turns_applying_into_interrupted_and_leaves_every_other_status_alone(tmp_path):
    db = database(tmp_path)
    ids: dict[str, str] = {}
    for status in ("applying", "applied", "interrupted", "restore_failed", "undone", "failed", "kept"):
        row = raw_apply(a_run(db), status=status, error=f"was {status}")
        ids[status] = row.id
        with db.session() as s:
            s.add(row)
    db.recover_interrupted()
    with db.session() as s:
        rows = {r.id: r for r in s.execute(select(TaskApply)).scalars()}
    hit = rows[ids["applying"]]
    assert hit.status == "interrupted" and hit.error == INTERRUPTED and hit.updated_at != STAMP
    for status in ("applied", "interrupted", "restore_failed", "undone", "failed", "kept"):
        row = rows[ids[status]]
        assert (row.status, row.error, row.updated_at) == (status, f"was {status}", STAMP)  # a way back that was already known is not reworded


def test_the_restart_count_includes_it(tmp_path):
    db = database(tmp_path)
    with db.session() as s:
        s.add(raw_apply(a_run(db), status="applying"))
    assert db.recover_interrupted() == 1
    assert db.recover_interrupted() == 0  # and only once: it is interrupted now
