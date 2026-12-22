"""Docker sandbox: a hardened command builder and a runner that fails closed.

Fail closed means: if no Linux container engine is available, `run` raises `SandboxUnavailable`. There is no
fallback that runs the script on the host, and no flag that turns the check off.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path, PureWindowsPath

from ..cancelled import Cancelled  # noqa: F401  (the one class lives in its own module since slice CK, so `ai/` can raise it too; `skillforge.sandbox.Cancelled` is the same object)

IMAGE = re.compile(r"^[a-z0-9][a-z0-9._/-]*(:[A-Za-z0-9._-]+)?(@sha256:[0-9a-f]{64})?\Z")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*\Z")
DOCKER = ("docker",)


class SandboxUnavailable(Exception):
    """There is no safe place to run this. The script was NOT run anywhere."""


class ImageNotPulled(SandboxUnavailable):
    """The engine works but this language's image is not on the machine. Images are never fetched at run time."""

    def __init__(self, image: str, pull_command: str) -> None:
        self.image = image
        self.pull_command = pull_command
        super().__init__(f"Not run. The image {image} is not on this machine yet. Fetch it once with: {pull_command}")


@dataclass(frozen=True)
class SandboxStatus:
    available: bool
    reason: str
    engine_os: str | None = None
    prefix: tuple[str, ...] = DOCKER  # how to reach docker: ("docker",) or ("wsl.exe", "--exec", "docker")
    wsl: bool = False  # True when docker runs inside WSL, so host paths must be mapped to /mnt/<drive>/...


@dataclass(frozen=True)
class Limits:
    memory: str = "256m"
    cpus: str = "1"
    pids: int = 64
    timeout_s: int = 30
    max_output_bytes: int = 200_000
    tmpfs_size: str = "16m"


@dataclass
class RunResult:
    exit_code: int | None  # None when the run timed out
    stdout: str
    stderr: str
    timed_out: bool
    truncated: bool


def _decode(data: bytes | str | None) -> str:
    """wsl.exe writes UTF-16 text; other tools write UTF-8. Return plain text either way."""
    if data is None:
        return ""
    if isinstance(data, str):
        return data
    return data.decode("utf-16-le", "replace") if b"\x00" in data else data.decode("utf-8", "replace")


def _engine_status(out, prefix: tuple[str, ...], wsl: bool, where: str) -> SandboxStatus:
    if out.returncode != 0:
        detail = " ".join((_decode(getattr(out, "stdout", None)) + _decode(getattr(out, "stderr", None))).split()).lower()
        if wsl and "no installed distributions" in detail:
            return SandboxStatus(False, "WSL is installed but has no Linux distribution yet (see docs/sandbox-wsl.md).", None, prefix, wsl)
        if wsl and "not installed" in detail:
            return SandboxStatus(False, "The Windows Subsystem for Linux is not installed.", None, prefix, wsl)
        if wsl:
            return SandboxStatus(False, "WSL is installed but Docker is not running inside it (or no Linux distribution exists).", None, prefix, wsl)
        return SandboxStatus(False, "Docker is installed but its engine is not running or not reachable.", None, prefix, wsl)
    engine = _decode(out.stdout).strip().lower()
    if engine == "linux":
        return SandboxStatus(True, f"{where} is running Linux containers.", "linux", prefix, wsl)
    if engine == "windows":
        return SandboxStatus(False, f"{where} is in Windows-container mode; the sandbox needs Linux containers.", "windows", prefix, wsl)
    return SandboxStatus(False, f"{where} reports an unexpected engine OS: {engine or 'unknown'}.", engine or None, prefix, wsl)


def probe_docker(timeout: float = 8.0, run: Callable = subprocess.run) -> SandboxStatus:
    """Is there a native Docker engine that runs Linux containers? Anything else means no sandbox from it."""
    try:
        out = run([*DOCKER, "version", "--format", "{{.Server.Os}}"], capture_output=True, timeout=timeout)
    except FileNotFoundError:
        return SandboxStatus(False, "Docker is not installed or not on PATH.")
    except (subprocess.TimeoutExpired, OSError):
        return SandboxStatus(False, "Docker did not answer in time.")
    return _engine_status(out, DOCKER, False, "Docker")


def probe_wsl_docker(timeout: float = 20.0, run: Callable = subprocess.run, distro: str | None = None) -> SandboxStatus:
    """Is there Docker inside WSL? `--exec` runs it directly, with no shell between us and docker."""
    prefix = ("wsl.exe", *(("-d", distro) if distro else ()), "--exec", "docker")
    try:
        out = run([*prefix, "version", "--format", "{{.Server.Os}}"], capture_output=True, timeout=timeout)
    except FileNotFoundError:
        return SandboxStatus(False, "WSL is not available on this machine (wsl.exe not found).", None, prefix, True)
    except (subprocess.TimeoutExpired, OSError):
        return SandboxStatus(False, "WSL did not answer in time.", None, prefix, True)
    return _engine_status(out, prefix, True, "Docker inside WSL")


def probe_sandbox(
    timeout: float = 8.0, run: Callable = subprocess.run, distro: str | None = None
) -> SandboxStatus:
    """The first safe place found: native Docker with Linux containers, else Docker inside WSL."""
    native = probe_docker(timeout, run)
    if native.available:
        return native
    wsl = probe_wsl_docker(timeout + 12, run, distro or os.environ.get("SKILLFORGE_WSL_DISTRO") or None)
    if wsl.available:
        return wsl
    return SandboxStatus(False, f"{native.reason} WSL: {wsl.reason}", native.engine_os)


def to_wsl_path(path: str) -> str:
    """C:\\Users\\me\\x -> /mnt/c/Users/me/x. Only plain drive paths can be mapped."""
    p = PureWindowsPath(path)
    if not p.drive or len(p.drive) != 2 or p.drive[1] != ":":
        raise ValueError(f"Cannot map this path into WSL: {path}")
    return "/mnt/" + p.drive[0].lower() + "/" + "/".join(p.parts[1:])


@dataclass(frozen=True)
class Mount:
    """A folder of ours put into a box at `target`. Read-only unless `writable`, and only the install container (`docker_install_args`) may have a writable one, and only at `/out`."""

    host: Path
    target: str
    writable: bool = False


# The install container (slice AV, docs/install-packages.md): bigger than the test box because a scratch disk counts against the container's memory (settled by running pip and npm for real).
INSTALL_LIMITS = Limits(memory="2g", cpus="2", pids=256, timeout_s=300, tmpfs_size="1g")

SAFE_SEGMENT = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}\Z")  # one folder name in a path given to the box: no dot first (so no `..`), no space, no colon
_TARGET = re.compile(r"^/(?:[A-Za-z0-9_][A-Za-z0-9_.-]{0,99})(?:/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}){0,4}\Z")
_RESERVED_ROOTS = frozenset({"bin", "boot", "dev", "etc", "home", "lib", "lib32", "lib64", "libx32", "media", "mnt", "proc", "root", "run", "sbin", "skill", "srv", "sys", "tmp", "usr", "var"})
_PACKAGE_PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._~-]{0,99}\Z")  # one part of an npm package name (a `~` is allowed in a name; the folder-name rule above has none)
MODULES_DEPTH = 8  # folders below /skill that a `node_modules` mount may sit under (a workspace package at its deepest: a project folder of three, a list entry of four, and one more)
_SKILL_MODULES = re.compile(rf"^/skill(?:/[A-Za-z0-9_][A-Za-z0-9_.-]{{0,99}}){{1,{MODULES_DEPTH}}}/node_modules\Z")
_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,39}\Z")
_ENV_VALUE_MAX = 1000
INSTALL_OUT = "/out"  # the one folder the install container may write


def _package_target_ok(target: str) -> bool:
    """`/node_modules/<package>` or `/node_modules/<package>/node_modules` (slice BQ, docs/npm-workspaces.md): a workspace package, or the packages npm installed below it. The package is a plain
    name, with or without a scope, and never `node_modules` itself. Parsed part by part, never with one pattern, so a scope cannot be read as a package or the other way round."""
    parts = target[len("/node_modules/"):].split("/")
    scoped = parts[0].startswith("@")
    name, rest = parts[: 2 if scoped else 1], parts[2 if scoped else 1:]
    if len(name) != (2 if scoped else 1) or rest not in ([], ["node_modules"]):
        return False
    return all(_PACKAGE_PART.match(part) and part != "node_modules" for part in ([name[0][1:], *name[1:]] if scoped else name))


def _clean_target(target: str) -> str:
    """Where a folder of ours goes inside the box: a plain absolute path that is not a system folder, not `/skill` and not `/tmp`. Two places are narrower than that, exactly: below `/skill` only
    `/skill/<folders>/node_modules` (the packages npm installed below a workspace package), and below `/node_modules` only a package (`_package_target_ok`)."""
    if isinstance(target, str):
        if target.startswith("/skill/"):
            ok = bool(_SKILL_MODULES.match(target)) and "node_modules" not in target.split("/")[2:-1]
        elif target.startswith("/node_modules/"):
            ok = _package_target_ok(target)
        else:
            ok = bool(_TARGET.match(target)) and target.split("/")[1] not in _RESERVED_ROOTS
        if ok:
            return target
    raise ValueError(f"Not a place a folder may be put in the box: {target!r}")


def _clean_workdir(workdir: str, roots: tuple[str, ...]) -> str:
    """The folder the command starts in: one of `roots`, or a plain sub-folder of one (names of letters, digits, `_`, `.` and `-`, a dot never first)."""
    if isinstance(workdir, str):
        for root in roots:
            if workdir == root:
                return workdir
            if workdir.startswith(root + "/") and all(SAFE_SEGMENT.match(part) for part in workdir[len(root) + 1:].split("/")):
                return workdir
    raise ValueError(f"Not a folder the box may start in: {workdir!r}")


def _env_args(env: Mapping[str, str] | None) -> list[str]:
    """`--env NAME=value` for each variable, sorted so the command is the same every time. HOME is the box's own and cannot be set."""
    out: list[str] = []
    for key in sorted(env or {}):
        value = env[key]  # type: ignore[index]
        if not isinstance(key, str) or not _ENV_NAME.match(key) or key == "HOME":
            raise ValueError(f"Not an environment variable the box may be given: {key!r}")
        if not isinstance(value, str) or len(value) > _ENV_VALUE_MAX or any(c in value for c in "\x00\n\r"):
            raise ValueError(f"Not a value an environment variable may have: {key}")
        out += ["--env", f"{key}={value}"]
    return out


def _mount_spec(mount: Mount, wsl_paths: bool) -> str:
    target = _clean_target(mount.target)
    host = Path(mount.host).resolve()
    if not host.is_dir():
        raise ValueError(f"Not a directory: {host}")
    text = to_wsl_path(str(host)) if wsl_paths else str(host)
    body = text[2:] if len(text) > 1 and text[1] == ":" and text[0].isalpha() else text  # a Windows drive letter's colon is allowed; any other would change what the `-v` text means
    if any(c in body for c in ":,\x00\n\r"):
        raise ValueError("A folder whose path holds a colon, a comma or a line break cannot be put in the box.")
    return f"{text}:{target}" + ("" if mount.writable else ":ro")


def _command(
    image: str, name: str, argv: Sequence[str], limits: Limits, *, prefix: tuple[str, ...], network: str, stdin: bool, env: Mapping[str, str] | None, volumes: list[str], workdir: str,
) -> list[str]:
    """The one place the box's locks are written, so the test box and the install container cannot drift apart. Only `network` and `volumes` (and the numbers in `limits`) differ between them."""
    if not IMAGE.match(image):
        raise ValueError(f"Not a valid image reference: {image!r}")
    if not NAME.match(name):
        raise ValueError(f"Not a valid container name: {name!r}")
    if not argv or not all(isinstance(a, str) and "\x00" not in a for a in argv):
        raise ValueError("argv must be a non-empty list of strings")
    return [
        *prefix, "run", "--rm", *(["-i"] if stdin else []), "--name", name,  # -i only when text is piped in
        "--pull", "never",  # never reach the network to fetch an image at run time
        "--network", network,
        "--read-only",  # the root file system cannot be written
        "--cap-drop", "ALL",  # no Linux capabilities
        "--security-opt", "no-new-privileges",
        "--pids-limit", str(limits.pids),  # no fork bombs
        "--memory", limits.memory, "--memory-swap", limits.memory,
        "--cpus", limits.cpus,
        "--ipc", "none",
        "--user", "65534:65534",  # nobody
        "--tmpfs", f"/tmp:rw,noexec,nosuid,size={limits.tmpfs_size}",  # the only writable place that is not a mount, and not executable
        "--env", "HOME=/tmp",
        *_env_args(env),
        *[part for volume in volumes for part in ("-v", volume)],
        "-w", workdir,
        image, *argv,
    ]


def docker_run_args(
    image: str, host_dir: Path, argv: list[str], limits: Limits, name: str,
    *, prefix: tuple[str, ...] = DOCKER, wsl_paths: bool = False, stdin: bool = False,
    mounts: Sequence[Mount] = (), env: Mapping[str, str] | None = None, workdir: str = "",
) -> list[str]:
    """The exact `docker run` command of the test box. A list, never a shell string, so nothing is ever interpreted by a shell. With none of `mounts`, `env` and `workdir` it is exactly what it
    has always been; those three are for slice AV: more folders of ours, READ-ONLY (a writable one is refused here), environment variables, and a sub-folder of the project to start in."""
    host_dir = Path(host_dir).resolve()
    if not host_dir.is_dir():
        raise ValueError(f"Not a directory: {host_dir}")
    if any(m.writable for m in mounts):
        raise ValueError("The test box never gets a writable folder.")
    mount = to_wsl_path(str(host_dir)) if wsl_paths else str(host_dir)
    volumes = [f"{mount}:/skill:ro", *(_mount_spec(m, wsl_paths) for m in mounts)]  # the project's own mount stays first
    return _command(
        image, name, argv, limits, prefix=prefix, network="none", stdin=stdin, env=env, volumes=volumes,  # no network: the script cannot talk to anything
        workdir=_clean_workdir(workdir, ("/skill",)) if workdir else "/skill",
    )


def docker_install_args(
    image: str, mounts: Sequence[Mount], argv: Sequence[str], limits: Limits, name: str,
    *, workdir: str, env: Mapping[str, str], prefix: tuple[str, ...] = DOCKER, wsl_paths: bool = False,
) -> list[str]:
    """The `docker run` command of the INSTALL container (slice AV, docs/install-packages.md): every lock of the test box, with three differences: the network is on (the one step that reaches
    a registry), exactly one folder is writable (`/out`, the cache entry being made) and the numbers in `limits` are larger. Nothing of the person's project is mounted. Folders are `/in` (inputs),
    `/tools` (our copier) and `/out`; it starts in the scratch disk or in `/out`."""
    writable = [m for m in mounts if m.writable]
    if len(writable) != 1 or writable[0].target != INSTALL_OUT:
        raise ValueError(f"The install container needs exactly one writable folder, and it is {INSTALL_OUT}.")
    if len(mounts) > 8:
        raise ValueError("Too many folders for the install container.")
    volumes = [_mount_spec(m, wsl_paths) for m in mounts]
    return _command(
        image, name, argv, limits, prefix=prefix, network="bridge", stdin=False, env=env, volumes=volumes, workdir=_clean_workdir(workdir, ("/tmp", INSTALL_OUT)),
    )


def _clip(data: bytes | str | None, limit: int) -> tuple[str, bool]:
    raw = data if isinstance(data, bytes) else (data or "").encode("utf-8", "replace")
    return raw[:limit].decode("utf-8", "replace"), len(raw) > limit


KEEP_BYTES = 1_000_000  # what `bounded_run` keeps of each stream: more than any `Limits.max_output_bytes`, so `_clip` still sees that a run printed more than it may


STOP_LOOK_S = 0.25  # how often a run that can be stopped looks at its stop: a press ends the program within about this long (a finished program is never held up by it)


def _wait(proc: subprocess.Popen, timeout: float | None, cancel: threading.Event | None) -> None:
    """Wait for `proc` to end. With a `cancel` the wait is made of short steps so a stop is seen within `STOP_LOOK_S`: `Cancelled` is raised, the program is NOT touched here (the caller kills it).
    `subprocess.TimeoutExpired` is raised at the time limit, as `proc.wait` does."""
    if cancel is None:
        proc.wait(timeout=timeout)
        return
    limit = None if timeout is None else time.monotonic() + timeout
    while True:
        if cancel.is_set():
            raise Cancelled()
        step = STOP_LOOK_S if limit is None else min(STOP_LOOK_S, limit - time.monotonic())
        if step <= 0:
            raise subprocess.TimeoutExpired(proc.args, timeout if timeout is not None else 0)
        try:
            proc.wait(timeout=step)
            return
        except subprocess.TimeoutExpired:
            continue  # not over yet: look at the stop again


def bounded_run(
    cmd: list[str], *, capture_output: bool = True, timeout: float | None = None, input: bytes | None = None, keep: int = KEEP_BYTES, cancel: threading.Event | None = None,
) -> subprocess.CompletedProcess:
    """`subprocess.run(cmd, capture_output=True, timeout=timeout, input=input)` that holds only the first `keep` bytes of each of standard output and standard error in memory.

    `subprocess.run` keeps everything a run prints until it ends, so a test that prints in a loop for two minutes would grow the server by gigabytes before anything clipped it (slice AU's
    independent review). Here two reader threads read as fast as the program writes and throw away what is past `keep`, so memory is bounded and neither stream can block the other. The result and
    the way a timeout is raised (`subprocess.TimeoutExpired`, with what was printed so far) are the same as `subprocess.run`'s, which is why `DockerRunner` can use either. `capture_output` exists
    only to take the same call: output is always captured. Without `input` the program gets no input at all (not this process's terminal).

    With a `cancel` event (slice BT) a stop ends the program within `STOP_LOOK_S`: it is killed, its readers are drained and `Cancelled` is raised. A `cancel` that is already set starts nothing.
    """
    if cancel is not None and cancel.is_set():
        raise Cancelled()
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out, err = bytearray(), bytearray()

    def drain(stream, into: bytearray) -> None:
        try:
            while chunk := stream.read1(65536):
                room = keep - len(into)
                if room > 0:
                    into += chunk[:room]
        except (OSError, ValueError):  # the pipe was closed under us: the program was killed
            pass

    stdin = proc.stdin

    def feed() -> None:
        if stdin is None or input is None:
            return
        try:
            stdin.write(input)
        except OSError:  # the program stopped reading
            pass
        finally:
            try:
                stdin.close()
            except OSError:
                pass

    workers = [threading.Thread(target=drain, args=(proc.stdout, out), daemon=True), threading.Thread(target=drain, args=(proc.stderr, err), daemon=True)]
    if input is not None:
        workers.append(threading.Thread(target=feed, daemon=True))
    for worker in workers:
        worker.start()
    try:
        _wait(proc, timeout, cancel)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        for worker in workers:
            worker.join(timeout=5)
        raise subprocess.TimeoutExpired(cmd, timeout if timeout is not None else 0, output=bytes(out), stderr=bytes(err)) from None
    except Cancelled:
        proc.kill()
        proc.wait()
        for worker in workers:
            worker.join(timeout=5)
        raise
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    for worker in workers:
        worker.join(timeout=10)  # at the end of the program its pipes close; a grandchild that kept one open must not hold us
    return subprocess.CompletedProcess(cmd, proc.returncode, bytes(out), bytes(err))


class DockerRunner:
    def __init__(
        self,
        image: str,
        limits: Limits | None = None,
        *,
        probe: Callable[[], SandboxStatus] = probe_sandbox,
        runner: Callable = subprocess.run,
    ) -> None:
        self.image = image
        self.limits = limits or Limits()
        self._probe = probe
        self._runner = runner

    def run(
        self, skill_dir: Path, argv: list[str], stdin: str | None = None, *, mounts: Sequence[Mount] = (), env: Mapping[str, str] | None = None, workdir: str = "",
        cancel: threading.Event | None = None,
    ) -> RunResult:
        """Run `argv` in the box. `stdin` is text piped to the program; None (or empty) means no input at all. `mounts` (read-only), `env` and `workdir` are `docker_run_args`'s.

        With a `cancel` event (slice BT) a stop kills the container by name, as a timeout does, and raises `Cancelled`. The event is handed to the runner only when given, so a runner that does not know it
        (`subprocess.run`) keeps working."""
        status = self._probe()
        if not status.available:
            raise SandboxUnavailable(f"Not run. {status.reason}")
        name = f"skillforge-{uuid.uuid4().hex[:12]}"
        piped = stdin.encode("utf-8") if stdin else None
        cmd = docker_run_args(
            self.image, skill_dir, argv, self.limits, name,
            prefix=status.prefix, wsl_paths=status.wsl, stdin=piped is not None, mounts=mounts, env=env, workdir=workdir,
        )
        extra: dict[str, object] = {"input": piped} if piped is not None else {}
        if cancel is not None:
            extra["cancel"] = cancel
        try:
            proc = self._runner(cmd, capture_output=True, timeout=self.limits.timeout_s, **extra)
        except subprocess.TimeoutExpired as exc:
            self._runner([*status.prefix, "kill", name], capture_output=True, timeout=10)
            out, t1 = _clip(exc.stdout, self.limits.max_output_bytes)
            err, t2 = _clip(exc.stderr, self.limits.max_output_bytes)
            return RunResult(None, out, err, True, t1 or t2)
        except Cancelled:
            try:  # the program that held the container's output is gone; the container itself is ended by name. A kill that fails must not hide the stop.
                self._runner([*status.prefix, "kill", name], capture_output=True, timeout=10)
            except (OSError, subprocess.SubprocessError):
                pass
            raise
        out, t1 = _clip(proc.stdout, self.limits.max_output_bytes)
        err, t2 = _clip(proc.stderr, self.limits.max_output_bytes)
        return RunResult(proc.returncode, out, err, False, t1 or t2)


# ---- the install container, watched while it runs (slice AV) -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Watch:
    """What `run_install` checks while the install container runs: `measure()` says (bytes, files) of what the install has written so far; passing either bound ends the container. A `stop`
    (slice BT) that is set ends it too, and `run_install` then raises `Cancelled`."""

    measure: Callable[[], tuple[int, int]]
    max_bytes: int
    max_files: int
    stop: threading.Event | None = None


@dataclass(frozen=True)
class InstallRun:
    """How an install ended: what the container printed, and `killed_for`: "" when it ended by itself (or by its time limit, which `result.timed_out` says), "size" or "files" when the watch
    ended it."""

    result: RunResult
    killed_for: str = ""


def run_install(
    image: str, mounts: Sequence[Mount], argv: Sequence[str], limits: Limits, *, workdir: str, env: Mapping[str, str], watch: Watch | None,
    probe: Callable[[], SandboxStatus] = probe_sandbox, runner: Callable = bounded_run, poll_s: float = 2.0, sleep: Callable[[float], object] | None = None,
) -> InstallRun:
    """Run the install container (`docker_install_args`) in a thread and, while it runs, ask `watch` every `poll_s` seconds how much it has written; the container is killed BY NAME as soon as a
    bound is passed, and at `limits.timeout_s`. Like `DockerRunner.run` it never runs anywhere without a Linux container engine: no engine raises `SandboxUnavailable`. `sleep` waits between polls
    (the default returns the moment the run ends, so a finished install is never held up for a poll). An error from starting the run is raised to the caller, after the container is killed."""
    status = probe()
    if not status.available:
        raise SandboxUnavailable(f"Not run. {status.reason}")
    stop = watch.stop if watch is not None else None
    if stop is not None and stop.is_set():
        raise Cancelled()  # asked to stop before it began: no container is started
    name = f"skillforge-install-{uuid.uuid4().hex[:12]}"
    cmd = docker_install_args(image, mounts, list(argv), limits, name, workdir=workdir, env=env, prefix=status.prefix, wsl_paths=status.wsl)
    ended = threading.Event()
    done: dict[str, object] = {}

    def start() -> None:
        try:
            done["proc"] = runner(cmd, capture_output=True, timeout=limits.timeout_s)
        except subprocess.TimeoutExpired as exc:
            done["timeout"] = exc
        except BaseException as exc:  # noqa: BLE001 - handed to the thread that called us
            done["error"] = exc
        finally:
            ended.set()

    def kill() -> None:
        try:
            runner([*status.prefix, "kill", name], capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass  # it may already be gone; nothing more can be done from here

    pause = sleep if sleep is not None else ended.wait
    worker = threading.Thread(target=start, daemon=True)
    worker.start()
    killed_for = ""
    stopped = False
    try:
        while not ended.is_set():
            if stop is not None and stop.is_set():
                stopped = True
                kill()
                break
            if watch is not None and not killed_for:
                try:
                    used, count = watch.measure()
                except Exception:  # noqa: BLE001 - a poll that fails is skipped; the next one asks again
                    used = count = 0
                killed_for = "size" if used > watch.max_bytes else "files" if count > watch.max_files else ""
                if killed_for:
                    kill()
            pause(poll_s)
    finally:
        if not ended.is_set() and not stopped:  # we are leaving early (an interrupt): do not leave a container running (a stop has killed it already)
            kill()
    worker.join(timeout=30)
    if stopped:
        raise Cancelled()
    error = done.get("error")
    if isinstance(error, BaseException):
        raise error
    expired = done.get("timeout")
    if isinstance(expired, subprocess.TimeoutExpired):
        kill()
        out, t1 = _clip(expired.stdout, limits.max_output_bytes)
        err, t2 = _clip(expired.stderr, limits.max_output_bytes)
        return InstallRun(RunResult(None, out, err, True, t1 or t2), killed_for)
    proc = done.get("proc")
    if not isinstance(proc, subprocess.CompletedProcess):  # the worker did not finish: treat as a run that never ended
        kill()
        return InstallRun(RunResult(None, "", "", True, False), killed_for)
    out, t1 = _clip(proc.stdout, limits.max_output_bytes)
    err, t2 = _clip(proc.stderr, limits.max_output_bytes)
    return InstallRun(RunResult(proc.returncode, out, err, False, t1 or t2), killed_for)


# ---- containers a stopped server left behind (slice CP, docs/sandbox-wsl.md) -----------------------------------------------------------------------

# Both kinds of container run with `--rm` and are killed BY NAME when their time is up or a person presses Stop. If the server dies first (a crash, a closed window, a power cut) nobody kills
# them, and a runaway script in one runs on. `serve` looks for them at start (`sweep_leftover_containers`, in a daemon thread: it never holds up the start).
LONGEST_RUN_S = max(Limits().timeout_s, INSTALL_LIMITS.timeout_s)  # the longest any sandbox run is given: a test guards that no other `Limits(timeout_s=...)` in the code is longer
LEFTOVER_MARGIN_S = 300  # on top: a slow start of a container, a busy machine
LEFTOVER_AFTER_S = LONGEST_RUN_S + LEFTOVER_MARGIN_S  # a younger container may belong to a live server of ANOTHER data folder: it is never touched
SECOND_SWEEP_AFTER_S = LEFTOVER_AFTER_S + 30  # `serve` looks once more this long after it starts (a container that was brand new at the start is old enough by then)
LEFTOVER_NAME = re.compile(r"^skillforge-(?:install-)?[0-9a-f]{12}\Z")  # exactly the two names made above; a person's own container called `skillforge-something` is not matched
SWEEP_CALL_TIMEOUT_S = 10  # every docker command the sweep runs
_DOCKER_TIME = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(Z|[+-]\d{2}:\d{2})\Z")  # RFC 3339, the way Docker writes a time


def _docker_time(text: str) -> datetime | None:
    """A time as Docker writes it (`Z` or an offset, up to nine digits after the second) as an instant, or None when it is not one. A time before the year 2000 is "never started": None too."""
    found = _DOCKER_TIME.match(text.strip())
    if found is None:
        return None
    try:
        offset = found.group(7)
        zone = timezone.utc if offset == "Z" else timezone(timedelta(hours=int(offset[1:3]), minutes=int(offset[4:6])) * (1 if offset[0] == "+" else -1))
        when = datetime(*(int(found.group(i)) for i in range(1, 7)), tzinfo=zone)
    except ValueError:
        return None
    return when if when.year >= 2000 else None


def sweep_leftover_containers(*, probe: Callable[[], SandboxStatus] = probe_sandbox, runner: Callable = subprocess.run) -> list[str]:
    """Kill, by name, the running containers a stopped server left: names with EXACTLY the shape of `skillforge-<12 hex>` or `skillforge-install-<12 hex>` that started more than
    `LEFTOVER_AFTER_S` seconds ago. Returns the names it killed. Never raises, and every command has a short time limit.

    It goes through the same probe and runner as a sandbox run, so with no Linux container engine it runs nothing at all (never anything on this computer). The age is worked out from the
    engine's own clock (`docker info`), because the clock of a WSL machine can be hours off after the computer slept. A time it cannot read kills nothing."""
    killed: list[str] = []
    try:
        status = probe()
        if not status.available:
            return killed

        def ask(*args: str):
            return runner([*status.prefix, *args], capture_output=True, timeout=SWEEP_CALL_TIMEOUT_S)

        listed = ask("ps", "--filter", "name=skillforge-", "--format", "{{.Names}}")  # Docker matches the name as a pattern, so it can list more than we want: the exact shape is checked here
        if listed.returncode != 0:
            return killed
        names = list(dict.fromkeys(line.strip() for line in _decode(listed.stdout).splitlines() if LEFTOVER_NAME.match(line.strip())))
        if not names:
            return killed
        inspected = ask("inspect", "--format", "{{.Name}} {{.State.StartedAt}}", *names)
        started: dict[str, datetime] = {}
        for line in _decode(inspected.stdout).splitlines():
            name, _, text = line.strip().partition(" ")
            when = _docker_time(text)
            if name.lstrip("/") in names and when is not None:  # only a name we asked about: what the engine prints is never trusted to add one
                started[name.lstrip("/")] = when
        if not started:
            return killed
        clock = ask("info", "--format", "{{.SystemTime}}")
        now = _docker_time(_decode(clock.stdout)) if clock.returncode == 0 else None
        if now is None:
            return killed
        for name in names:
            if name in started and (now - started[name]).total_seconds() > LEFTOVER_AFTER_S:
                try:
                    done = ask("kill", name)
                except (OSError, subprocess.SubprocessError):
                    continue  # this one could not be killed (the engine did not answer in time): try the next
                if done.returncode == 0:
                    killed.append(name)
    except Exception:  # noqa: BLE001 - a clean-up that must never stop a server from starting, whatever the engine or the system does
        pass
    return killed


def sweep_at_start_and_once_more(*, wait: Callable[[float], object] = time.sleep, **sweep_options) -> list[str]:
    """What `serve` runs in its background thread: the sweep at start, then, `SECOND_SWEEP_AFTER_S` seconds later, once more. A crash and a quick restart leave a runaway container that is
    still younger than `LEFTOVER_AFTER_S` at the restart, so the first look must spare it (it might be a live run of another server); without the second look it would run on until the next
    restart. By the second look every container older than `LEFTOVER_AFTER_S` is a leftover, whenever it started: a live run is killed by name long before that. Returns every name killed."""
    killed = sweep_leftover_containers(**sweep_options)
    wait(SECOND_SWEEP_AFTER_S)
    return [*killed, *sweep_leftover_containers(**sweep_options)]
