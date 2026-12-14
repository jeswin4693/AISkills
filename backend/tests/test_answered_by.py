"""The model that really answered is the one that is named: slice BX, item 3 of the audit of documented limits (docs/superpowers/plans/2026-12-14-limits-audit.md).

Before this slice a skill, an agent and a plan named the model that was asked FIRST. When it could not answer (a rate limit, overloaded) and a backup model
wrote the file, the README still said the first one made it. The service knows which model answered each call; now it says so.
"""

from __future__ import annotations

import pytest
from test_agent_build import SPEC as AGENT_SPEC
from test_agent_build import agent_draft
from test_ai_service import Answer, Fake, boom, gen, service
from test_conductor import PROMPT, SMALL, model_for
from test_guide import GRAPH as GUIDE_GRAPH
from test_guide import docs as guide_docs
from test_guide import draft as guide_draft
from test_quality import SPEC as SKILL_SPEC
from test_skill_build import NOW, draft
from test_suggest import REPO as SUGGEST_REPO
from test_suggest import good_answer

from skillforge.ai.tasks import Task
from skillforge.build.agent import assemble_agent
from skillforge.build.pipeline import _assemble
from skillforge.build.render import render_files
from skillforge.conductor import make_plan
from skillforge.guide.pipeline import build_guide
from skillforge.providers import MockProvider, ProviderError
from skillforge.suggest.pipeline import suggest


class DictCache:
    """Anything with get and put does for the service's cache."""

    def __init__(self):
        self.items = {}

    def get(self, key):
        return self.items.get(key)

    def put(self, key, text):
        self.items[key] = text


def ask(svc):
    return svc.generate(Task.DESIGN, Answer, "q")


def fallen_back():
    """A service whose first model could not answer, so a backup model wrote the answer."""
    svc = service(Fake([boom("rate_limit")], "gemini", "m1"), fallbacks=[Fake([gen()], "groq", "g1")])
    ask(svc)
    return svc


# ---- what the service remembers ----------------------------------------------------------------------


def test_before_any_answer_nobody_is_named():
    svc = service(Fake([]))
    assert svc.answered_by == () and svc.last_answered_by is None


def test_the_model_that_answered_is_named_by_provider_and_model():
    svc = service(Fake([gen()], "gemini", "m1"))
    ask(svc)
    assert svc.answered_by == (("gemini", "m1"),) and svc.last_answered_by == ("gemini", "m1")


def test_a_backup_that_answered_is_named_and_the_model_that_could_not_is_not():
    svc = fallen_back()
    assert svc.answered_by == (("groq", "g1"),) and svc.last_answered_by == ("groq", "g1")


def test_models_are_listed_in_the_order_of_their_first_answer_and_never_twice():
    svc = service(Fake([boom("rate_limit"), gen(), gen()], "gemini", "m1"), fallbacks=[Fake([gen()], "groq", "g1")])
    for _ in range(3):
        ask(svc)
    assert svc.answered_by == (("groq", "g1"), ("gemini", "m1")) and svc.last_answered_by == ("gemini", "m1")


@pytest.mark.parametrize("kind", ["auth", "bad_request"])
def test_a_call_that_fails_names_nobody(kind):
    svc = service(Fake([boom(kind, False)]))
    with pytest.raises(ProviderError):
        ask(svc)
    assert svc.answered_by == () and svc.last_answered_by is None


def test_an_answer_taken_from_the_cache_names_nobody():
    cache = DictCache()
    ask(service(Fake([gen()]), cache=cache))
    again = service(Fake([]), cache=cache)
    ask(again)
    assert again.answered_by == () and again.last_answered_by is None


# ---- a skill, an agent and their files ---------------------------------------------------------------


def test_a_skill_made_after_a_fallback_names_the_backup_that_wrote_it():
    prov = _assemble(draft(), SKILL_SPEC, fallen_back(), NOW).provenance
    assert (prov.provider, prov.model) == ("groq", "g1")


def test_a_skill_made_by_the_first_model_names_it():
    svc = service(Fake([gen()], "gemini", "m1"))
    ask(svc)
    prov = _assemble(draft(), SKILL_SPEC, svc, NOW).provenance
    assert (prov.provider, prov.model) == ("gemini", "m1")


def test_a_skill_made_with_no_live_answer_names_the_model_that_was_asked():
    prov = _assemble(draft(), SKILL_SPEC, service(Fake([], "gemini", "m1")), NOW).provenance  # an answer from the cache, say
    assert (prov.provider, prov.model) == ("gemini", "m1")


def test_a_provider_that_does_not_say_who_answered_is_named_as_before():
    prov = _assemble(draft(), SKILL_SPEC, MockProvider([]), NOW).provenance
    assert (prov.provider, prov.model) == ("mock", "mock-1")


def test_the_readme_of_a_skill_made_after_a_fallback_says_who_made_it():
    sdm = _assemble(draft(), SKILL_SPEC, fallen_back(), NOW)
    assert "made by `groq/g1`" in render_files(sdm, SKILL_SPEC)["README.md"]


def test_an_agent_made_after_a_fallback_names_the_backup_that_wrote_it():
    prov = assemble_agent(agent_draft(), AGENT_SPEC, fallen_back(), NOW).provenance
    assert (prov.provider, prov.model) == ("groq", "g1")


# ---- a guide and a list of suggestions ---------------------------------------------------------------


def test_a_guide_drawn_after_a_fallback_names_the_backup_that_drew_it():
    svc = service(Fake([boom("rate_limit")], "gemini", "m1"), fallbacks=[Fake([gen(guide_draft())], "groq", "g1")])
    got = build_guide(GUIDE_GRAPH, guide_docs(), svc, "shop")
    assert got["status"] == "ok" and (got["provider"], got["model"]) == ("groq", "g1")


def test_suggestions_made_after_a_fallback_name_the_backup_that_made_them(graph):
    svc = service(Fake([boom("rate_limit")], "gemini", "m1"), fallbacks=[Fake([gen(good_answer())], "groq", "g1")])
    report = suggest(graph(SUGGEST_REPO), svc, with_ideas=False)
    assert (report.provider, report.model) == ("groq", "g1")


# ---- a plan ------------------------------------------------------------------------------------------


def test_a_plan_names_the_model_that_answered(repo):
    root = repo(SMALL)
    mock = model_for(root)
    mock.answered_by = (("groq", "g1"),)
    assert make_plan(PROMPT, provider=mock, repo=root).model == "groq/g1"


def test_a_plan_with_answers_from_two_models_names_both(repo):
    root = repo(SMALL)
    mock = model_for(root)
    mock.answered_by = (("groq", "g1"), ("gemini", "m1"))
    assert make_plan(PROMPT, provider=mock, repo=root).model == "groq/g1 (also: gemini/m1)"
