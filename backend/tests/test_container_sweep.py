"""A server that dies mid-run can leave its sandbox container running: `serve` now looks for such containers when it starts (slice CP, item 2).

The test box and the install container are named `skillforge-<12 hex>` and `skillforge-install-<12 hex>` and run with `--rm`; if the server dies before it can kill one by name,
the container lives on (until its own script ends: a runaway one never does). At start `serve` lists the running containers whose name has EXACTLY one of those two shapes and kills
those older than the longest time any sandbox run is given, plus a margin (a younger one may belong to a live server of another data folder). It goes through the same probe and the
same runner as the sandbox, so with no Linux container engine it does nothing at all, and never anything on the host.

Offline: there is no Docker here. A scripted runner plays the part of `docker` and records every command it was given.
"""

from __future__ import annotations

import ast
import re
import subprocess
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from servekit import serve_args, stub_server

from skillforge import cli, serverlock
from skillforge.builder import Builder
from skillforge.graph.store import data_dir
from skillforge.sandbox import docker as sandbox
from skillforge.sandbox.docker import SandboxStatus

REAL_START = cli._start_container_sweep  # taken at import: the conftest swaps the module's name for a no-op in every test (no test may reach a real Docker)

NOW = datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)
OLD = "0123456789ab"
OLDER = "fedcba987654"
INSTALL = "abcdef012345"
AVAILABLE = SandboxStatus(True, "Docker is running Linux containers.", "linux", ("docker",), False)
WSL = SandboxStatus(True, "Docker inside WSL is running Linux containers.", "linux", ("wsl.exe", "-d", "skillforge-ubuntu", "--exec", "docker"), True)


def stamp(when: datetime, offset: str = "Z") -> str:
    """The way Docker writes a time: RFC 3339 with nine digits after the second (`Z` or a `+hh:mm` offset; the instant is the same)."""
    if offset != "Z":
        hours, minutes = int(offset[1:3]), int(offset[4:6])
        shift = timedelta(hours=hours, minutes=minutes) * (1 if offset[0] == "+" else -1)
        return (when + shift).strftime("%Y-%m-%dT%H:%M:%S") + ".123456789" + offset
    return when.strftime("%Y-%m-%dT%H:%M:%S") + ".123456789Z"


def ago(seconds: float) -> str:
    return stamp(NOW - timedelta(seconds=seconds))


class FakeDocker:
    """Plays `docker`: answers ps, inspect, info and kill from what is "running", and records every command and its options."""

    def __init__(self, running: dict[str, str], *, listed: list[str] | None = None, now: str | None = None, prefix: tuple[str, ...] = ("docker",)) -> None:
        self.running = running  # name -> the StartedAt text `docker inspect` gives
        self.listed = list(running) if listed is None else listed  # what `docker ps --filter name=skillforge-` prints (Docker matches the name as a pattern, so it can print more than we want)
        self.now = stamp(NOW) if now is None else now
        self.prefix = prefix
        self.calls: list[tuple[list[str], dict]] = []
        self.fail: dict[str, Exception | int] = {}  # a subcommand -> an exception to raise, or an exit code to give
        self.reply: dict[str, str] = {}  # a subcommand -> the text to print instead

    def __call__(self, cmd, **kwargs):
        cmd = list(cmd)
        self.calls.append((cmd, kwargs))
        assert cmd[: len(self.prefix)] == list(self.prefix), f"not started through the sandbox's own prefix: {cmd}"
        sub = cmd[len(self.prefix)]
        failure = self.fail.get(sub)
        if isinstance(failure, Exception):
            raise failure
        if sub == "ps":
            out = "\r\n".join(self.listed)
        elif sub == "inspect":
            asked = cmd[cmd.index("--format") + 2 :]
            out = "\n".join(f"/{name} {self.running[name]}" for name in asked if name in self.running)
        elif sub == "info":
            out = self.now
        elif sub == "kill":
            out = cmd[-1]
        else:
            raise AssertionError(f"the sweep may only list, inspect, ask for the time and kill: {cmd}")
        out = self.reply.get(sub, out)
        return subprocess.CompletedProcess(cmd, failure if isinstance(failure, int) else 0, out.encode(), b"")

    @property
    def killed(self) -> list[str]:
        return [cmd[-1] for cmd, _ in self.calls if cmd[len(self.prefix)] == "kill"]

    def subcommands(self) -> list[str]:
        return [cmd[len(self.prefix)] for cmd, _ in self.calls]


def sweep(docker: FakeDocker, status: SandboxStatus = AVAILABLE) -> list[str]:
    return sandbox.sweep_leftover_containers(probe=lambda: status, runner=docker)


OVER = sandbox.LEFTOVER_AFTER_S + 5
UNDER = sandbox.LEFTOVER_AFTER_S - 5


# ---- which containers ---------------------------------------------------------------------------------------------------------------------------------------


def test_an_old_test_box_and_an_old_install_container_are_killed_by_name():
    docker = FakeDocker({f"skillforge-{OLD}": ago(OVER), f"skillforge-install-{INSTALL}": ago(OVER)})
    assert sweep(docker) == [f"skillforge-{OLD}", f"skillforge-install-{INSTALL}"]
    assert docker.killed == [f"skillforge-{OLD}", f"skillforge-install-{INSTALL}"]


def test_the_kill_command_is_docker_kill_with_the_exact_name_through_the_sandboxs_prefix():
    docker = FakeDocker({f"skillforge-{OLD}": ago(OVER)}, prefix=WSL.prefix)
    sweep(docker, WSL)
    assert [cmd for cmd, _ in docker.calls if "kill" in cmd] == [[*WSL.prefix, "kill", f"skillforge-{OLD}"]]


def test_a_container_that_only_starts_with_skillforge_is_never_touched():
    # Docker's name filter is a pattern (it also lists `my-skillforge-x`); a person's own container may well be called skillforge-something.
    others = [
        "skillforge-notes", "skillforge-mcp", "skillforge-ubuntu", "skillforge-install-notes", "skillforge-", "skillforge-install-",
        f"skillforge-{OLD}-extra", f"skillforge-{OLD.upper()}", f"my-skillforge-{OLD}", f"skillforge-{OLD}0", f"skillforge-{OLD[:-1]}",
        f"skillforge-install-{INSTALL}0", f"skillforge-install-{INSTALL[:-1]}", f"skillforge-install-install-{INSTALL}", f"skillforge_{OLD}",
        "skillforge-gggggggggggg",
    ]
    docker = FakeDocker({name: ago(10 * OVER) for name in [*others, f"skillforge-{OLD}"]})
    assert sweep(docker) == [f"skillforge-{OLD}"]  # only the one real shape
    asked = [cmd for cmd, _ in docker.calls if "inspect" in cmd]
    assert asked and all(name == f"skillforge-{OLD}" for name in asked[0][asked[0].index("--format") + 2 :])  # the others were not even looked at


def test_the_name_shapes_are_exactly_the_two_the_sandbox_makes():
    # Read from the code that names the containers, so a change to a name there must show here.
    source = Path(sandbox.__file__).read_text(encoding="utf-8")
    made = re.findall(r'name = f"(skillforge-[a-z-]*)\{uuid\.uuid4\(\)\.hex\[:(\d+)\]\}"', source)
    assert sorted(made) == [("skillforge-", "12"), ("skillforge-install-", "12")], made
    assert sandbox.LEFTOVER_NAME.fullmatch(f"skillforge-{OLD}") and sandbox.LEFTOVER_NAME.fullmatch(f"skillforge-install-{INSTALL}")
    assert not sandbox.LEFTOVER_NAME.fullmatch("skillforge-mcp") and sandbox.LEFTOVER_NAME.match(f"skillforge-{OLD}\n") is None  # a `$` would let a trailing newline through


def test_a_lying_inspect_cannot_add_a_name_to_what_is_killed():
    docker = FakeDocker({f"skillforge-{OLD}": ago(OVER), "skillforge-notes": ago(OVER)}, listed=[f"skillforge-{OLD}"])
    docker.reply["inspect"] = f"/skillforge-{OLD} {ago(OVER)}\n/skillforge-notes {ago(OVER)}"
    assert sweep(docker) == [f"skillforge-{OLD}"]


# ---- which age ----------------------------------------------------------------------------------------------------------------------------------------------


def test_a_container_younger_than_the_limit_is_left_alone_it_may_belong_to_a_live_server():
    docker = FakeDocker({f"skillforge-{OLD}": ago(UNDER), f"skillforge-install-{INSTALL}": ago(10)})
    assert sweep(docker) == [] and docker.killed == []


def test_the_age_rule_is_strictly_older_than_the_limit():
    docker = FakeDocker({f"skillforge-{OLD}": ago(sandbox.LEFTOVER_AFTER_S + 1), f"skillforge-{OLDER}": ago(sandbox.LEFTOVER_AFTER_S - 1)})
    assert sweep(docker) == [f"skillforge-{OLD}"]


def test_the_limit_is_longer_than_every_time_limit_a_sandbox_run_is_given_plus_a_margin():
    seen: dict[str, int] = {}
    for path in (Path(sandbox.__file__).parents[1]).rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "Limits":
                for keyword in node.keywords:
                    if keyword.arg == "timeout_s" and isinstance(keyword.value, ast.Constant):
                        seen[f"{path.name}:{node.lineno}"] = keyword.value.value
    assert seen, "the scan found no Limits(timeout_s=...): it no longer reads the code"
    assert sandbox.INSTALL_LIMITS.timeout_s in seen.values() and sandbox.Limits().timeout_s == 30
    longest = max([*seen.values(), sandbox.Limits().timeout_s])
    assert sandbox.LONGEST_RUN_S >= longest, f"a sandbox run is given {longest} seconds somewhere, more than the sweep believes ({sandbox.LONGEST_RUN_S}): {seen}"
    assert sandbox.LEFTOVER_AFTER_S >= sandbox.LONGEST_RUN_S + 300  # and the margin is not thin: a slow start, a busy machine


def test_the_age_is_read_in_the_engines_own_clock_not_this_computers():
    # A WSL clock can be hours off after the machine slept. Both times come from the engine, so the offset between the two clocks cannot kill a young container.
    docker = FakeDocker({f"skillforge-{OLD}": ago(UNDER)})
    docker.now = stamp(NOW)  # the engine says it is NOW and the container started UNDER the limit ago, whatever this computer's clock says
    assert sweep(docker) == []
    assert "info" in docker.subcommands()


def test_times_written_with_an_offset_are_compared_as_instants():
    started_at = stamp(NOW - timedelta(seconds=UNDER), "-05:00")  # 05:00 behind, still UNDER seconds ago
    docker = FakeDocker({f"skillforge-{OLD}": started_at}, now=stamp(NOW, "+05:30"))
    assert sweep(docker) == [], (started_at, docker.now)
    older = FakeDocker({f"skillforge-{OLD}": stamp(NOW - timedelta(seconds=OVER), "-05:00")}, now=stamp(NOW, "+05:30"))
    assert sweep(older) == [f"skillforge-{OLD}"]


@pytest.mark.parametrize("started", ["", "yesterday", "0001-01-01T00:00:00Z", "2026-12-21 10:00:00", "2026-13-45T99:99:99Z", "2026-12-21T10:00:00", "garbage Z"])
def test_a_start_time_that_cannot_be_read_never_gets_a_container_killed(started):
    docker = FakeDocker({f"skillforge-{OLD}": started})
    assert sweep(docker) == [] and docker.killed == []


@pytest.mark.parametrize("now", ["", "soon", "0001-01-01T00:00:00Z", "2026-12-21 12:00:00"])
def test_an_engine_time_that_cannot_be_read_kills_nothing(now):
    docker = FakeDocker({f"skillforge-{OLD}": ago(10 * OVER)}, now=now)
    assert sweep(docker) == [] and docker.killed == []


# ---- when it does nothing -----------------------------------------------------------------------------------------------------------------------------------


def test_with_no_linux_engine_nothing_is_run_at_all():
    docker = FakeDocker({f"skillforge-{OLD}": ago(OVER)})
    unavailable = SandboxStatus(False, "Docker is not installed or not on PATH.")
    assert sweep(docker, unavailable) == []
    assert docker.calls == []  # not even a `docker ps`: with no engine there is nothing to ask, and nothing on this computer is ever run instead


def test_a_windows_container_engine_is_not_used_either():
    docker = FakeDocker({f"skillforge-{OLD}": ago(OVER)})
    assert sweep(docker, SandboxStatus(False, "Docker is in Windows-container mode; the sandbox needs Linux containers.", "windows")) == []
    assert docker.calls == []


def test_the_default_probe_is_the_sandboxs_own():
    assert sandbox.sweep_leftover_containers.__kwdefaults__["probe"] is sandbox.probe_sandbox  # the same look at the machine as every sandbox run makes: native Docker, else Docker inside WSL


def test_the_default_runner_is_the_one_the_sandbox_uses():
    assert sandbox.sweep_leftover_containers.__kwdefaults__["runner"] is subprocess.run
    assert sandbox.DockerRunner.__init__.__kwdefaults__["runner"] is subprocess.run  # the same one: a test that replaces it for the box replaces it for the sweep


def test_nothing_listed_means_no_further_question():
    docker = FakeDocker({})
    assert sweep(docker) == [] and docker.subcommands() == ["ps"]


def test_only_other_peoples_containers_listed_means_no_inspect_and_no_kill():
    docker = FakeDocker({"skillforge-notes": ago(OVER), "redis": ago(OVER)})
    assert sweep(docker) == [] and docker.subcommands() == ["ps"]


# ---- it never raises and never hangs ------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("sub", ["ps", "inspect", "info"])
@pytest.mark.parametrize("failure", [OSError("no docker"), subprocess.TimeoutExpired("docker", 10), FileNotFoundError("docker"), subprocess.SubprocessError("odd"), ValueError("odd")])
def test_a_question_that_fails_kills_nothing_and_raises_nothing(sub, failure):
    docker = FakeDocker({f"skillforge-{OLD}": ago(OVER)})
    docker.fail[sub] = failure
    assert sweep(docker) == [] and docker.killed == []


@pytest.mark.parametrize("sub", ["ps", "info"])
def test_a_question_the_engine_answers_with_an_error_kills_nothing(sub):
    docker = FakeDocker({f"skillforge-{OLD}": ago(OVER)})
    docker.fail[sub] = 1
    assert sweep(docker) == [] and docker.killed == []


def test_one_kill_that_fails_does_not_stop_the_next_and_is_not_reported():
    docker = FakeDocker({f"skillforge-{OLD}": ago(OVER), f"skillforge-{OLDER}": ago(OVER)})
    real = docker.__call__

    def flaky(cmd, **kwargs):
        if cmd[-1] == f"skillforge-{OLD}" and "kill" in cmd:
            docker.calls.append((list(cmd), kwargs))
            raise subprocess.TimeoutExpired(cmd, 10)
        return real(cmd, **kwargs)

    assert sandbox.sweep_leftover_containers(probe=lambda: AVAILABLE, runner=flaky) == [f"skillforge-{OLDER}"]
    assert docker.killed == [f"skillforge-{OLD}", f"skillforge-{OLDER}"]  # both were tried, in order


def test_a_kill_the_engine_refuses_is_not_reported_as_killed():
    docker = FakeDocker({f"skillforge-{OLD}": ago(OVER)})
    docker.fail["kill"] = 1
    assert sweep(docker) == []
    assert docker.killed == [f"skillforge-{OLD}"]


def test_a_probe_that_raises_does_nothing_and_raises_nothing():
    def probe():
        raise RuntimeError("the probe broke")

    docker = FakeDocker({f"skillforge-{OLD}": ago(OVER)})
    assert sandbox.sweep_leftover_containers(probe=probe, runner=docker) == [] and docker.calls == []


def test_every_command_has_a_short_time_limit_and_is_a_list_never_a_shell_string():
    docker = FakeDocker({f"skillforge-{OLD}": ago(OVER), f"skillforge-install-{INSTALL}": ago(OVER)})
    sweep(docker)
    assert docker.subcommands() == ["ps", "inspect", "info", "kill", "kill"]
    for cmd, options in docker.calls:
        assert isinstance(cmd, list) and all(isinstance(part, str) for part in cmd)
        assert 0 < options["timeout"] <= 15 and options.get("capture_output") is True
        assert not options.get("shell") and "input" not in options


def test_the_commands_are_exactly_these():
    docker = FakeDocker({f"skillforge-{OLD}": ago(OVER)})
    sweep(docker)
    assert [cmd for cmd, _ in docker.calls] == [
        ["docker", "ps", "--filter", "name=skillforge-", "--format", "{{.Names}}"],
        ["docker", "inspect", "--format", "{{.Name}} {{.State.StartedAt}}", f"skillforge-{OLD}"],
        ["docker", "info", "--format", "{{.SystemTime}}"],
        ["docker", "kill", f"skillforge-{OLD}"],
    ]


def test_output_from_wsl_in_either_encoding_is_read():
    # `wsl.exe` can answer in UTF-16: the sandbox's own `_decode` reads both.
    docker = FakeDocker({f"skillforge-{OLD}": ago(OVER)})
    real = docker.__call__

    def utf16(cmd, **kwargs):
        done = real(cmd, **kwargs)
        return subprocess.CompletedProcess(cmd, done.returncode, done.stdout.decode().encode("utf-16-le"), done.stderr)

    assert sandbox.sweep_leftover_containers(probe=lambda: AVAILABLE, runner=utf16) == [f"skillforge-{OLD}"]


# ---- `serve` starts it, in a thread, after the lock ---------------------------------------------------------------------------------------------------------


def test_the_starter_runs_the_sweep_in_a_daemon_thread_and_does_not_wait_for_it(monkeypatch):
    entered, release, seen = threading.Event(), threading.Event(), {}

    def slow():
        seen["thread"] = threading.current_thread()
        entered.set()
        release.wait(30)

    monkeypatch.setattr(sandbox, "sweep_leftover_containers", slow)
    REAL_START()  # returns at once, though the sweep is still working
    try:
        assert entered.wait(10), "the sweep did not start"
        assert seen["thread"] is not threading.main_thread() and seen["thread"].daemon  # a daemon: it never keeps the process alive when the server is stopped
        assert not release.is_set()
    finally:
        release.set()


@pytest.fixture
def started(monkeypatch):
    return stub_server(monkeypatch)


def spy_on_the_sweep(monkeypatch, started):
    monkeypatch.setattr(cli, "_start_container_sweep", lambda: started.order.append("sweep"))


def test_serve_starts_the_sweep_after_the_lock_and_the_database_and_before_listening(monkeypatch, started):
    spy_on_the_sweep(monkeypatch, started)
    assert cli._run_serve(serve_args("--port", "0")) == 0
    assert started.order == ["library", "builder", "sweep", "app", "uvicorn"]
    assert started.locks and started.locks[0][0] == data_dir()  # the lock was asked for first (here it is a recorder)


def test_no_sweep_when_the_lock_is_refused(monkeypatch):
    started = stub_server(monkeypatch, real_lock=True)
    spy_on_the_sweep(monkeypatch, started)
    with serverlock.hold(data_dir(), port=8765):
        with pytest.raises(ValueError):
            cli._run_serve(serve_args("--port", "0"))
    assert started.nothing  # no sweep either: it would be run by a server that is not going to serve


def test_no_sweep_when_the_start_fails_before_listening(monkeypatch, started):
    spy_on_the_sweep(monkeypatch, started)

    def refuse(_library, **_options):
        raise ValueError("the database was not opened")

    monkeypatch.setattr(Builder, "default", refuse)
    with pytest.raises(ValueError):
        cli._run_serve(serve_args("--port", "0"))
    assert "sweep" not in started.order


def test_the_conftest_keeps_every_other_test_away_from_a_real_docker():
    assert cli._start_container_sweep is not REAL_START  # the autouse fixture in tests/conftest.py replaced it for this very test
    assert callable(REAL_START)


# ---- a second look (slice CP close-out, review finding A1) ----------------------------------------------------------------------------------------------
# A crash and a quick restart: at the restart the runaway container is still younger than LEFTOVER_AFTER_S, so the first look leaves it alone; without a second look it runs on until the next restart.


def test_a_container_that_was_too_young_at_start_is_killed_by_the_second_look():
    docker = FakeDocker({f"skillforge-{OLD}": ago(UNDER)})  # started just under the limit before the server did
    waited: list[float] = []

    def wait(seconds: float) -> None:
        waited.append(seconds)
        docker.now = stamp(NOW + timedelta(seconds=seconds))  # the engine's own clock moves on while the server waits

    sandbox.sweep_at_start_and_once_more(probe=lambda: AVAILABLE, runner=docker, wait=wait)
    assert waited == [sandbox.SECOND_SWEEP_AFTER_S]
    assert docker.killed == [f"skillforge-{OLD}"]  # not at the start (too young), killed by the second look
    assert docker.subcommands().count("kill") == 1 and docker.subcommands().count("ps") == 2


def test_the_second_look_still_spares_a_container_that_is_young_when_it_looks():
    docker = FakeDocker({f"skillforge-{OLD}": ago(10)})  # a live run of another server's, started 10 s ago

    def wait(seconds: float) -> None:
        docker.now = stamp(NOW + timedelta(seconds=100))  # only 100 s pass: it is 110 s old at the second look

    sandbox.sweep_at_start_and_once_more(probe=lambda: AVAILABLE, runner=docker, wait=wait)
    assert docker.killed == []


def test_the_second_look_comes_after_the_age_a_leftover_has_and_the_starter_runs_both(monkeypatch):
    assert sandbox.SECOND_SWEEP_AFTER_S > sandbox.LEFTOVER_AFTER_S  # a container that was brand new at the start is old enough by then
    calls: list[str] = []
    done = threading.Event()

    def counted():
        calls.append("look")
        if len(calls) == 2:
            done.set()
        return []

    monkeypatch.setattr(sandbox, "sweep_leftover_containers", counted)
    monkeypatch.setattr(sandbox, "SECOND_SWEEP_AFTER_S", 0.05)  # the starter's wait reads this when it waits
    REAL_START()
    assert done.wait(10), f"the starter's thread looked {len(calls)} time(s), not twice"
