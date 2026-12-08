"""Slice BB task 4 (the first end-to-end walk): a person who has not set up a model is told what to do.

The walk started from a fresh clone with no `.env`. `models` and `suggest` both ended with `error: LLM_PROVIDER is ''. Supported: ... Set it in .env.`, which names a
setting but not the file to make, the other two settings it needs, or the command that checks the result. Two parts now: the error itself (`NoModelError`, raised only
when no provider is chosen at all) says in plain words that no model is set up, which is all a web page needs because its Settings page does the rest; and the command
line, which has no Settings page, adds numbered steps under it. Offline: nothing here makes a model call, and every file or command the steps name is checked to exist."""

from __future__ import annotations

import pytest

from skillforge import cli
from skillforge.providers import NoModelError, ProviderError, build_provider, provider_from_env, supported_names

THE_START = "No model is set up yet."


def error_for(env: dict) -> ProviderError:
    with pytest.raises(ProviderError) as info:
        provider_from_env(env)
    return info.value


# ---- the error: the same plain sentence for every surface ---------------------------------------------------


def test_with_no_provider_chosen_the_error_says_so_in_plain_words_and_lists_the_choices():
    err = error_for({})
    assert isinstance(err, NoModelError) and isinstance(err, ProviderError)
    text = str(err)
    assert text.startswith(THE_START)
    for name in supported_names():
        assert name in text, name


def test_the_error_names_no_file_and_no_command_because_a_web_page_shows_it_too():
    text = str(error_for({}))
    assert ".env" not in text and "python" not in text and "skillforge" not in text


def test_a_provider_made_only_of_spaces_counts_as_not_set():
    assert isinstance(error_for({"LLM_PROVIDER": "   "}), NoModelError)
    with pytest.raises(NoModelError, match="No model is set up yet"):
        build_provider("", "", {})


def test_a_key_without_a_provider_is_never_copied_into_the_message():
    assert "key-abc-12345678" not in str(error_for({"GOOGLE_API_KEY": "key-abc-12345678"}))


def test_a_provider_that_is_set_but_not_known_keeps_its_own_message():
    err = error_for({"LLM_PROVIDER": "gemni"})
    assert not isinstance(err, NoModelError)  # it IS set, wrongly: saying "nothing is set up" would send a person looking in the wrong place
    assert "'gemni'" in str(err) and "Supported:" in str(err)


def test_the_other_ways_a_model_is_half_set_up_are_unchanged():
    for env, text in (
        ({"LLM_PROVIDER": "gemini"}, "LLM_MODEL is empty"),
        ({"LLM_PROVIDER": "gemini", "LLM_MODEL": "m"}, "GOOGLE_API_KEY is empty"),
    ):
        err = error_for(env)
        assert text in str(err) and not isinstance(err, NoModelError)


def test_the_web_pages_get_the_plain_sentence_as_the_reason():
    from skillforge.builder import provider_status

    def nothing():
        return provider_from_env({})

    status = provider_status(nothing)
    assert status["configured"] is False and status["detail"].startswith(THE_START)


# ---- the command line adds the steps ----------------------------------------------------------------------


def run(capsys, *argv: str):
    code = cli.main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


@pytest.fixture()
def folder(tmp_path):
    (tmp_path / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("argv", [("models",), ("models", "--test"), ("models", "--json")])
def test_models_with_no_model_says_what_to_do_and_exits_2(capsys, argv):
    code, out, err = run(capsys, *argv)
    assert code == 2 and out == ""
    first, *steps = err.splitlines()
    assert first.startswith("error: " + THE_START)
    text = "\n".join(steps)
    for needed in ("1.", "2.", "3.", ".env.example", ".env", "LLM_PROVIDER", "LLM_MODEL", "key", "README", "python -m skillforge models --test", "backend", "need no model"):
        assert needed in text, needed
    assert "Traceback" not in err


def test_suggest_with_no_model_says_the_same_and_the_facts_only_form_still_works(capsys, folder):
    code, out, err = run(capsys, "suggest", str(folder), "--no-history")
    assert code == 2 and out == "" and err.startswith("error: " + THE_START) and "python -m skillforge models --test" in err
    code, out, err = run(capsys, "suggest", str(folder), "--facts-only", "--no-history")
    assert code == 0 and "Traceback" not in err and out.strip() != ""


def test_the_steps_are_not_added_to_a_model_that_is_set_wrongly(capsys, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemni")
    code, out, err = run(capsys, "models")
    assert code == 2 and "'gemni'" in err and "python -m skillforge models --test" not in err


def test_the_graph_needs_no_model_at_all(capsys, folder):
    code, out, err = run(capsys, "graph", "stats", str(folder), "--no-history")
    assert code == 0 and err == "" and "files" in out.lower()


# ---- what the steps name is real --------------------------------------------------------------------------


def test_the_file_the_steps_tell_a_person_to_copy_exists_and_holds_the_settings_they_name():
    example = cli.REPO_ROOT / ".env.example"
    assert example.is_file()
    text = example.read_text(encoding="utf-8")
    for setting in ("LLM_PROVIDER", "LLM_MODEL", "GOOGLE_API_KEY"):
        assert setting in text, setting


def test_the_command_the_steps_name_is_a_real_command(capsys):
    with pytest.raises(SystemExit) as stop:
        cli.main(["models", "--help"])
    assert stop.value.code == 0
    assert "--test" in capsys.readouterr().out
