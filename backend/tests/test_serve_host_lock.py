"""The lock that keeps the API on this machine: tests for it (slice CO, task 4; the security audit found it had none).

The local API has NO sign-in. Anyone who can reach it can read the person's library and spend their model keys. So `serve` listens on this machine only
unless the hosted version is set up (SKILLFORGE_MODE=hosted with a strong SKILLFORGE_ACCESS_TOKEN, both from the REAL environment). Each test says, in a
`Fails if` line, which change to the production code it is there to catch.

Offline: every server, database and listener is a recorder (tests/servekit.py), and every port is 0 (the system's choice, never tried).
"""

from __future__ import annotations

import os
import socket

import pytest
from servekit import serve_args, stub_server

from skillforge import cli

NO_SIGN_IN = "would let other machines reach an API that has no sign-in"
STRONG_TOKEN = "a-long-enough-access-token-1234567890"  # 37 characters: the hosted version wants 20 or more


@pytest.fixture
def started(monkeypatch):
    started = stub_server(monkeypatch)  # also clears every SKILLFORGE_* name the hosted setup reads, so each test starts from a plain local machine
    monkeypatch.setattr(socket, "create_server", lambda *a, **k: pytest.fail("nothing may be bound in this test"))
    return started


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.5", "::", "10.0.0.1", "example.com"])
def test_an_address_other_machines_can_reach_is_refused_without_the_hosted_setup(host, started):
    # Fails if: the refusal is deleted, or `hosted is None` stops being part of its condition.
    with pytest.raises(ValueError) as caught:
        cli._run_serve(serve_args("--host", host, "--port", "0"))
    assert NO_SIGN_IN in str(caught.value) and f"Listening on {host} " in str(caught.value)
    assert started.nothing  # no folder handle, no database (Builder.default), no web app, no listener


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.5", "::"])
def test_the_command_says_it_in_one_clean_line_and_exits_2(host, started, capsys):
    # Fails if: the refusal stops being a ValueError (the command line would print a traceback instead of one line).
    assert cli.main(["serve", "--host", host, "--port", "0"]) == 2
    captured = capsys.readouterr()
    assert captured.err.startswith(f"error: Listening on {host} {NO_SIGN_IN}.") and captured.err.count("\n") == 1
    assert captured.out == ""  # the "SkillForge API on ..." line was not printed: nothing started
    assert started.nothing


@pytest.mark.parametrize("mode", ["local", " Local ", ""])
def test_saying_local_or_nothing_does_not_unlock_it(mode, started, monkeypatch):
    # Fails if: any SKILLFORGE_MODE value other than "hosted" is allowed to open the API to the network.
    monkeypatch.setenv("SKILLFORGE_MODE", mode)
    with pytest.raises(ValueError, match=NO_SIGN_IN):
        cli._run_serve(serve_args("--host", "0.0.0.0", "--port", "0"))
    assert started.nothing


def test_a_line_in_the_env_file_does_not_unlock_it(started, monkeypatch, tmp_path):
    # The hosted setup is read from the REAL environment only: a `.env` that says "hosted" must not open the API to the network.
    env = tmp_path / ".env"
    env.write_text(f"SKILLFORGE_MODE=hosted\nSKILLFORGE_ACCESS_TOKEN={STRONG_TOKEN}\n", encoding="utf-8")
    monkeypatch.setattr("skillforge.settings.store.default_env_file", lambda: env)
    with pytest.raises(ValueError, match=NO_SIGN_IN):
        cli._run_serve(serve_args("--host", "0.0.0.0", "--port", "0"))
    assert started.nothing
    assert "SKILLFORGE_MODE" not in os.environ  # and `serve` did not copy the file into the environment to get there


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
def test_this_machine_is_not_refused_and_the_listener_gets_that_address(host, started, capsys):
    # Fails if: a name is taken out of the loopback tuple (this machine would be refused), or put into it by mistake (the lock above would stop holding).
    assert cli._run_serve(serve_args("--host", host, "--port", "0")) == 0
    assert started.order == ["library", "builder", "app", "uvicorn"]
    assert started.servers[0]["host"] == host
    assert "this machine only" in capsys.readouterr().out  # the local wording, not the hosted one


def test_the_default_address_of_serve_is_this_machine():
    # Fails if: the default of --host in the real parser changes to anything else (for example 0.0.0.0).
    assert serve_args().host == "127.0.0.1"


def test_leaving_host_out_starts_a_local_server_on_this_machine(started):
    # Fails if: the default changes, or `_run_serve` ignores it: the listener must get the parser's own default.
    assert cli._run_serve(serve_args("--port", "0")) == 0
    assert started.servers[0]["host"] == serve_args().host == "127.0.0.1"


def test_a_short_access_token_stops_the_hosted_setup_before_anything_starts(started, monkeypatch, capsys):
    # Fails if: the length check in Hosted.from_env is removed, or `_run_serve` stops turning its error into a ValueError.
    token = "Sh0rt-T0ken-Xq7"
    monkeypatch.setenv("SKILLFORGE_MODE", "hosted")
    monkeypatch.setenv("SKILLFORGE_ACCESS_TOKEN", token)
    with pytest.raises(ValueError) as caught:
        cli._run_serve(serve_args("--host", "0.0.0.0", "--port", "0"))
    assert "SKILLFORGE_ACCESS_TOKEN is too short" in str(caught.value) and token not in str(caught.value)
    assert started.nothing
    assert cli.main(["serve", "--host", "0.0.0.0", "--port", "0"]) == 2
    captured = capsys.readouterr()
    assert captured.err.startswith("error: SKILLFORGE_ACCESS_TOKEN is too short") and "Traceback" not in captured.err and token not in captured.err


@pytest.mark.parametrize("token", ["", "   "])
def test_no_access_token_stops_the_hosted_setup_too(token, started, monkeypatch):
    # Fails if: an empty token is accepted as "hosted".
    monkeypatch.setenv("SKILLFORGE_MODE", "hosted")
    monkeypatch.setenv("SKILLFORGE_ACCESS_TOKEN", token)
    with pytest.raises(ValueError, match="SKILLFORGE_ACCESS_TOKEN is empty"):
        cli._run_serve(serve_args("--host", "0.0.0.0", "--port", "0"))
    assert started.nothing


def test_a_mode_that_is_not_understood_stops_the_server_instead_of_being_taken_as_local(started, monkeypatch):
    # Fails if: an unknown SKILLFORGE_MODE (a typo of "hosted") is treated as local use.
    monkeypatch.setenv("SKILLFORGE_MODE", "hosteed")
    with pytest.raises(ValueError, match="SKILLFORGE_MODE is 'hosteed'"):
        cli._run_serve(serve_args("--port", "0"))
    assert started.nothing


def test_only_a_strong_token_opens_the_network_and_then_the_hosted_wording_is_used(started, monkeypatch, capsys):
    # The control for the lock: the hosted version with a strong token is the one way to listen beyond this machine.
    # Fails if: the hosted version is refused its own address, or the local "this machine only" line is printed for it.
    monkeypatch.setenv("SKILLFORGE_MODE", "hosted")
    monkeypatch.setenv("SKILLFORGE_ACCESS_TOKEN", STRONG_TOKEN)
    assert cli._run_serve(serve_args("--host", "0.0.0.0", "--port", "0")) == 0
    out = capsys.readouterr().out
    assert "hosted version: sign-in required" in out and "this machine only" not in out and STRONG_TOKEN not in out
    assert started.servers[0]["host"] == "0.0.0.0"
