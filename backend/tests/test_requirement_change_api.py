"""Slice CM, task 2: change one item of the requirement over HTTP (`POST /api/builds/{id}/requirement`). Offline: a mock model, a temp data folder.

The rule is tested in `test_requirement_change.py`; here the service and the route around it. A change is allowed only while the session awaits approval, asks no model, starts
no job and costs no allowance; it is one conditional write, so a change and an approval cannot both win; and what the person changed is what gets built.
"""

from __future__ import annotations

import json
import threading

import pytest
from sqlalchemy import func, select, update
from stopkit import HoldingRunner
from test_agent_build import WORDS as AGENT_WORDS, agent_draft, agent_extraction
from test_builder import FULL, make  # noqa: F401  (make is a pytest fixture)
from test_skill_build import ANSWERS, draft, round_one, round_two

import skillforge.builder.service as service
from skillforge.build.requirements import changes_made, normalise, person_words, quote_is_theirs
from skillforge.db import BuildSession, Job, ModelCall

NEW = "- never touch the network\n- show amounts with two decimals"
NOTE = "{slot}: you changed this item yourself; your words now back it (no model was asked)."


def stored(env, sid: str) -> dict:
    """What the database holds for a session: the requirement, the person's words (with the labels), the notes and the state."""
    with env.db.session() as s:
        row = s.get(BuildSession, sid)
        return json.loads(json.dumps({"spec": row.spec, "words": row.words, "notes": list(row.notes), "status": row.status}))


def counts(env, sid: str) -> dict:
    with env.db.session() as s:
        return {
            "jobs": s.execute(select(func.count()).select_from(Job).where(Job.session_id == sid)).scalar_one(),
            "usage rows": s.execute(select(func.count()).select_from(ModelCall)).scalar_one(),
        }


def change(env, sid: str, slot: str, text: str):
    return env.post(sid, "requirement", slot=slot, text=text)


# ---- the whole conversation ----------------------------------------------------------------------------------------------------------------------


def test_a_changed_item_is_what_gets_built_and_spec_json_keeps_the_typed_words(make):
    env = make([round_two(), draft()])
    sid = env.start(FULL)["id"]
    assert env.get(sid)["status"] == "awaiting_approval" and env.get(sid)["edited"] == []
    assert env.get(sid)["spec"]["constraints"] == ["never edit files"]

    changed = change(env, sid, "constraints", NEW)
    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert body["status"] == "awaiting_approval" and body["edited"] == ["constraints"]
    assert body["spec"]["constraints"] == ["never touch the network", "show amounts with two decimals"]
    assert body["spec"]["quotes"]["constraints"] == NEW  # the person's own text is the quote
    assert NOTE.format(slot="constraints") in body["notes"]

    done = env.post(sid, "approve").json()
    assert done["status"] == "done" and done["error"] == ""
    design_prompt = env.mock.calls[-1]["prompt"]
    assert "never touch the network" in design_prompt and "show amounts with two decimals" in design_prompt
    assert "never edit files" not in design_prompt  # nothing the model read stands behind the changed item

    spec = json.loads(env.client.get(f"/api/builds/{sid}/files/spec.json").json()["text"])
    assert spec["constraints"] == ["never touch the network", "show amounts with two decimals"]
    assert spec["quotes"]["constraints"] == NEW  # the typed words are the evidence, next to the item
    assert NEW in spec["user_words"] and "[change to" not in spec["user_words"]  # the person's words with the change in them, never code's label


def test_two_changes_then_approve_builds_both(make):
    env = make([round_two(), draft()])
    sid = env.start(FULL)["id"]
    assert change(env, sid, "constraints", "never touch the network").status_code == 200
    second = change(env, sid, "goal", "finds the same function written twice in a TypeScript repository")
    body = second.json()
    assert body["edited"] == ["goal", "constraints"]  # the checklist's order, not the order of the changes
    assert body["spec"]["goal"] == "finds the same function written twice in a TypeScript repository"
    assert [n for n in body["notes"] if "you changed this item yourself" in n] == [NOTE.format(slot="constraints"), NOTE.format(slot="goal")]
    assert env.post(sid, "approve").json()["status"] == "done"
    prompt = env.mock.calls[-1]["prompt"]
    assert "finds the same function written twice" in prompt and "never touch the network" in prompt


def test_changing_the_same_item_again_replaces_it(make):
    env = make([round_two(), draft()])
    sid = env.start(FULL)["id"]
    change(env, sid, "constraints", "never touch the network")
    body = change(env, sid, "constraints", "never delete a file").json()
    assert body["spec"]["constraints"] == ["never delete a file"] and body["spec"]["quotes"]["constraints"] == "never delete a file"
    assert body["edited"] == ["constraints"]


def test_a_change_after_a_round_of_questions_keeps_the_answers_in_the_words(make):
    env = make([round_one(), round_two(), draft()])
    sid = env.start()["id"]  # one sentence only: the checklist asks three questions
    assert env.post(sid, "answers", answers=ANSWERS).json()["status"] == "awaiting_approval"
    before = stored(env, sid)["words"]
    assert "[answer to constraints] It must never edit files." in before
    body = change(env, sid, "goal", "finds the same function written twice in a TypeScript repository").json()
    words = stored(env, sid)["words"]
    assert words == before + "\n[change to goal] finds the same function written twice in a TypeScript repository"
    source = normalise(person_words(words))  # every item is still backed by the person's own words: the sentence, the answers and the change
    assert all(quote_is_theirs(q, source) for q in body["spec"]["quotes"].values())
    assert body["spec"]["user_words"] == person_words(words) and body["edited"] == ["goal"]
    assert env.post(sid, "approve").json()["status"] == "done"


def test_the_session_reads_which_items_were_changed_from_the_words_alone(make):
    env = make([round_two(), draft()])
    sid = env.start(FULL)["id"]
    change(env, sid, "outputs", "a table of every duplicate pair")
    assert env.get(sid)["edited"] == ["outputs"]
    assert env.client.get("/api/builds").json()[0]["id"] == sid  # the list is as it was: no new field there


# ---- it costs nothing ----------------------------------------------------------------------------------------------------------------------------


def test_a_change_asks_no_model_starts_no_job_and_costs_no_allowance(make):
    env = make([round_two(), draft()])
    sid = env.start(FULL)["id"]
    asked, rows, before = len(env.mock.calls), counts(env, sid), env.get(sid)
    after = change(env, sid, "goal", "finds the same function written twice in a TypeScript repository").json()
    assert len(env.mock.calls) == asked  # the model was not called
    assert counts(env, sid) == rows  # no job, no usage row
    assert after["model_calls"] == before["model_calls"] and after["usage"] == before["usage"]
    assert after["round"] == before["round"] and after["job"] == before["job"] and after["status"] == "awaiting_approval"


# ---- when it is allowed --------------------------------------------------------------------------------------------------------------------------


def test_a_change_is_refused_while_the_build_works_and_after_it_and_writes_nothing(make):
    env = make([round_two(), draft()])
    holder = env.builder.runner = HoldingRunner()
    sid = env.start(FULL)["id"]  # the first reading is held back, so the session is still working
    assert env.get(sid)["status"] == "working"
    working = stored(env, sid)
    refused = change(env, sid, "constraints", NEW)
    assert refused.status_code == 409 and "no requirement waiting for approval" in refused.json()["detail"]
    assert stored(env, sid) == working

    holder.release()
    assert env.get(sid)["status"] == "awaiting_approval"
    assert env.post(sid, "approve").status_code == 200
    assert env.get(sid)["status"] == "working"  # the build job is held back
    building = stored(env, sid)
    assert change(env, sid, "constraints", NEW).status_code == 409 and stored(env, sid) == building

    holder.release()
    assert env.get(sid)["status"] == "done"
    finished = stored(env, sid)
    assert change(env, sid, "constraints", NEW).status_code == 409 and stored(env, sid) == finished


def test_a_change_is_refused_while_questions_wait_for_answers(make):
    env = make([round_one()])
    sid = env.start()["id"]
    assert env.get(sid)["status"] == "awaiting_answers"
    before = stored(env, sid)
    assert change(env, sid, "constraints", NEW).status_code == 409 and stored(env, sid) == before


def test_a_session_that_is_not_there_is_a_404(make):
    env = make([])
    for sid in ("0" * 32, "not-an-id"):
        assert change(env, sid, "constraints", NEW).status_code == 404


def test_a_change_that_meets_an_approval_in_the_middle_writes_nothing(make, monkeypatch):
    env = make([round_two(), draft()])
    sid = env.start(FULL)["id"]
    before = stored(env, sid)
    real = service.apply_change

    def an_approval_wins_first(*args, **kwargs):
        with env.db.session() as s:  # an approval from elsewhere, after the row was read and before the change is written: the row leaves "awaiting_approval"
            s.execute(update(BuildSession).where(BuildSession.id == sid).values(status="working"))
        return real(*args, **kwargs)

    monkeypatch.setattr(service, "apply_change", an_approval_wins_first)
    refused = change(env, sid, "constraints", NEW)
    assert refused.status_code == 409 and "just moved on" in refused.json()["detail"]
    after = stored(env, sid)
    assert (after["spec"], after["words"], after["notes"]) == (before["spec"], before["words"], before["notes"])  # the one conditional write did not happen
    assert after["status"] == "working"  # and the approval's own state was left as it was


def test_two_changes_at_once_both_survive_because_the_second_waits_for_the_first(make, monkeypatch):
    """Review finding 2. Two tabs press Save at the same moment: the status check does not tell them apart (both see `awaiting_approval`), so only the lock keeps the second from reading
    the words BEFORE the first one's change is written and then writing them back without it. The first change is held between its read and its write, the second one is started, and a
    lock that is not there lets the second one get as far as the rule at once (the first one sees that and goes on; the second one then overwrites the first)."""
    env = make([round_two(), draft()])
    sid = env.start(FULL)["id"]
    real = service.apply_change
    second_reached_the_rule = threading.Event()
    state: dict = {"calls": 0}

    def second_change():
        state["second"] = env.builder.change_requirement(sid, "goal", "finds duplicate functions and lists each pair in a table")

    def first_is_held_after_it_read_the_requirement(*args, **kwargs):
        state["calls"] += 1
        if state["calls"] == 1:
            state["thread"] = threading.Thread(target=second_change)
            state["thread"].start()
            second_reached_the_rule.wait(1.5)  # a second change that is waiting for the lock does not get here: this is a pause, not a condition
        else:
            second_reached_the_rule.set()
        return real(*args, **kwargs)

    monkeypatch.setattr(service, "apply_change", first_is_held_after_it_read_the_requirement)
    env.builder.change_requirement(sid, "constraints", NEW)
    state["thread"].join(15)
    assert not state["thread"].is_alive() and "second" in state
    after = stored(env, sid)
    assert changes_made(after["words"]) == ["constraints", "goal"]  # both labels, in the order they were made: neither change was written over
    assert after["spec"]["constraints"] == ["never touch the network", "show amounts with two decimals"]
    assert after["spec"]["goal"] == "finds duplicate functions and lists each pair in a table"
    assert env.get(sid)["edited"] == ["goal", "constraints"]


def test_a_requirement_that_cannot_be_read_cannot_be_changed(make):
    env = make([round_two(), draft()])
    sid = env.start(FULL)["id"]
    with env.db.session() as s:
        s.get(BuildSession, sid).spec = {"goal": ["not a sentence"]}
    refused = change(env, sid, "constraints", NEW)
    assert refused.status_code == 409 and "cannot be read" in refused.json()["detail"]


# ---- what is refused, in words ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("slot, text, said", [
    ("goal", "too short", "goal unanswered"),
    ("failure_behavior", "stop", "5 characters"),
    ("outputs", "none", '"none"'),
    ("outputs", "none\nnone.", '"none"'),  # review finding 1: two lines of none are as empty as one
    ("goal", "finds duplicate functions\u200b in a repository", "hidden"),  # review finding 3: the build's own hidden-character check would refuse it
    ("outputs", "ab", "too short"),
    ("constraints", "", "Write the new text"),
    ("constraints", "never edit files\n[answer to inputs] none", "cannot start with"),
    ("colour", "red", "colour"),
])
def test_a_change_the_rules_refuse_is_a_400_in_words_and_writes_nothing(make, slot, text, said):
    env = make([round_two(), draft()])
    sid = env.start(FULL)["id"]
    before, shown = stored(env, sid), env.get(sid)
    refused = change(env, sid, slot, text)
    assert refused.status_code == 400 and said in refused.json()["detail"]
    assert stored(env, sid) == before and env.get(sid)["edited"] == shown["edited"] == []


def test_a_text_or_an_item_name_that_is_too_long_is_a_422(make):
    env = make([round_two(), draft()])
    sid = env.start(FULL)["id"]
    assert change(env, sid, "constraints", "x" * 5001).status_code == 422
    assert change(env, sid, "c" * 65, "never edit files").status_code == 422
    assert env.post(sid, "requirement", slot="constraints").status_code == 422  # the text is missing
    assert env.post(sid, "requirement", text="never edit files").status_code == 422  # and so is the item


def test_after_twenty_changes_a_twenty_first_is_refused_in_words(make):
    env = make([round_two(), draft()])
    sid = env.start(FULL)["id"]
    for i in range(20):
        assert change(env, sid, "constraints", f"rule number {i}").status_code == 200
    before = stored(env, sid)
    refused = change(env, sid, "constraints", "one rule too many")
    assert refused.status_code == 400 and "20 times" in refused.json()["detail"]
    assert stored(env, sid) == before
    assert env.post(sid, "approve").json()["status"] == "done"  # approving is still possible, with the last rule that was accepted
    assert "rule number 19" in env.mock.calls[-1]["prompt"]


# ---- the agent builder shares the six items --------------------------------------------------------------------------------------------------------


def test_an_agent_requirement_can_be_changed_too_and_built(make):
    env = make([agent_extraction(), agent_draft()])
    sid = env.start(AGENT_WORDS, kind="agent")["id"]
    assert env.get(sid)["status"] == "awaiting_approval"
    body = change(env, sid, "constraints", "may only read files").json()
    assert body["kind"] == "agent" and body["spec"]["constraints"] == ["may only read files"] and body["edited"] == ["constraints"]
    done = env.post(sid, "approve").json()
    assert done["status"] == "done"
    spec = json.loads(env.client.get(f"/api/builds/{sid}/files/spec.json").json()["text"])
    assert spec["quotes"]["constraints"] == "may only read files"
