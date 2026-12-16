"""Check a run's proposed change on a throwaway copy of the project (slice AU, docs/check-the-change.md).

Four checks, in this order, each reported as passed, failed or could not run (with the reason):

1. **same files**: every file a proposal was made from is still as it was (else the patch is stale and nothing else is run);
2. **the patch applies**: `git apply --check` of the downloadable patch against the unchanged copy;
3. **compiles**: each changed Python and JavaScript file passes a syntax check in the sandbox;
4. **tests, before and after**: a test command from a fixed list is run on the unchanged copy and on the changed one, in the sandbox, and the two are compared.

Since slice AV (docs/install-packages.md) a fifth row can sit between the first and the second: **the project's packages**, installed by `conductor/install.py` from the project's own lists, with
no setup code run, and given to the tests read-only. It is a precondition like the first row, never a finding: a run in which only the install worked is still "not run".

Code decides every verdict. "Could not run" is never counted as a pass; the check of the files being unchanged is a precondition and never counts as finding nothing; the sentence for each outcome
never says the change works, is safe or is right. The person's folder is only read, the sandbox's isolation flags are not touched (`sandbox/docker.py` builds the command), and the copy is removed
in a `finally`.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from ..library.remove import remove_tree
from ..sandbox import Cancelled, DockerRunner, ImageNotPulled, InstallRun, Limits, Mount, RunResult, SandboxStatus, SandboxUnavailable, Watch, probe_sandbox, run_install
from ..sandbox.docker import SAFE_SEGMENT, bounded_run
from ..sandbox.images import RUNNERS
from .actions import FILE_MAX_BYTES, Proposal, Refused, patch_text, plain_relative
from .check_copy import SELECT_CHARS, SELECT_MAX, Selection, left_out_of_the_copy, make_copy, select_tests, stale_files, write_proposals
from .check_parse import SuiteResult, clean_output, missing_module, parse_jest_json, parse_pytest, parse_tap, parse_unittest, says_no_tests
from .deps import edits_dependencies
from .workspaces import mounts_for

if TYPE_CHECKING:
    from .install import InstallResult

log = logging.getLogger(__name__)

PASSED, FAILED, COULD_NOT_RUN = "passed", "failed", "could_not_run"
STALE, PATCH_FAILS, SYNTAX_ERRORS, TESTS_REGRESSED, NOTHING_FOUND, NOT_RUN = "stale", "patch_fails", "syntax_errors", "tests_regressed", "nothing_found", "not_run"
OUTCOMES = (STALE, PATCH_FAILS, SYNTAX_ERRORS, TESTS_REGRESSED, NOTHING_FOUND, NOT_RUN)  # worst first

TITLES = {
    "same_files": "The files are still as the run read them",
    "packages": "The project's packages",
    "patch_applies": "The patch applies cleanly (git apply --check)",
    "compiles": "The changed files compile",
    "tests": "Tests, before and after the change",
}
FINDING_CHECKS = ("patch_applies", "compiles", "tests")  # the checks whose passing counts as "nothing found" (the first one, and the packages, are preconditions, not findings)

# 900,000 bytes of output hold the JSON report of about 2,000 tests (measured: about 400 bytes a test) and stay under what `bounded_run` keeps (1,000,000), which is how a longer one is seen to be cut.
TEST_LIMITS = Limits(timeout_s=120, memory="512m", max_output_bytes=900_000)  # tests are heavier than a script; the safety is in the flags, which are not changed
COMPILE_LIMITS = Limits()
GIT_TIMEOUT_S = 30
CHECK_DEADLINE_S = 480  # no sandbox call STARTS after this many seconds; the longest one that did start (120 s) and git (30 s, twice) can still end after it: about ten minutes at most
SCOPES = ("all", "changed")  # which test files a check runs (slice CB, docs/check-this-repo.md): every one in the folder, or only the ones named for the changed files
SELECTION_SHOWN = 20  # how many names of test files the report lists
PY_IMAGE = RUNNERS["python"][0]
NODE_IMAGE = RUNNERS["javascript"][0]
_PY_COMPILE = "import sys; compile(open(sys.argv[1], 'rb').read(), sys.argv[1], 'exec')"  # reads the file and compiles it, writes nothing (the copy is mounted read-only)


@dataclass(frozen=True)
class SuiteCommand:
    id: str
    label: str
    image: str
    argv: tuple[str, ...]
    parse: Callable[[str], SuiteResult]
    no_tests: str  # what to say when it finds nothing to run
    kind: str  # which packages it needs installed: "python" or "node"
    # True when the command prints a JSON report as the last line of STANDARD OUTPUT (slice BO: jest and vitest). `parse` is then given standard output only, so a line a test wrote to standard error
    # can never be taken for the report; what a report cannot say is read from standard error by `_run_suite`; and the output shown to a person is standard error (the runner's own human report) when
    # there is any, because the JSON is for programs.
    json_report: bool = False
    # What goes between the command and the names of test files when the check runs only some of them (slice CB): `()` for a command that takes the names as they are, `("--runTestsByPath",)` for
    # jest, whose words are patterns unless told otherwise. `None` for a command that takes no names, so a selection cannot be made for it (unittest discovers, `node --test` takes its own).
    file_args: tuple[str, ...] | None = None
    # True for vitest, which reads every name it is given as a FILTER on a path (a file is kept when its path CONTAINS a name), not as a path. A name then also picks the files beside it whose paths
    # contain it, so a run must be given the same names before and after the change (the final review of slice CB): see `run_checks`.
    names_are_filters: bool = False


# vitest's report goes to a file on the box's own scratch disk and is then printed (slice CB). Measured in the real box (docs/check-this-repo.md): vitest 5 given no file creates `.vitest/json` inside
# the project, which is read-only there, so it crashed with `ENOENT` and printed no report; given `--outputFile` it ran (3.2.4 and 4.1.12 too, by the live tests). The file is printed last, so the report
# is still the last line of standard output; vitest's own exit code is kept; `"$@"` is the names of the test files, handed over as they are and never read by the shell as anything else.
VITEST_REPORT = "/tmp/skillforge-vitest.json"
VITEST_SCRIPT = (
    "node /node_modules/vitest/vitest.mjs run --reporter=json "
    f"--outputFile={VITEST_REPORT} --no-color --no-file-parallelism --coverage.enabled=false --configLoader=runner \"$@\"; "
    f"code=$?; cat {VITEST_REPORT} 2>/dev/null; exit $code"
)

SUITES: dict[str, SuiteCommand] = {
    "python-unittest": SuiteCommand(
        "python-unittest", "Python unittest (python -m unittest discover)", PY_IMAGE, ("python", "-m", "unittest", "discover"), parse_unittest,
        "unittest found no tests. It finds only unittest-style tests in importable folders; tests written for pytest need pytest, which has to be among the project's own packages.", "python",
    ),
    # No cache folder (the copy is read-only), no colour, failures and errors listed by name at the end, and none of the project's own options: an option for a plugin that is not installed
    # would stop the whole run, and a project's `addopts` is text a project chose.
    "python-pytest": SuiteCommand(
        "python-pytest", "Python pytest (python -m pytest)", PY_IMAGE, ("python", "-m", "pytest", "-p", "no:cacheprovider", "--color=no", "-rfE", "-o", "addopts="), parse_pytest,
        "pytest found no tests.", "python", file_args=(),
    ),
    "node-test": SuiteCommand(
        "node-test", "Node's test runner (node --test)", NODE_IMAGE, ("node", "--test", "--test-reporter=tap"), parse_tap, "Node's test runner found no tests.", "node",
    ),
    # jest and vitest (slice BO, docs/js-test-runners.md). Started by their real files, because the packages are mounted from a cache copy that holds no links (`node_modules/.bin/jest` is one). The
    # arguments were settled by running them in the locked box: no snapshot is written (`--ci`), one process (`--runInBand`; the box has 512 MB), no watchman, no coverage (a project's config may turn
    # it on and it writes a folder), and `--forceExit` so a test that leaves a handle open does not hold the run, and the report with it, until the time limit.
    "node-jest": SuiteCommand(
        "node-jest", "jest (jest --ci --json)", NODE_IMAGE,
        ("node", "/node_modules/jest/bin/jest.js", "--ci", "--json", "--runInBand", "--watchman=false", "--coverage=false", "--forceExit"),
        parse_jest_json, "jest found no tests.", "node", json_report=True, file_args=("--runTestsByPath",),
    ),
    "node-vitest": SuiteCommand(
        "node-vitest", "vitest (vitest run --reporter=json)", NODE_IMAGE, ("sh", "-c", VITEST_SCRIPT, "sh"),
        parse_jest_json, "vitest found no tests.", "node", json_report=True, file_args=(), names_are_filters=True,
    ),
}
TEST_CHOICES = ("none", *SUITES)
TEST_LABELS = {"none": "Do not run tests", **{k: v.label for k, v in SUITES.items()}}

RUNNER_PACKAGE = {"node-jest": "jest", "node-vitest": "vitest"}  # the package each of these commands needs among the project's OWN packages: the check never adds one the project did not list
VITEST_FIRST = (3, 1)  # the first vitest that accepts `--configLoader=runner`, without which vite writes a file next to node_modules, which is read-only in the box (3.0.9 and 2.x refuse the option)
VITEST_NEXT_MAJOR = 6  # the newest vitest this check was tried with is 5.1 (slice CB); from 6 on it is refused as untried, not known to fail
_VERSION_START = re.compile(r"(\d+)\.(\d+)")


def runner_problem(command: str, runners: tuple[tuple[str, str], ...]) -> str:
    """Why the version of this command's runner that the project locks cannot be run in the test box, in a sentence, or `""` when it can (or when the command has no such rule). Only `node-vitest`
    has one: 3.1 up to 5.x. Only 3.2.4, 4.1.12 and 5.1.1 were run in the real box; the rest of the window is not tried (see docs/js-test-runners.md). jest has none: it was measured at 29.7 and 30.5, and any other version whose report cannot be read ends as
    "could not run", which is never a pass. `runners` is `InstallPlan.node_runners`: (name, exact version) pairs a reader has already checked, so a version that is not digits and dots is
    refused here and not guessed at. A runner missing from the list is the caller's to report (it is "not among the project's packages"), not a version problem."""
    if command != "node-vitest":
        return ""
    version = dict(runners).get("vitest")
    if version is None:
        return ""
    found = _VERSION_START.match(version)
    if found is None:
        return "The version of vitest could not be read."
    major, minor = int(found.group(1)), int(found.group(2))
    if (major, minor) < VITEST_FIRST:
        return f"vitest {version} is older than {VITEST_FIRST[0]}.{VITEST_FIRST[1]}, the first version that can start in the read-only test box (it needs the option --configLoader=runner)."
    if major >= VITEST_NEXT_MAJOR:
        return f"vitest {version} is newer than {VITEST_NEXT_MAJOR - 1}.x, the newest version this check was tried with, so it is not run here."
    return ""


# ---- the sandbox -----------------------------------------------------------------------------------------------------------------------------


class CheckRunner(Protocol):
    """What a check needs of a sandbox: whether there is one, to run one command in it on a folder mounted read-only (with, when given, more read-only folders, environment variables and a
    sub-folder to start in), and to run the INSTALL container (slice AV: the one step with a network). It raises `SandboxUnavailable` (or `ImageNotPulled`) when it cannot. With a `cancel` event
    (slice BT) a stop ends the command in progress and raises `Cancelled`; it is passed only when there is one, so a runner written before it existed keeps working."""

    def status(self) -> tuple[bool, str]: ...

    def __call__(
        self, image: str, folder: Path, argv: list[str], limits: Limits, *, mounts: Sequence[Mount] = (), env: Mapping[str, str] | None = None, workdir: str = "",
        cancel: threading.Event | None = None,
    ) -> RunResult: ...

    def install(
        self, image: str, mounts: Sequence[Mount], argv: Sequence[str], limits: Limits, *, workdir: str, env: Mapping[str, str], watch: Watch | None,
    ) -> InstallRun: ...


class SandboxCheckRunner:
    """The real thing: one command in the locked container (`sandbox/docker.py` builds the command: no network, read-only, no capabilities, non-root). Never on the host. A good probe is
    remembered; a failed one is asked again next time, because Docker may be started while the server runs."""

    def __init__(self, probe: Callable[[], SandboxStatus] = probe_sandbox, execute: Callable = bounded_run) -> None:  # bounded: a test that floods its output cannot grow this process
        self._probe = probe
        self._execute = execute
        self._status: SandboxStatus | None = None

    def _current(self) -> SandboxStatus:
        if self._status is None or not self._status.available:
            self._status = self._probe()
        return self._status

    def status(self) -> tuple[bool, str]:
        current = self._current()
        return current.available, current.reason

    def __call__(
        self, image: str, folder: Path, argv: list[str], limits: Limits, *, mounts: Sequence[Mount] = (), env: Mapping[str, str] | None = None, workdir: str = "",
        cancel: threading.Event | None = None,
    ) -> RunResult:
        status = self._current()
        if not status.available:
            raise SandboxUnavailable(f"Not run. {status.reason}")
        box = DockerRunner(image, limits, probe=lambda: status, runner=self._execute)
        try:
            result = box.run(folder, argv, mounts=mounts, env=env, workdir=workdir, cancel=cancel)  # `DockerRunner.run` hands it on only when it is not None
        except OSError as exc:  # docker went away between the probe and the run
            raise SandboxUnavailable("Not run. The sandbox could not be started.") from exc
        if result.exit_code == 125 and "Unable to find image" in result.stderr:
            raise ImageNotPulled(image, f"{' '.join(status.prefix)} pull {image}")
        return result

    def install(
        self, image: str, mounts: Sequence[Mount], argv: Sequence[str], limits: Limits, *, workdir: str, env: Mapping[str, str], watch: Watch | None,
    ) -> InstallRun:
        """The install container (`sandbox/docker.py::run_install`): network on, one writable folder, watched while it runs. Like the test box it never runs without a Linux engine."""
        status = self._current()
        if not status.available:
            raise SandboxUnavailable(f"Not run. {status.reason}")
        try:
            run = run_install(image, mounts, argv, limits, workdir=workdir, env=env, watch=watch, probe=lambda: status, runner=self._execute)
        except OSError as exc:  # docker went away between the probe and the run
            raise SandboxUnavailable("Not run. The sandbox could not be started.") from exc
        if run.result.exit_code == 125 and "Unable to find image" in run.result.stderr:
            raise ImageNotPulled(image, f"{' '.join(status.prefix)} pull {image}")
        return run


# ---- the report ------------------------------------------------------------------------------------------------------------------------------


@dataclass
class CheckResult:
    id: str
    title: str
    status: str
    detail: str = ""
    output: str = ""  # a project's own text, cleaned and clipped, shown as plain text
    # True when the sandbox kept only the START of what the command printed (`RunResult.truncated`) and `output` is made from that: the real end of what it printed, where a runner lists its
    # failures, is then missing from the box, and `clean_output` keeping "the last 4,000 characters" of it is the last of what was KEPT, not of what was printed (slice BD). It is about the output
    # this item SHOWS: false for an item with no output and for one whose output did not come from the sandbox (git's own text).
    output_cut: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "status": self.status, "detail": self.detail, "output": self.output, "output_cut": self.output_cut}


@dataclass
class CheckReport:
    outcome: str
    checks: list[CheckResult]
    tests: dict[str, Any]  # {"command", "before", "after", "newly_failing", "compared_by"}
    copy: dict[str, Any]  # {"files", "bytes", "skipped"}
    did_not_run: list[str]

    def as_dict(self) -> dict[str, Any]:
        return {"outcome": self.outcome, "checks": [c.as_dict() for c in self.checks], "tests": self.tests, "copy": self.copy, "did_not_run": self.did_not_run}


def verdict_of(results: Sequence[CheckResult]) -> str:
    """The worst thing found, by code. `nothing_found` needs at least one real check to have passed (the patch, the compile or the tests); the check that the files are unchanged is only a
    precondition, so a run in which nothing else could run is `not_run`."""
    got = {r.id: r.status for r in results}
    if got.get("same_files") == FAILED:
        return STALE
    if got.get("patch_applies") == FAILED:
        return PATCH_FAILS
    if got.get("compiles") == FAILED:
        return SYNTAX_ERRORS
    if got.get("tests") == FAILED:
        return TESTS_REGRESSED
    return NOTHING_FOUND if any(got.get(i) == PASSED for i in FINDING_CHECKS) else NOT_RUN


_SENTENCE = {
    STALE: "A file the change is made from is not as the run read it, so the proposed change was not checked.",  # edited since, gone, or left out of the copy: the detail says which
    PATCH_FAILS: "The patch does not apply cleanly to a copy of the project.",
    SYNTAX_ERRORS: "A changed file does not compile.",
    TESTS_REGRESSED: "Tests that did not fail before the change fail after it.",
    NOTHING_FOUND: "No problem found by the checks that ran. That is evidence, not proof: the change may still be wrong.",
    NOT_RUN: "None of the checks could run, so nothing is known about this change.",
}


def headline(outcome: str, did_not_run: Sequence[str]) -> str:
    """One sentence for the outcome, then everything that did not run. It never says the change works, is safe or is right."""
    text = _SENTENCE[outcome]
    return f"{text} Did not run: {'; '.join(did_not_run)}." if did_not_run else text


# ---- the four checks -------------------------------------------------------------------------------------------------------------------------


def _find_git() -> str | None:
    return shutil.which("git")


def _listed(paths: Sequence[str]) -> str:
    return ", ".join(paths[:10]) + (f" and {len(paths) - 10} more" if len(paths) > 10 else "")


def _same_files(stale: Sequence[str], left_out: Sequence[str] = ()) -> CheckResult:
    """`left_out` are the stale paths that are in the project but were not copied: a copy cannot be made from them, which is not the same as the person having changed them."""
    if not stale:
        return CheckResult("same_files", TITLES["same_files"], PASSED, "Every file the proposals were made from is as the run read it.")
    changed = [path for path in stale if path not in left_out]
    parts: list[str] = []
    if left_out:
        parts.append(
            f"These files are not in the copy: {_listed(list(left_out))}. A copy leaves out files with a second name on disk, files over {FILE_MAX_BYTES:,} bytes and files it could not read, "
            "so a change to them cannot be checked."
        )
    if changed:
        parts.append(
            f"These files are not as the run read them: {_listed(changed)}. They changed since, or the run is from before runs kept what they proposed, so the proposed change was not checked."
        )
    return CheckResult("same_files", TITLES["same_files"], FAILED, " ".join(parts))


def _not_tried(why: str) -> list[CheckResult]:
    return [CheckResult(i, TITLES[i], COULD_NOT_RUN, why) for i in ("patch_applies", "compiles", "tests")]


def _git_base_env(home: Path) -> dict[str, str]:
    """What git is run with: none of its own variables from this process, and none of anybody's settings (the system's, the person's, a `HOME` or `XDG_CONFIG_HOME` file): a setting can name a
    "filter", which is a shell command git runs on each file it reads."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
        HOME=str(home), USERPROFILE=str(home), XDG_CONFIG_HOME=str(home),
    )
    return env


def _git_env(folder: Path, repository: Path) -> dict[str, str]:
    """The environment `git apply` runs in. It is given an EMPTY repository of its own (`repository`, away from the copy), with the copy as the work tree, so it never goes looking: a project's
    own files can be laid out like a repository (a `HEAD`, a `config`, `objects/`), and git would take the copy for one and read the project's `config`, where a filter is a command the host
    would run (the independent review's Critical finding). It may not look above the copy's folder either, so it can never find somebody's repository and apply a patch to the wrong tree."""
    env = _git_base_env(repository.parent)
    env.update(GIT_DIR=str(repository), GIT_WORK_TREE=str(folder), GIT_CEILING_DIRECTORIES=str(folder.parent))
    return env


def _patch_check(copy_root: Path, proposals: Sequence[Proposal]) -> CheckResult:
    git = _find_git()
    title = TITLES["patch_applies"]
    if git is None:
        return CheckResult("patch_applies", title, COULD_NOT_RUN, "git was not found on this computer, so the patch could not be tried.")
    with tempfile.TemporaryDirectory(prefix="skillforge-git-", ignore_cleanup_errors=True) as scratch:
        try:
            made = subprocess.run([git, "init", "--quiet", "--template=", scratch], env=_git_base_env(Path(scratch)), capture_output=True, timeout=GIT_TIMEOUT_S)
            if made.returncode != 0:
                return CheckResult("patch_applies", title, COULD_NOT_RUN, "git could not make the empty repository it is run in, so the patch could not be tried.")
            done = subprocess.run(
                [git, "apply", "--check", "-"], input=patch_text(proposals).encode("utf-8"), cwd=copy_root, env=_git_env(copy_root, Path(scratch) / ".git"), capture_output=True, timeout=GIT_TIMEOUT_S,
            )
        except (OSError, subprocess.TimeoutExpired):
            return CheckResult("patch_applies", title, COULD_NOT_RUN, "git did not answer, so the patch could not be tried.")
    if done.returncode == 0:
        return CheckResult("patch_applies", title, PASSED, "git says the patch applies cleanly to the unchanged copy.")
    return CheckResult("patch_applies", title, FAILED, "git could not apply the patch to the unchanged copy.", clean_output(done.stderr.decode("utf-8", "replace")))


def _compile_command(path: str) -> tuple[str, list[str]] | None:
    low = path.lower()
    if low.endswith(".py"):
        return PY_IMAGE, ["python", "-c", _PY_COMPILE, path]
    if low.endswith((".js", ".mjs", ".cjs")):
        return NODE_IMAGE, ["node", "--check", "./" + path]  # "./": a name that starts with "-" must not be read as an option
    return None


def _names(paths: Sequence[str], limit: int = 10) -> str:
    return ", ".join(paths[:limit]) + (f" and {len(paths) - limit} more" if len(paths) > limit else "")


def _compile_check(runner: CheckRunner, copy_root: Path, proposals: Sequence[Proposal]) -> CheckResult:
    title = TITLES["compiles"]
    good: list[str] = []
    bad: list[str] = []
    slow: list[str] = []
    unchecked: list[str] = []
    outputs: list[str] = []
    cut = False  # the sandbox kept only the start of a complaint that is SHOWN (only a failing file's is)
    for path in sorted(p.path for p in proposals):
        command = _compile_command(path)
        if command is None:
            unchecked.append(path)
            continue
        image, argv = command
        try:
            result = runner(image, copy_root, argv, COMPILE_LIMITS)
        except SandboxUnavailable as exc:
            return CheckResult("compiles", title, COULD_NOT_RUN, str(exc))
        if result.timed_out:
            slow.append(path)
        elif result.exit_code == 0:
            good.append(path)
        else:
            bad.append(path)
            outputs.append(f"{path}\n{result.stderr or result.stdout}")
            cut = cut or result.truncated
    note = (f" No checker for this kind of file: {_names(unchecked)}." if unchecked else "") + (f" Ran out of time on: {_names(slow)}." if slow else "")
    output = clean_output("\n\n".join(outputs))
    if bad:
        return CheckResult("compiles", title, FAILED, f"These changed files do not compile: {_names(bad)}.{note}", output, output_cut=cut)
    if good:
        return CheckResult("compiles", title, PASSED, f"{len(good)} changed file{'s' if len(good) != 1 else ''} compile.{note}")
    return CheckResult("compiles", title, COULD_NOT_RUN, note.strip() or "There was no changed file to check.")


@dataclass(frozen=True)
class _Ran:
    exit_code: int | None
    timed_out: bool
    truncated: bool  # the sandbox kept only the START of what was printed, so a failure listed at the end may be missing
    suite: SuiteResult
    output: str  # cleaned and clipped

    def summary(self) -> dict[str, Any]:
        return {
            "exit_code": self.exit_code, "timed_out": self.timed_out, "truncated": self.truncated, "ran": self.suite.ran, "failed": list(self.suite.failed), "parsed": self.suite.parsed,
        }


@dataclass(frozen=True)
class _Where:
    """What the test command is given beyond the copy (slice AV): the installed packages (read-only folders and the variables that point at them) and the folder it starts in. All empty means the
    call is made exactly as it was before there was an install, and `_Deadline` then passes none of them on."""

    mounts: tuple[Mount, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict)
    workdir: str = ""


def _argv(suite: SuiteCommand, files: Sequence[str]) -> list[str]:
    """The command, and with `files` (slice CB) the names of the test files it is to run, after whatever its runner wants before them. The names were checked to be plain by `select_tests`."""
    if not files:
        return list(suite.argv)
    if suite.file_args is None:
        raise ValueError(f"{suite.id} takes no file names.")
    return [*suite.argv, *suite.file_args, *files]


def _run_suite(runner: CheckRunner, suite: SuiteCommand, folder: Path, where: _Where | None = None, files: Sequence[str] = ()) -> tuple[_Ran | None, str]:
    """One run of the test command: what it said, or why it could not be asked. With `files`, only those test files (as paths from the folder the tests start in)."""
    where = where or _Where()
    try:
        result = runner(suite.image, folder, _argv(suite, files), TEST_LIMITS, mounts=where.mounts, env=where.env, workdir=where.workdir)
    except SandboxUnavailable as exc:
        return None, str(exc)
    if suite.json_report:
        read = suite.parse(result.stdout)  # the report is the last line of standard output: nothing on standard error is ever taken for it
        if not read.parsed:
            # What there is no report to say (measured in the box): jest prints NO report when it finds no tests, only a line on standard error, and a config that cannot load prints its
            # complaint there too. Only when there is no report: when there is one, a module is named by the failed file's own message, not by any line a test printed.
            if says_no_tests(result.stderr):
                read = replace(read, no_tests=True)
            if not read.missing_module:
                read = replace(read, missing_module=missing_module(result.stderr))
        text = result.stderr if result.stderr.strip() else result.stdout  # the runner's human report if it printed one, else all there is
    else:
        text = f"{result.stdout}\n{result.stderr}"  # unittest writes to standard error and node to standard output
        read = suite.parse(text)
    return _Ran(result.exit_code, result.timed_out, result.truncated, read, clean_output(text)), ""


def _baseline_problem(run: _Ran, suite: SuiteCommand, installed: bool = False) -> str:
    """Why the run on the UNCHANGED copy cannot be compared with anything ("" when it can). A project whose packages are missing must never look like one whose tests failed. `installed` says the
    project's own packages were installed first, so the reasons a module can still be missing are named (none of them is guessed to be the one)."""
    if run.timed_out:
        return f"The tests ran out of time ({TEST_LIMITS.timeout_s} seconds) before the change."
    if run.suite.missing_module and run.exit_code != 0:  # a run that passed imported everything it needed, whatever it printed
        if installed:
            return (
                f"The tests need a package that is not there ({run.suite.missing_module}), even after the project's own list was installed. The usual reasons: it comes from a private package index, "
                "it needs compiling or another setup step, which this install does not run, or the project does not list it."
            )
        return f"The tests need a package that is not installed in the sandbox ({run.suite.missing_module}). This check was run without installing the project's packages."
    if run.suite.no_tests:
        return suite.no_tests
    if run.suite.parsed and run.suite.ran == 0 and run.exit_code != 0:
        # The runner's own report, and not one test in it (the independent review of slice CB): a test file that cannot even start (a jsdom component test in the box, a syntax error) is a failed
        # FILE, not a failed test. The run after the change would fail the same way, "it failed before it too" would call that a pass, and nothing would have been tested at all.
        listed = f": {_names(run.suite.failed)}" if run.suite.failed else ""
        return f"No test ran before the change (exit code {run.exit_code}){listed}, so there is nothing to compare the run after it with."
    if run.exit_code != 0 and not run.suite.parsed:
        if run.truncated and suite.json_report:  # the report is the LAST thing jest and vitest print to standard output, and the sandbox keeps the START of it
            return (
                f"The output was longer than the {TEST_LIMITS.max_output_bytes:,} bytes the sandbox keeps, so the end of it, where the runner prints its report, was cut off and could not be read "
                f"(exit code {run.exit_code})."
            )
        return f"The output was not the test runner's own (exit code {run.exit_code}), so it could not be read."
    if _silent_success(run):
        return _SILENT_SUCCESS
    return ""


_SILENT_SUCCESS = "The run exited with code 0 but printed nothing of the test runner's own, so nothing shows that a test ran."


def _silent_success(run: _Ran) -> bool:
    """Exit code 0 with none of the runner's own lines (slice BB task 3, from slice AU's review). The command is ours, so this only happens when the project's code ends the process itself (an
    `os._exit(0)` at import), and "passed" would be said about no test at all. Not when the output was cut: the sandbox keeps the START, a runner's count comes at the END, and a chatty project
    that really passed must stay a pass."""
    return run.exit_code == 0 and not run.suite.parsed and not run.truncated  # a run that timed out has no exit code, so it is never this


def _info(suite: SuiteCommand | None, before: _Ran | None = None, after: _Ran | None = None, newly: Sequence[str] = (), by: str = "") -> dict[str, Any]:
    return {
        "command": suite.label if suite else None, "before": before.summary() if before else None, "after": after.summary() if after else None, "newly_failing": list(newly), "compared_by": by,
    }


def _files(count: int) -> str:
    return f"{count} test file{'s' if count != 1 else ''}"


def selection_info(selection: Selection) -> dict[str, Any]:
    """What the report says about a selection: counts, and the first names (names only, never a claim that these tests cover anything)."""
    return {
        "named": list(selection.files[:SELECTION_SHOWN]), "ran": len(selection.files) + selection.pulled, "of": selection.total, "new": len(selection.new), "outside": selection.outside,
        "cut": selection.cut, "unplain": selection.unplain, "unnamed": list(selection.unnamed[:SELECTION_SHOWN]),
        **({"pulled": selection.pulled} if selection.pulled else {}),  # only said when it happened: the report keeps the shape it had
    }


def _unplain_note(count: int) -> str:
    return (
        f"{_files(count)} named for the changed files {'has' if count == 1 else 'have'} a name the check does not pass on (it passes on only letters, digits, underscores, dashes and dots, "
        "with a slash between folders, and no name may start with a dash or a dot)."
    )


def _nothing_named(selection: Selection, installing: bool) -> str:
    """The sentence for a selection with no test file that exists to run before the change. Nothing is run, so nothing is installed either: an install sends package names to a registry. A file that
    IS named but whose name is not passed on is said as that, never as "no test file is named" (the independent review of slice CB)."""
    done = "no test was run and no package was installed" if installing else "no test was run"
    anyway = "To run tests anyway, choose all the tests in the folder."
    note = f" {_unplain_note(selection.unplain)}" if selection.unplain else ""
    if selection.new:
        return (
            "The only test files named for the changed files are new ones that the change makes, so nothing could run before the change and there is nothing to compare with: "
            f"{done}.{note} {anyway}"
        )
    if selection.unplain:
        return f"{_unplain_note(selection.unplain)} So {done}. {anyway}"
    return f"No test file is named for the changed files, so {done}. {anyway}"


def _partial_run(results: Sequence[CheckResult], info: Mapping[str, Any]) -> str:
    """"" or the sentence that says the tests that passed or failed were only SOME of the test files. A run that "could not run" has its own reason, and a selection that is every test file needs no
    sentence. This is the line that reaches the headline, so a pass on a part is never read as a pass on the whole."""
    selection = info.get("selection")
    tests = next((r for r in results if r.id == "tests"), None)
    if not selection or tests is None or tests.status == COULD_NOT_RUN:
        return ""
    parts: list[str] = []
    ran, of = selection["ran"], selection["of"]
    if ran < of:
        left = of - ran
        parts.append(f"only {ran} of {of} test files ran, the ones named for the changed files; the other {left} {'was' if left == 1 else 'were'} not run.")
    if selection["new"]:
        parts.append(f"{_files(selection['new'])} the change makes ran after it only.")
    if selection.get("pulled"):
        parts.append(f"{selection['pulled']} more test file{'s' if selection['pulled'] != 1 else ''} ran too, because vitest reads a name as part of a longer path.")
    if selection["cut"]:
        parts.append(
            f"{_files(selection['cut'])} named for the changed files {'was' if selection['cut'] == 1 else 'were'} left out, because the check passes on at most {SELECT_MAX} test files "
            f"and {SELECT_CHARS:,} characters of names."
        )
    if selection["unplain"]:
        parts.append(_unplain_note(selection["unplain"]))
    if selection["unnamed"]:
        parts.append(f"No test is named for: {_names(selection['unnamed'])}.")
    if selection["outside"]:
        parts.append(f"{selection['outside']} changed file{'s are' if selection['outside'] != 1 else ' is'} outside the folder the tests start in, so no test was chosen for {'it' if selection['outside'] == 1 else 'them'}.")
    return " ".join(parts)


def _tests_check(
    runner: CheckRunner, suite: SuiteCommand | None, copy_root: Path, before: _Ran | None, blocked: str, where: _Where | None = None, installed: bool = False,
    files: Sequence[str] = (),
) -> tuple[CheckResult, dict[str, Any]]:
    title = TITLES["tests"]
    if suite is None:
        return CheckResult("tests", title, COULD_NOT_RUN, "You chose not to run tests."), _info(None)
    # Each result below shows the output of ONE run, and says whether the sandbox cut THAT run: the run before when nothing could be compared or the run after could not be made, else the run after.
    if before is None or blocked:
        return CheckResult("tests", title, COULD_NOT_RUN, blocked, before.output if before else "", output_cut=before.truncated if before else False), _info(suite, before)
    after, reason = _run_suite(runner, suite, copy_root, where, files)  # `files`: the test files that exist now plus the ones the change makes
    if after is None:
        return CheckResult("tests", title, COULD_NOT_RUN, reason, before.output, output_cut=before.truncated), _info(suite, before)

    def result(status: str, detail: str, newly: Sequence[str] = (), by: str = "") -> tuple[CheckResult, dict[str, Any]]:
        return CheckResult("tests", title, status, detail, after.output, output_cut=after.truncated), _info(suite, before, after, newly, by)

    if after.timed_out:
        return result(FAILED, f"The tests ran out of time ({TEST_LIMITS.timeout_s} seconds) after the change; before it they finished.")
    if after.suite.no_tests:
        return result(FAILED, f"No tests were found after the change, but {before.suite.ran} ran before it.")
    if _silent_success(after):
        # A change after which the tests print nothing of their own is a finding, like "no tests were found" above: it is never counted as a pass.
        earlier = f"; {before.suite.ran} ran before it" if before.suite.parsed else ""  # a cut-off run before has no count to give
        return result(FAILED, f"After the change the run exited with code 0 but printed nothing of the test runner's own, so nothing shows that a test ran{earlier}.")
    if after.exit_code == 0:
        return result(PASSED, "The tests pass after the change." + (f" {len(before.suite.failed) or 'Some'} failed before it." if before.exit_code != 0 else ""))
    if after.suite.missing_module:
        # The run before the change had everything the tests need (a run that could not import something was stopped above), so a module they cannot import NOW is the change's doing: a typo or a
        # missed rename, which is the likely mistake, or a new dependency the sandbox does not have. Calling it "could not run" let a plain break come out as "nothing found". Both are said.
        if installed:
            second = "it adds a dependency that is not among the packages installed from the project's own list."
        else:
            second = "it adds a dependency the sandbox does not have (this check ran without installing the project's packages)."
        return result(
            FAILED,
            f"After the change the tests cannot import '{after.suite.missing_module}', which they did not need before. Either the change imports something that does not exist, or {second}",
            (), "import",
        )
    if after.suite.parsed and after.suite.names_complete and not after.truncated and after.suite.failed:
        # Counted, not just named: two failures may share a name, and one more of them is a new failure.
        newly = sorted((Counter(after.suite.failed) - Counter(before.suite.failed)).elements())
        if newly:
            return result(FAILED, f"{len(newly)} test{'s' if len(newly) != 1 else ''} fail after the change that did not fail before it: {_names(newly)}.", newly, "names")
        return result(PASSED, f"The {len(after.suite.failed)} test{'s' if len(after.suite.failed) != 1 else ''} that fail after the change failed before it too, so none is counted against the change.", (), "names")
    # The names of the failures cannot be relied on (none could be read, some could not be named, or the end of the output, where a runner lists them, was cut): exit codes are all there is.
    if after.truncated:
        why = f"The output was longer than the {TEST_LIMITS.max_output_bytes:,} bytes kept, so its end, where failures are listed, was cut."
    elif not after.suite.names_complete:
        why = "Some failing tests could not be named."
    else:
        why = "No test name could be read."
    if before.exit_code == 0:
        return result(FAILED, f"The tests fail after the change (exit code {after.exit_code}) and passed before it. {why} So this is compared by exit code only.", (), "exit_code")
    return result(COULD_NOT_RUN, f"The tests failed before the change and after it. {why} So whether it got worse cannot be said.", (), "exit_code")


# ---- the whole ------------------------------------------------------------------------------------------------------------------------------


def _remove(path: Path) -> None:
    """Take the copy away. A failure here must never hide what the checks found (it is in a `finally`): it is logged, and the sweep at the next start removes what is left."""
    try:
        if path.exists() and not remove_tree(path, path.parent):
            log.warning("a check's copy could not be removed completely: %s", path.name)
    except Exception:  # noqa: BLE001
        log.warning("a check's copy could not be removed: %s", path.name, exc_info=True)


class _Deadline:
    """The runner, but no call STARTS once the checks have used up their overall time. A check cannot be stopped, and up to twenty changed files are compiled one call each, so without this the
    time it could hold a worker was the sum of every limit (the independent review). The refusal is the same exception as "no sandbox", so every check says "could not run" with the reason.

    Since slice BT it also carries the person's stop: no call starts once the stop is set (`Cancelled`, not "could not run": a stop is not a finding), and the call that is running is given the event so
    it can be ended at once."""

    def __init__(self, runner: CheckRunner, seconds: float, clock: Callable[[], float], stop: threading.Event | None = None) -> None:
        self._runner = runner
        self._seconds = seconds
        self._clock = clock
        self._stop = stop
        self._start = clock()

    def check_stop(self) -> None:
        if self._stop is not None and self._stop.is_set():
            raise Cancelled()

    def _check_time(self) -> None:
        self.check_stop()
        if self._clock() - self._start > self._seconds:
            raise SandboxUnavailable(f"Not run. The checks used up their overall time ({int(self._seconds)} seconds).")

    def __call__(
        self, image: str, folder: Path, argv: list[str], limits: Limits, *, mounts: Sequence[Mount] = (), env: Mapping[str, str] | None = None, workdir: str = "",
        cancel: threading.Event | None = None,
    ) -> RunResult:
        self._check_time()
        extra: dict[str, Any] = {}  # passed on only when given, so a runner written before they existed keeps working
        event = cancel if cancel is not None else self._stop
        if event is not None:
            extra["cancel"] = event
        if mounts:
            extra["mounts"] = mounts
        if env:
            extra["env"] = env
        if workdir:
            extra["workdir"] = workdir
        return self._runner(image, folder, argv, limits, **extra)

    def install(
        self, image: str, mounts: Sequence[Mount], argv: Sequence[str], limits: Limits, *, workdir: str, env: Mapping[str, str], watch: Watch | None,
    ) -> InstallRun:
        self._check_time()  # the install counts against the same overall time as every other sandbox call (and does not start once a stop is set)
        return self._runner.install(image, mounts, argv, limits, workdir=workdir, env=env, watch=watch)

    def status(self) -> tuple[bool, str]:
        return self._runner.status()


class Installer(Protocol):
    """What a check needs to get the project's packages (`conductor/install.py::PackageInstaller`): read the project's own lists from `root` (the person's folder, so the bytes read are the bytes
    installed) and say what the tests are to be given. It never raises for a problem of the project's: that is a `could_not_run` result with the reason."""

    def install(self, kind: str, root: Path, folder: str = "") -> InstallResult: ...


class FolderRefused(ValueError):
    """The folder the tests were to start in is not one they can start in. Its words are about a folder name that was already checked to be plain, so they are safe to show."""


def plain_test_folder(folder: str) -> str:
    """The sub-folder of the project the tests start in, in one plain form ("" for the project itself), or `FolderRefused`. It becomes part of a path inside the sandbox, so each part must be
    one the sandbox accepts (letters, digits, `_`, `.` and `-`, a dot never first): a name that is anything else is refused here, before anything is copied."""
    try:
        clean = plain_relative(folder, folder=True)
    except Refused as exc:
        raise FolderRefused(f"That is not a folder the tests can start in: {exc}") from exc
    if any(not SAFE_SEGMENT.match(part) for part in clean.split("/") if part):
        raise FolderRefused("That is not a folder the tests can start in: every name in it may hold only letters, digits, '_', '.' and '-', and may not start with a dot.")
    return clean


def _dependency_edit_problem(proposals: Sequence[Proposal], read: Iterable[str] = ()) -> str:
    """"" or the sentence for a change that edits a file deciding what gets installed: one that looks like one by its name, or one the install read (`read`, from its own report). The packages
    were installed from those files as they are now, so tests run after the change would show how the OLD packages behave, which says nothing about the new list either way (a package it adds
    is missing, one it drops is still there)."""
    edited = edits_dependencies((p.path for p in proposals), read)
    if not edited:
        return ""
    return (
        f"This change edits {_names(edited)}, which decide what gets installed. The packages were installed from those files as they are now, so the tests were not run after the change: they would "
        "only show how the old packages behave. The run before the change is shown."
    )


def run_checks(
    root: Path, proposals: Sequence[Proposal], tests: str, runner: CheckRunner, work: Path, *, folder: str = "", installer: Installer | None = None,
    deadline_s: float = CHECK_DEADLINE_S, clock: Callable[[], float] = time.monotonic, stop: threading.Event | None = None, scope: str = "all",
) -> CheckReport:
    """Make the copy in `work` (which must not exist), run the checks and return what they found. The copy is removed whatever happens. A project too large to copy raises `CheckRefused`;
    a problem of the project's (a missing package, a failing test) is a result, never an exception. No sandbox call starts after `deadline_s` seconds.

    `stop` (slice BT, docs/stop-a-check.md): when the event is set the check ends with `Cancelled` (a `BaseException`, so no `except Exception` turns it into a finding), at the next look: before the copy, after
    it, before each sandbox call, inside the call and inside the install. It reports nothing: half of a check is not a check. The copy is removed all the same.

    `folder` is the sub-folder of the project the tests start in ("" for the project itself); it must be a plain one and must exist in the copy, else `ValueError`. With an `installer` (and a test
    command chosen) the project's packages are installed after the files are found unchanged and given to the tests; without one nothing is installed, as before slice AV.

    `scope` (slice CB, docs/check-this-repo.md): "all" runs every test the command finds; "changed" runs only the test files NAMED for the changed files (`check_copy.select_tests`: names only, a file
    is never opened), the same list before the change and after it, plus after it the test files the change makes. It exists for a project whose whole suite does not fit the time the box gives, and
    only for the commands that take file names (`ValueError` for the others). The report then says how many test files ran out of how many, among what did not run."""
    if tests not in TEST_CHOICES:
        raise ValueError(f"Unknown test command: {tests!r}")
    if scope not in SCOPES:
        raise ValueError(f"Unknown scope: {scope!r}")
    ordered = sorted(proposals, key=lambda p: p.path)
    if not ordered:
        raise ValueError("There is nothing to check: the run proposed no edit.")
    clean = plain_test_folder(folder)
    suite = SUITES.get(tests)
    if scope == "changed" and (suite is None or suite.file_args is None):
        raise ValueError(f"A selection of test files cannot be made for {tests!r}: it takes no file names.")
    install = installer if suite is not None else None  # with no tests chosen there is nothing to install for
    copy_root = Path(work)
    runner = _Deadline(runner, deadline_s, clock, stop)
    extra: dict[str, Any] = {"folder": clean} if clean or installer is not None else {}  # what the report says beyond what it said before slice AV
    if scope == "changed":
        extra["scope"] = scope  # a check that asked for everything keeps the report it always had
    before_files: tuple[str, ...] = ()  # the test files each run is given when a selection was asked for: before the change, and after it (those, and the ones the change makes)
    after_files: tuple[str, ...] = ()
    nothing_named = ""
    where = _Where(workdir=f"/skill/{clean}" if clean else "")
    try:
        runner.check_stop()  # a stop that came before anything was made makes nothing
        plan = make_copy(root, copy_root)
        runner.check_stop()  # copying a big project takes a while: a press during it is seen now, not after the install
        copy = {"files": plan.files, "bytes": plan.bytes, "skipped": dict(plan.skipped)}
        if clean and not (copy_root / clean).is_dir():
            raise FolderRefused(f"The folder '{clean}' is not in the project, so the tests cannot start there.")
        stale = stale_files(copy_root, ordered)
        if stale:
            why = "Not tried: a file the change is made from is not as the run read it."
            results = [_same_files(stale, left_out_of_the_copy(root, copy_root, stale)), *([CheckResult("packages", TITLES["packages"], COULD_NOT_RUN, why)] if install else []), *_not_tried(why)]
            return _report(results, {**_info(suite), **extra}, copy)
        if scope == "changed":
            selection = select_tests(tests, copy_root, clean, [p.path for p in ordered])  # on the copy as it is: a test file the change makes is not in it yet, so it is `new`
            extra["selection"] = selection_info(selection)
            before_files, after_files = selection.files, (*selection.files, *selection.new)
            if suite.names_are_filters:
                # A name is a filter on a path: the name of a test file the change makes (`Panel.test.ts`) also picks an existing one beside it (`Panel.test.tsx`). Given to the run after the change only,
                # that file would run after and not before, and a test in it that already failed would count against the change. The same names go to both runs; a name that matches no file yet
                # runs nothing.
                before_files = after_files
            if not selection.files:  # nothing that exists is named: a new file's name alone is no run before the change
                nothing_named = _nothing_named(selection, installer is not None)
                install = None  # nothing will run, so nothing is installed
        results = [_same_files(())]
        not_installed = ""
        read_files: Sequence[str] = ()  # the files the install read: a change to one of them is a change to what is installed
        if install is not None and suite is not None:
            got = install.install(suite.kind, root, clean, **({"stop": stop} if stop is not None else {}))  # read from the person's folder, never from the copy
            status, detail, workspace_mounts = got.status, got.detail, ()
            if status == PASSED and got.workspaces:
                try:
                    workspace_mounts = mounts_for(copy_root, got.workspaces)  # npm workspaces (slice BQ): the packages of the project itself, from the copy
                except OSError as exc:  # fixed words, never the copy's path (`mounts_for` says so): a folder the copy lacks, or cannot be prepared
                    status, detail = COULD_NOT_RUN, f"The packages were installed, but the test box could not be given the workspace packages: {exc}"
            results.append(CheckResult("packages", TITLES["packages"], status, detail))
            extra["packages"] = got.info
            read_files = got.info.get("files", ())
            if status == PASSED:
                where = _Where(tuple(got.mounts) + workspace_mounts, dict(got.env), where.workdir)
            else:
                not_installed = detail
        runner.check_stop()  # the patch check starts git (up to 30 s): do not begin it for a person who has already pressed Stop
        results.append(_patch_check(copy_root, ordered))
        before: _Ran | None = None
        blocked = ""
        if suite is not None:
            if nothing_named:
                blocked = nothing_named  # no run at all: not before the change, so not after it either
            elif not_installed:
                blocked = f"The tests were not run, because the packages could not be installed: {not_installed}"  # tests that need packages are not run without them
            else:
                before, blocked = _run_suite(runner, suite, copy_root, where, before_files)  # on the copy as it is, before any proposal is written
                if before is not None:
                    blocked = _baseline_problem(before, suite, install is not None)
                    if not blocked and install is not None:
                        blocked = _dependency_edit_problem(ordered, read_files)
        write_proposals(copy_root, ordered)
        results.append(_compile_check(runner, copy_root, ordered))
        tests_result, info = _tests_check(runner, suite, copy_root, before, blocked, where, install is not None, after_files)
        results.append(tests_result)
        return _report(results, {**info, **extra}, copy)
    finally:
        _remove(copy_root)


def _report(results: list[CheckResult], info: dict[str, Any], copy: dict[str, Any]) -> CheckReport:
    did_not_run = [f"{r.title}: {r.detail}" for r in results if r.status == COULD_NOT_RUN]
    partial = _partial_run(results, info)
    if partial:
        did_not_run.append(f"{TITLES['tests']}: {partial}")
    return CheckReport(verdict_of(results), results, info, copy, did_not_run)
