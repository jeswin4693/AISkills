"""Slice BB task 4 (the first end-to-end walk): starting the command line must not load every model provider's SDK.

A fresh clone took 72 seconds for `skillforge --help` the first time and about 6 seconds afterwards; 3.6 of the 5.2 seconds of loading the command line were the Anthropic SDK, which most people never use
(Gemini and the OpenAI-compatible providers do not need it). The adapter is now loaded only when the `anthropic` provider is asked for. Each test starts a clean Python process, because what is already
loaded in the test run's own process says nothing about a user's first start. Offline: nothing here makes a model call."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]


def in_a_clean_process(code: str) -> str:
    env = {**os.environ, "PYTHONPATH": str(BACKEND)}
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=BACKEND, timeout=180)
    assert done.returncode == 0, done.stderr[-800:]
    return done.stdout.strip()


def test_starting_the_command_line_does_not_load_the_anthropic_sdk():
    assert in_a_clean_process("import sys; import skillforge.cli, skillforge.providers; print('anthropic' in sys.modules)") == "False"


def test_a_provider_other_than_anthropic_does_not_load_it_either():
    code = "import sys; from skillforge.providers import build_provider; build_provider('gemini', 'm', {'GOOGLE_API_KEY': 'k'}); print('anthropic' in sys.modules)"
    assert in_a_clean_process(code) == "False"


def test_a_name_the_package_does_not_have_is_still_an_attribute_error():
    import skillforge.providers as providers

    assert not hasattr(providers, "NotAProvider")
    with pytest.raises(AttributeError, match="NotAProvider"):
        providers.NotAProvider  # noqa: B018 (the access is the test)
    with pytest.raises(ImportError):
        exec("from skillforge.providers import NotAProvider")


def test_every_name_the_package_lists_can_be_loaded_and_the_anthropic_provider_is_listed():
    import skillforge.providers as providers

    assert "AnthropicProvider" in providers.__all__
    for name in providers.__all__:
        assert getattr(providers, name) is not None, name


def test_the_anthropic_provider_is_still_there_when_it_is_asked_for():
    code = (
        "import sys; from skillforge.providers import AnthropicProvider, build_provider; "
        "p = build_provider('anthropic', 'm', {'ANTHROPIC_API_KEY': 'k'}); print(type(p).__name__, isinstance(p, AnthropicProvider), 'anthropic' in sys.modules)"
    )
    assert in_a_clean_process(code) == "AnthropicProvider True True"
