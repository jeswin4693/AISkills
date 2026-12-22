"""`serve` refuses a busy port BEFORE it touches the database (slice CO, task 1).

Before: a second `serve` ran `Builder.default` first. That opens the database, marks the FIRST server's running jobs "interrupted" and sweeps
folders, and only then did the web server find the port taken. Now the port is tried first, with a socket that is closed at once, so a
second copy changes nothing.

Offline, no fixed port: every port here is chosen by the operating system (port 0) and every server is a recorder (tests/servekit.py).
"""

from __future__ import annotations

import errno
import re
import shutil
import socket
import subprocess
import sys

import pytest
from servekit import free_port, hold_a_port, serve_args, stub_server

from skillforge import cli

LOCAL = "127.0.0.1"


def busy_sentence(port: int, host: str = LOCAL) -> str:
    return (
        f"Port {port} on {host} is already in use. If it is another SkillForge server, close that one (two servers must not use one data folder). "
        "If it is another program, pick another port with --port."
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


# ---- the busy sentence is for a busy port ONLY (the independent review ran this on a real Windows PC) ------------------------------------------------------
# Windows keeps some ports back for itself (`netsh int ipv4 show excludedportrange protocol=tcp`): binding one raises PermissionError (errno 13), a made-up
# address gives WinError 10049, a host that cannot be found gives socket.gaierror. None of those is "another SkillForge server is running".


def cannot_be_opened_sentence(port: int, host: str, reason: str) -> str:
    return (
        f"Port {port} on {host} cannot be opened ({reason}). Another program may be using it, or the system may keep that port for itself: "
        "choose another port with --port."
    )


def refuse_every_bind(monkeypatch, error: OSError) -> None:
    def refuse(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(socket, "create_server", refuse)


def test_address_in_use_by_its_error_number_gets_the_busy_sentence(monkeypatch, started):
    # Fails if: the busy sentence is given for any other error again, or is no longer given for EADDRINUSE (the number differs by system: 98 on Linux, 10048 on Windows).
    refuse_every_bind(monkeypatch, OSError(errno.EADDRINUSE, "Address already in use"))
    with pytest.raises(ValueError) as caught:
        cli._check_port_free(LOCAL, 8123)
    assert str(caught.value) == busy_sentence(8123)


def test_a_refused_permission_does_not_say_another_server_is_running(monkeypatch, started):
    # Fails if: every OSError is still taken for a busy port.
    refuse_every_bind(monkeypatch, PermissionError(errno.EACCES, "access denied"))
    with pytest.raises(ValueError) as caught:
        cli._check_port_free(LOCAL, 8005)
    assert str(caught.value) == cannot_be_opened_sentence(8005, LOCAL, "access denied")
    assert "already in use" not in str(caught.value) and "already be running" not in str(caught.value)


def test_an_address_the_machine_does_not_have_does_not_say_another_server_is_running(monkeypatch, started):
    # WinError 10049 and its Linux twin: the `--host` is not an address of this machine.
    refuse_every_bind(monkeypatch, OSError(errno.EADDRNOTAVAIL, "The requested address is not valid in its context"))
    with pytest.raises(ValueError) as caught:
        cli._check_port_free("192.0.2.7", 8000)
    assert str(caught.value) == cannot_be_opened_sentence(8000, "192.0.2.7", "The requested address is not valid in its context")
    assert "already" not in str(caught.value)


def test_a_host_that_cannot_be_found_names_the_host_and_the_port(monkeypatch, started):
    # socket.gaierror is an OSError too, so it used to be called "already in use".
    refuse_every_bind(monkeypatch, socket.gaierror(-2, "Name or service not known"))
    with pytest.raises(ValueError) as caught:
        cli._check_port_free("no-such-host.invalid", 8000)
    assert str(caught.value) == cannot_be_opened_sentence(8000, "no-such-host.invalid", "Name or service not known")


def test_python_adds_the_address_to_the_reason_and_it_is_not_said_twice(monkeypatch, started):
    # `socket.create_server` rewrites the text to "<reason> (while attempting to bind on address (...))": the host and port are already in the sentence.
    refuse_every_bind(
        monkeypatch, PermissionError(errno.EACCES, "An attempt was made to access a socket in a way forbidden by its access permissions (while attempting to bind on address ('127.0.0.1', 8005))")
    )
    with pytest.raises(ValueError) as caught:
        cli._check_port_free(LOCAL, 8005)
    assert str(caught.value) == cannot_be_opened_sentence(8005, LOCAL, "An attempt was made to access a socket in a way forbidden by its access permissions")


def test_an_error_with_no_text_is_named_by_its_kind_in_plain_words_not_by_its_class(monkeypatch, started):
    refuse_every_bind(monkeypatch, OSError())
    with pytest.raises(ValueError) as caught:
        cli._check_port_free(LOCAL, 8000)
    assert str(caught.value) == cannot_be_opened_sentence(8000, LOCAL, "the computer could not finish a read or a write")
    assert "OSError" not in str(caught.value)


def test_the_command_prints_the_other_sentence_as_one_clean_line_too(monkeypatch, started, capsys):
    refuse_every_bind(monkeypatch, PermissionError(errno.EACCES, "access denied"))
    assert cli.main(["serve", "--port", "8005"]) == 2
    captured = capsys.readouterr()
    assert captured.err == f"error: {cannot_be_opened_sentence(8005, LOCAL, 'access denied')}\n" and "Traceback" not in captured.err
    assert started.nothing


def ports_this_machine_keeps_back() -> list[int]:
    """The first port of every range Windows reports as kept back (read-only: `netsh` only lists). Empty on any other system, or without `netsh`."""
    netsh = shutil.which("netsh") if sys.platform == "win32" else None
    if netsh is None:
        return []
    try:
        listed = subprocess.run([netsh, "int", "ipv4", "show", "excludedportrange", "protocol=tcp"], capture_output=True, text=True, timeout=20, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [int(m.group(1)) for line in listed.splitlines() if (m := re.match(r"\s*(\d+)\s+(\d+)\s*\*?\s*$", line))]


def test_a_port_this_machine_really_keeps_back_is_not_called_busy(started):
    # For real, read-only: the port is one THIS machine reports as excluded and refuses to bind (nothing is hard-coded: another PC lists other ports, or none).
    refused: int | None = None
    for port in ports_this_machine_keeps_back():
        try:
            socket.create_server((LOCAL, port), family=socket.AF_INET).close()
        except PermissionError:
            refused = port
            break
        except OSError:
            continue
    if refused is None:
        pytest.skip("this machine lists no excluded port that refuses a bind (not Windows, no netsh, or an empty list)")
    with pytest.raises(ValueError) as caught:
        cli._check_port_free(LOCAL, refused)
    assert str(caught.value).startswith(f"Port {refused} on {LOCAL} cannot be opened (") and "already in use" not in str(caught.value)
    assert "already be running" not in str(caught.value) and "while attempting" not in str(caught.value)


# ---- a port number that is not one ---------------------------------------------------------------------------------------------------------------------------


def not_a_port_sentence(port: int) -> str:
    return f"Port {port} is not a port number: use a whole number from 0 to 65535."


@pytest.mark.parametrize("number", ["65536", "-1", "99999999999"])
def test_a_number_that_is_not_a_port_is_one_clean_line_and_nothing_starts(number, started, capsys):
    # Fails if: the range check is removed (the bind then raises a raw OverflowError and a traceback is printed).
    assert cli.main(["serve", "--port", number]) == 2
    captured = capsys.readouterr()
    assert captured.err == f"error: {not_a_port_sentence(int(number))}\n" and captured.out == ""
    assert "Traceback" not in captured.err and "OverflowError" not in captured.err
    assert started.nothing


@pytest.mark.parametrize("number", [0, 1, 65535])
def test_the_ends_of_the_range_are_ports(number, monkeypatch, started):
    # Fails if: the range is made smaller by one at either end. Nothing is really bound: the bind is a recorder.
    tried: list[tuple] = []

    class Closed:
        def close(self) -> None:
            pass

    monkeypatch.setattr(socket, "create_server", lambda address, **kwargs: tried.append(address) or Closed())
    cli._check_port_free(LOCAL, number)
    assert tried == ([] if number == 0 else [(LOCAL, number)])  # 0 is the system's choice: no bind, and no refusal either


def test_the_range_is_checked_before_the_port_0_shortcut_and_before_any_bind(monkeypatch, started):
    monkeypatch.setattr(socket, "create_server", lambda *a, **k: pytest.fail("a number outside 0-65535 must be refused before any bind"))
    with pytest.raises(ValueError) as caught:
        cli._check_port_free(LOCAL, 65536)
    assert str(caught.value) == not_a_port_sentence(65536)
