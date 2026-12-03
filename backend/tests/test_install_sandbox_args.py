"""Slice AV, task 1: the box's command builders (docs/install-packages.md).

The test box gains three optional things (read-only extra mounts, environment variables, a working folder) and the install container gets a command of its own. The point of these tests is
what does NOT change: with nothing extra, `docker_run_args` is exactly what it was, and the install container differs from the test box in exactly the ways the design names.
"""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from skillforge.sandbox import INSTALL_LIMITS, Limits, Mount, SandboxStatus, SandboxUnavailable, Watch, docker_install_args, docker_run_args, run_install

TOOLS = ["python", "-m", "unittest"]


def pair_after(cmd: list[str], flag: str) -> str:
    return cmd[cmd.index(flag) + 1]


def pairs(cmd: list[str], flag: str) -> list[str]:
    return [cmd[i + 1] for i, part in enumerate(cmd) if part == flag]


def test_no_extras_is_todays_command(tmp_path: Path):
    expected = [
        "docker", "run", "--rm", "--name", "skillforge-abc123", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--pids-limit", "64", "--memory", "256m", "--memory-swap", "256m", "--cpus", "1", "--ipc", "none", "--user", "65534:65534", "--tmpfs", "/tmp:rw,noexec,nosuid,size=16m",
        "--env", "HOME=/tmp", "-v", f"{tmp_path.resolve()}:/skill:ro", "-w", "/skill", "python:3.13-slim", "python", "-m", "unittest",
    ]
    assert docker_run_args("python:3.13-slim", tmp_path, TOOLS, Limits(), "skillforge-abc123") == expected


def test_read_only_mounts_env_and_workdir_are_rendered(tmp_path: Path):
    deps = tmp_path / "deps"
    deps.mkdir()
    cmd = docker_run_args(
        "python:3.13-slim", tmp_path, TOOLS, Limits(), "n1", mounts=[Mount(deps, "/deps")], env={"PYTHONPATH": "/deps", "A_B": "1"}, workdir="/skill/backend",
    )
    assert f"{deps.resolve()}:/deps:ro" in pairs(cmd, "-v")
    assert pairs(cmd, "-v")[0].endswith(":/skill:ro")  # the project's own mount stays first
    assert pairs(cmd, "--env") == ["HOME=/tmp", "A_B=1", "PYTHONPATH=/deps"]  # sorted, after the fixed one
    assert pair_after(cmd, "-w") == "/skill/backend"
    assert pair_after(cmd, "--network") == "none"  # nothing about the box's locks moved


@pytest.mark.parametrize("target", ["/", "/skill", "/skill/x", "/tmp", "/tmp/x", "deps", "/a:b", "/a,b", "/a/../b", "/usr/local", "/etc", "/proc", "/deps/", "", "/a b"])
def test_run_args_refuse_a_bad_mount_target(tmp_path: Path, target: str):
    with pytest.raises(ValueError):
        docker_run_args("python:3.13-slim", tmp_path, TOOLS, Limits(), "n1", mounts=[Mount(tmp_path, target)])


def test_run_args_refuse_a_writable_mount(tmp_path: Path):
    with pytest.raises(ValueError):
        docker_run_args("python:3.13-slim", tmp_path, TOOLS, Limits(), "n1", mounts=[Mount(tmp_path, "/deps", writable=True)])


def test_run_args_refuse_a_missing_mount_folder(tmp_path: Path):
    with pytest.raises(ValueError):
        docker_run_args("python:3.13-slim", tmp_path, TOOLS, Limits(), "n1", mounts=[Mount(tmp_path / "nope", "/deps")])


@pytest.mark.parametrize("name", ["lower", "A B", "1A", "A=B", "", "A" * 60, "HOME"])  # HOME is the box's own
def test_run_args_refuse_a_bad_env_name(tmp_path: Path, name: str):
    with pytest.raises(ValueError):
        docker_run_args("python:3.13-slim", tmp_path, TOOLS, Limits(), "n1", env={name: "x"})


@pytest.mark.parametrize("value", ["a\nb", "a\x00b", "a\rb", "x" * 1001])  # a line break, a NUL, and one character more than the 1,000 a value may have
def test_run_args_refuse_a_bad_env_value(tmp_path: Path, value: str):
    with pytest.raises(ValueError):
        docker_run_args("python:3.13-slim", tmp_path, TOOLS, Limits(), "n1", env={"A": value})


def test_run_args_accept_an_env_value_of_exactly_the_longest_length(tmp_path: Path):
    assert pairs(docker_run_args("python:3.13-slim", tmp_path, TOOLS, Limits(), "n1", env={"A": "x" * 1000}), "--env")[-1] == "A=" + "x" * 1000


@pytest.mark.parametrize("value", [5, None, b"x", ["x"]])
def test_run_args_refuse_an_env_value_that_is_not_text(tmp_path: Path, value):
    with pytest.raises(ValueError):  # a ValueError in words, never a TypeError from somewhere inside
        docker_run_args("python:3.13-slim", tmp_path, TOOLS, Limits(), "n1", env={"A": value})


def test_run_args_refuse_a_folder_whose_path_holds_a_comma(tmp_path: Path):
    folder = tmp_path / "a,b"  # in `-v host:target` a comma could be read as the start of another option by a tool that splits on it
    folder.mkdir()
    with pytest.raises(ValueError):
        docker_run_args("python:3.13-slim", tmp_path, TOOLS, Limits(), "n1", mounts=[Mount(folder, "/deps")])


@pytest.mark.parametrize("workdir", ["/etc", "/skill/../x", "/skill/a b", "skill", "/skill/", "/skill//a", "/skillx", "/skill/a/../..", "/skill/a:b"])
def test_run_args_refuse_a_bad_workdir(tmp_path: Path, workdir: str):
    with pytest.raises(ValueError):
        docker_run_args("python:3.13-slim", tmp_path, TOOLS, Limits(), "n1", workdir=workdir)


def test_run_args_accept_the_skill_root_and_a_plain_subfolder(tmp_path: Path):
    assert pair_after(docker_run_args("python:3.13-slim", tmp_path, TOOLS, Limits(), "n1", workdir="/skill"), "-w") == "/skill"
    assert pair_after(docker_run_args("python:3.13-slim", tmp_path, TOOLS, Limits(), "n1", workdir="/skill/a/b_c-d.e"), "-w") == "/skill/a/b_c-d.e"


def install_cmd(tmp_path: Path, limits: Limits = INSTALL_LIMITS, **more):
    (tmp_path / "in").mkdir(exist_ok=True)
    (tmp_path / "out").mkdir(exist_ok=True)
    mounts = more.pop("mounts", [Mount(tmp_path / "in", "/in"), Mount(tmp_path / "out", "/out", writable=True)])
    return docker_install_args("python:3.13-slim", mounts, TOOLS, limits, "n1", workdir=more.pop("workdir", "/tmp"), env=more.pop("env", {"PIP_CONFIG_FILE": "/dev/null"}))


def strip(cmd: list[str], flags: tuple[str, ...]) -> list[str]:
    """The command without the named flags and their values."""
    out, skip = [], False
    for part in cmd:
        if skip:
            skip = False
        elif part in flags:
            skip = True
        else:
            out.append(part)
    return out


def test_install_args_differ_from_the_test_box_in_exactly_three_ways(tmp_path: Path):
    run = docker_run_args("python:3.13-slim", tmp_path, TOOLS, INSTALL_LIMITS, "n1", env={"PIP_CONFIG_FILE": "/dev/null"})
    install = install_cmd(tmp_path)
    # (1) the network is on, (2) one folder is writable (the mounts), (3) the numbers are larger: same limits object here, so the only left-over differences are the network flag and the mounts.
    assert pair_after(run, "--network") == "none" and pair_after(install, "--network") != "none"
    assert pairs(install, "-v")[-1].endswith(":/out")  # the one writable folder: no ":ro"
    assert all(v.endswith(":ro") for v in pairs(install, "-v")[:-1])
    assert strip(run, ("--network", "-v", "-w")) == strip(install, ("--network", "-v", "-w"))  # every other flag and value is equal
    for must in (("--read-only",), ("--cap-drop", "ALL"), ("--security-opt", "no-new-privileges"), ("--user", "65534:65534"), ("--pull", "never"), ("--ipc", "none")):
        assert all(m in install for m in must), must


def test_install_limits_are_larger_than_the_test_box_limits():
    assert INSTALL_LIMITS == Limits(memory="2g", cpus="2", pids=256, timeout_s=300, tmpfs_size="1g")
    assert INSTALL_LIMITS.timeout_s > Limits().timeout_s and INSTALL_LIMITS.pids > Limits().pids


def test_install_args_render_the_working_folder_and_env(tmp_path: Path):
    cmd = install_cmd(tmp_path, workdir="/out/work", env={"TMPDIR": "/tmp", "PIP_CONFIG_FILE": "/dev/null"})
    assert pair_after(cmd, "-w") == "/out/work"
    assert pairs(cmd, "--env") == ["HOME=/tmp", "PIP_CONFIG_FILE=/dev/null", "TMPDIR=/tmp"]
    assert cmd[-3:] == TOOLS


@pytest.mark.parametrize(
    "mounts",
    [
        "two_writable", "writable_not_out", "no_writable", "skill_target", "bad_target",
    ],
)
def test_install_args_allow_exactly_one_writable_mount_and_it_is_out(tmp_path: Path, mounts: str):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    bad = {
        "two_writable": [Mount(a, "/out", writable=True), Mount(b, "/other", writable=True)],
        "writable_not_out": [Mount(a, "/data", writable=True)],
        "no_writable": [Mount(a, "/in")],
        "skill_target": [Mount(a, "/out", writable=True), Mount(b, "/skill")],
        "bad_target": [Mount(a, "/out", writable=True), Mount(b, "/a:b")],
    }[mounts]
    with pytest.raises(ValueError):
        install_cmd(tmp_path, mounts=bad)


@pytest.mark.parametrize("workdir", ["/", "/etc", "/out/../x", "/skill", "out", "/out/a b", "/tmp/../etc", "/in", "/tools"])  # only the scratch disk and /out, never the root or the read-only inputs
def test_install_args_refuse_a_bad_workdir(tmp_path: Path, workdir: str):
    with pytest.raises(ValueError):
        install_cmd(tmp_path, workdir=workdir)


def test_install_args_allow_at_most_eight_folders(tmp_path: Path):
    shared = tmp_path / "shared"
    shared.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    reads = [Mount(shared, f"/m{i}") for i in range(7)]
    assert len(pairs(install_cmd(tmp_path, mounts=[*reads, Mount(out, "/out", writable=True)]), "-v")) == 8  # eight is the most
    with pytest.raises(ValueError):
        install_cmd(tmp_path, mounts=[*reads, Mount(shared, "/m7"), Mount(out, "/out", writable=True)])  # nine


@pytest.mark.parametrize("workdir", ["/tmp", "/tmp/work", "/out", "/out/work"])
def test_install_args_accept_the_scratch_and_out_folders(tmp_path: Path, workdir: str):
    assert pair_after(install_cmd(tmp_path, workdir=workdir), "-w") == workdir


def test_install_args_refuse_an_empty_command_a_bad_image_and_a_bad_name(tmp_path: Path):
    (tmp_path / "out").mkdir()
    mounts = [Mount(tmp_path / "out", "/out", writable=True)]
    with pytest.raises(ValueError):
        docker_install_args("python:3.13-slim", mounts, [], INSTALL_LIMITS, "n1", workdir="/tmp", env={})
    with pytest.raises(ValueError):
        docker_install_args("Python:3", mounts, TOOLS, INSTALL_LIMITS, "n1", workdir="/tmp", env={})
    with pytest.raises(ValueError):
        docker_install_args("python:3.13-slim", mounts, TOOLS, INSTALL_LIMITS, "bad name; x", workdir="/tmp", env={})


@pytest.mark.skipif(sys.platform != "win32", reason="maps a Windows drive path")
def test_install_args_map_host_paths_for_wsl(tmp_path: Path):
    (tmp_path / "out").mkdir()
    cmd = docker_install_args(
        "python:3.13-slim", [Mount(tmp_path / "out", "/out", writable=True)], TOOLS, INSTALL_LIMITS, "n1", workdir="/tmp", env={}, prefix=("wsl.exe", "--exec", "docker"), wsl_paths=True,
    )
    assert cmd[:4] == ["wsl.exe", "--exec", "docker", "run"]
    assert pairs(cmd, "-v")[0].startswith("/mnt/c/") and pairs(cmd, "-v")[0].endswith("/out:/out")


# ---- run_install: the install container, watched while it runs (task 5) --------------------------------------------------------------------------


class FakeDocker:
    """Stands in for `docker`: a `run` blocks until the test releases it (or the container is killed), a `kill` records itself and releases the run."""

    def __init__(self, *, exit_code: int = 0, stdout: bytes = b"COPIED 1 SKIPPED 0\n", stderr: bytes = b"", hang: bool = False, expire: bool = False) -> None:
        self.calls: list[list[str]] = []
        self.killed = threading.Event()
        self.release = threading.Event()
        self._exit, self._out, self._err, self._hang, self._expire = exit_code, stdout, stderr, hang, expire

    def __call__(self, cmd, *, capture_output=True, timeout=None, **kw):
        self.calls.append(list(cmd))
        if cmd[1] == "kill":
            self.killed.set()
            return subprocess.CompletedProcess(cmd, 0, b"", b"")
        if self._expire:  # the run reaches its time limit at once
            raise subprocess.TimeoutExpired(cmd, timeout or 0, output=b"so far", stderr=b"")
        if self._hang:  # a run that never ends by itself: only a kill ends it
            if not self.killed.wait(10):
                raise subprocess.TimeoutExpired(cmd, timeout or 0, output=b"so far", stderr=b"")
            return subprocess.CompletedProcess(cmd, 137, b"", b"Killed")
        self.release.wait(10)
        return subprocess.CompletedProcess(cmd, self._exit, self._out, self._err)

    def kills(self) -> list[list[str]]:
        return [c for c in self.calls if c[1] == "kill"]


def installing(tmp_path: Path, fake: FakeDocker, watch, **more):
    (tmp_path / "out").mkdir(exist_ok=True)
    status = SandboxStatus(True, "Docker is running Linux containers.", "linux")
    return run_install(
        "python:3.13-slim", [Mount(tmp_path / "out", "/out", writable=True)], TOOLS, INSTALL_LIMITS, workdir="/tmp", env={"A": "1"}, watch=watch,
        probe=lambda: status, runner=fake, poll_s=0.0, sleep=lambda s: time.sleep(0.001), **more,
    )


def test_run_install_runs_the_install_command_and_returns_what_it_printed(tmp_path: Path):
    fake = FakeDocker()
    fake.release.set()
    run = installing(tmp_path, fake, None)
    assert run.killed_for == "" and (run.result.exit_code, run.result.stdout, run.result.timed_out) == (0, "COPIED 1 SKIPPED 0\n", False)
    cmd = fake.calls[0]
    assert cmd[:2] == ["docker", "run"] and pair_after(cmd, "--network") == "bridge" and pairs(cmd, "--env")[-1] == "A=1"
    assert fake.kills() == []


@pytest.mark.parametrize("report,bound", [((101, 5), "size"), ((50, 11), "files"), ((101, 11), "size")])
def test_run_install_kills_the_container_when_a_bound_is_passed(tmp_path: Path, report, bound: str):
    fake = FakeDocker(hang=True)
    polls: list[int] = []

    def measure() -> tuple[int, int]:
        polls.append(1)
        return (50, 5) if len(polls) < 3 else report  # two quiet polls, then the bound is passed

    run = installing(tmp_path, fake, Watch(measure, max_bytes=100, max_files=10))
    assert run.killed_for == bound and len(polls) >= 3
    kills = fake.kills()
    assert len(kills) == 1 and kills[0][:2] == ["docker", "kill"]
    assert kills[0][2] == pair_after(fake.calls[0], "--name")  # the container that was started is the one that was killed
    assert run.result.exit_code == 137 and run.result.timed_out is False


def test_run_install_does_not_kill_a_container_that_stays_within_the_bounds(tmp_path: Path):
    fake = FakeDocker()
    polls: list[int] = []

    def measure() -> tuple[int, int]:
        polls.append(1)
        if len(polls) == 4:
            fake.release.set()  # the install finishes by itself
        return 100, 10  # exactly at the bound is not past it

    run = installing(tmp_path, fake, Watch(measure, max_bytes=100, max_files=10))
    assert run.killed_for == "" and run.result.exit_code == 0 and fake.kills() == [] and len(polls) >= 4


def test_run_install_kills_the_container_when_its_time_is_up_and_says_so(tmp_path: Path):
    fake = FakeDocker(expire=True)  # nothing passes a bound, but the run reaches its time limit: the runner raises TimeoutExpired and the container is killed by name
    run = installing(tmp_path, fake, Watch(lambda: (1, 1), 100, 10))
    assert run.result.timed_out is True and run.result.exit_code is None and run.killed_for == ""
    assert run.result.stdout == "so far"
    assert len(fake.kills()) == 1 and fake.kills()[0][2] == pair_after(fake.calls[0], "--name")


def test_run_install_ignores_a_poll_that_fails(tmp_path: Path):
    fake = FakeDocker()
    polls: list[int] = []

    def measure() -> tuple[int, int]:
        polls.append(1)
        if len(polls) == 3:
            fake.release.set()
        raise OSError("the folder moved")

    run = installing(tmp_path, fake, Watch(measure, 100, 10))
    assert run.killed_for == "" and run.result.exit_code == 0 and len(polls) >= 3


def test_run_install_gives_the_run_the_installs_own_time_limit(tmp_path: Path):
    seen: list[tuple[str, object]] = []

    def runner(cmd, *, capture_output=True, timeout=None, **kw):
        seen.append((cmd[1], timeout))
        return subprocess.CompletedProcess(cmd, 0, b"COPIED 1 SKIPPED 0\n", b"")

    (tmp_path / "out").mkdir()
    status = SandboxStatus(True, "ok", "linux")
    run_install("python:3.13-slim", [Mount(tmp_path / "out", "/out", writable=True)], TOOLS, INSTALL_LIMITS, workdir="/tmp", env={}, watch=None, probe=lambda: status, runner=runner, poll_s=0.0, sleep=lambda s: None)
    assert seen == [("run", INSTALL_LIMITS.timeout_s)]  # the limit the runner enforces is the install's 300 seconds, not the test box's and not longer


def test_run_install_kills_the_container_when_the_wait_is_interrupted(tmp_path: Path):
    fake = FakeDocker(hang=True)  # a run that only a kill ends
    (tmp_path / "out").mkdir()
    status = SandboxStatus(True, "ok", "linux")

    def interrupted(seconds: float) -> None:
        while not fake.calls:  # let the worker start its `docker run` first, so the test is not racing it
            time.sleep(0.001)
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run_install("python:3.13-slim", [Mount(tmp_path / "out", "/out", writable=True)], TOOLS, INSTALL_LIMITS, workdir="/tmp", env={}, watch=None, probe=lambda: status, runner=fake, poll_s=0.0, sleep=interrupted)
    assert fake.killed.wait(5)  # a container must never be left running because the server was stopped
    assert len(fake.kills()) == 1 and fake.kills()[0][2] == pair_after(fake.calls[0], "--name")


def test_run_install_passes_on_an_error_from_the_run_and_kills_nothing_it_did_not_start(tmp_path: Path):
    def broken(cmd, **kw):
        raise OSError("docker went away")

    status = SandboxStatus(True, "ok", "linux")
    (tmp_path / "out").mkdir()
    with pytest.raises(OSError):
        run_install("python:3.13-slim", [Mount(tmp_path / "out", "/out", writable=True)], TOOLS, INSTALL_LIMITS, workdir="/tmp", env={}, watch=Watch(lambda: (1, 1), 100, 10), probe=lambda: status, runner=broken, poll_s=0.0)


def test_run_install_refuses_when_there_is_no_sandbox_and_runs_nothing(tmp_path: Path):
    fake = FakeDocker()
    (tmp_path / "out").mkdir()
    with pytest.raises(SandboxUnavailable, match="Not run"):
        run_install(
            "python:3.13-slim", [Mount(tmp_path / "out", "/out", writable=True)], TOOLS, INSTALL_LIMITS, workdir="/tmp", env={}, watch=None,
            probe=lambda: SandboxStatus(False, "Docker is not running."), runner=fake,
        )
    assert fake.calls == []


def test_run_install_keeps_only_the_limit_of_each_stream(tmp_path: Path):
    fake = FakeDocker(stdout=b"x" * 500_000, stderr=b"y" * 500_000)
    fake.release.set()
    run = installing(tmp_path, fake, None)
    assert len(run.result.stdout) == INSTALL_LIMITS.max_output_bytes and len(run.result.stderr) == INSTALL_LIMITS.max_output_bytes and run.result.truncated is True


def test_the_runner_passes_mounts_env_and_workdir_to_the_command(tmp_path: Path):
    from types import SimpleNamespace

    from skillforge.sandbox import DockerRunner, SandboxStatus

    deps = tmp_path / "deps"
    deps.mkdir()
    seen: list[list[str]] = []

    def record(cmd, **kw):
        seen.append(cmd)
        return SimpleNamespace(stdout=b"", stderr=b"", returncode=0)

    status = SandboxStatus(True, "Docker is running Linux containers.", "linux")
    DockerRunner("python:3.13-slim", probe=lambda: status, runner=record).run(
        tmp_path, ["python", "-m", "pytest"], mounts=[Mount(deps, "/deps")], env={"PYTHONPATH": "/deps"}, workdir="/skill/backend",
    )
    cmd = seen[0]
    assert f"{deps.resolve()}:/deps:ro" in pairs(cmd, "-v")
    assert "PYTHONPATH=/deps" in pairs(cmd, "--env")
    assert pair_after(cmd, "-w") == "/skill/backend"
