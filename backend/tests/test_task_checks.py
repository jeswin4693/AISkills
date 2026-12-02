"""Slice AU, tasks 4 and 5: a check as a kept row and a polled job (`db/models.py::TaskCheck`, `builder/task_checks.py`, docs/check-the-change.md).

Task 4 (this top half): the table and its migration, what a restart does to a check that was working, that a run's checks go with it, that a working check counts as work, and that erasing
a person erases their checks. The service (preview, start, get, list, delete, the job) is tested below the line, in task 5.
"""

from __future__ import annotations

import uuid

from sqlalchemy import inspect, select
from test_accounts_isolation import World
from test_erase_person import block, erase, ew  # noqa: F401  (ew is a pytest fixture)
from test_task_runs import raw_row

from skillforge.db import Database, TaskCheck, TaskRun


def raw_check(run_id: str, **over) -> TaskCheck:
    base = dict(
        id=uuid.uuid4().hex, created_at="2026-12-02T00:00:00.000+00:00", updated_at="2026-12-02T00:00:00.000+00:00", user_id="local", run_id=run_id, status="done", outcome="nothing_found",
        tests_choice="none", result={}, error="",
    )
    return TaskCheck(**{**base, **over})


def database(tmp_path) -> Database:
    db = Database(f"sqlite:///{(tmp_path / 'c.db').as_posix()}")
    db.migrate()
    return db


# ---- the table ------------------------------------------------------------------------------------------------------------------------------


def test_a_database_from_before_this_slice_upgrades_and_gets_an_empty_task_checks_table(tmp_path):
    db = Database(f"sqlite:///{(tmp_path / 'm.db').as_posix()}")
    db.migrate("0014")
    with db.engine.connect() as c:
        assert "task_checks" not in inspect(c).get_table_names()
    db.migrate()
    with db.engine.connect() as c:
        assert "task_checks" in inspect(c).get_table_names()
        assert {col["name"] for col in inspect(c).get_columns("task_checks")} == {
            "id", "created_at", "updated_at", "user_id", "run_id", "status", "outcome", "tests_choice", "result", "error",
        }
    with db.session() as s:
        assert s.execute(select(TaskCheck)).first() is None


def test_the_migration_goes_back_down_without_touching_runs(tmp_path):
    db = database(tmp_path)
    with db.session() as s:
        s.add(raw_row(id="r" * 32, status="done"))
    from alembic import command
    from alembic.config import Config

    from skillforge.db.database import MIGRATIONS

    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    with db.engine.begin() as connection:  # `migrate` only goes up: a real downgrade, which is a plain drop of the new table
        config.attributes["connection"] = connection
        command.downgrade(config, "0014")
    with db.engine.connect() as c:
        assert "task_checks" not in inspect(c).get_table_names()
    with db.session() as s:
        assert s.get(TaskRun, "r" * 32) is not None  # the run is still there


def test_deleting_a_run_deletes_its_checks_and_only_its_own(tmp_path):
    db = database(tmp_path)
    with db.session() as s:
        s.add_all([raw_row(id="a" * 32, status="done"), raw_row(id="b" * 32, status="done")])
        s.flush()
        s.add_all([raw_check("a" * 32), raw_check("a" * 32), raw_check("b" * 32)])
    with db.session() as s:
        s.delete(s.get(TaskRun, "a" * 32))
    with db.session() as s:
        assert [c.run_id for c in s.execute(select(TaskCheck)).scalars()] == ["b" * 32]


def test_a_bulk_delete_of_runs_deletes_their_checks_too(tmp_path):
    """`TaskRuns.drop_runs_of` and the erase use a bulk delete, which skips the ORM: the database's own cascade has to do it."""
    from sqlalchemy import delete

    db = database(tmp_path)
    with db.session() as s:
        s.add(raw_row(id="a" * 32, status="done"))
        s.flush()
        s.add(raw_check("a" * 32))
    with db.session() as s:
        s.execute(delete(TaskRun).where(TaskRun.user_id == "local"))
    with db.session() as s:
        assert s.execute(select(TaskCheck)).first() is None


# ---- a restart ------------------------------------------------------------------------------------------------------------------------------


def test_a_working_check_is_failed_and_retryable_at_restart_and_finished_ones_are_left_alone(tmp_path):
    db = database(tmp_path)
    with db.session() as s:
        s.add(raw_row(id="a" * 32, status="done"))
        s.flush()
        s.add_all([raw_check("a" * 32, id="1" * 32, status="working", outcome=""), raw_check("a" * 32, id="2" * 32, status="done"), raw_check("a" * 32, id="3" * 32, status="failed", error="x")])
    assert db.recover_interrupted() >= 1
    with db.session() as s:
        rows = {c.id: c for c in s.execute(select(TaskCheck)).scalars()}
    assert rows["1" * 32].status == "failed" and "server stopped" in rows["1" * 32].error and "Check" in rows["1" * 32].error
    assert rows["2" * 32].status == "done" and rows["2" * 32].error == ""
    assert rows["3" * 32].error == "x"


def test_the_restart_count_includes_the_working_check(tmp_path):
    db = database(tmp_path)
    with db.session() as s:
        s.add(raw_row(id="a" * 32, status="done"))
        s.flush()
        s.add(raw_check("a" * 32, status="working", outcome=""))
    assert db.recover_interrupted() == 1


# ---- work and erase -------------------------------------------------------------------------------------------------------------------------


def test_working_for_counts_a_working_check(tmp_path):
    w = World(tmp_path)
    try:
        w.person(1)
        w.person(2)
        uid = w.uid(1)
        with w.db.session() as s:
            s.add(raw_row(id="a" * 32, status="done", user_id=uid))
            s.flush()
            s.add(raw_check("a" * 32, user_id=uid, status="done"))
        assert w.builder.working_for(uid) == 0
        with w.db.session() as s:
            s.add(raw_check("a" * 32, user_id=uid, status="working", outcome=""))
        assert w.builder.working_for(uid) == 1
        assert w.builder.working_for(w.uid(2)) == 0  # nobody else's
    finally:
        w.close()


def test_erasing_a_person_removes_their_checks_and_nobody_elses(ew):  # noqa: F811
    w = ew()
    w.person(1)
    w.person(2)
    a, b = w.uid(1), w.uid(2)
    with w.db.session() as s:
        s.add_all([raw_row(id="a" * 32, status="done", user_id=a), raw_row(id="b" * 32, status="done", user_id=b)])
        s.flush()
        s.add_all([raw_check("a" * 32, user_id=a), raw_check("b" * 32, user_id=b)])
    owner = w.owner()
    block(owner, a)
    assert erase(owner, a, "p1@example.com").status_code == 200
    with w.db.session() as s:
        assert [c.user_id for c in s.execute(select(TaskCheck)).scalars()] == [b]
