"""Install a project's packages into a cached folder so its tests can run (slice AV, docs/install-packages.md).

The install is the one step of a check that reaches the internet, so it is the most tightly specified:

* What is installed comes only from the strict readers in `deps.py` (public registries, no setup code, none of the project's own pip or npm settings), written again from what was understood.
* It runs in its own container (`sandbox/docker.py::docker_install_args`: every lock of the test box, with the network on, one writable folder, larger limits), started with the command
  `("sh", "-c", SCRIPT)` where SCRIPT is one of the two CONSTANTS below. No text of the project, a folder name, a package name or a file's content, is ever part of that string: the container
  is told what to install only through the files it is given in the read-only folder `/in`.
* pip installs wheels only (`--only-binary=:all:`, so nothing is built and no project code runs) and npm runs `npm ci --ignore-scripts` (so no package's install script runs); both install on the
  container's own scratch disk, and then our fixed copier writes the tree into the cache entry (`/out`).
* The result is a folder in the cache (`install_cache.py`) that is later mounted READ-ONLY into the no-network test box.

Every problem is a result, "could not run", with a reason in plain words; nothing here raises for a project's problem, and nothing is kept after a failure.
"""

from __future__ import annotations

import logging
import re
import secrets
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..library.remove import remove_tree
from ..sandbox import INSTALL_LIMITS, InstallRun, Mount, SandboxUnavailable, Watch
from ..sandbox.images import RUNNERS
from .check_parse import clean_output
from .deps import DepsRefused, NodeDeps, PythonDeps, read_node, read_python
from .install_cache import ENTRY_MAX_BYTES, ENTRY_MAX_FILES, Entry, InstallCache, InstallFailed, cache_key, measure
from .workspaces import Placed
from ..plain import unexpected_error

if TYPE_CHECKING:
    from .checks import CheckRunner

log = logging.getLogger(__name__)

PASSED, COULD_NOT_RUN = "passed", "could_not_run"
INSTALL_FLAGS_VERSION = "2"  # part of every cache key: change a flag below and bump this, so an entry made with the old flags is never reused. 2: pip `--quiet` and npm `--loglevel=error`
OUTPUT_SHOWN = 1000  # characters of pip's or npm's output shown when an install fails
ASSETS = Path(__file__).parent / "install_assets"

# The two constants the container is told to run. Fixed text: a test pins that no placeholder, quote, `$`, backtick or `;` is in them and that the argv is exactly ("sh", "-c", <one of these>).
# The tools are run QUIET (`--quiet`, `--loglevel=error`; errors and warnings still print): the line that says the copy finished is the last one printed, the sandbox keeps only the first 200,000
# bytes of output, and a long list of packages makes pip print more than that in progress lines alone (the independent review's I4).
PY_INSTALL_SCRIPT = (
    "python -m pip install --quiet --target /tmp/site --only-binary=:all: --no-cache-dir --no-input --disable-pip-version-check --no-compile -r /in/requirements.txt"
    " && python /tools/copy_tree.py /tmp/site /out/site"
)
NODE_INSTALL_SCRIPT = (
    "mkdir /tmp/work && cp /in/package.json /in/package-lock.json /tmp/work/ && cd /tmp/work"
    " && npm ci --ignore-scripts --no-audit --no-fund --loglevel=error --registry https://registry.npmjs.org/ --userconfig /tmp/none-user --globalconfig /tmp/none-global --cache /tmp/npm-cache"
    " && node /tools/copy_tree.js /tmp/work/node_modules /out/node_modules"
)  # two DIFFERENT nonexistent config paths: npm refuses /dev/null twice ("double-loading config")

# A project that uses workspaces (npm: slice BQ, docs/npm-workspaces.md; Yarn and pnpm: slice BR, their lockfile already turned into npm's): the whole staged skeleton (the root's and every workspace's manifest, and the lockfile) is copied to the scratch disk, npm runs
# exactly as above, and our copier copies EVERY top-level node_modules in it (`--workspaces`). A constant too: no name or folder of the project is part of it.
NODE_WS_INSTALL_SCRIPT = (
    "mkdir /tmp/work && cp -R /in/. /tmp/work/ && cd /tmp/work"
    " && npm ci --ignore-scripts --no-audit --no-fund --loglevel=error --registry https://registry.npmjs.org/ --userconfig /tmp/none-user --globalconfig /tmp/none-global --cache /tmp/npm-cache"
    " && node /tools/copy_tree.js /tmp/work /out --workspaces"
)
MOUNT_POINT_PATH_MAX = 240  # characters of the host path of an empty workspace folder in a cache entry: Windows makes a folder only up to 248 (its limit is lower for a folder than for a file), and a scoped name alone can be 203

_OFFLINE = re.compile(
    r"(?i)temporary failure in name resolution|name or service not known|network is unreachable|could not resolve host|getaddrinfo|enotfound|eai_again|econnrefused|etimedout|econnreset"
    r"|failed to establish a new connection|max retries exceeded|connection refused|connection timed out|no route to host"
)
_COPIED = re.compile(r"(?m)^COPIED (\d+) SKIPPED (\d+)$")


@dataclass(frozen=True)
class _Kind:
    image: str
    script: str
    env: Mapping[str, str]  # for the install container
    tool: str  # the copier, in install_assets/
    folder: str  # what the copier makes in /out, and what the tests are given
    target: str  # where the tests see it
    test_env: Mapping[str, str]  # what the tests are told about it


KINDS: dict[str, _Kind] = {
    "python": _Kind(
        RUNNERS["python"][0], PY_INSTALL_SCRIPT, {"PIP_CONFIG_FILE": "/dev/null", "PIP_INDEX_URL": "https://pypi.org/simple", "TMPDIR": "/tmp"}, "copy_tree.py", "site", "/deps", {"PYTHONPATH": "/deps"},
    ),
    "node": _Kind(RUNNERS["javascript"][0], NODE_INSTALL_SCRIPT, {"TMPDIR": "/tmp"}, "copy_tree.js", "node_modules", "/node_modules", {}),
}


def _kind(kind: str) -> _Kind:
    if kind not in KINDS:
        raise ValueError(f"Unknown kind of packages: {kind!r}")
    return KINDS[kind]


@dataclass(frozen=True)
class InstallPlan:
    """What an install WOULD do, worked out without a network or a container: the files that were read, how many packages, how many have an install script (never run), whether the list is
    floating, the reasons it was refused (empty when it was not) and the cache entry that already holds it (None when none does)."""

    kind: str
    files: tuple[str, ...]
    packages: int
    install_scripts: int
    floating: bool
    refused: tuple[str, ...]
    cached: Entry | None
    has_pytest: bool = False  # `pytest` is among the Python packages listed (a list that was refused, and every Node list, says False): the test command `python-pytest` is offered only then
    node_runners: tuple[tuple[str, str], ...] = ()  # (name, exact version) of each of jest and vitest among the Node packages the project lists and the lockfile holds (a refused list, and every Python list, says ()): `node-jest` and `node-vitest` are offered only then
    workspaces: int = 0  # how many workspace packages the project has (slices BQ and BR); 0 for a project without, a refused list and every Python list
    not_read: tuple[str, ...] = ()  # what a pyproject.toml lists that was NOT installed (group names, "and N more", fixed labels); a refused list and a Node list say ()


@dataclass(frozen=True)
class InstallResult:
    """`status` is "passed" or "could_not_run". When it passed, `mounts` and `env` are what the test box is given (read-only); otherwise both are empty and `detail` says why."""

    status: str
    detail: str
    mounts: tuple[Mount, ...]
    env: dict[str, str]
    info: dict[str, Any]
    workspaces: tuple[Placed, ...] = ()  # the project's workspace packages as the test box needs them (slice BQ); () for a project without


def _could_not_run(detail: str, info: dict[str, Any] | None = None) -> InstallResult:
    return InstallResult(COULD_NOT_RUN, detail, (), {}, info or {})


def _failure_text(stderr: str, stdout: str) -> str:
    """Why a non-zero exit, in plain words: whether the registry could not be reached, and the END of what pip or npm printed, cleaned and short."""
    printed = (stderr or "").strip() or (stdout or "").strip()
    reason = "The install container could not reach the package registry (is this computer online?)." if _OFFLINE.search(f"{stderr}\n{stdout}") else "The install failed."
    return f"{reason} What it printed: {clean_output(printed, OUTPUT_SHOWN)}" if printed else reason


class PackageInstaller:
    """`plan` says what would be installed and whether it is already saved; `install` makes sure it is, and says what the tests are to be given."""

    def __init__(self, cache: InstallCache, runner: CheckRunner) -> None:
        self.cache = cache
        self.runner = runner
        self._stage = cache.root.parent / f"{cache.root.name}-in"  # the inputs of an install in progress, one folder each

    # ---- reading --------------------------------------------------------------------------------------------------------------------------

    @staticmethod
    def _read(kind: str, root: Path, folder: str) -> PythonDeps | NodeDeps:
        """The project's package files, read strictly. The files are the project's: whatever a reader does not foresee is a refusal in fixed words (the log has the details), never an exception
        that ends the check or the page's preview."""
        try:
            return read_python(root, folder) if kind == "python" else read_node(root, folder)
        except DepsRefused:
            raise
        except Exception:  # noqa: BLE001 - see above
            log.exception("reading the project's package files failed unexpectedly")
            raise DepsRefused(["The package files could not be read (an unexpected error; the server's log has the details)."]) from None

    @staticmethod
    def _key(kind: str, spec: _Kind, deps: PythonDeps | NodeDeps) -> str:
        if isinstance(deps, PythonDeps):
            payload = deps.text.encode("utf-8")
        else:
            payload = deps.package_json + b"\0" + deps.lock
            for ws in deps.workspaces:  # a workspace's folder and manifest decide what npm installs for it; a project without workspaces keeps the key it always had
                payload += b"\0" + ws.path.encode("ascii") + b"\0" + str(len(ws.manifest)).encode("ascii") + b"\0" + ws.manifest
        return cache_key(kind, spec.image, INSTALL_FLAGS_VERSION, payload)

    def plan(self, kind: str, root: Path, folder: str) -> InstallPlan:
        """What an install of the packages in `folder` would do. Asks no model, uses no container and no network; a list that cannot be installed comes back with its reasons."""
        spec = _kind(kind)
        try:
            deps = self._read(kind, root, folder)
        except DepsRefused as exc:
            return InstallPlan(kind, (), 0, 0, False, exc.reasons, None)
        floating = deps.floating if isinstance(deps, PythonDeps) else False
        scripts = deps.install_scripts if isinstance(deps, NodeDeps) else 0
        cached = self.cache.find(self._key(kind, spec, deps), floating=floating)
        python = isinstance(deps, PythonDeps)
        return InstallPlan(
            kind, deps.files, deps.packages, scripts, floating, (), cached, has_pytest=python and deps.has_pytest, not_read=deps.not_read if python else (),
            node_runners=deps.runners if isinstance(deps, NodeDeps) else (), workspaces=len(deps.workspaces) if isinstance(deps, NodeDeps) else 0,
        )

    # ---- installing -----------------------------------------------------------------------------------------------------------------------

    def install(self, kind: str, root: Path, folder: str, *, allow_network: bool = True, stop: threading.Event | None = None) -> InstallResult:
        """Install the packages in `folder` unless an entry already holds them; return what the tests are given. A project's problem is a result ("could not run"), never an exception, and
        nothing is kept after one. With `allow_network` false a saved entry is still used, but when there is none nothing is made: the container (which has a network) is not started. A check
        asked for without the confirmation that package names are sent (because the packages were saved then) is run this way, so it can never send them after all if the entry was removed.

        A `stop` (slice BT) that is set ends the install container and raises `sandbox.Cancelled`, which is a `BaseException` and so passes the catch-all below on purpose: the person asked
        for the check to end, which is not "could not run". Nothing is kept (the cache removes its private folder on any exit, `_discard` removes the staging folder)."""
        spec = _kind(kind)
        try:
            deps = self._read(kind, root, folder)
        except DepsRefused as exc:
            return _could_not_run(f"These packages cannot be installed: {exc}")
        floating = deps.floating if isinstance(deps, PythonDeps) else False
        scripts = deps.install_scripts if isinstance(deps, NodeDeps) else 0
        info: dict[str, Any] = {
            "kind": kind, "packages": deps.packages, "floating": floating, "install_scripts": scripts, "files": list(deps.files), "from_cache": False,
            "not_read": list(deps.not_read) if isinstance(deps, PythonDeps) else [],
        }
        if isinstance(deps, NodeDeps) and deps.workspaces:
            info["workspaces"] = len(deps.workspaces)
        key = self._key(kind, spec, deps)
        try:
            entry = self.cache.find(key, floating=floating)
            if entry is not None:
                info["from_cache"] = True
            elif not allow_network:
                return _could_not_run(
                    "These packages are no longer saved on this computer, and installing them would send their names and versions to the package registry, which was not confirmed for this check. "
                    "Ask for the check again and confirm.", info,
                )
            else:
                entry = self.cache.make(key, floating=floating, packages=deps.packages, build=lambda out: self._build(spec, deps, out, stop))
        except InstallFailed as exc:
            return _could_not_run(str(exc), info)
        except SandboxUnavailable as exc:  # no engine, or the image is not on this machine (the message carries the pull command)
            return _could_not_run(str(exc), info)
        except OSError as exc:
            log.warning("installing packages hit a disk error", exc_info=True)  # the log has the path; the page gets only the error's number
            number = f" (error {exc.errno})" if exc.errno else ""
            return _could_not_run(f"The packages could not be saved on this computer's disk; it may be full or not writable{number}.", info)
        except Exception as exc:  # noqa: BLE001 - a bug here must not end the whole check: it is "could not run", recorded without its text and logged
            log.exception("installing packages failed unexpectedly")
            return _could_not_run(f"{unexpected_error(exc)} The server's log has the details.", info)
        mount = Mount(entry.path / spec.folder, spec.target)
        return InstallResult(PASSED, self._said(deps, entry, info["from_cache"]), (mount,), dict(spec.test_env), info, self._placed(deps, entry))

    @staticmethod
    def _placed(deps: PythonDeps | NodeDeps, entry: Entry) -> tuple[Placed, ...]:
        """The workspace packages as the test box needs them: where each one is in the project and the folder that holds the packages npm installed below it, if it has one."""
        if not isinstance(deps, NodeDeps) or not deps.workspaces:
            return ()
        prefix = f"{deps.base}/" if deps.base else ""
        placed = []
        for ws in deps.workspaces:
            nested = entry.path / "ws" / ws.path / "node_modules"
            placed.append(Placed(ws.name, f"{prefix}{ws.path}", nested if nested.is_dir() else None))
        return tuple(placed)

    @staticmethod
    def _workspace_note(deps: PythonDeps | NodeDeps) -> str:
        """What to say about a project with workspaces (npm, Yarn or pnpm): how many packages, that their packages were installed together, and that the box gets the other workspace packages from the copy."""
        if not isinstance(deps, NodeDeps) or not deps.workspaces:
            return ""
        count = len(deps.workspaces)
        return f" The project has {count} workspace package{'s' if count != 1 else ''}: their packages are installed together, and the tests are given the other workspace packages from the copy being checked."

    @staticmethod
    def _converted(deps: PythonDeps | NodeDeps) -> str:
        """What to say about a Yarn or pnpm lockfile (slice BP): that it was turned into an npm one, and what Yarn's file cannot tell. Nothing for an npm project or for Python."""
        if not isinstance(deps, NodeDeps) or deps.manager == "npm":
            return ""
        lock = deps.files[-1].rsplit("/", 1)[-1]
        said = f" {lock} was turned into an npm lockfile by this program first."
        if deps.manager == "yarn":
            said += " Yarn's file does not say which packages have an install script or which systems a package is for, so install scripts are not counted, and packages for other systems are left out of the saved copy."
        return said

    @staticmethod
    def _said(deps: PythonDeps | NodeDeps, entry: Entry, from_cache: bool) -> str:
        files = ", ".join(deps.files)
        left_out = f" Left out of the install: {', '.join(deps.not_read)}." if isinstance(deps, PythonDeps) and deps.not_read else ""  # said in the result too, not only in the preview
        converted = PackageInstaller._converted(deps) + PackageInstaller._workspace_note(deps)
        if from_cache:
            return f"Used the saved install of these {deps.packages} packages (made {entry.installed_at[:10]}), from {files}.{left_out}{converted}"
        if isinstance(deps, NodeDeps):
            skipped = f" {deps.install_scripts} of them have an install script, which was not run." if deps.install_scripts else ""
            return f"Installed {deps.packages} packages from {files} with npm ci --ignore-scripts, so no package's setup code ran.{skipped}{converted}"
        return f"Installed {deps.packages} packages from {files}, wheels only, so no setup code ran.{left_out}"

    def _build(self, spec: _Kind, deps: PythonDeps | NodeDeps, out: Path, stop: threading.Event | None = None) -> None:
        """Fill `out` (the cache's private folder, mounted writable as /out): stage the inputs and our copier, run the install container, check how it ended."""
        if isinstance(deps, NodeDeps):
            for ws in deps.workspaces:  # the host makes an empty folder with each name once the install is done: a path the disk cannot hold is found now, not after minutes of npm
                if len(str(out / spec.folder / ws.name)) > MOUNT_POINT_PATH_MAX:
                    raise InstallFailed("A workspace package's name makes a folder path that is too long for this computer's disk, so the packages were not installed.")
        stage = self._stage / secrets.token_hex(8)
        try:
            inputs, tools = stage / "in", stage / "tools"
            inputs.mkdir(parents=True)
            tools.mkdir()
            if isinstance(deps, PythonDeps):
                (inputs / "requirements.txt").write_bytes(deps.text.encode("utf-8"))
            else:
                (inputs / "package.json").write_bytes(deps.package_json)
                (inputs / "package-lock.json").write_bytes(deps.lock)
                for ws in deps.workspaces:  # each workspace's manifest where npm looks for it; `ws.path` is plain names (workspaces.expand), never `..`
                    (inputs / ws.path).mkdir(parents=True, exist_ok=True)
                    (inputs / ws.path / "package.json").write_bytes(ws.manifest)
            (tools / spec.tool).write_bytes((ASSETS / spec.tool).read_bytes())
            mounts = (Mount(inputs, "/in"), Mount(tools, "/tools"), Mount(out, "/out", writable=True))
            watch = Watch(lambda: measure(out), ENTRY_MAX_BYTES, ENTRY_MAX_FILES, stop=stop)
            script = NODE_WS_INSTALL_SCRIPT if isinstance(deps, NodeDeps) and deps.workspaces else spec.script
            run = self.runner.install(spec.image, mounts, ("sh", "-c", script), INSTALL_LIMITS, workdir="/tmp", env=dict(spec.env), watch=watch)
        finally:
            self._discard(stage)
        self._check(run, spec, out)
        if isinstance(deps, NodeDeps):
            for ws in deps.workspaces:  # an empty folder where npm made a link: the test box mounts the workspace package itself over it (a mount needs the folder to exist)
                try:
                    (out / spec.folder / ws.name).mkdir(parents=True, exist_ok=True)
                except OSError:  # the cause is the disk or the path, not the packages: say that, in words (the real error holds a path made of names the project chose)
                    log.warning("the empty folder for a workspace package could not be made", exc_info=True)
                    raise InstallFailed("An empty folder for a workspace package could not be made on this computer's disk (a path it cannot hold, or a disk problem), so nothing is kept.") from None

    @staticmethod
    def _check(run: InstallRun, spec: _Kind, out: Path) -> None:
        result = run.result
        if run.killed_for == "size":
            raise InstallFailed(f"The installed packages grew larger than {ENTRY_MAX_BYTES // 1_000_000} MB, so the install was stopped.")
        if run.killed_for == "files":
            raise InstallFailed(f"The install made more than {ENTRY_MAX_FILES:,} files, so it was stopped.")
        if result.timed_out:
            raise InstallFailed(f"The install took longer than {INSTALL_LIMITS.timeout_s} seconds, so it was stopped.")
        if result.exit_code != 0:
            raise InstallFailed(_failure_text(result.stderr, result.stdout))
        if not _COPIED.search(result.stdout) or not (out / spec.folder).is_dir():
            if result.truncated:  # the line is the last one printed, so a cut loses exactly it: say that, not that the copy did not finish
                raise InstallFailed(
                    f"The install printed more than {INSTALL_LIMITS.max_output_bytes:,} bytes, so the line that says the packages were copied was cut off, and none are kept."
                )
            raise InstallFailed("The install did not finish copying the packages, so none are kept.")

    # ---- leftovers ------------------------------------------------------------------------------------------------------------------------

    def _discard(self, path: Path) -> None:
        try:
            remove_tree(path, self._stage, allow_inner_links=True)
        except Exception:  # noqa: BLE001 - what will not go is left for `sweep` at the next start
            log.warning("an install staging folder could not be removed: %s", path.name, exc_info=True)

    def sweep(self) -> int:
        """Remove what an earlier server left: the cache's private folders and entries that are not whole, and staging folders. Called once at start. Returns how many were removed."""
        removed = self.cache.sweep()
        try:
            leftovers = list(self._stage.iterdir())
        except OSError:
            return removed
        for entry in leftovers:
            try:
                if remove_tree(entry, self._stage, allow_inner_links=True):
                    removed += 1
            except Exception:  # noqa: BLE001 - a link, or something that will not go: left alone, and the next start tries again
                log.warning("an install staging folder could not be removed: %s", entry.name, exc_info=True)
        return removed
