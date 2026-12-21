"""Slice CN, task 1: a lone surrogate in a body is a clean 422 (docs/superpowers/specs/2026-12-21-cleanup-after-cm-design.md, "Contract").

A lone surrogate (half of an emoji: `\\ud800` in a JSON string) is a valid JSON escape but cannot be written to the database as UTF-8. Only a broken paste or a hostile client sends one. It used to
reach the database and end in a server error (a 500). The three routes that take the person's own text (`POST /api/builds`, `.../answers`, `.../requirement`) must answer 422 in words, write
nothing, ask no model, and never repeat the text the person sent.

The JSON body is built by hand (`body_of`): `json.dumps` with its default `ensure_ascii=True` turns a lone surrogate into the escape `\\ud800`, so the bytes below really hold the escape, and the
client is made with `raise_server_exceptions=False` so that an unhandled exception shows up as the 500 it would be for a real client. Tests named `control` pass before the fix on purpose.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from test_builder import FULL, make  # noqa: F401  (make is a pytest fixture)
from test_requirement_change_api import NEW, stored
from test_skill_build import ANSWERS, draft, round_one, round_two

from skillforge.db import BuildSession, Job

TELL = "zebrafish"  # a word that must never come back in a response: it is the person's own text, and a refusal is not allowed to repeat it
HIGH, LOW = "\ud800", "\udfff"  # a lone first half and a lone second half of a pair
LONE = pytest.mark.parametrize("lone", [HIGH, LOW], ids=["lone-high-surrogate", "lone-low-surrogate"])
EMOJI = "\U0001f600"
EMOJI_FORMS = pytest.mark.parametrize("escaped", [True, False], ids=["emoji-as-escaped-pair", "emoji-as-character"])


def body_of(**fields) -> bytes:
    """The JSON body as the bytes a client sends. The default `ensure_ascii=True` writes a lone surrogate as its escape (`\\ud800`), which is what a hostile client sends."""
    body = json.dumps(fields).encode("ascii")
    assert b"\\ud" in body, "the body does not hold a surrogate escape"
    return body


def send(env, path: str, body: bytes):
    """POST the raw bytes on the same app as `env.client`, with a client that hands back a server error instead of raising it."""
    client = TestClient(env.client.app, base_url="http://localhost", raise_server_exceptions=False)
    return client.post(path, content=body, headers={"content-type": "application/json"})


def rows(env) -> dict:
    with env.db.session() as s:
        return {
            "sessions": s.execute(select(func.count()).select_from(BuildSession)).scalar_one(),
            "jobs": s.execute(select(func.count()).select_from(Job)).scalar_one(),
        }


def assert_clean_422(r, env, calls_before: int) -> None:
    assert r.status_code == 422, f"expected a clean 422, got {r.status_code}: {r.text[:300]}"
    assert TELL not in r.text, "the refusal repeats the text the person sent"
    assert len(env.mock.calls) == calls_before, "a refused body must never reach a model"


# ---- the first description (POST /api/builds) ------------------------------------------------------------------------------------------------------


@LONE
def test_control_a_lone_surrogate_in_the_first_description_is_already_a_422_and_no_session_is_made(make, lone):
    """Control: pydantic's own string check (the field has a `max_length`) already refuses it today. The shared validator of the fix must not break that."""
    env = make([])
    assert rows(env) == {"sessions": 0, "jobs": 0}
    r = send(env, "/api/builds", body_of(description=f"a skill that {TELL} {lone} counts words in a text file"))
    assert_clean_422(r, env, calls_before=0)
    assert rows(env) == {"sessions": 0, "jobs": 0}


@EMOJI_FORMS
def test_control_a_normal_emoji_in_the_first_description_is_accepted(make, escaped):
    env = make([round_two(), draft()])
    body = json.dumps({"description": FULL + f" {EMOJI}"}, ensure_ascii=escaped).encode("utf-8")
    assert (b"\\ud83d\\ude00" in body) is escaped  # the pair is sent as two escapes, or as the character itself
    r = send(env, "/api/builds", body)
    assert r.status_code == 201, r.text
    assert env.get(r.json()["id"])["status"] == "awaiting_approval"


# ---- an answer (POST /api/builds/{id}/answers) -----------------------------------------------------------------------------------------------------


@LONE
def test_a_lone_surrogate_in_one_answer_is_a_422_and_the_session_is_unchanged(make, lone):
    """The hole: a value of `answers` has no length field, so the string reaches the database and a UnicodeEncodeError ends as a 500 today."""
    env = make([round_one()])
    sid = env.start()["id"]  # one sentence only: the checklist asks three questions
    assert env.get(sid)["status"] == "awaiting_answers"
    before, calls = stored(env, sid), len(env.mock.calls)
    answers = {"constraints": ANSWERS["constraints"], "acceptance_criteria": f"It works when {TELL} {lone} every pair is listed."}  # a clean value first: ANY value is checked
    r = send(env, f"/api/builds/{sid}/answers", body_of(answers=answers))
    assert_clean_422(r, env, calls_before=calls)
    assert stored(env, sid) == before
    assert env.get(sid)["status"] == "awaiting_answers"


@LONE
def test_a_lone_surrogate_in_an_answer_KEY_is_a_422_too(make, lone):
    """Review of slice CN (A, Important 1): the check reads the keys as well as the values. A key reaches the service's own 400 sentence ("Not a question that was asked: <key>"), which cannot be
    written out with half an emoji in it: reading only the values answered a 500 here and every other test stayed green."""
    env = make([round_one()])
    sid = env.start()["id"]
    assert env.get(sid)["status"] == "awaiting_answers"
    before, calls = stored(env, sid), len(env.mock.calls)
    answers = {f"{TELL}{lone}": "a clean value of more than ten characters"}  # the value is clean: only the key is bad
    r = send(env, f"/api/builds/{sid}/answers", body_of(answers=answers))
    assert_clean_422(r, env, calls_before=calls)
    assert stored(env, sid) == before
    assert env.get(sid)["status"] == "awaiting_answers"


@EMOJI_FORMS
def test_control_a_normal_emoji_in_an_answer_is_accepted(make, escaped):
    env = make([round_one(), round_two(), draft()])
    sid = env.start()["id"]
    answers = {**ANSWERS, "constraints": ANSWERS["constraints"] + f" {EMOJI}"}
    r = send(env, f"/api/builds/{sid}/answers", json.dumps({"answers": answers}, ensure_ascii=escaped).encode("utf-8"))
    assert r.status_code == 200, r.text
    assert env.get(sid)["status"] == "awaiting_approval"
    assert EMOJI in stored(env, sid)["words"]


# ---- a change (POST /api/builds/{id}/requirement) --------------------------------------------------------------------------------------------------


@LONE
def test_control_a_lone_surrogate_in_a_change_is_already_a_422_and_the_requirement_is_unchanged(make, lone):
    """Control: the change route answers a clean 422 today (its field has a `max_length`, so pydantic refuses the string). The shared validator of the fix must not break that."""
    env = make([round_two(), draft()])
    sid = env.start(FULL)["id"]
    assert env.get(sid)["status"] == "awaiting_approval"
    before, calls = stored(env, sid), len(env.mock.calls)
    r = send(env, f"/api/builds/{sid}/requirement", body_of(slot="constraints", text=f"never touch the {TELL} {lone} network"))
    assert_clean_422(r, env, calls_before=calls)
    assert stored(env, sid) == before
    assert env.get(sid)["edited"] == []


@EMOJI_FORMS
def test_control_a_normal_emoji_in_a_change_is_accepted(make, escaped):
    env = make([round_two(), draft()])
    sid = env.start(FULL)["id"]
    body = json.dumps({"slot": "constraints", "text": NEW + f" {EMOJI}"}, ensure_ascii=escaped).encode("utf-8")
    r = send(env, f"/api/builds/{sid}/requirement", body)
    assert r.status_code == 200, r.text
    assert EMOJI in stored(env, sid)["words"]
    assert env.get(sid)["edited"] == ["constraints"]
