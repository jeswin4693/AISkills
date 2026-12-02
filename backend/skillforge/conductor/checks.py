"""Check a run's proposed change on a throwaway copy of the project (slice AU, docs/check-the-change.md).

Four checks, in this order, each reported as passed, failed or could not run (with the reason):

1. **same files**: every file a proposal was made from is still as it was (else the patch is stale and nothing else is run);
2. **the patch applies**: `git apply --check` of the downloadable patch against the unchanged copy;
3. **compiles**: each changed Python and JavaScript file passes a syntax check in the sandbox;
4. **tests, before and after**: a test command from a fixed list is run on the unchanged copy and on the changed one, in the sandbox, and the two are compared.

Code decides every verdict. "Could not run" is never counted as a pass; the check of the files being unchanged is a precondition and never counts as finding nothing; the sentence for each outcome
never says the change works, is safe or is right. The person's folder is only read, the sandbox's isolation flags are not touched (`sandbox/docker.py` builds the command), and the copy is removed
in a `finally`.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from ..library.remove import remove_tree
from ..sandbox import DockerRunner, ImageNotPulled, InstallRun, Limits, Mount, RunResult, SandboxStatus, SandboxUnavailable, Watch, probe_sandbox, run_install
from ..sandbox.docker import bounded_run
from ..sandbox.images import RUNNERS
from .actions import Proposal, patch_text
from .check_copy import make_copy, stale_files, write_proposals
from .check_parse import SuiteResult, clean_output, parse_tap, parse_unittest

log = logging.getLogger(__name__)

PASSED, FAILED, COULD_NOT_RUN = "passed", "failed", "could_not_run"
STALE, PATCH_FAILS, SYNTAX_ERRORS, TESTS_REGRESSED, NOTHING_FOUND, NOT_RUN = "stale", "patch_fails", "syntax_errors", "tests_regressed", "nothing_found", "not_run"
OUTCOMES = (STALE, PATCH_FAILS, SYNTAX_ERRORS, TESTS_REGRESSED, NOTHING_FOUND, NOT_RUN)  # worst first

TITLES = {
    "same_files": "The files are still as the run read them",
    "patch_applies": "The patch applies cleanly (git apply --check)",
    "compiles": "The changed files compile",
    "tests": "Tests, before and after the change",
}
FINDING_CHECKS = ("patch_applies", "compiles", "tests")  # the checks whose passing counts as "nothing found" (the first one is a precondition, not a finding)

TEST_LIMITS = Limits(timeout_s=120, memory="512m")  # tests are heavier than a script; the safety is in the flags, which are not changed
COMPILE_LIMITS = Limits()
GIT_TIMEOUT_S = 30
CHECK_DEADLINE_S = 480  # no sandbox call STARTS after this many seconds; the longest one that did start (120 s) and git (30 s, twice) can still end after it: about ten minutes at most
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


SUITES: dict[str, SuiteCommand] = {
    "python-unittest": SuiteCommand(
        "python-unittest", "Python unittest (python -m unittest discover)", PY_IMAGE, ("python", "-m", "unittest", "discover"), parse_unittest,
        "unittest found no tests. It finds only unittest-style tests in importable folders; tests written for pytest need pytest, which is not in the sandbox.",
    ),
    "node-test": SuiteCommand(
        "node-test", "Node's test runner (node --test)", NODE_IMAGE, ("node", "--test", "--test-reporter=tap"), parse_tap, "Node's test runner found no tests.",
    ),
}
TEST_CHOICES = ("none", *SUITES)
TEST_LABELS = {"none": "Do not run tests", **{k: v.label for k, v in SUITES.items()}}


# ---- the sandbox -----------------------------------------------------------------------------------------------------------------------------


class CheckRunner(Protocol):
    """What a check needs of a sandbox: whether there is one, to run one command in it on a folder mounted read-only (with, when given, more read-only folders, environment variables and a
    sub-folder to start in), and to run the INSTALL container (slice AV: the one step with a network). It raises `SandboxUnavailable` (or `ImageNotPulled`) when it cannot."""

    def status(self) -> tuple[bool, str]: ...

    def __call__(
        self, image: str, folder: Path, argv: list[str], limits: Limits, *, mounts: Sequence[Mount] = (), env: Mapping[str, str] | None = None, workdir: str = "",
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
    ) -> RunResult:
        status = self._current()
        if not status.available:
            raise SandboxUnavailable(f"Not run. {status.reason}")
        box = DockerRunner(image, limits, probe=lambda: status, runner=self._execute)
        try:
            result = box.run(folder, argv, mounts=mounts, env=env, workdir=workdir)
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

    def as_dict(self) -> dict[str, str]:
        return {"id": self.id, "title": self.title, "status": self.status, "detail": self.detail, "output": self.output}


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
    STALE: "The files changed since the run read them, so the proposed change was not checked.",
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


def _same_files(stale: Sequence[str]) -> CheckResult:
    if not stale:
        return CheckResult("same_files", TITLES["same_files"], PASSED, "Every file the proposals were made from is as the run read it.")
    shown = ", ".join(stale[:10]) + (f" and {len(stale) - 10} more" if len(stale) > 10 else "")
    return CheckResult(
        "same_files", TITLES["same_files"], FAILED,
        f"These files are not as the run read them: {shown}. They changed since, or the run is from before runs kept what they proposed, so the proposed change was not checked.",
    )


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
    note = (f" No checker for this kind of file: {_names(unchecked)}." if unchecked else "") + (f" Ran out of time on: {_names(slow)}." if slow else "")
    output = clean_output("\n\n".join(outputs))
    if bad:
        return CheckResult("compiles", title, FAILED, f"These changed files do not compile: {_names(bad)}.{note}", output)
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


def _run_suite(runner: CheckRunner, suite: SuiteCommand, folder: Path) -> tuple[_Ran | None, str]:
    """One run of the test command: what it said, or why it could not be asked."""
    try:
        result = runner(suite.image, folder, list(suite.argv), TEST_LIMITS)
    except SandboxUnavailable as exc:
        return None, str(exc)
    text = f"{result.stdout}\n{result.stderr}"  # unittest writes to standard error and node to standard output
    return _Ran(result.exit_code, result.timed_out, result.truncated, suite.parse(text), clean_output(text)), ""


def _baseline_problem(run: _Ran, suite: SuiteCommand) -> str:
    """Why the run on the UNCHANGED copy cannot be compared with anything ("" when it can). A project whose packages are missing must never look like one whose tests failed."""
    if run.timed_out:
        return f"The tests ran out of time ({TEST_LIMITS.timeout_s} seconds) before the change."
    if run.suite.missing_module and run.exit_code != 0:  # a run that passed imported everything it needed, whatever it printed
        return f"The tests need a package that is not installed in the sandbox ({run.suite.missing_module}). Installing a project's packages is not built yet."
    if run.suite.no_tests:
        return suite.no_tests
    if run.exit_code != 0 and not run.suite.parsed:
        return f"The output was not the test runner's own (exit code {run.exit_code}), so it could not be read."
    return ""


def _info(suite: SuiteCommand | None, before: _Ran | None = None, after: _Ran | None = None, newly: Sequence[str] = (), by: str = "") -> dict[str, Any]:
    return {
        "command": suite.label if suite else None, "before": before.summary() if before else None, "after": after.summary() if after else None, "newly_failing": list(newly), "compared_by": by,
    }


def _tests_check(runner: CheckRunner, suite: SuiteCommand | None, copy_root: Path, before: _Ran | None, blocked: str) -> tuple[CheckResult, dict[str, Any]]:
    title = TITLES["tests"]
    if suite is None:
        return CheckResult("tests", title, COULD_NOT_RUN, "You chose not to run tests."), _info(None)
    if before is None or blocked:
        return CheckResult("tests", title, COULD_NOT_RUN, blocked, before.output if before else ""), _info(suite, before)
    after, reason = _run_suite(runner, suite, copy_root)
    if after is None:
        return CheckResult("tests", title, COULD_NOT_RUN, reason, before.output), _info(suite, before)

    def result(status: str, detail: str, newly: Sequence[str] = (), by: str = "") -> tuple[CheckResult, dict[str, Any]]:
        return CheckResult("tests", title, status, detail, after.output), _info(suite, before, after, newly, by)

    if after.timed_out:
        return result(FAILED, f"The tests ran out of time ({TEST_LIMITS.timeout_s} seconds) after the change; before it they finished.")
    if after.suite.no_tests:
        return result(FAILED, f"No tests were found after the change, but {before.suite.ran} ran before it.")
    if after.exit_code == 0:
        return result(PASSED, "The tests pass after the change." + (f" {len(before.suite.failed) or 'Some'} failed before it." if before.exit_code != 0 else ""))
    if after.suite.missing_module:
        # The run before the change had everything the tests need (a run that could not import something was stopped above), so a module they cannot import NOW is the change's doing: a typo or a
        # missed rename, which is the likely mistake, or a new dependency the sandbox does not have. Calling it "could not run" let a plain break come out as "nothing found". Both are said.
        return result(
            FAILED,
            f"After the change the tests cannot import '{after.suite.missing_module}', which they did not need before. Either the change imports something that does not exist, or it adds a dependency "
            "the sandbox does not have (installing a project's packages is not built yet).",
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
    time it could hold a worker was the sum of every limit (the independent review). The refusal is the same exception as "no sandbox", so every check says "could not run" with the reason."""

    def __init__(self, runner: CheckRunner, seconds: float, clock: Callable[[], float]) -> None:
        self._runner = runner
        self._seconds = seconds
        self._clock = clock
        self._start = clock()

    def _check_time(self) -> None:
        if self._clock() - self._start > self._seconds:
            raise SandboxUnavailable(f"Not run. The checks used up their overall time ({int(self._seconds)} seconds).")

    def __call__(
        self, image: str, folder: Path, argv: list[str], limits: Limits, *, mounts: Sequence[Mount] = (), env: Mapping[str, str] | None = None, workdir: str = "",
    ) -> RunResult:
        self._check_time()
        extra: dict[str, Any] = {}  # passed on only when given, so a runner written before they existed keeps working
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
        self._check_time()  # the install counts against the same overall time as every other sandbox call
        return self._runner.install(image, mounts, argv, limits, workdir=workdir, env=env, watch=watch)

    def status(self) -> tuple[bool, str]:
        return self._runner.status()


def run_checks(
    root: Path, proposals: Sequence[Proposal], tests: str, runner: CheckRunner, work: Path, *, deadline_s: float = CHECK_DEADLINE_S, clock: Callable[[], float] = time.monotonic,
) -> CheckReport:
    """Make the copy in `work` (which must not exist), run the four checks and return what they found. The copy is removed whatever happens. A project too large to copy raises `CheckRefused`;
    a problem of the project's (a missing package, a failing test) is a result, never an exception. No sandbox call starts after `deadline_s` seconds."""
    if tests not in TEST_CHOICES:
        raise ValueError(f"Unknown test command: {tests!r}")
    ordered = sorted(proposals, key=lambda p: p.path)
    if not ordered:
        raise ValueError("There is nothing to check: the run proposed no edit.")
    suite = SUITES.get(tests)
    copy_root = Path(work)
    runner = _Deadline(runner, deadline_s, clock)
    try:
        plan = make_copy(root, copy_root)
        copy = {"files": plan.files, "bytes": plan.bytes, "skipped": dict(plan.skipped)}
        stale = stale_files(copy_root, ordered)
        if stale:
            results = [_same_files(stale), *_not_tried("Not tried: the files changed after the run read them.")]
            return _report(results, _info(suite), copy)
        results = [_same_files(())]
        results.append(_patch_check(copy_root, ordered))
        before: _Ran | None = None
        blocked = ""
        if suite is not None:
            before, blocked = _run_suite(runner, suite, copy_root)  # on the copy as it is, before any proposal is written
            if before is not None:
                blocked = _baseline_problem(before, suite)
        write_proposals(copy_root, ordered)
        results.append(_compile_check(runner, copy_root, ordered))
        tests_result, info = _tests_check(runner, suite, copy_root, before, blocked)
        results.append(tests_result)
        return _report(results, info, copy)
    finally:
        _remove(copy_root)


def _report(results: list[CheckResult], info: dict[str, Any], copy: dict[str, Any]) -> CheckReport:
    return CheckReport(verdict_of(results), results, info, copy, [f"{r.title}: {r.detail}" for r in results if r.status == COULD_NOT_RUN])
