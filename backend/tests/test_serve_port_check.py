"""`serve` refuses a busy port BEFORE it touches the database (slice CO, task 1).

Before: a second `serve` ran `Builder.default` first. That opens the database, marks the FIRST server's running jobs "interrupted" and sweeps
folders, and only then did the web server find the port taken. Now the port is tried first, with a socket that is closed at once, so a
second copy changes nothing.

Offline, no fixed port: every port here is chosen by the operating system (port 0) and every server is a recorder (tests/servekit.py).
"""

from __future__ import annotations

import socket

import pytest
from servekit import free_port, hold_a_port, serve_args, stub_server

from skillforge import cli

LOCAL = "127.0.0.1"


def busy_sentence(port: int, host: str = LOCAL) -> str:
    return (
        f"Port {port} on {host} is already in use. Another SkillForge server may already be running (close it first), "
        "or pick another port with --port."
    )


@pytest.fixture
def started(monkeypatch):
    return stub_server(monkeypatch)


@pytest.fixture
def held_port():
    held, port = hold_a_port()
    try:
        yield port
    finally:
        held.close()


def test_a_busy_port_is_refused_with_the_sentence(started, held_port):
    with pytest.raises(ValueError) as caught:
        cli._run_serve(serve_args("--port", str(held_port)))
    assert str(caught.value) == busy_sentence(held_port)


def test_the_message_names_the_port_and_the_address(started, held_port):
    with pytest.raises(ValueError) as caught:
        cli._run_serve(serve_args("--port", str(held_port), "--host", "localhost"))
    assert f"Port {held_port} on localhost" in str(caught.value)


def test_a_busy_port_touches_nothing_not_the_folders_the_database_or_the_server(started, held_port):
    with pytest.raises(ValueError):
        cli._run_serve(serve_args("--port", str(held_port)))
    assert started.nothing  # no Library, no Builder.default (the database), no app, no uvicorn.run


def test_a_second_server_on_the_same_port_is_one_clean_line_and_exit_2(started, held_port, capsys):
    assert cli.main(["serve", "--port", str(held_port)]) == 2
    captured = capsys.readouterr()
    assert captured.err == f"error: {busy_sentence(held_port)}\n"
    assert "Traceback" not in captured.err and captured.out == ""  # and the "SkillForge API on ..." line was not printed either
    assert started.nothing


def test_a_free_port_passes_the_check_and_the_flow_goes_on(started):
    port = free_port()
    assert cli._run_serve(serve_args("--port", str(port))) == 0
    assert started.order == ["library", "builder", "app", "uvicorn"]
    assert started.servers[0]["port"] == port and started.servers[0]["host"] == LOCAL


def test_the_port_is_tried_before_the_database_is_opened(monkeypatch, started):
    seen: list[str] = []
    real = socket.create_server

    def watch(address, **kwargs):
        seen.append(f"port tried while {started.order or 'nothing'} had been started")
        return real(address, **kwargs)

    monkeypatch.setattr(socket, "create_server", watch)
    assert cli._run_serve(serve_args("--port", str(free_port()))) == 0
    assert seen == ["port tried while nothing had been started"]  # exactly once, and before the first `library` / `builder`


def test_the_socket_used_for_the_check_is_closed(monkeypatch, started):
    made: list[socket.socket] = []
    real = socket.create_server

    def keep(address, **kwargs):
        made.append(real(address, **kwargs))
        return made[-1]

    monkeypatch.setattr(socket, "create_server", keep)
    cli._check_port_free(LOCAL, free_port())
    assert len(made) == 1 and made[0].fileno() == -1  # closed, not just forgotten


def test_the_port_can_be_taken_again_right_after_the_check(started):
    port = free_port()
    cli._check_port_free(LOCAL, port)
    again = socket.create_server((LOCAL, port))  # the real server's own bind: it must not be blocked by the check
    again.close()


def test_the_check_sets_no_reuse_flag_that_would_hide_a_used_port_on_windows(monkeypatch, started):
    asked: list[dict] = []
    real = socket.create_server

    def watch(address, **kwargs):
        asked.append(kwargs)
        return real(address, **kwargs)

    monkeypatch.setattr(socket, "create_server", watch)
    cli._check_port_free(LOCAL, free_port())
    assert asked == [{"family": socket.AF_INET}]  # no reuse_port, no dualstack, no option of any kind beyond the address family


def test_port_0_means_any_free_port_and_is_not_checked(monkeypatch, started):
    monkeypatch.setattr(socket, "create_server", lambda *a, **k: pytest.fail("port 0 asks the system for a port: there is nothing to check"))
    assert cli._run_serve(serve_args("--port", "0")) == 0
    assert started.servers[0]["port"] == 0


def test_an_ipv6_address_is_checked_on_an_ipv6_socket(started):
    if not socket.has_ipv6:
        pytest.skip("this machine has no IPv6")
    try:
        held, port = hold_a_port("::1")
    except OSError:
        pytest.skip("this machine cannot listen on ::1")
    try:
        with pytest.raises(ValueError) as caught:
            cli._check_port_free("::1", port)
    finally:
        held.close()
    assert str(caught.value) == busy_sentence(port, "::1")
