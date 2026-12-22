"""Slice AU, tasks 4 and 5: a check as a kept row and a polled job (`db/models.py::TaskCheck`, `builder/task_checks.py`, docs/check-the-change.md).

Task 4 (this top half): the table and its migration, what a restart does to a check that was working, that a run's checks go with it, that a working check counts as work, and that erasing
a person erases their checks. The service (preview, start, get, list, delete, the job) is tested below the line, in task 5.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

import pytest
from sqlalchemy import event, inspect, select, text, update
from test_accounts_isolation import World
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_checks import OK, UT_OK, FakeRunner, installed, not_installed
from test_conductor import SMALL
from test_erase_person import block, erase, ew  # noqa: F401  (ew is a pytest fixture)
from test_plan_api import leaks, root  # noqa: F401  (root is a pytest fixture: a small repository)
from test_runner_actions import link_to
from test_task_runs import Lab, edit, finish, raw_row

from skillforge.builder import BadRequest, Builder, SessionNotFound, WrongState
from skillforge.builder.task_checks import CHECK_LIST_MAX, request_of
from skillforge.conductor import check_copy
from skillforge.conductor.checks import OUTCOMES, headline
from skillforge.conductor.install import InstallPlan
from skillforge.conductor.install_cache import Entry
from skillforge.db import Database, TaskCheck, TaskRun
from skillforge.library import Library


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
            "proposals_digest",  # slice AX (migration 0017): the change a check was made for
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
    with db.engine.connect() as c:  # plain SQL: the ORM would also ask for columns of later migrations (slice AW's `check_plan`), which this older schema does not have
        assert c.execute(text("SELECT count(*) FROM task_runs WHERE id = :id"), {"id": "r" * 32}).scalar_one() == 1  # the run is still there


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


def test_erasing_a_person_removes_a_check_of_theirs_even_if_it_sits_on_somebody_elses_run(ew):  # noqa: F811
    """The database cascades a check away with ITS RUN, so a check owned by the erased person but attached to another person's run is only removed by the explicit delete."""
    w = ew()
    w.person(1)
    w.person(2)
    a, b = w.uid(1), w.uid(2)
    with w.db.session() as s:
        s.add_all([raw_row(id="a" * 32, status="done", user_id=a), raw_row(id="b" * 32, status="done", user_id=b)])
        s.flush()
        s.add_all([raw_check("b" * 32, id="1" * 32, user_id=b), raw_check("b" * 32, id="2" * 32, user_id=a)])
    owner = w.owner()
    block(owner, a)
    assert erase(owner, a, "p1@example.com").status_code == 200
    with w.db.session() as s:
        assert [c.id for c in s.execute(select(TaskCheck)).scalars()] == ["1" * 32]


# =====================================================================================================================================================
# Task 5: the service (`Builder.task_checks`)
# =====================================================================================================================================================


class Checking(Lab):
    """A finished run of the small repository that proposed one edit to src/util.py, and a builder whose sandbox is the scripted `runner`."""

    def __init__(self, make, root, runner=None, *actions, installer=None) -> None:
        self.runner = runner or FakeRunner()
        self.installer = installer  # a scripted `PackageInstaller` (slice AV), or None for the builder's own (which would need a real sandbox: no test asks it to)
        extra = {"installer": installer} if installer is not None else {}
        super().__init__(lambda brain: make(brain, check_runner=self.runner, **extra), root, *(actions or (edit(), finish("Done."))))
        view = self.start()
        assert view["status"] == "done" and view["proposed"] == 1, view
        self.rid: str = view["id"]
        self.checks = self.env.builder.task_checks


def checking(make, root, runner=None, *actions, installer=None) -> Checking:
    return Checking(make, root, runner, *actions, installer=installer)


def working_check(lab, **over) -> str:
    cid = uuid.uuid4().hex
    with lab.env.db.session() as s:
        s.add(raw_check(lab.rid, id=cid, status="working", outcome="", **over))
    return cid


# ---- a check, start to end ------------------------------------------------------------------------------------------------------------------


def test_a_check_of_a_finished_run_runs_and_is_kept(make, root):
    lab = checking(make, root, FakeRunner(lambda i, f, argv, l: UT_OK if "unittest" in argv else OK))
    made = lab.checks.start(lab.rid, "python-unittest")
    shown = lab.checks.get(lab.rid, made["id"])
    assert shown["status"] == "done" and shown["error"] == ""
    assert shown["outcome"] in OUTCOMES
    assert [c["id"] for c in shown["result"]["checks"]] == ["same_files", "patch_applies", "compiles", "tests"]
    assert shown["headline"] == headline(shown["outcome"], shown["result"]["did_not_run"])
    assert shown["tests_choice"] == "python-unittest"
    assert [c["id"] for c in lab.checks.list(lab.rid)] == [made["id"]]
    assert not leaks(root, shown)  # a person's own folder is never in an answer
    assert "text" not in json.dumps(shown["result"]["copy"])  # no file text in the summary of the copy


def test_a_check_is_still_working_in_the_view_until_it_ends(make, root):
    lab = checking(make, root)
    cid = working_check(lab)
    shown = lab.checks.get(lab.rid, cid)
    assert shown["status"] == "working" and shown["result"] is None and shown["headline"] == ""


def test_a_report_is_shown_only_for_a_check_that_is_done_and_a_sentence_only_for_an_outcome_it_knows(make, root):
    lab = checking(make, root)
    full = {"outcome": "nothing_found", "checks": [], "tests": {}, "copy": {}, "did_not_run": []}  # looks complete, but belongs to a check that has not ended
    with lab.env.db.session() as s:
        s.add_all([
            raw_check(lab.rid, id="1" * 32, status="working", outcome="", result=full),
            raw_check(lab.rid, id="2" * 32, status="failed", outcome="", result=full, error="The server stopped."),
            raw_check(lab.rid, id="3" * 32, status="done", outcome="banana", result=full),  # a record this code never wrote
        ])
    for cid in ("1" * 32, "2" * 32):
        shown = lab.checks.get(lab.rid, cid)
        assert shown["result"] is None and shown["headline"] == ""  # a half-finished record is never turned into a statement about the change
    odd = lab.checks.get(lab.rid, "3" * 32)
    assert odd["headline"] == ""  # no sentence is invented for a code it does not know, and the page does not crash


def test_two_presses_at_the_same_moment_make_one_check(make, root, monkeypatch):
    """Looking for a working check and adding one are a single step under a lock. A pause is put between the two (after the look), so that without the lock both presses would see none."""
    lab = checking(make, root)
    monkeypatch.setattr(lab.checks.runner, "submit", lambda fn, *args: None)  # nothing runs the check, so it stays "working"

    def pause(conn, cursor, statement, parameters, context, executemany):
        if "FROM task_checks" in statement and "task_checks.run_id =" in statement and "AS task_checks_id" not in statement:
            time.sleep(0.4)  # the look for a working check of this run

    event.listen(lab.env.db.engine, "after_cursor_execute", pause)
    gate = threading.Barrier(2)
    outcomes: list[str] = []

    def press():
        gate.wait()
        try:
            lab.checks.start(lab.rid, "none")
            outcomes.append("started")
        except WrongState:
            outcomes.append("refused")

    try:
        threads = [threading.Thread(target=press) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        event.remove(lab.env.db.engine, "after_cursor_execute", pause)
    assert sorted(outcomes) == ["refused", "started"]
    with lab.env.db.session() as s:
        assert len(s.execute(select(TaskCheck)).scalars().all()) == 1


def test_the_check_looks_at_the_files_as_they_are_now(make, root):
    lab = checking(make, root)
    (root / "src/util.py").write_bytes(b"def parse_config(path):\n    return 0\n")  # the person edited it after the run
    shown = lab.checks.start(lab.rid, "none")
    assert shown["outcome"] == "stale"
    assert lab.runner.calls == []


def test_the_check_uses_the_runner_the_builder_was_given(make, root):
    lab = checking(make, root)
    lab.checks.start(lab.rid, "none")
    assert lab.runner.calls  # the scripted sandbox was asked (and no container was started)


# ---- what is refused ------------------------------------------------------------------------------------------------------------------------


def test_the_check_needs_a_proposal(make, root):
    lab = Lab(lambda brain: make(brain, check_runner=FakeRunner()), root, finish("Nothing to change."))
    run = lab.start()
    with pytest.raises(BadRequest, match="proposed no edit"):
        lab.env.builder.task_checks.start(run["id"], "none")
    with pytest.raises(BadRequest, match="proposed no edit"):
        lab.env.builder.task_checks.preview(run["id"])


def test_a_run_that_is_working_cannot_be_checked(make, root):
    lab = checking(make, root)
    with lab.env.db.session() as s:
        s.execute(update(TaskRun).where(TaskRun.id == lab.rid).values(status="working"))
    with pytest.raises(WrongState, match="still going"):
        lab.checks.start(lab.rid, "none")


def test_a_second_check_while_one_works_is_refused(make, root):
    lab = checking(make, root)
    working_check(lab)
    with pytest.raises(WrongState, match="already"):
        lab.checks.start(lab.rid, "none")


def test_a_run_with_a_working_check_cannot_be_deleted(make, root):
    lab = checking(make, root)
    cid = working_check(lab)
    with pytest.raises(WrongState, match="check"):
        lab.env.builder.task_runs.delete(lab.rid)
    with lab.env.db.session() as s:
        s.execute(update(TaskCheck).where(TaskCheck.id == cid).values(status="done"))
    lab.env.builder.task_runs.delete(lab.rid)  # once the check has ended it can
    with lab.env.db.session() as s:
        assert s.execute(select(TaskCheck)).first() is None


def test_the_folder_having_moved_is_refused_in_words_and_no_check_is_made(make, root):
    lab = checking(make, root)
    root.rename(root.parent / "moved")
    with pytest.raises(BadRequest, match="Not a directory"):
        lab.checks.start(lab.rid, "none")
    with pytest.raises(BadRequest, match="Not a directory"):
        lab.checks.preview(lab.rid)
    with lab.env.db.session() as s:
        assert s.execute(select(TaskCheck)).first() is None


def test_a_run_whose_saved_folder_is_now_another_repository_is_refused_in_words(make, root, tmp_path):
    lab = checking(make, root)
    other = tmp_path / "another-project"
    other.mkdir()
    (other / "a.py").write_text("x = 1\n", encoding="utf-8")
    with lab.env.db.session() as s:
        s.execute(update(TaskRun).where(TaskRun.id == lab.rid).values(repo_ref=str(other)))  # a folder that exists, but is not the one the run was made for
    with pytest.raises(BadRequest, match="was made for"):
        lab.checks.start(lab.rid, "none")
    with pytest.raises(BadRequest, match="was made for"):
        lab.checks.preview(lab.rid)
    assert lab.runner.calls == []
    with lab.env.db.session() as s:
        assert s.execute(select(TaskCheck)).first() is None


def test_a_test_command_that_is_not_in_the_list_or_not_offered_is_refused(make, root):
    lab = checking(make, root)
    with pytest.raises(BadRequest, match="not one of"):
        lab.checks.start(lab.rid, "pytest")
    with pytest.raises(BadRequest, match="no Node tests"):
        lab.checks.start(lab.rid, "node-test")  # the small repository has no JavaScript tests
    assert lab.runner.calls == []


def test_a_project_too_large_to_copy_is_refused_in_words_and_no_check_is_made(make, root, monkeypatch):
    lab = checking(make, root)
    monkeypatch.setattr(check_copy, "COPY_MAX_FILES", 1)
    with pytest.raises(BadRequest, match="too many"):
        lab.checks.start(lab.rid, "none")
    assert lab.checks.preview(lab.rid)["copy"]["refused"].startswith("The project has more than")
    with lab.env.db.session() as s:
        assert s.execute(select(TaskCheck)).first() is None


# ---- the job never raises and never leaves a copy ----------------------------------------------------------------------------------------------


def test_a_failing_job_is_recorded_not_raised_and_leaves_no_copy(make, root):
    def boom(image, folder, argv, limits):
        raise RuntimeError("secret detail: C:\\Users\\somebody\\project")

    lab = checking(make, root, FakeRunner(boom))
    made = lab.checks.start(lab.rid, "none")
    shown = lab.checks.get(lab.rid, made["id"])
    assert shown["status"] == "failed"
    assert shown["error"] == "Unexpected error. The server's log has the details."  # no class name either: the exception's own text could hold a path
    assert "somebody" not in json.dumps(shown)
    work = lab.checks.work_root
    assert not work.exists() or list(work.iterdir()) == []


def test_a_check_that_cannot_find_the_folder_when_it_runs_fails_in_words(make, root):
    lab = checking(make, root)
    cid = working_check(lab, tests_choice="none")
    root.rename(root.parent / "gone")
    lab.checks._execute(cid)  # the job, as it would run in the background
    shown = lab.checks.get(lab.rid, cid)
    assert shown["status"] == "failed" and "Not a directory" in shown["error"]


# ---- the preview ----------------------------------------------------------------------------------------------------------------------------


def test_the_preview_names_the_files_the_copy_and_the_tests_and_asks_nothing(make, root):
    lab = checking(make, root)
    asked = len(lab.brain.prompts)
    view = lab.checks.preview(lab.rid)
    assert len(lab.brain.prompts) == asked  # no model was asked
    assert view["run_id"] == lab.rid and view["files"] == ["src/util.py"]
    assert view["copy"]["files"] >= 3 and view["copy"]["refused"] == "" and set(view["copy"]["skipped"]) >= {"secret_name", "dependency_folder"}
    assert [t["id"] for t in view["tests"]] == ["python-unittest"]  # the small repository has test files in the unittest naming
    assert view["sandbox"] == {"available": True, "reason": "fake"}
    assert "Nothing leaves this computer" in view["sends"]
    assert view["limits"]["tests_timeout_s"] == 120 and view["limits"]["output_chars"] == 4_000
    assert view["not_run"]
    assert not leaks(root, view) and str(root) not in json.dumps(view)
    assert lab.runner.calls == []  # and nothing was run


# ---- whose it is ----------------------------------------------------------------------------------------------------------------------------


def test_another_persons_run_is_a_404_for_every_call(make, root):
    lab = checking(make, root)
    mine = lab.checks.start(lab.rid, "none")["id"]
    other = "f" * 32  # somebody else
    for call in (
        lambda: lab.checks.preview(lab.rid, user=other),
        lambda: lab.checks.start(lab.rid, "none", user=other),
        lambda: lab.checks.get(lab.rid, mine, user=other),
        lambda: lab.checks.list(lab.rid, user=other),
        lambda: lab.checks.delete(lab.rid, mine, user=other),
    ):
        with pytest.raises(SessionNotFound):
            call()
    assert lab.checks.get(lab.rid, mine)["id"] == mine  # untouched


def test_a_check_is_found_only_through_its_own_run_and_a_bad_id_is_a_404(make, root):
    lab = checking(make, root)
    mine = lab.checks.start(lab.rid, "none")["id"]
    for bad in ("0" * 32, "not-an-id", "", "../x"):
        with pytest.raises(SessionNotFound):
            lab.checks.get(lab.rid, bad)
    with pytest.raises(SessionNotFound):
        lab.checks.get("1" * 32, mine)  # right check, wrong run


def test_a_check_is_not_found_through_another_run_of_the_same_person(make, root):
    lab = checking(make, root)
    mine = lab.checks.start(lab.rid, "none")["id"]
    with lab.env.db.session() as s:
        s.add(raw_row(id="2" * 32, status="done", user_id="local"))  # a second run, a real one, the same person's
    for call in (lambda: lab.checks.get("2" * 32, mine), lambda: lab.checks.delete("2" * 32, mine)):
        with pytest.raises(SessionNotFound):
            call()
    assert lab.checks.get(lab.rid, mine)["id"] == mine


def test_a_check_owned_by_somebody_else_is_not_found_even_when_it_sits_on_my_run(make, root):
    lab = checking(make, root)
    with lab.env.db.session() as s:
        s.add(raw_check(lab.rid, id="3" * 32, user_id="f" * 32))
    for call in (lambda: lab.checks.get(lab.rid, "3" * 32), lambda: lab.checks.delete(lab.rid, "3" * 32)):
        with pytest.raises(SessionNotFound):
            call()
    with lab.env.db.session() as s:
        assert s.get(TaskCheck, "3" * 32) is not None  # and the refused delete left it where it was


# ---- the list and delete --------------------------------------------------------------------------------------------------------------------


def test_the_list_is_newest_first_and_at_most_ten(make, root):
    lab = checking(make, root)
    with lab.env.db.session() as s:
        for n in range(CHECK_LIST_MAX + 2):
            s.add(raw_check(lab.rid, id=f"{n:032x}", created_at=f"2026-12-02T00:00:{n:02d}.000+00:00"))
    listed = lab.checks.list(lab.rid)
    assert len(listed) == CHECK_LIST_MAX == 10
    assert listed[0]["id"] == f"{CHECK_LIST_MAX + 1:032x}" and listed[-1]["id"] == f"{2:032x}"
    assert all(item["result"] is None or "checks" in item["result"] for item in listed)


def test_a_finished_check_can_be_deleted_and_a_working_one_cannot(make, root):
    lab = checking(make, root)
    done = lab.checks.start(lab.rid, "none")["id"]
    going = working_check(lab)
    with pytest.raises(WrongState, match="still going"):
        lab.checks.delete(lab.rid, going)
    lab.checks.delete(lab.rid, done)
    with pytest.raises(SessionNotFound):
        lab.checks.get(lab.rid, done)


# ---- leftover copies ------------------------------------------------------------------------------------------------------------------------


def test_sweep_removes_leftover_copies_and_nothing_else(make, root, tmp_path):
    lab = checking(make, root)
    work = lab.checks.work_root
    (work / "left1" / "sub").mkdir(parents=True)
    (work / "left1" / "sub" / "a.py").write_text("x", encoding="utf-8")
    (work / "left2").mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    beside = work.parent / "beside.txt"
    beside.write_text("beside", encoding="utf-8")
    linked = link_to(outside, work / "jn")
    assert lab.checks.sweep() >= 2
    assert not (work / "left1").exists() and not (work / "left2").exists()
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "keep"  # a link was never followed
    assert beside.exists()
    if not linked:
        pytest.skip("this machine cannot make a folder link or junction (the rest was checked)")


def test_sweep_removes_a_leftover_copy_that_holds_a_link_without_following_it(make, root, tmp_path):
    lab = checking(make, root)
    work = lab.checks.work_root
    outside = tmp_path / "outside-of-the-copy"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    (work / "left3").mkdir(parents=True)
    (work / "left3" / "a.py").write_text("x", encoding="utf-8")
    if not link_to(outside, work / "left3" / "inner"):
        pytest.skip("this machine cannot make a folder link or junction")
    assert lab.checks.sweep() == 1
    assert not (work / "left3").exists()  # the copy and the link in it are gone
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "keep"  # what the link pointed at is not


def test_sweep_with_nothing_to_sweep_is_zero(make, root):
    lab = checking(make, root)
    assert lab.checks.sweep() == 0


def test_builder_default_marks_interrupted_checks_and_then_sweeps(tmp_path, monkeypatch):
    from skillforge.builder.task_checks import TaskChecks
    from skillforge.db import Database as RealDatabase
    from skillforge.graph.store import data_dir

    monkeypatch.setenv("SKILLFORGE_DATA_DIR", str(tmp_path / "data"))
    order: list[str] = []
    real_recover, real_sweep = RealDatabase.recover_interrupted, TaskChecks.sweep
    monkeypatch.setattr(RealDatabase, "recover_interrupted", lambda self: (order.append("recover"), real_recover(self))[1])
    monkeypatch.setattr(TaskChecks, "sweep", lambda self: (order.append("sweep"), real_sweep(self))[1])
    left = data_dir() / "checks" / "leftover"
    left.mkdir(parents=True)
    (left / "a.txt").write_text("x", encoding="utf-8")
    builder = Builder.default(Library(tmp_path / "lib"))
    try:
        assert order == ["recover", "sweep"]  # nothing can be working after a restart: first mark it, then clean up
        assert not left.exists()
    finally:
        builder.close()


def test_the_builder_has_a_real_sandbox_runner_unless_it_is_given_one(make, root):
    from skillforge.conductor.checks import SandboxCheckRunner

    env = make(lambda schema, prompt, system: None)
    assert isinstance(env.builder.check_runner, SandboxCheckRunner)


# =====================================================================================================================================================
# Slice AV, task 8: which folder, which packages, and the consent (`TaskChecks.preview` and `start`)
# =====================================================================================================================================================

FOLDERS = {
    **SMALL,
    "backend/requirements.txt": "pytest==8.3.0\n",
    "backend/tests/test_b.py": "def test_b():\n    pass\n",
    "svc/requirements.txt": "requests==2.31.0\n",
    "svc/test_s.py": "def test_s():\n    pass\n",
}
SAVED = Entry("k" * 32, Path("/never/shown/entry"), "2026-12-01T10:00:00+00:00", False, 1)


def to_install(kind: str = "python", packages: int = 1, *, cached: Entry | None = None, pytest: bool = False, refused: tuple[str, ...] = (), not_read: tuple[str, ...] = (), workspaces: int = 0) -> InstallPlan:
    return InstallPlan(kind, () if refused else ("requirements.txt",), 0 if refused else packages, 0, False, refused, cached, has_pytest=pytest, not_read=not_read, workspaces=workspaces)


class ScriptedInstaller:
    """A `PackageInstaller` that uses no network and no container. `plan` answers from `plans` (a list nobody gave is "there is no requirements file"); `install` answers `result` and
    records what it was asked, including whether the network was allowed."""

    def __init__(self, plans: dict | None = None, result=None) -> None:
        self.plans = plans or {}
        self.result = result or installed()
        self.planned: list[tuple[str, str]] = []
        self.calls: list[dict] = []
        self.stops: list = []  # the stop signal each `install` was given

    def plan(self, kind, root, folder):
        self.planned.append((kind, folder))
        return self.plans.get((kind, folder)) or to_install(refused=("There is no requirements*.txt file, pyproject.toml or Pipfile in the chosen folder.",))

    def install(self, kind, root, folder="", *, allow_network=True, stop=None):
        """Like `PackageInstaller.install` (slice BT added `stop`: the check's own stop signal, always given by `TaskChecks`). It is kept apart from `calls`, which older tests compare whole."""
        self.calls.append({"kind": kind, "folder": folder, "allow_network": allow_network, "root_is_the_persons_folder": Path(root).is_dir()})
        self.stops.append(stop)
        return self.result

    def sweep(self):
        return 0


def without_stop(extras):
    """What the sandbox was handed beyond the four, minus the stop signal that every check hands it since slice BT (`test_task_checks_stop.py` pins that one)."""
    return [{k: v for k, v in e.items() if k != "cancel"} for e in extras]


def packages_lab(make, repo, plans=None, result=None, runner=None):
    installer = ScriptedInstaller(plans if plans is not None else {("python", "backend"): to_install(pytest=True), ("python", "svc"): to_install(cached=SAVED)}, result)
    return checking(make, repo(FOLDERS), runner or FakeRunner(lambda i, f, argv, l: UT_OK if "unittest" in argv else OK), installer=installer)


def no_check_was_made(lab) -> bool:
    with lab.env.db.session() as s:
        return s.execute(select(TaskCheck)).first() is None and lab.runner.calls == [] and lab.installer.calls == []


# ---- the preview ----------------------------------------------------------------------------------------------------------------------------


def test_the_preview_offers_every_folder_and_says_what_an_install_would_do_without_using_the_network(make, repo):
    lab = packages_lab(make, repo)
    asked = len(lab.brain.prompts)
    view = lab.checks.preview(lab.rid)
    assert [(t["folder"], t["id"]) for t in view["tests"]] == [("", "python-unittest"), ("backend", "python-pytest"), ("backend", "python-unittest"), ("svc", "python-unittest")]
    by = {(t["folder"], t["id"]): t for t in view["tests"]}
    assert by[("backend", "python-unittest")]["install"] == {
        "kind": "python", "files": ["requirements.txt"], "packages": 1, "install_scripts": 0, "floating": False, "refused": [], "cached": None, "needs_network": True, "not_read": [], "workspaces": 0,
    }
    assert by[("svc", "python-unittest")]["install"]["cached"] == {"installed_at": "2026-12-01T10:00:00+00:00", "floating": False}  # a saved entry: its date, never its place on disk
    assert by[("svc", "python-unittest")]["install"]["needs_network"] is False
    refused = by[("", "python-unittest")]["install"]
    assert refused["refused"] == ["There is no requirements*.txt file, pyproject.toml or Pipfile in the chosen folder."] and refused["needs_network"] is False and refused["packages"] == 0
    assert by[("backend", "python-pytest")]["label"] == "Python pytest (python -m pytest)" and by[("backend", "python-unittest")]["label"].startswith("Python unittest")
    assert len(lab.brain.prompts) == asked and lab.runner.calls == [] and lab.installer.calls == []  # no model, no sandbox, no install: it only read
    assert not leaks(lab.root, view) and "never/shown" not in json.dumps(view) and str(lab.root) not in json.dumps(view)


def test_the_preview_carries_what_a_pyproject_did_not_read(make, repo):
    lab = packages_lab(make, repo, plans={("python", "backend"): to_install(not_read=("docs", "and 2 more"))})  # slice BC
    view = lab.checks.preview(lab.rid)
    by = {(t["folder"], t["id"]): t for t in view["tests"]}
    assert by[("backend", "python-unittest")]["install"]["not_read"] == ["docs", "and 2 more"]
    assert by[("", "python-unittest")]["install"]["not_read"] == []  # a list that was refused read nothing, so it has nothing to say it left out


def test_pytest_is_offered_only_where_it_is_among_the_packages_and_the_others_say_why(make, repo):
    lab = packages_lab(make, repo)
    view = lab.checks.preview(lab.rid)
    assert {(t["folder"], t["id"]) for t in view["tests"]} >= {("backend", "python-pytest")}
    assert not any(t["id"] == "python-pytest" and t["folder"] in ("", "svc") for t in view["tests"])
    reasons = {(n["folder"], n["id"]): n["reason"] for n in view["not_offered"]}
    assert reasons[("svc", "python-pytest")] == "pytest is not among the project's packages."
    assert "cannot be read" in reasons[("", "python-pytest")]  # the root has no list at all: nothing can be said about pytest


def test_the_preview_says_what_install_sends_and_how_long_it_may_take(make, repo):
    from skillforge.conductor.checks import TEST_LIMITS
    from skillforge.sandbox import INSTALL_LIMITS

    lab = packages_lab(make, repo)
    view = lab.checks.preview(lab.rid)
    sends = view["sends_packages"]
    assert "names and versions" in sends and "pypi.org" in sends and "registry.npmjs.org" in sends and "No file contents leave" in sends and "setup code" in sends
    assert view["limits"]["install_timeout_s"] == INSTALL_LIMITS.timeout_s == 300 and view["limits"]["tests_timeout_s"] == TEST_LIMITS.timeout_s
    assert "Nothing leaves this computer" in view["sends"] and "unless" in view["sends"]  # still true, and now says when it is not


def test_the_not_run_list_no_longer_says_installing_or_pytest_are_missing(make, repo):
    lab = packages_lab(make, repo)
    view = lab.checks.preview(lab.rid)
    text = " ".join(view["not_run"]).lower()
    assert "installing" not in text and "pytest" not in text and "unittest" not in text
    assert any("jest" in line for line in view["not_run"]) and any("right" in line for line in view["not_run"])  # what still does not run is still said


def test_a_project_with_only_a_root_and_no_lists_offers_what_it_always_did(make, root):
    lab = checking(make, root, installer=ScriptedInstaller())
    view = lab.checks.preview(lab.rid)
    assert [(t["folder"], t["id"]) for t in view["tests"]] == [("", "python-unittest")]
    assert view["not_offered"] == [{"id": "python-pytest", "folder": "", "label": "Python pytest (python -m pytest)", "reason": "The project's packages cannot be read, so it is not known whether pytest is among them."}]


# ---- what start refuses, and makes no row for ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tests,body,says",
    [
        ("node-test", {"folder": "backend"}, "no Node tests"),
        ("python-unittest", {"folder": "nope"}, "no Python unittest tests"),
        ("python-unittest", {"folder": "../x"}, "folder"),
        ("python-unittest", {"folder": "back end"}, "folder"),
        ("none", {"folder": "backend"}, "folder is for running tests"),
        ("none", {"install": True}, "Installing packages is for running tests"),
        ("python-pytest", {"folder": "backend"}, "Install must be ticked"),
        ("python-pytest", {"folder": "backend", "install": True}, "tick"),  # pytest is listed, but the names have to be confirmed to be sent
        ("python-pytest", {"folder": "svc", "install": True, "confirm_packages_sent": True}, "pytest is not among"),  # svc has tests but pytest is not in its list
        ("python-unittest", {"folder": "backend", "install": True}, "confirm"),
    ],
)
def test_a_start_that_is_not_allowed_is_refused_in_words_and_makes_nothing(make, repo, tests, body, says):
    lab = packages_lab(make, repo)
    with pytest.raises(BadRequest, match=says):
        lab.checks.start(lab.rid, tests, **body)
    assert no_check_was_made(lab)


def test_a_list_the_readers_refuse_is_refused_with_its_reasons_before_anything_is_made(make, repo):
    lab = packages_lab(make, repo, {("python", "backend"): to_install(refused=("requirements.txt line 3: an index option is not allowed", "requirements.txt line 5: a URL is not allowed"))})
    with pytest.raises(BadRequest) as caught:
        lab.checks.start(lab.rid, "python-unittest", folder="backend", install=True, confirm_packages_sent=True)
    assert "cannot be installed" in str(caught.value) and "line 3" in str(caught.value) and "line 5" in str(caught.value)
    assert no_check_was_made(lab)


def test_pytest_that_is_not_among_the_packages_is_refused_even_with_install_ticked(make, repo):
    lab = packages_lab(make, repo, {("python", "backend"): to_install(pytest=False)})
    with pytest.raises(BadRequest, match="pytest is not among"):
        lab.checks.start(lab.rid, "python-pytest", folder="backend", install=True, confirm_packages_sent=True)
    assert no_check_was_made(lab)


def test_a_saved_install_starts_without_confirmation_and_the_network_is_not_allowed(make, repo):
    lab = packages_lab(make, repo)
    made = lab.checks.start(lab.rid, "python-unittest", folder="svc", install=True)  # svc's packages are saved: nothing would be sent
    assert made["status"] == "done"
    assert lab.installer.calls == [{"kind": "python", "folder": "svc", "allow_network": False, "root_is_the_persons_folder": True}]  # if the entry is gone by the time it runs, it is NOT made


def test_a_confirmed_install_may_use_the_network(make, repo):
    lab = packages_lab(make, repo)
    lab.checks.start(lab.rid, "python-unittest", folder="backend", install=True, confirm_packages_sent=True)
    assert lab.installer.calls == [{"kind": "python", "folder": "backend", "allow_network": True, "root_is_the_persons_folder": True}]


def test_the_confirmation_is_ignored_when_install_is_not_asked_for(make, repo):
    lab = packages_lab(make, repo)
    made = lab.checks.start(lab.rid, "python-unittest", folder="backend", confirm_packages_sent=True)
    assert made["status"] == "done" and lab.installer.calls == [] and made["request"] == {"folder": "backend", "install": False}
    assert "packages" not in {c["id"] for c in made["result"]["checks"]}  # nothing was installed, so there is no row for it


# ---- a started check ------------------------------------------------------------------------------------------------------------------------


def test_a_started_check_runs_in_the_folder_with_the_installed_packages_and_keeps_the_packages_row(make, repo):
    lab = packages_lab(make, repo)
    made = lab.checks.start(lab.rid, "python-unittest", folder="backend", install=True, confirm_packages_sent=True)
    shown = lab.checks.get(lab.rid, made["id"])
    assert shown["status"] == "done" and [c["id"] for c in shown["result"]["checks"]] == ["same_files", "packages", "patch_applies", "compiles", "tests"]
    assert shown["result"]["tests"]["packages"]["kind"] == "python" and shown["result"]["tests"]["folder"] == "backend"
    assert shown["request"] == {"folder": "backend", "install": True}  # still said after it is done
    extras = [e for e in without_stop(lab.runner.extras) if e]
    assert extras and all(e["workdir"] == "/skill/backend" and e["env"] == {"PYTHONPATH": "/deps"} and e["mounts"] for e in extras)
    assert not leaks(lab.root, shown)


def test_a_working_check_shows_what_it_was_asked_for(make, repo):
    lab = packages_lab(make, repo)
    cid = working_check(lab, tests_choice="python-unittest", result={"request": {"folder": "backend", "install": True, "confirmed": True}})
    shown = lab.checks.get(lab.rid, cid)
    assert shown["status"] == "working" and shown["request"] == {"folder": "backend", "install": True} and shown["result"] is None  # the request is not a report


@pytest.mark.parametrize(
    "damaged",
    [{}, {"request": None}, {"request": "x"}, {"request": {"folder": "backend"}}, {"request": {"folder": 5, "install": True, "confirmed": True}}, {"request": {"folder": "../x", "install": True, "confirmed": True}},
     {"request": {"folder": "", "install": "yes", "confirmed": True}}],
)
def test_a_working_row_without_a_usable_request_is_run_as_the_project_folder_with_no_install(make, repo, damaged):
    lab = packages_lab(make, repo)
    cid = working_check(lab, tests_choice="python-unittest", result=damaged)
    assert lab.checks.get(lab.rid, cid)["request"] == {"folder": "", "install": False}
    lab.checks._execute(cid)
    shown = lab.checks.get(lab.rid, cid)
    assert shown["status"] == "done" and lab.installer.calls == [] and "packages" not in shown["result"]["tests"]
    assert all(e == {} for e in without_stop(lab.runner.extras))  # exactly as before slice AV (a check always hands the sandbox its stop signal since slice BT: that is all it adds)


def test_a_stored_confirmation_never_outlives_its_install():
    def read(install: bool, confirmed: bool) -> dict:
        row = raw_check("r1", result={"request": {"folder": "", "install": install, "confirmed": confirmed}})
        return request_of(row)

    assert read(False, True) == {"folder": "", "install": False, "confirmed": False}  # a tick with nothing to install is no consent to anything
    assert read(True, True) == {"folder": "", "install": True, "confirmed": True}
    assert read(True, False) == {"folder": "", "install": True, "confirmed": False}


def test_a_folder_that_is_no_longer_in_the_project_fails_the_check_in_words(make, repo):
    lab = packages_lab(make, repo)
    cid = working_check(lab, tests_choice="python-unittest", result={"request": {"folder": "gone", "install": False, "confirmed": False}})
    lab.checks._execute(cid)
    shown = lab.checks.get(lab.rid, cid)
    assert shown["status"] == "failed" and "gone" in shown["error"] and "not in the project" in shown["error"]
    assert not lab.checks.work_root.exists() or list(lab.checks.work_root.iterdir()) == []


def test_an_install_that_could_not_run_is_a_finished_check_not_a_failed_one(make, repo):
    lab = packages_lab(make, repo, result=not_installed("The install failed. What it printed: no matching distribution for requests==9"))
    made = lab.checks.start(lab.rid, "python-unittest", folder="svc", install=True)
    shown = lab.checks.get(lab.rid, made["id"])
    assert shown["status"] == "done" and shown["outcome"] in OUTCOMES
    by = {c["id"]: c for c in shown["result"]["checks"]}
    assert by["packages"]["status"] == "could_not_run" and "no matching distribution" in by["packages"]["detail"] and by["tests"]["status"] == "could_not_run"
    assert any(line.startswith("The project's packages:") for line in shown["result"]["did_not_run"])


def test_another_persons_run_is_a_404_for_the_new_arguments_too(make, repo):
    lab = packages_lab(make, repo)
    with pytest.raises(SessionNotFound):
        lab.checks.start(lab.rid, "python-unittest", user="f" * 32, folder="backend", install=True, confirm_packages_sent=True)
    assert no_check_was_made(lab)


def test_the_builder_owns_one_installer_over_the_installs_folder_and_sweeps_it_at_start(make, tmp_path, monkeypatch):
    from skillforge.conductor.install import PackageInstaller
    from skillforge.graph.store import data_dir

    env = make(lambda schema, prompt, system: None)
    assert isinstance(env.builder.installer, PackageInstaller) and env.builder.task_checks.installer is env.builder.installer
    assert env.builder.installer.cache.root == tmp_path / "e0" / "installs"  # beside the builds, like the checks' copies
    monkeypatch.setenv("SKILLFORGE_DATA_DIR", str(tmp_path / "data"))
    left = data_dir() / "installs" / ("tmp-" + "ab" * 8)  # the shape the cache gives its private folders: nothing else in there is ever removed
    left.mkdir(parents=True)
    (left / "a.txt").write_text("x", encoding="utf-8")
    builder = Builder.default(Library(tmp_path / "lib"))
    try:
        assert not left.exists()  # an install an earlier server left half made is nobody's: removed at start
    finally:
        builder.close()
