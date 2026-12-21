"""Two servers must not share one data folder (slice CP, item 1).

Before: the port check only looks at the port. A second `serve` on ANOTHER port with the same data folder passed it, ran `Builder.default` (which marks the first
server's running jobs failed and deletes its running check copies) and the first server lost its work. The old busy-port sentence even said "pick another port".
Now `serve` takes a lock on `<data folder>/server.lock` after the two quick refusals (`.env`-only options, busy port) and before it touches anything in the folder,
and keeps it for as long as the server runs. The lock is the operating system's, so a server that crashes frees it by itself: there is no stale lock to clean up.

Offline and side by side safe: every folder is a throwaway one in `tmp_path`; the child processes are plain Python that load only `serverlock.py`; no fixed port.
"""

from __future__ import annotations

import ast
import inspect
import os
import subprocess
import sys

import pytest
from servekit import free_port, hold_a_port, serve_args, stub_server

from skillforge import cli, serverlock
from skillforge.builder import Builder
from skillforge.graph.store import data_dir

STRONG_TOKEN = "a-long-enough-access-token-1234567890"
HOSTED = {
    "SKILLFORGE_MODE": "hosted", "SKILLFORGE_ACCESS_TOKEN": STRONG_TOKEN, "SKILLFORGE_GOOGLE_CLIENT_ID": "111111111111-test.apps.googleusercontent.com",
    "SKILLFORGE_ALLOWED_EMAILS": "ada@example.com",
}


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "data"  # does not exist yet: the lock makes it


def refused(folder, **kwargs) -> str:
    with pytest.raises(serverlock.AnotherServerRunning) as caught:
        serverlock.hold(folder, **kwargs)
    return str(caught.value)


def overwrite_info(folder, raw: bytes) -> None:
    """Somebody (or a crash, or an old version) leaves other words in the first bytes of the lock file. The locked byte is far past them."""
    with open(folder / serverlock.LOCK_NAME, "r+b") as handle:
        handle.write(raw)


# ---- the lock itself, in one process ------------------------------------------------------------------------------------------------------------------------


def test_the_lock_makes_the_folder_and_its_file(folder):
    lock = serverlock.hold(folder, port=8000)
    try:
        assert (folder / serverlock.LOCK_NAME).is_file()
    finally:
        lock.release()


def test_the_file_is_named_server_lock():
    assert serverlock.LOCK_NAME == "server.lock"  # the docs table names it


def test_a_second_hold_on_the_same_folder_is_refused(folder):
    with serverlock.hold(folder, port=8000):
        text = refused(folder, port=8001)
    assert issubclass(serverlock.AnotherServerRunning, ValueError)  # the command line prints a ValueError as one plain line
    assert text.startswith(serverlock.BUSY_HEAD) and serverlock.BUSY_ADVICE in text


def test_the_refusal_names_the_folder_and_both_ways_out_and_never_a_port_as_the_cure(folder):
    with serverlock.hold(folder, port=8000):
        text = refused(folder)
    assert str(folder) in text
    assert "SKILLFORGE_DATA_DIR" in text and "another folder" in text and "Close the other server" in text
    lowered = text.lower()
    assert "--port" not in lowered and "another port" not in lowered and "different port" not in lowered  # a different port is NOT a way out: the folder is what is shared


def test_the_refusal_says_which_process_and_which_port_when_it_can(folder):
    with serverlock.hold(folder, port=8123):
        text = refused(folder, port=9)
    assert f"process {os.getpid()}" in text and "port 8123" in text and "port 9" not in text  # the holder's words, not the asker's


def test_a_holder_without_a_port_is_named_by_its_process_only(folder):
    with serverlock.hold(folder, port=0):  # port 0 is "any free port": there is none to name yet
        text = refused(folder)
    assert f"process {os.getpid()}" in text and "on port" not in text


@pytest.mark.parametrize(
    "raw",
    [b"not json at all", b" " * 512, b"\x00" * 64, b'{"pid": "1; echo hacked", "port": "x"}', b'{"pid": -4, "port": 99999}', b'{"pid": true, "port": false}', b"[1, 2]"],
)
def test_words_that_cannot_be_read_still_give_a_right_refusal_and_are_never_repeated(folder, raw):
    with serverlock.hold(folder, port=8000):
        overwrite_info(folder, raw)
        text = refused(folder)
    assert text.startswith(serverlock.BUSY_HEAD) and serverlock.BUSY_ADVICE in text and str(folder) in text
    assert "process" not in text and "hacked" not in text and "99999" not in text  # nothing from an unreadable file is shown as a fact


def test_the_lock_is_free_again_after_release(folder):
    first = serverlock.hold(folder, port=8000)
    first.release()
    again = serverlock.hold(folder, port=8001)
    again.release()


def test_releasing_twice_is_harmless(folder):
    lock = serverlock.hold(folder)
    lock.release()
    lock.release()
    serverlock.hold(folder).release()


def test_a_with_block_releases_even_when_it_raises(folder):
    with pytest.raises(RuntimeError):
        with serverlock.hold(folder):
            raise RuntimeError("the server broke")
    serverlock.hold(folder).release()


def test_two_different_folders_do_not_get_in_each_others_way(tmp_path):
    with serverlock.hold(tmp_path / "a"), serverlock.hold(tmp_path / "b"):
        pass


def test_a_folder_that_cannot_be_used_is_one_plain_refusal_that_is_not_called_another_server(tmp_path):
    blocker = tmp_path / "a-file-where-the-folder-should-be"
    blocker.write_text("x")
    with pytest.raises(ValueError) as caught:
        serverlock.hold(blocker / "data")
    assert not isinstance(caught.value, serverlock.AnotherServerRunning)
    text = str(caught.value)
    assert serverlock.CANNOT_LOCK in text and "SKILLFORGE_DATA_DIR" in text and str(blocker / "data") in text
    assert "Traceback" not in text and "Errno" not in text and "OSError" not in text  # words a person can read


def test_an_unexpected_error_from_the_system_lock_is_never_taken_for_another_server(folder, monkeypatch):
    # A file system that cannot lock at all (some network folders) must fail closed in its own words, not claim another server runs.
    real = serverlock._try_lock

    def broken(_fd):
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(serverlock, "_try_lock", broken)
    with pytest.raises(ValueError) as caught:
        serverlock.hold(folder)
    assert not isinstance(caught.value, serverlock.AnotherServerRunning) and serverlock.CANNOT_LOCK in str(caught.value)
    assert "Input/output" not in str(caught.value) or "system said" in str(caught.value)  # the system's own words may be shown, as the port check does, and only as such
    monkeypatch.setattr(serverlock, "_try_lock", real)
    serverlock.hold(folder).release()  # and nothing was left held behind


def test_a_good_process_id_with_a_port_that_is_no_port_names_the_process_only(folder):
    with serverlock.hold(folder, port=8000):
        overwrite_info(folder, b'{"pid": 4242, "port": 99999}')
        text = refused(folder)
    assert "process 4242" in text and "99999" not in text and "on port" not in text


def test_the_module_uses_only_the_standard_library():
    tree = ast.parse(inspect.getsource(serverlock))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            imported.add((node.module or "").split(".")[0])
    imported.discard("__future__")
    assert imported <= {"errno", "json", "os", "pathlib", "sys", "msvcrt", "fcntl", "typing"}, imported  # nothing of ours and nothing from outside: the child processes of these tests load only this file


# ---- the lock across real processes ------------------------------------------------------------------------------------------------------------------------

CHILD = r"""
import importlib.util, os, sys

spec = importlib.util.spec_from_file_location("serverlock", sys.argv[1])
module = importlib.util.module_from_spec(spec)
sys.modules["serverlock"] = module
spec.loader.exec_module(module)
lock = module.hold(sys.argv[2], port=int(sys.argv[3]))
print("locked", os.getpid(), flush=True)
command = sys.stdin.readline().strip()
if command == "crash":
    os._exit(3)  # no release and no clean-up of any kind: what a crashed or killed server leaves
lock.release()
print("released", flush=True)
"""


class Child:
    """A real second process that holds the lock on `folder` until it is told to let go (`let_go`) or to crash (`crash`)."""

    def __init__(self, folder, port: int) -> None:
        self.process = subprocess.Popen(
            [sys.executable, "-I", "-c", CHILD, serverlock.__file__, str(folder), str(port)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        line = self.process.stdout.readline()
        assert line.startswith("locked "), f"the child did not take the lock: {line!r} {self.stderr()}"
        self.pid = int(line.split()[1])  # the child's own process id (on Windows a virtual environment starts the real Python as a second process, so `Popen.pid` can be another one)

    def stderr(self) -> str:
        return self.process.stderr.read() if self.process.poll() is not None else ""

    def let_go(self) -> None:
        out, _ = self.process.communicate("go\n", timeout=60)
        assert "released" in out and self.process.returncode == 0

    def crash(self) -> None:
        self.process.communicate("crash\n", timeout=60)
        assert self.process.returncode == 3

    def close(self) -> None:
        if self.process.poll() is None:
            try:
                self.process.communicate("go\n", timeout=30)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.communicate()


@pytest.fixture
def child(folder):
    made: list[Child] = []

    def start(port: int = 8777) -> Child:
        made.append(Child(folder, port))
        return made[-1]

    yield start
    for item in made:
        item.close()


def test_another_process_holding_the_lock_refuses_this_one_and_is_named(folder, child):
    other = child(8777)
    text = refused(folder, port=1)
    assert f"process {other.pid}" in text and "port 8777" in text  # read while the other process holds its locked byte (on Windows a locked byte cannot be read, so it is not the one with the words)
    assert str(folder) in text and serverlock.BUSY_ADVICE in text


def test_the_lock_is_free_when_the_other_process_lets_go(folder, child):
    other = child()
    refused(folder)
    other.let_go()
    serverlock.hold(folder, port=8001).release()


def test_a_crashed_process_leaves_no_stale_lock(folder, child):
    other = child()
    refused(folder)
    other.crash()  # os._exit: no release, no clean-up
    assert (folder / serverlock.LOCK_NAME).exists()  # the file is still there ...
    serverlock.hold(folder, port=8001).release()  # ... and the operating system has freed the lock


def test_after_a_crash_a_new_holder_overwrites_the_dead_ones_words(folder, child):
    child(8777).crash()
    with serverlock.hold(folder, port=8555):
        text = refused(folder)
    assert "port 8555" in text and "port 8777" not in text and f"process {os.getpid()}" in text


def test_this_process_holding_the_lock_refuses_another_process(folder):
    with serverlock.hold(folder, port=8444):
        process = subprocess.run(
            [sys.executable, "-I", "-c", CHILD, serverlock.__file__, str(folder), "1"], input="go\n", capture_output=True, text=True, timeout=60,
        )
    assert process.returncode != 0 and "AnotherServerRunning" in process.stderr and f"process {os.getpid()}" in process.stderr and "port 8444" in process.stderr


# ---- `serve` takes it, in the right place ------------------------------------------------------------------------------------------------------------------


@pytest.fixture
def started(monkeypatch):
    return stub_server(monkeypatch, real_lock=True)


@pytest.fixture
def held_port():
    held, port = hold_a_port()
    try:
        yield port
    finally:
        held.close()


def test_a_second_server_on_the_same_data_folder_is_refused_before_anything_starts(started):
    with serverlock.hold(data_dir(), port=8765):
        with pytest.raises(ValueError) as caught:
            cli._run_serve(serve_args("--port", "0"))
    assert str(caught.value).startswith(serverlock.BUSY_HEAD) and str(data_dir()) in str(caught.value)
    assert started.nothing  # no folder handle, no `Builder.default` (the database and its sweeps), no web app, no listener


def test_another_port_does_not_get_a_second_server_in(started):
    # The case the evaluation found: the other server is on another port, so the port check passes, and only the folder tells them apart.
    other_port = free_port()
    with serverlock.hold(data_dir(), port=other_port):
        with pytest.raises(ValueError) as caught:
            cli._run_serve(serve_args("--port", str(free_port())))
    assert serverlock.BUSY_ADVICE in str(caught.value) and f"port {other_port}" in str(caught.value)
    assert started.nothing


def test_the_command_prints_one_clean_line_and_exits_2(started, capsys):
    with serverlock.hold(data_dir(), port=8765):
        assert cli.main(["serve", "--port", "0"]) == 2
    captured = capsys.readouterr()
    assert captured.err.startswith(f"error: {serverlock.BUSY_HEAD}") and captured.err.count("\n") == 1
    assert "Traceback" not in captured.err and captured.out == ""  # the "SkillForge API on ..." line was not printed either
    assert started.nothing


def test_the_lock_is_taken_after_the_port_check_a_busy_port_is_said_first(started, held_port):
    with serverlock.hold(data_dir()):
        with pytest.raises(ValueError, match="is already in use"):
            cli._run_serve(serve_args("--port", str(held_port)))
    assert started.nothing


def test_the_lock_is_taken_after_the_env_only_check(started, tmp_path, monkeypatch):
    env_file = tmp_path / "dotenv" / ".env"
    env_file.parent.mkdir()
    env_file.write_text("SKILLFORGE_UI_ORIGINS=http://example.test\n", encoding="utf-8", newline="\n")
    monkeypatch.setattr("skillforge.settings.store.default_env_file", lambda: env_file)
    monkeypatch.delenv("SKILLFORGE_UI_ORIGINS", raising=False)
    with serverlock.hold(data_dir()):
        with pytest.raises(ValueError, match="SKILLFORGE_UI_ORIGINS is set in the .env file"):
            cli._run_serve(serve_args("--port", "0"))


def test_the_lock_comes_before_the_folder_handle_and_the_database(monkeypatch, started):
    real = serverlock.hold

    def spy(*args, **kwargs):
        started.order.append("lock")
        return real(*args, **kwargs)

    monkeypatch.setattr(serverlock, "hold", spy)
    assert cli._run_serve(serve_args("--port", "0")) == 0
    assert started.order == ["lock", "library", "builder", "app", "uvicorn"]  # nothing touches the data folder or the database before the lock


def test_the_lock_is_for_the_data_folder_and_names_the_port(monkeypatch, started):
    asked: list[tuple] = []
    real = serverlock.hold

    def spy(folder, **kwargs):
        asked.append((folder, kwargs))
        return real(folder, **kwargs)

    monkeypatch.setattr(serverlock, "hold", spy)
    port = free_port()
    assert cli._run_serve(serve_args("--port", str(port))) == 0
    assert asked == [(data_dir(), {"port": port})]
    assert (data_dir() / serverlock.LOCK_NAME).is_file()


def test_the_lock_is_held_for_as_long_as_the_server_runs(started, monkeypatch):
    import uvicorn

    seen: dict[str, str] = {}

    def run(_app, **_options):
        seen["while_running"] = refused(data_dir())  # a second server, asked while the first is "serving"

    monkeypatch.setattr(uvicorn, "run", run)
    assert cli._run_serve(serve_args("--port", "0")) == 0
    assert seen["while_running"].startswith(serverlock.BUSY_HEAD)


def test_the_lock_is_freed_when_the_server_stops(started):
    assert cli._run_serve(serve_args("--port", "0")) == 0
    serverlock.hold(data_dir()).release()  # a later `serve` on the same folder is not refused


def test_the_lock_is_freed_when_the_start_fails_after_it_was_taken(started, monkeypatch):
    def refuse(_library, **_options):
        raise ValueError("the database could not be opened")

    monkeypatch.setattr(Builder, "default", refuse)
    with pytest.raises(ValueError, match="could not be opened"):
        cli._run_serve(serve_args("--port", "0"))
    serverlock.hold(data_dir()).release()  # the person fixes the problem and starts again: the lock must not be what stops them


def test_the_lock_is_freed_when_the_server_is_stopped_by_an_error_while_serving(started, monkeypatch):
    import uvicorn

    def crash(_app, **_options):
        raise KeyboardInterrupt  # Ctrl+C in the window

    monkeypatch.setattr(uvicorn, "run", crash)
    with pytest.raises(KeyboardInterrupt):
        cli._run_serve(serve_args("--port", "0"))
    serverlock.hold(data_dir()).release()


def test_the_hosted_version_is_locked_too(started, monkeypatch):
    for name, value in HOSTED.items():
        monkeypatch.setenv(name, value)
    with serverlock.hold(data_dir(), port=8765):
        with pytest.raises(ValueError) as caught:
            cli._run_serve(serve_args("--host", "0.0.0.0", "--port", "0"))
    assert str(caught.value).startswith(serverlock.BUSY_HEAD)
    assert started.nothing
    assert cli._run_serve(serve_args("--host", "0.0.0.0", "--port", "0")) == 0  # the control: without a holder the hosted version starts


def test_builder_default_does_not_take_the_lock_the_tests_build_it_many_times_in_one_process():
    source = inspect.getsource(Builder.default)
    assert "serverlock" not in source and "hold(" not in source
    run_serve = inspect.getsource(cli._run_serve)
    assert run_serve.index("serverlock.hold(") < run_serve.index("Builder.default(") < run_serve.index("uvicorn.run(")  # and `serve` takes it before the database is opened
    assert run_serve.index("_check_port_free(") < run_serve.index("serverlock.hold(") and run_serve.index("_refuse_env_only_options()") < run_serve.index("serverlock.hold(")


def test_the_busy_port_sentence_no_longer_says_another_port_is_a_way_out_for_another_skillforge_server(started, held_port):
    with pytest.raises(ValueError) as caught:
        cli._run_serve(serve_args("--port", str(held_port)))
    text = str(caught.value)
    assert text.startswith(f"Port {held_port} on 127.0.0.1 is already in use.")
    assert "close that one" in text and "two servers must not use one data folder" in text
    assert "pick another port" in text and "another program" in text  # a port is a way out only when the one in the way is not a SkillForge server
    assert "Another SkillForge server may already be running" not in text
