"""Server options that are named only in `.env` are refused by `serve`, not applied late (slice CO, task 2).

Four options are read by the server from the real environment, at the moment they are needed: where the data lives (SKILLFORGE_DATA_DIR),
which web pages may call the API (SKILLFORGE_UI_ORIGINS), how long usage rows are kept (SKILLFORGE_USAGE_KEEP_DAYS) and which WSL Linux the
sandbox uses (SKILLFORGE_WSL_DISTRO). The `.env` file is read later, at the first model lookup, and only for a name that is not set yet.
So a line for one of them in `.env` would be applied late or never, and the data folder could end up in two places. `serve` now stops
and says so. The real environment always wins, exactly as everywhere else, and the hosted version stays real-environment-only.

Offline: the `.env` here is a file in `tmp_path`, never the real one (the conftest points `default_env_file` at an empty place for every test).
"""

from __future__ import annotations

import inspect
import os
import socket

import pytest
from servekit import hold_a_port, serve_args, stub_server

from skillforge import cli
from skillforge.settings import setting_named
from skillforge.settings.store import FOLD_CASE

NAMES = ("SKILLFORGE_DATA_DIR", "SKILLFORGE_UI_ORIGINS", "SKILLFORGE_USAGE_KEEP_DAYS", "SKILLFORGE_WSL_DISTRO")
FILE_VALUE = "value-that-only-the-file-holds-12345"


def refusal(name: str) -> str:
    return (
        f"{name} is set in the .env file, but the server reads it only from a real environment variable, so the file's value would be used late or not at all. "
        f'Set it as an environment variable (PowerShell: $env:{name} = "...") or remove the line from .env.'
    )


@pytest.fixture
def started(monkeypatch):
    return stub_server(monkeypatch)


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    """The `.env` the command reads (a throwaway one), with none of the four names set in the real environment."""
    path = tmp_path / "dotenv" / ".env"
    path.parent.mkdir()
    monkeypatch.setattr("skillforge.settings.store.default_env_file", lambda: path)
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)
    return path


def write_env(path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


def test_the_four_names_are_exactly_these_in_this_order():
    assert cli.SERVER_ENV_ONLY == NAMES  # the docs import this tuple: a rename or a reorder must be seen


def test_the_settings_page_cannot_write_any_of_them():
    # The premise of the refusal: nothing in the product writes these names into `.env`, so a line for one is the person's own hand edit.
    assert [setting_named(name) for name in NAMES] == [None] * 4


@pytest.mark.parametrize("name", NAMES)
def test_a_name_that_only_the_file_holds_is_refused_with_the_sentence(name, env_file, started):
    write_env(env_file, f"{name}={FILE_VALUE}\n")
    with pytest.raises(ValueError) as caught:
        cli._run_serve(serve_args("--port", "0"))
    assert str(caught.value) == refusal(name)
    assert FILE_VALUE not in str(caught.value)  # the name is shown, never the value
    assert started.nothing  # and nothing was opened, made or started


@pytest.mark.parametrize("name", NAMES)
def test_the_command_prints_the_name_and_never_the_value(name, env_file, started, capsys):
    write_env(env_file, f"OTHER=1\n{name}={FILE_VALUE}\n")
    assert cli.main(["serve", "--port", "0"]) == 2
    captured = capsys.readouterr()
    assert captured.err == f"error: {refusal(name)}\n" and captured.out == ""
    assert FILE_VALUE not in captured.err and "Traceback" not in captured.err


@pytest.mark.parametrize("line", ["export {name}={v}", "{name} = {v}", '{name}="{v}"', "{name}='{v}'", "{name}={v}  # a note"])
def test_the_ways_a_line_can_be_written_are_the_ways_the_server_would_read_it(line, env_file, started):
    write_env(env_file, line.format(name="SKILLFORGE_UI_ORIGINS", v=FILE_VALUE) + "\n")
    with pytest.raises(ValueError, match="SKILLFORGE_UI_ORIGINS is set in the .env file"):
        cli._run_serve(serve_args("--port", "0"))


def test_an_empty_value_is_not_a_setting(env_file, started):
    write_env(env_file, "".join(f"{name}=\n" for name in NAMES))
    assert cli._run_serve(serve_args("--port", "0")) == 0
    assert started.order == ["library", "builder", "app", "uvicorn"]


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("quoted", ['"  "', "'  '", '"\t"'])
def test_a_value_of_only_spaces_is_no_setting_either(name, quoted, env_file, started):
    # The readers (graph/store.py, api/security.py, builder/retention.py, sandbox/docker.py) treat blank text as "not set", so refusing it would be a false alarm.
    # Fails if: the value is no longer stripped before the "is there anything" test.
    write_env(env_file, f"{name}={quoted}\n")
    assert cli._run_serve(serve_args("--port", "0")) == 0
    assert started.order == ["library", "builder", "app", "uvicorn"]


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("quoted", ['"  text  "', '" x"', "'x '"])
def test_a_value_with_text_around_spaces_is_still_refused(name, quoted, env_file, started):
    write_env(env_file, f"{name}={quoted}\n")
    with pytest.raises(ValueError) as caught:
        cli._run_serve(serve_args("--port", "0"))
    assert str(caught.value) == refusal(name)
    assert started.nothing


@pytest.mark.parametrize("name", NAMES)
def test_a_name_in_the_real_environment_wins_and_is_not_refused(name, env_file, started, monkeypatch):
    write_env(env_file, f"{name}={FILE_VALUE}\n")
    monkeypatch.setenv(name, "the-real-environment-value")
    assert cli._run_serve(serve_args("--port", "0")) == 0
    assert os.environ[name] == "the-real-environment-value"  # the command did not copy the file's value over it
    assert started.order[-1] == "uvicorn"


def test_a_name_set_to_nothing_in_the_real_environment_still_counts_as_set(env_file, started, monkeypatch):
    # `load_dotenv` only fills a name that is absent, so an empty real value is "set": the file would not be applied to it either.
    write_env(env_file, f"SKILLFORGE_DATA_DIR={FILE_VALUE}\n")
    monkeypatch.setenv("SKILLFORGE_DATA_DIR", "")
    assert cli._run_serve(serve_args("--port", "0")) == 0


def test_a_missing_file_changes_nothing(env_file, started):
    assert not env_file.exists()
    assert cli._run_serve(serve_args("--port", "0")) == 0
    assert started.order == ["library", "builder", "app", "uvicorn"]


def test_a_file_that_cannot_be_read_right_now_changes_nothing(env_file, started):
    env_file.write_bytes(b"SKILLFORGE_DATA_DIR=" + FILE_VALUE.encode() + b"\n\xff\xfe\x80 not text\n")  # not valid UTF-8: the reader answers "cannot read"
    assert cli._run_serve(serve_args("--port", "0")) == 0
    assert started.order == ["library", "builder", "app", "uvicorn"]


def test_other_names_in_the_file_are_not_this_commands_business(env_file, started):
    write_env(env_file, "GOOGLE_API_KEY=a-key-for-another-purpose\nSKILLFORGE_LLM_CACHE=1\nSKILLFORGE_DATA_DIR_NOT=1\nSKILLFORGE_MODE=\n")
    assert cli._run_serve(serve_args("--port", "0")) == 0


def test_only_the_first_name_is_reported_in_the_order_of_the_list(env_file, started):
    write_env(env_file, "".join(f"{name}={FILE_VALUE}\n" for name in reversed(NAMES)))  # written in the other order on purpose
    with pytest.raises(ValueError) as caught:
        cli._run_serve(serve_args("--port", "0"))
    assert str(caught.value) == refusal("SKILLFORGE_DATA_DIR")


def test_a_name_that_is_set_is_skipped_and_the_next_one_in_the_file_is_reported(env_file, started, monkeypatch):
    write_env(env_file, "".join(f"{name}={FILE_VALUE}\n" for name in NAMES))
    monkeypatch.setenv("SKILLFORGE_DATA_DIR", "real")
    with pytest.raises(ValueError) as caught:
        cli._run_serve(serve_args("--port", "0"))
    assert str(caught.value) == refusal("SKILLFORGE_UI_ORIGINS")


def test_a_name_in_another_case_is_the_same_name_only_where_the_platform_says_so(env_file, started):
    # The same rule the Settings code uses (settings.store.FOLD_CASE): Windows treats `skillforge_data_dir` as SKILLFORGE_DATA_DIR, other systems do not.
    write_env(env_file, f"skillforge_data_dir={FILE_VALUE}\n")
    if FOLD_CASE:
        with pytest.raises(ValueError) as caught:
            cli._run_serve(serve_args("--port", "0"))
        assert str(caught.value) == refusal("SKILLFORGE_DATA_DIR")
    else:
        assert cli._run_serve(serve_args("--port", "0")) == 0


def test_the_refusal_comes_before_the_port_is_tried_and_before_the_database(env_file, started, monkeypatch):
    held, port = hold_a_port()  # a busy port too: whichever check runs first decides the message
    try:
        monkeypatch.setattr(socket, "create_server", lambda *a, **k: pytest.fail("the port must not be tried before the .env line is refused"))
        write_env(env_file, f"SKILLFORGE_WSL_DISTRO={FILE_VALUE}\n")
        with pytest.raises(ValueError) as caught:
            cli._run_serve(serve_args("--port", str(port)))
    finally:
        held.close()
    assert str(caught.value) == refusal("SKILLFORGE_WSL_DISTRO")
    assert started.nothing


def test_the_refusal_comes_after_the_hosted_checks(env_file, started, monkeypatch):
    write_env(env_file, f"SKILLFORGE_DATA_DIR={FILE_VALUE}\n")
    with pytest.raises(ValueError, match="would let other machines reach an API that has no sign-in"):
        cli._run_serve(serve_args("--host", "0.0.0.0", "--port", "0"))


def test_serve_never_puts_the_files_values_into_the_environment(env_file, started):
    # The hosted version must stay real-environment-only, and the local one must not start reading `.env` here either (that is the Settings code's job, later).
    write_env(env_file, "SKILLFORGE_FILE_ONLY_TEST_NAME=abc\nGOOGLE_API_KEY=not-a-real-key\n")
    before = dict(os.environ)
    assert cli._run_serve(serve_args("--port", "0")) == 0
    assert dict(os.environ) == before
    assert "SKILLFORGE_FILE_ONLY_TEST_NAME" not in os.environ


def test_serve_does_not_load_the_env_file_into_the_process():
    # Read the code itself: `serve` and the two checks it makes before it starts must never call `load_dotenv` or the Settings code that merges the file into `os.environ`.
    for function in (cli._run_serve, cli._refuse_env_only_options, cli._check_port_free):
        source = inspect.getsource(function)
        assert "load_dotenv" not in source and "default_settings" not in source and "EnvSettings" not in source and "environ[" not in source, function.__name__
    assert "_refuse_env_only_options()" in inspect.getsource(cli._run_serve)  # the check is really made by `serve`
    assert "read_env_values" in inspect.getsource(cli._refuse_env_only_options)  # and it only READS the file
