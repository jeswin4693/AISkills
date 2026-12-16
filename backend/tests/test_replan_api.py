"""Slice AO: a kept Task Plan made again from the person's answers, over HTTP. Offline: a mock model, SQLite in a temp folder, small repositories in a temp folder.

The reading and what is carried over are in test_replan.py. Here: the route, the new kept plan and what it says about where it came from, that the earlier plan and
its approval are never touched, the repository and the limits checked before a model is asked, and that one person cannot reach another's plan."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_conductor import SMALL
from test_github_link import LINK, served  # noqa: F401  (`served` is a pytest fixture)
from test_hosted import TOKEN, hosted
from test_plan_api import TASK, leaks
from test_plan_sessions import ASSUMPTIONS, COMPLETE_A, COMPLETE_Q, GAPS, answers_for, approve, by_schema, keep, ready, save

import skillforge.builder.plan_sessions as plan_sessions
from skillforge.api import create_app
from skillforge.builder import SessionNotFound
from skillforge.conductor.models import GapAsked
from skillforge.db import Database, PlanSession
from skillforge.providers import MockProvider
from test_conductor import reading


@pytest.fixture
def root(repo):
    return repo(SMALL)


def replan(env, pid, **body):
    return env.client.post(f"/api/plans/{pid}/replan", json=body)


def made_again(env, **body) -> tuple[dict, dict]:
    """A kept plan with its blocking questions answered, and the new plan made from it: (the earlier plan as it stands, the new plan)."""
    first = ready(env)
    r = replan(env, first["id"], **body)
    assert r.status_code == 201, r.text
    return first, r.json()


# ---- the database ---------------------------------------------------------------------------------------------


def test_a_database_from_before_this_slice_upgrades_and_old_plans_have_no_origin(tmp_path):
    db = Database(f"sqlite:///{(tmp_path / 'm.db').as_posix()}")
    db.migrate("0011")
    with db.engine.connect() as c:
        assert "origin" not in {col["name"] for col in inspect(c).get_columns("plan_sessions")}
    db.migrate()
    with db.engine.connect() as c:
        assert "origin" in {col["name"] for col in inspect(c).get_columns("plan_sessions")}
    from alembic import command
    from alembic.config import Config

    from skillforge.db.database import MIGRATIONS

    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    with db.engine.begin() as connection:  # `migrate` only goes up: a real downgrade, to see the column go and the table stay
        config.attributes["connection"] = connection
        command.downgrade(config, "0011")
    with db.engine.connect() as c:
        assert "origin" not in {col["name"] for col in inspect(c).get_columns("plan_sessions")}
        assert "plan_sessions" in inspect(c).get_table_names()
    db.close()


# ---- making a plan again --------------------------------------------------------------------------------------


def test_a_plan_with_no_saved_answer_cannot_be_planned_again_and_no_model_is_asked(make):
    env = make(answers_for(2))
    plan = keep(env)
    calls = len(env.mock.calls)
    r = replan(env, plan["id"])
    assert r.status_code == 400 and "Answer at least one question first" in r.json()["detail"]
    assert len(env.mock.calls) == calls and len(env.client.get("/api/plans").json()) == 1


def test_planning_again_keeps_a_new_plan_made_from_the_same_request_and_the_answers(make):
    env = make(answers_for(2))
    first, new = made_again(env)
    assert new["id"] != first["id"] and new["status"] == "open" and new["approval"] is None
    assert new["plan"]["prompt"] == TASK  # the request, word for word: never with the answers added
    assert [(e["question"], e["answer"]) for e in new["plan"]["earlier"]] == [
        (GAPS[0].question, COMPLETE_Q["0"]), (GAPS[1].question, COMPLETE_Q["1"]),
    ]
    shown = env.mock.calls[1]["prompt"]  # the second reading of the request: the one made from the answers
    assert COMPLETE_Q["0"] in shown and GAPS[0].question in shown and "<your_answers>" in shown
    assert len(env.client.get("/api/plans").json()) == 2


def test_the_new_plan_says_where_it_came_from(make):
    env = make(answers_for(2))
    first, new = made_again(env)
    assert new["origin"] == {"from": first["id"], "from_kept": True, "answers_used": 2, "carried_questions": 2, "carried_assumptions": 2}
    assert [e["what"] for e in new["events"]] == ["made again"]
    assert first["origin"] is None  # a plan made from the request alone has no origin


def test_the_earlier_plan_and_its_approval_are_not_touched(make):
    env = make(answers_for(2))
    first = ready(env)
    approved = approve(env, first["id"], first["rev"]).json()
    assert replan(env, first["id"]).status_code == 201
    after = env.client.get(f"/api/plans/{first['id']}").json()
    assert after["status"] == "approved" and after["rev"] == approved["rev"] and after["approval"] == approved["approval"] and after["approval"]["intact"] is True
    assert after["events"] == approved["events"] and after["questions"] == approved["questions"]


def test_a_question_and_an_assumption_the_new_plan_asks_again_word_for_word_carry_their_answer_and_decision(make):
    env = make(answers_for(2))
    _, new = made_again(env)
    assert [q["answer"] for q in new["questions"]] == [COMPLETE_Q["0"], COMPLETE_Q["1"], None]  # the third question was never answered
    assert [a["decision"] for a in new["assumptions"]] == [COMPLETE_A["0"], COMPLETE_A["1"]]
    assert new["rev"] == 0 and new["can_approve"] is True and new["missing"] == []  # carried at once, so nothing blocking is left to answer again


def test_nothing_is_carried_to_a_question_that_only_looks_the_same(make):
    different = reading(
        gaps=[GapAsked(question="What should the JSON look like for a nested list?", why="w", blocking=True, kind="other", about="")], assumptions=[],
    )
    env = make([answers_for(1)[0], different])
    _, new = made_again(env)
    assert [q["answer"] for q in new["questions"]] == [None] and new["origin"]["carried_questions"] == 0 and new["can_approve"] is False


def test_a_carried_answer_is_still_the_persons_to_change_and_the_new_plan_starts_not_approved(make):
    env = make(answers_for(2))
    _, new = made_again(env)
    r = save(env, new["id"], new["rev"], {**COMPLETE_Q, "0": "A different answer, written now."}, COMPLETE_A)
    assert r.status_code == 200 and r.json()["questions"][0]["answer"] == "A different answer, written now."
    assert approve(env, new["id"], r.json()["rev"]).status_code == 200


def test_the_markdown_lists_the_answers_the_plan_was_made_from_and_a_plain_plan_has_no_such_section(make):
    env = make(answers_for(2))
    first, new = made_again(env)
    md = new["plan"]["markdown"]
    assert "## Answers this plan was made from" in md and COMPLETE_Q["0"] in md.split("## Answers this plan was made from")[1].split("## 6.")[0]
    assert "## Answers this plan was made from" not in first["plan"]["markdown"]
    assert "not measured again" in md.lower() and "Plan again with my answers" in md


def test_the_body_cannot_carry_a_new_request(make):
    env = make(answers_for(2))
    first = ready(env)
    calls = len(env.mock.calls)
    assert replan(env, first["id"], task="Something else entirely, please.").status_code == 422
    assert len(env.mock.calls) == calls


# ---- the repository -------------------------------------------------------------------------------------------


def test_a_plan_made_for_a_repository_is_planned_again_for_the_same_one_and_never_stores_its_path(make, root):
    env = make(by_schema)
    first = ready_with(env, repo=str(root))
    r = replan(env, first["id"], repo=str(root))
    assert r.status_code == 201 and r.json()["plan"]["repo"] == root.name and not leaks(root, r.json())
    with env.db.session() as s:
        stored = str([row.plan for row in s.execute(select(PlanSession)).scalars()]) + str([row.origin for row in s.execute(select(PlanSession)).scalars()])
    assert str(root) not in stored and str(root.parent) not in stored


def test_another_repository_is_refused_before_the_model_is_asked(make, root, repo):
    env = make(by_schema)
    first = ready_with(env, repo=str(root))
    calls = len(env.mock.calls)
    other = repo(SMALL)
    r = replan(env, first["id"], repo=str(other))
    assert r.status_code == 400 and root.name in r.json()["detail"] and other.name in r.json()["detail"]
    assert str(root.parent) not in r.json()["detail"] and len(env.mock.calls) == calls


def test_a_link_to_another_repository_is_refused_before_it_is_downloaded(make, served):
    env = make(by_schema)
    first = ready_with(env, repo=LINK)
    assert served["calls"] == 1  # the first plan downloaded its own repository
    calls = len(env.mock.calls)
    r = replan(env, first["id"], repo="https://github.com/other/thing")
    assert r.status_code == 400 and r.json()["detail"] == 'This plan was made for "acme/shop-api", not "other/thing". Give the same repository, or make a new plan.'
    assert served["calls"] == 1 and len(env.mock.calls) == calls  # nothing was downloaded for the wrong repository, and no model was asked
    for wrong in ("github.com/other/thing/tree/main", "https://github.com/ACME/shop-api2"):  # a bare address, another ref, a name that only starts the same
        assert replan(env, first["id"], repo=wrong).status_code == 400
    assert served["calls"] == 1


def test_a_link_to_the_same_repository_is_still_accepted_whatever_the_branch(make, served):
    env = make(by_schema)
    first = ready_with(env, repo=LINK)
    r = replan(env, first["id"], repo=LINK + "/tree/main")
    assert r.status_code == 201 and r.json()["plan"]["repo"] == "acme/shop-api", r.text


def test_a_bad_link_is_still_a_bad_request_when_a_plan_is_planned_again(make, served):
    env = make(by_schema)
    first = ready_with(env, repo=LINK)
    r = replan(env, first["id"], repo="https://example.com/acme/shop-api")
    assert r.status_code == 400 and served["calls"] == 1


def test_no_repository_at_all_is_refused_for_a_plan_that_was_measured_against_one(make, root):
    env = make(by_schema)
    first = ready_with(env, repo=str(root))
    calls = len(env.mock.calls)
    r = replan(env, first["id"])
    assert r.status_code == 400 and root.name in r.json()["detail"] and len(env.mock.calls) == calls


def test_a_plan_that_named_no_repository_can_be_planned_again_with_one_and_is_then_measured(make, root):
    env = make(by_schema)
    first = ready(env)
    assert first["plan"]["repo"] == ""
    r = replan(env, first["id"], repo=str(root))
    assert r.status_code == 201 and r.json()["plan"]["repo"] == root.name and any(m["text"] == "parse_config" for m in r.json()["plan"]["mentions"])


def test_a_name_in_backticks_in_an_answer_is_measured_even_with_no_model(make, root):
    env = make(by_schema)
    first = ready_with(env, repo=str(root))
    saved = save(env, first["id"], first["rev"], {**COMPLETE_Q, "0": "Reuse `helper` for the empty case."}, COMPLETE_A).json()
    calls = len(env.mock.calls)
    r = replan(env, saved["id"], repo=str(root), no_ai=True)
    assert r.status_code == 201 and len(env.mock.calls) == calls  # nothing was sent to a model
    plan = r.json()["plan"]
    assert plan["mode"] == "facts only" and any(m["text"] == "helper" and not m["ambiguous"] for m in plan["mentions"]) and any(x["target"] == "helper" for x in plan["reach"])


# ---- limits and other people ----------------------------------------------------------------------------------


def test_the_most_kept_plans_is_checked_before_the_model_is_asked(make, monkeypatch):
    monkeypatch.setattr(plan_sessions, "MAX_KEPT", 1)
    env = make(answers_for(2))
    first = ready(env)
    calls = len(env.mock.calls)
    r = replan(env, first["id"])
    assert r.status_code == 429 and r.json()["limit"] == "plans" and len(env.mock.calls) == calls


def test_another_persons_plan_cannot_be_planned_again_and_looks_like_one_that_never_existed(make):
    env = make(answers_for(2))
    first = ready(env)
    sessions = env.builder.plans
    with pytest.raises(SessionNotFound) as theirs:
        sessions.replan_source(first["id"], user="a1" * 16)
    with pytest.raises(SessionNotFound) as never:
        sessions.replan_source("0" * 32, user="a1" * 16)
    assert str(theirs.value) == str(never.value) == "There is no such plan."
    assert replan(env, "0" * 32).status_code == 404 and replan(env, "../etc").status_code == 404


def test_a_new_plan_belongs_to_the_person_who_made_it(make):
    env = make(answers_for(2))
    _, new = made_again(env)
    with env.db.session() as s:
        assert s.get(PlanSession, new["id"]).user_id == "local"


# ---- the list -------------------------------------------------------------------------------------------------


def test_the_list_tells_which_plan_was_made_again_and_whether_the_earlier_one_is_still_kept(make):
    env = make(answers_for(2))
    first, new = made_again(env)
    rows = {r["id"]: r for r in env.client.get("/api/plans").json()}
    assert rows[new["id"]]["origin"] == {"from": first["id"], "from_kept": True} and rows[first["id"]]["origin"] is None
    assert env.client.delete(f"/api/plans/{first['id']}").status_code == 200  # the earlier plan can go: the new one stays whole
    rows = {r["id"]: r for r in env.client.get("/api/plans").json()}
    assert list(rows) == [new["id"]] and rows[new["id"]]["origin"] == {"from": first["id"], "from_kept": False}
    again = env.client.get(f"/api/plans/{new['id']}").json()
    assert again["origin"]["from_kept"] is False and again["questions"][0]["answer"] == COMPLETE_Q["0"]


def test_a_plan_can_be_planned_again_more_than_once(make):
    env = make(answers_for(3))
    first = ready(env)
    assert replan(env, first["id"]).status_code == 201 and replan(env, first["id"]).status_code == 201
    assert len(env.client.get("/api/plans").json()) == 3


# ---- hosted, and no model after the plan is made ---------------------------------------------------------------


def test_planning_again_is_off_in_the_hosted_version(tmp_path):
    from skillforge.builder import Builder, JobRunner
    from skillforge.library import Library

    db = Database(f"sqlite:///{(tmp_path / 'h.db').as_posix()}")
    db.migrate()
    lib = Library(tmp_path / "library")
    builder = Builder(db, lib, tmp_path / "builds", provider_factory=lambda: MockProvider(answers_for(3)), runner=JobRunner(inline=True))
    client = TestClient(create_app(lib, builder=builder, hosted=hosted()), base_url="http://localhost")
    assert client.post("/api/auth/login", json={"token": TOKEN}).status_code == 200
    r = client.post(f"/api/plans/{'0' * 32}/replan", json={})
    assert r.status_code == 403 and "hosted" in r.json()["detail"]
    builder.runner.shutdown()
    db.close()


def ready_with(env, **body) -> dict:
    """A plan made with these options and its blocking questions answered."""
    plan = keep(env, **body)
    r = save(env, plan["id"], plan["rev"], COMPLETE_Q, COMPLETE_A)
    assert r.status_code == 200, r.text
    return r.json()


# ---- fixes from the independent review ---------------------------------------------------------------------------


def different_question(text="What is the exit code?"):
    """A reading whose only question is a new one: a plan made again from a plan that asked something else."""
    return reading(gaps=[GapAsked(question=text, why="w", blocking=True, kind="other", about="")], assumptions=[])


def test_a_carried_answer_and_decision_are_marked_as_carried_until_the_person_changes_them(make):
    env = make(answers_for(2))
    _, new = made_again(env)
    assert [q["carried"] for q in new["questions"]] == [True, True, False]  # the third question was never answered
    assert [a["carried"] for a in new["assumptions"]] == [True, True]
    saved = save(env, new["id"], new["rev"], {**COMPLETE_Q, "0": "A different answer, written now."}, {**COMPLETE_A, "1": "approve"}).json()
    assert [q["carried"] for q in saved["questions"]] == [False, True, False]  # a changed answer is the person's own, on this plan
    assert [a["carried"] for a in saved["assumptions"]] == [True, False]


def test_a_plan_made_from_the_request_alone_has_nothing_carried(make):
    env = make(answers_for())
    first = ready(env)
    assert [q["carried"] for q in first["questions"]] == [False, False, False] and [a["carried"] for a in first["assumptions"]] == [False, False]


def test_the_history_says_how_many_answers_and_decisions_were_carried(make):
    env = make(answers_for(2))
    _, new = made_again(env)
    assert new["events"][0]["what"] == "made again" and new["events"][0]["note"] == "2 answers and 2 decisions were carried over from the earlier plan"
    none = make([answers_for(1)[0], different_question()])
    _, again = made_again(none)
    assert again["events"][0]["note"] == "Nothing was carried over from the earlier plan"


def test_the_approved_text_marks_what_was_carried_and_what_was_typed_here(make):
    env = make(answers_for(2))
    _, new = made_again(env)
    mark = "carried over from the earlier plan"
    assert new["plan"]["markdown"].count(mark) >= 4  # two answers and two decisions, plus the sentence that explains the mark
    saved = save(env, new["id"], new["rev"], {**COMPLETE_Q, "0": "A different answer, written now."}, COMPLETE_A).json()
    md = saved["plan"]["markdown"]
    assert "A different answer, written now." in md
    changed = md.split("A different answer, written now.")[0].rsplit("\n- ", 1)[-1]  # the question the person answered again themselves
    assert mark not in changed
    first = ready(make(answers_for()))
    assert mark not in first["plan"]["markdown"]  # a plan made from the request alone has nothing carried


def test_a_plan_made_again_from_a_plan_made_again_is_read_with_the_first_plans_answers_too(make):
    env = make([answers_for(1)[0], different_question(), reading(gaps=[], assumptions=[])])
    first = ready(env)
    second = replan(env, first["id"]).json()
    assert [q["question"] for q in second["questions"]] == ["What is the exit code?"]  # the model did not ask the first questions again
    saved = save(env, second["id"], second["rev"], {"0": "Exit code zero, always."}, {}).json()
    third = replan(env, saved["id"])
    assert third.status_code == 201
    assert [(e["question"], e["answer"]) for e in third.json()["plan"]["earlier"]] == [
        (GAPS[0].question, COMPLETE_Q["0"]), (GAPS[1].question, COMPLETE_Q["1"]), ("What is the exit code?", "Exit code zero, always."),
    ]
    shown = env.mock.calls[2]["prompt"]
    assert COMPLETE_Q["0"] in shown and COMPLETE_Q["1"] in shown and "Exit code zero, always." in shown


def test_a_plan_made_again_with_no_answer_of_its_own_cannot_be_planned_again_yet(make):
    env = make([answers_for(1)[0], different_question()])
    first = ready(env)
    second = replan(env, first["id"]).json()
    assert second["plan"]["earlier"] and all(q["answer"] is None for q in second["questions"])  # it holds answers it was made from, but none of its own
    r = replan(env, second["id"])
    assert r.status_code == 400 and "Answer at least one question first" in r.json()["detail"]
