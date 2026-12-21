"""Slice CO, item B1: a lone surrogate in a cited place is a clean 422 (docs/superpowers/specs/2026-12-21-cleanup-after-cn-design.md).

`POST /api/builds` takes `evidence_nodes`, a list of strings, and checks only the length of each one. A hand-made start with `repo` set and a lone surrogate (half of an emoji, the JSON escape
`\\ud800`) in one place answered 201, and then every read of that session ended in a server error, because the text cannot be written out as UTF-8. The fix is the check `AnswersBody.checked`
already makes, in the `short_nodes` validator, with its own sentence: a cited place says `a cited place has a character that cannot be saved (half of an emoji, for example)`.

The helpers are the ones of `test_surrogate_bodies.py` (slice CN): the body is built by hand so the bytes hold the escape, and the client hands back a server error instead of raising it.
Tests named `control` pass before the fix on purpose: they hold what must not change (a normal list, a real emoji, the 400-character limit, the two text fields that pydantic already checks).
"""

from __future__ import annotations

import json

import pytest
from test_builder import FULL, make  # noqa: F401  (make is a pytest fixture)
from test_skill_build import draft, round_two
from test_suggest import REPO
from test_surrogate_bodies import EMOJI, EMOJI_FORMS, HIGH, LONE, LOW, TELL, assert_clean_422, body_of, rows, send

CITED = "a cited place has a character that cannot be saved (half of an emoji, for example)"
NOTHING = {"sessions": 0, "jobs": 0}


@pytest.fixture
def root(repo):
    return repo(REPO)


def repeats_the_surrogate(response) -> bool:
    """Whether a response shows the half of an emoji again: as the character or as its JSON escape."""
    text = response.text.lower()
    return any(half in response.text or f"\\u{ord(half):04x}" in text for half in (HIGH, LOW))


def place_of_400(where: str, lone: str) -> str:
    """A cited place of exactly 400 characters (the limit) with `lone` at the start, in the middle or at the end. It always holds TELL, so a refusal that repeats the text can be seen."""
    body = (TELL + "/") * 50
    place = {"start": lone + body[:399], "middle": body[:200] + lone + body[200:399], "end": body[:399] + lone}[where]
    assert len(place) == 400 and TELL in place
    return place


# ---- the refusal --------------------------------------------------------------------------------------------------------------------------------------


@LONE
def test_a_lone_surrogate_in_a_cited_place_is_a_422_in_words_and_no_session_is_made(make, root, lone):
    """Fails today because the start answers 201 and makes a session that no read can show."""
    env = make([])
    assert rows(env) == NOTHING
    r = send(env, "/api/builds", body_of(description=FULL, repo=str(root), evidence_nodes=["core.py", f"a/{TELL}{lone}.py"]))
    assert_clean_422(r, env, calls_before=0)
    assert CITED in r.text, f"the refusal does not say the cited-place sentence: {r.text[:300]}"
    assert rows(env) == NOTHING


@LONE
@pytest.mark.parametrize("where", ["start", "middle", "end"])
def test_a_lone_surrogate_anywhere_in_a_place_of_the_longest_allowed_size_is_refused(make, root, lone, where):
    """The place is exactly 400 characters, so the length check lets it through and only the new check can refuse it (a check that looks only at the first part or at the length would miss one)."""
    env = make([])
    r = send(env, "/api/builds", body_of(description=FULL, repo=str(root), evidence_nodes=[place_of_400(where, lone)]))
    assert_clean_422(r, env, calls_before=0)
    assert CITED in r.text
    assert rows(env) == NOTHING


@pytest.mark.parametrize("position", [0, 1, 2])
def test_a_lone_surrogate_in_any_element_of_the_list_is_refused_not_only_the_first(make, root, position):
    env = make([])
    nodes = ["core.py", "a.py", "b.py"]
    nodes[position] = f"{TELL}{HIGH}"
    r = send(env, "/api/builds", body_of(description=FULL, repo=str(root), evidence_nodes=nodes))
    assert_clean_422(r, env, calls_before=0)
    assert CITED in r.text
    assert rows(env) == NOTHING


@LONE
def test_the_refusal_names_where_and_why_but_never_repeats_the_place(make, root, lone):
    env = make([])
    r = send(env, "/api/builds", body_of(description=FULL, repo=str(root), evidence_nodes=[f"{TELL}/{lone}/{TELL}.py"]))
    assert r.status_code == 422
    assert TELL not in r.text, "the refusal repeats the place the person sent"
    assert not repeats_the_surrogate(r), "the refusal shows the half of an emoji again"
    detail = r.json()["detail"]  # the body is still valid JSON the page can read: a refusal that repeated the surrogate could not even be written out
    assert detail and "evidence_nodes" in detail[0]["loc"], detail


@LONE
def test_a_lone_surrogate_in_a_cited_place_is_refused_even_without_a_repository_and_creates_nothing(make, lone):
    """The check is on the field, so it does not depend on `repo` being set (the route's own 400 about a missing repository must not be what answers)."""
    env = make([])
    r = send(env, "/api/builds", body_of(description=FULL, evidence_nodes=[f"{TELL}{lone}"]))
    assert_clean_422(r, env, calls_before=0)
    assert CITED in r.text
    assert rows(env) == NOTHING


# ---- what must not change -----------------------------------------------------------------------------------------------------------------------------


def test_control_a_normal_list_of_places_still_starts_a_session_that_can_be_read(make, root):
    env = make([round_two(), draft()])
    started = env.start(FULL, repo=str(root), evidence_nodes=["core.py::shared", "a.py", "gone.py"])
    r = env.client.get(f"/api/builds/{started['id']}")
    assert r.status_code == 200 and r.json()["status"] == "awaiting_approval"
    assert r.json()["seed"] == {"repo": root.name, "focus": None, "places": 3}


@EMOJI_FORMS
def test_control_a_real_emoji_in_a_cited_place_is_accepted_and_the_session_can_be_read(make, root, escaped):
    """A whole emoji (a pair of halves) can be written, so only a LONE half is refused. Sent as two escapes and as the character itself."""
    env = make([round_two(), draft()])
    body = json.dumps({"description": FULL, "repo": str(root), "evidence_nodes": ["core.py", f"notes/{EMOJI}.md"]}, ensure_ascii=escaped).encode("utf-8")
    assert (b"\\ud83d\\ude00" in body) is escaped
    r = send(env, "/api/builds", body)
    assert r.status_code == 201, r.text
    again = env.client.get(f"/api/builds/{r.json()['id']}")
    assert again.status_code == 200 and again.json()["seed"]["places"] == 2


def test_control_a_place_of_exactly_400_characters_is_accepted_and_one_of_401_is_refused_for_its_length(make, root):
    env = make([round_two(), draft()])
    assert env.start(FULL, repo=str(root), evidence_nodes=["p" * 400])["status"] in ("working", "awaiting_approval", "awaiting_answers")
    long = send(env, "/api/builds", json.dumps({"description": FULL, "repo": str(root), "evidence_nodes": ["p" * 401]}).encode("ascii"))  # no surrogate here, so not `body_of`
    assert long.status_code == 422 and "longer than 400 characters" in long.text


@LONE
@pytest.mark.parametrize("field", ["repo", "focus"])
def test_control_a_lone_surrogate_in_the_other_text_fields_of_a_start_is_already_a_422(make, root, field, lone):
    """Control: `repo` and `focus` have a `max_length`, so pydantic's own string check refuses them today. The new validator must not break that."""
    env = make([])
    fields = {"description": FULL, "repo": str(root), "evidence_nodes": ["core.py"], field: f"{TELL}{lone}"}
    r = send(env, "/api/builds", body_of(**fields))
    assert_clean_422(r, env, calls_before=0)
    assert rows(env) == NOTHING
