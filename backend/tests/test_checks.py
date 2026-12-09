"""Slice AU, task 3: the four checks, the sandbox runner and the verdict (`conductor/checks.py`, docs/check-the-change.md).

The sandbox is replaced by a scripted runner here (tests never start a container; `test_checks_live.py` does, when Docker is there). What is tested: that each check says exactly what it found and
never more, that "could not run" is never counted as a pass, that the person's folder is never touched, that the copy is always removed, and that the verdict and its sentence are chosen by code.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace

import pytest

from skillforge.conductor import checks
from skillforge.conductor.actions import make_proposal
from skillforge.conductor.check_copy import CheckRefused
from skillforge.conductor.checks import (
    COULD_NOT_RUN,
    FAILED,
    FINDING_CHECKS,
    OUTCOMES,
    PASSED,
    SUITES,
    TEST_CHOICES,
    SandboxCheckRunner,
    CheckResult,
    headline,
    run_checks,
    verdict_of,
)
from skillforge.conductor.install import InstallResult
from skillforge.sandbox import ImageNotPulled, Limits, Mount, RunResult, SandboxStatus, SandboxUnavailable
from skillforge.sandbox.docker import bounded_run

OK = RunResult(0, "", "", False, False)
UT_OK = RunResult(0, "", "..\n----------------------------------------------------------------------\nRan 3 tests in 0.1s\n\nOK\n", False, False)
HAS_GIT = shutil.which("git") is not None


def unittest_run(*failed: str, ran: int = 3) -> RunResult:
    """What `python -m unittest` prints (to standard error) when the named tests fail."""
    heads = "".join(f"======================================================================\nFAIL: {n.rsplit('.', 1)[-1]} ({n})\n----------------------------------------------------------------------\nAssertionError\n\n" for n in failed)
    return RunResult(1 if failed else 0, "", f"{heads}----------------------------------------------------------------------\nRan {ran} tests in 0.1s\n\n{'FAILED' if failed else 'OK'}\n", False, False)


class FakeRunner:
    """A scripted sandbox: `respond(image, folder, argv, limits)` returns a RunResult or an exception to raise; every call is recorded."""

    def __init__(self, respond=None) -> None:
        self.respond = respond or (lambda image, folder, argv, limits: OK)
        self.calls: list[tuple[str, tuple[str, ...], Limits]] = []
        self.extras: list[dict] = []  # what each call was given beyond the four (slice AV: mounts, env, workdir), in the same order as `calls`

    def status(self) -> tuple[bool, str]:
        return True, "fake"

    def __call__(self, image, folder, argv, limits, **extra):
        self.calls.append((image, tuple(argv), limits))
        self.extras.append(dict(extra))
        out = self.respond(image, folder, argv, limits)
        if isinstance(out, Exception):
            raise out
        return out

    def test_calls(self):
        return [c for c in self.calls if "unittest" in c[1] or "--test" in c[1] or "pytest" in c[1]]

    def test_extras(self):
        return [e for c, e in zip(self.calls, self.extras) if "unittest" in c[1] or "--test" in c[1] or "pytest" in c[1]]

    def compile_calls(self):
        return [c for c in self.calls if "-c" in c[1] or "--check" in c[1]]

    def compile_extras(self):
        return [e for c, e in zip(self.calls, self.extras) if "-c" in c[1] or "--check" in c[1]]


class FakeInstaller:
    """A scripted `PackageInstaller`: `install(kind, root, folder)` answers `result` and records what it was asked."""

    def __init__(self, result: InstallResult | None = None) -> None:
        self.result = result or installed()
        self.calls: list[tuple[str, Path, str]] = []

    def install(self, kind, root, folder=""):
        self.calls.append((kind, root, folder))
        return self.result


def installed(*, kind: str = "python", from_cache: bool = False, packages: int = 3, files: tuple[str, ...] = ("requirements.txt",)) -> InstallResult:
    if kind == "python":
        mounts, env = (Mount(Path("/cache/entry/site"), "/deps"),), {"PYTHONPATH": "/deps"}
    else:
        mounts, env = (Mount(Path("/cache/entry/node_modules"), "/node_modules"),), {}
    info = {"kind": kind, "packages": packages, "floating": False, "install_scripts": [], "files": list(files), "from_cache": from_cache}
    return InstallResult(PASSED, f"Installed {packages} packages, wheels only, so no setup code ran.", mounts, env, info)


def not_installed(why: str = "The install failed. What it printed: no matching distribution") -> InstallResult:
    return InstallResult(COULD_NOT_RUN, why, (), {}, {"kind": "python", "packages": 0, "floating": False, "install_scripts": [], "files": [], "from_cache": False})


def project(tmp_path: Path, files: Mapping[str, str | bytes]) -> Path:
    root = tmp_path / "proj"
    for rel, data in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
    return root


def propose(root: Path, edits: dict[str, str]):
    return [make_proposal(root, path, text) for path, text in edits.items()]


def by_id(report):
    return {c.id: c for c in report.checks}


BASE = {"src/util.py": "def add(a, b):\n    return a + b\n", "tests/test_util.py": "import unittest\n"}
EDIT = {"src/util.py": "def add(a, b):\n    return a - b\n"}


# ---- same files -----------------------------------------------------------------------------------------------------------------------------


def test_a_stale_file_ends_the_checks_at_once(tmp_path):
    root = project(tmp_path, BASE)
    proposals = propose(root, EDIT)
    (root / "src/util.py").write_bytes(b"def add(a, b):\n    return 0\n")  # the person edited it after the run read it
    runner = FakeRunner()
    report = run_checks(root, proposals, "python-unittest", runner, tmp_path / "work")
    assert report.outcome == "stale"
    same = by_id(report)["same_files"]
    assert same.status == FAILED and "src/util.py" in same.detail
    assert runner.calls == []  # nothing was run: a mixture of old and new would mislead
    assert [by_id(report)[i].status for i in ("patch_applies", "compiles", "tests")] == [COULD_NOT_RUN] * 3  # all four rows are always there


def test_an_edited_file_is_said_to_have_changed_and_the_headline_is_true_for_every_cause(tmp_path):
    root = project(tmp_path, BASE)
    proposals = propose(root, EDIT)
    (root / "src/util.py").write_bytes(b"def add(a, b):\n    return 0\n")
    report = run_checks(root, proposals, "python-unittest", FakeRunner(), tmp_path / "work")
    same = by_id(report)["same_files"]
    assert "They changed since" in same.detail and "not in the copy" not in same.detail
    assert "not as the run read it" in headline(report.outcome, [])  # a file that is edited, left out of the copy or gone: one sentence that is true of all three


def test_a_proposed_file_that_the_copy_left_out_is_not_said_to_have_changed(tmp_path):
    # Slice BB task 3 (slice AU review, Minor): a file that gained a second name on disk after the run read it is left out of the copy, and "changed since the run read them" was false of it.
    root = project(tmp_path, BASE)
    proposals = propose(root, EDIT)
    try:
        os.link(root / "src/util.py", root / "src/alias.py")
    except OSError:
        pytest.skip("this machine cannot make a hard link")
    report = run_checks(root, proposals, "python-unittest", FakeRunner(), tmp_path / "work")
    same = by_id(report)["same_files"]
    assert report.outcome == "stale" and same.status == FAILED
    assert "src/util.py" in same.detail and "not in the copy" in same.detail and "second name" in same.detail
    assert "changed since" not in same.detail and "changed after" not in " ".join(report.did_not_run)
    assert (root / "src/util.py").read_bytes() == BASE["src/util.py"].encode()  # nothing was written to the person's folder


def test_a_file_that_is_gone_and_one_that_the_copy_left_out_are_told_apart(tmp_path):
    root = project(tmp_path, {**BASE, "src/other.py": "x = 1\n"})
    proposals = propose(root, {**EDIT, "src/other.py": "x = 2\n"})
    (root / "src/other.py").unlink()  # deleted since the run read it
    try:
        os.link(root / "src/util.py", root / "src/alias.py")
    except OSError:
        pytest.skip("this machine cannot make a hard link")
    same = by_id(run_checks(root, proposals, "python-unittest", FakeRunner(), tmp_path / "work"))["same_files"]
    left, gone = same.detail.split("These files are not as the run read them")
    assert "src/util.py" in left and "src/other.py" not in left  # the one the copy left out
    assert "src/other.py" in gone and "src/util.py" not in gone  # the one that is gone from the project


def test_the_persons_folder_is_never_changed(tmp_path):
    root = project(tmp_path, BASE)
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}
    run_checks(root, propose(root, EDIT), "python-unittest", FakeRunner(lambda *a: UT_OK), tmp_path / "work")
    assert before == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}


# ---- the patch ------------------------------------------------------------------------------------------------------------------------------


@pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")
def test_patch_check_passes_for_a_crlf_and_bom_file(tmp_path):
    root = project(tmp_path, {"a.py": b"\xef\xbb\xbfa = 1\r\nb = 2\r\n"})
    report = run_checks(root, propose(root, {"a.py": "a = 1\nb = 3\n"}), "none", FakeRunner(), tmp_path / "work")
    assert by_id(report)["patch_applies"].status == PASSED, by_id(report)["patch_applies"].output


@pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")
def test_patch_check_failing_is_patch_fails_and_the_rest_still_run(tmp_path, monkeypatch):
    root = project(tmp_path, BASE)
    monkeypatch.setattr(checks, "patch_text", lambda proposals: "this is not a patch\n")
    runner = FakeRunner()
    report = run_checks(root, propose(root, EDIT), "none", runner, tmp_path / "work")
    assert by_id(report)["patch_applies"].status == FAILED
    assert report.outcome == "patch_fails"
    assert by_id(report)["compiles"].status == PASSED  # what the person would get is not what was proposed, but the proposed files are still worth checking


def test_no_git_is_could_not_run_not_failed(tmp_path, monkeypatch):
    root = project(tmp_path, BASE)
    monkeypatch.setattr(checks, "_find_git", lambda: None)
    report = run_checks(root, propose(root, EDIT), "none", FakeRunner(), tmp_path / "work")
    patch = by_id(report)["patch_applies"]
    assert patch.status == COULD_NOT_RUN and "git" in patch.detail


# ---- compiling ------------------------------------------------------------------------------------------------------------------------------


def test_a_syntax_error_in_a_changed_python_file(tmp_path):
    root = project(tmp_path, BASE)

    def respond(image, folder, argv, limits):
        return RunResult(1, "", "  File \"src/util.py\", line 2\nSyntaxError: invalid syntax\n", False, False) if "-c" in argv else OK

    report = run_checks(root, propose(root, EDIT), "none", FakeRunner(respond), tmp_path / "work")
    compiled = by_id(report)["compiles"]
    assert compiled.status == FAILED and "src/util.py" in compiled.detail and "SyntaxError" in compiled.output
    assert report.outcome == "syntax_errors"


def test_compile_covers_python_and_javascript_and_names_the_rest(tmp_path):
    root = project(tmp_path, {"a.py": "a = 1\n", "b.js": "let b = 1;\n", "c.rs": "fn main() {}\n"})
    runner = FakeRunner()
    report = run_checks(root, propose(root, {"a.py": "a = 2\n", "b.js": "let b = 2;\n", "c.rs": "fn main() { }\n"}), "none", runner, tmp_path / "work")
    calls = runner.compile_calls()
    assert [c[1][0] for c in calls] == ["python", "node"]  # one call per supported file, in path order
    assert calls[0][1][-1] == "a.py" and calls[1][1][-2:] == ("--check", "./b.js")
    compiled = by_id(report)["compiles"]
    assert compiled.status == PASSED and "c.rs" in compiled.detail  # it says which file nobody checked
    only_rust = project(tmp_path / "two", {"c.rs": "fn main() {}\n"})
    only = run_checks(only_rust, propose(only_rust, {"c.rs": "fn main() { }\n"}), "none", FakeRunner(), tmp_path / "work2")
    assert by_id(only)["compiles"].status == COULD_NOT_RUN and "c.rs" in by_id(only)["compiles"].detail


def test_a_compile_that_runs_out_of_time_is_could_not_run(tmp_path):
    root = project(tmp_path, BASE)
    report = run_checks(root, propose(root, EDIT), "none", FakeRunner(lambda *a: RunResult(None, "", "", True, False)), tmp_path / "work")
    assert by_id(report)["compiles"].status == COULD_NOT_RUN


# ---- tests, before and after ----------------------------------------------------------------------------------------------------------------


def test_tests_regressed_names_the_newly_failing_test(tmp_path):
    root = project(tmp_path, BASE)
    results = iter([unittest_run("tests.test_util.T.test_old"), unittest_run("tests.test_util.T.test_old", "tests.test_util.T.test_new")])

    def respond(image, folder, argv, limits):
        return next(results) if "unittest" in argv else OK

    report = run_checks(root, propose(root, EDIT), "python-unittest", FakeRunner(respond), tmp_path / "work")
    t = by_id(report)["tests"]
    assert t.status == FAILED
    assert report.tests["newly_failing"] == ["tests.test_util.T.test_new"]
    assert report.tests["compared_by"] == "names"
    assert report.outcome == "tests_regressed"
    assert "tests.test_util.T.test_new" in t.detail


def test_a_test_that_failed_before_is_not_a_regression(tmp_path):
    root = project(tmp_path, BASE)
    same = unittest_run("tests.test_util.T.test_old")
    report = run_checks(root, propose(root, EDIT), "python-unittest", FakeRunner(lambda i, f, argv, l: same if "unittest" in argv else OK), tmp_path / "work")
    t = by_id(report)["tests"]
    assert t.status == PASSED and "before" in t.detail  # "failed before the change too": not counted against it
    assert report.tests["newly_failing"] == []
    assert report.outcome == "nothing_found"


def test_tests_that_pass_before_and_after(tmp_path):
    root = project(tmp_path, BASE)
    report = run_checks(root, propose(root, EDIT), "python-unittest", FakeRunner(lambda i, f, argv, l: UT_OK if "unittest" in argv else OK), tmp_path / "work")
    assert by_id(report)["tests"].status == PASSED
    assert report.tests["before"]["ran"] == 3 and report.tests["after"]["ran"] == 3
    assert report.outcome == "nothing_found"


def test_missing_module_means_could_not_run_and_the_after_run_is_skipped(tmp_path):
    root = project(tmp_path, BASE)
    missing = RunResult(1, "", "ERROR: tests.test_util (unittest.loader._FailedTest.tests.test_util)\nModuleNotFoundError: No module named 'requests'\nRan 1 test in 0.0s\n\nFAILED (errors=1)\n", False, False)
    runner = FakeRunner(lambda i, f, argv, l: missing if "unittest" in argv else OK)
    report = run_checks(root, propose(root, EDIT), "python-unittest", runner, tmp_path / "work")
    t = by_id(report)["tests"]
    assert t.status == COULD_NOT_RUN and "requests" in t.detail
    assert len(runner.test_calls()) == 1  # the unchanged copy decided it: the changed one was never run
    assert report.tests["after"] is None


def test_zero_tests_is_could_not_run_not_passed(tmp_path):
    root = project(tmp_path, BASE)
    none = RunResult(5, "", "\n----------------------------------------------------------------------\nRan 0 tests in 0.000s\n\nNO TESTS RAN\n", False, False)
    report = run_checks(root, propose(root, EDIT), "python-unittest", FakeRunner(lambda i, f, argv, l: none if "unittest" in argv else OK), tmp_path / "work")
    t = by_id(report)["tests"]
    assert t.status == COULD_NOT_RUN and "no tests" in t.detail.lower()


def test_a_run_that_runs_out_of_time_before_the_change_is_could_not_run(tmp_path):
    root = project(tmp_path, BASE)
    slow = RunResult(None, "", "", True, False)
    report = run_checks(root, propose(root, EDIT), "python-unittest", FakeRunner(lambda i, f, argv, l: slow if "unittest" in argv else OK), tmp_path / "work")
    t = by_id(report)["tests"]
    assert t.status == COULD_NOT_RUN and "out of time" in t.detail


def test_tests_that_run_out_of_time_only_after_the_change_are_a_finding(tmp_path):
    root = project(tmp_path, BASE)
    results = iter([UT_OK, RunResult(None, "", "", True, False)])
    report = run_checks(root, propose(root, EDIT), "python-unittest", FakeRunner(lambda i, f, argv, l: next(results) if "unittest" in argv else OK), tmp_path / "work")
    t = by_id(report)["tests"]
    assert t.status == FAILED and report.outcome == "tests_regressed"
    assert "out of time" in t.detail and "exit code" not in t.detail  # the reason is the timeout, not a made-up exit code (a timed-out run has none)


def test_tests_that_found_nothing_to_run_only_after_the_change_are_a_finding_that_says_why(tmp_path):
    root = project(tmp_path, BASE)
    none = RunResult(5, "", "\n----------------------------------------------------------------------\nRan 0 tests in 0.000s\n\nNO TESTS RAN\n", False, False)
    results = iter([UT_OK, none])
    report = run_checks(root, propose(root, EDIT), "python-unittest", FakeRunner(lambda i, f, argv, l: next(results) if "unittest" in argv else OK), tmp_path / "work")
    t = by_id(report)["tests"]
    assert t.status == FAILED and report.outcome == "tests_regressed"
    assert "No tests were found after the change" in t.detail and "3 ran before it" in t.detail  # not the unrelated "exit code" reason it would otherwise fall into


def test_a_before_run_that_is_not_the_test_runners_own_output_is_could_not_run_and_the_after_run_is_skipped(tmp_path):
    root = project(tmp_path, BASE)
    crashed = RunResult(139, "", "Segmentation fault\n", False, False)
    runner = FakeRunner(lambda i, f, argv, l: crashed if "unittest" in argv else OK)
    report = run_checks(root, propose(root, EDIT), "python-unittest", runner, tmp_path / "work")
    t = by_id(report)["tests"]
    assert t.status == COULD_NOT_RUN and "not the test runner's own" in t.detail and "139" in t.detail
    assert len(runner.test_calls()) == 1  # the unchanged copy decided it: nothing could be compared, so the changed one was never run
    assert report.tests["after"] is None


def test_a_test_run_after_the_change_that_exits_zero_and_printed_nothing_of_the_runners_own_is_never_a_pass(tmp_path):
    # Slice BB task 3 (slice AU review, Minor): the test command is ours, so this only happens when the project's own code ends the process (an `os._exit(0)` at import): nothing shows that a
    # test ran, and "The tests pass after the change" would be said about no test at all.
    root = project(tmp_path, BASE)
    results = iter([UT_OK, RunResult(0, "", "", False, False)])
    report = run_checks(root, propose(root, EDIT), "python-unittest", FakeRunner(lambda i, f, argv, l: next(results) if "unittest" in argv else OK), tmp_path / "work")
    t = by_id(report)["tests"]
    assert t.status == FAILED and report.outcome == "tests_regressed"
    assert "printed nothing of the test runner's own" in t.detail and "3 ran before it" in t.detail
    assert "tests pass" not in t.detail  # the sentence a pass would have used


def test_a_before_run_that_exits_zero_and_printed_nothing_of_the_runners_own_is_could_not_run_and_the_after_run_is_skipped(tmp_path):
    root = project(tmp_path, BASE)
    runner = FakeRunner(lambda i, f, argv, l: RunResult(0, "", "", False, False) if "unittest" in argv else OK)
    report = run_checks(root, propose(root, EDIT), "python-unittest", runner, tmp_path / "work")
    t = by_id(report)["tests"]
    assert t.status == COULD_NOT_RUN and "printed nothing of the test runner's own" in t.detail
    assert len(runner.test_calls()) == 1  # nothing could be compared, so the changed copy was never run
    assert report.tests["after"] is None


def test_a_run_whose_output_was_cut_and_exits_zero_is_still_a_pass_by_its_exit_code(tmp_path):
    # The sandbox keeps the START of a long output, and a runner prints its `Ran N tests` line at the END: a chatty project that passes must not be turned into a failure by the cut.
    root = project(tmp_path, BASE)
    cut = RunResult(0, "noise\n" * 100, "", False, True)
    report = run_checks(root, propose(root, EDIT), "python-unittest", FakeRunner(lambda i, f, argv, l: cut if "unittest" in argv else OK), tmp_path / "work")
    assert by_id(report)["tests"].status == PASSED


def test_a_silent_run_after_a_cut_off_run_before_it_does_not_claim_a_count_for_the_run_before(tmp_path):
    root = project(tmp_path, BASE)
    results = iter([RunResult(0, "noise\n" * 100, "", False, True), RunResult(0, "", "", False, False)])
    report = run_checks(root, propose(root, EDIT), "python-unittest", FakeRunner(lambda i, f, argv, l: next(results) if "unittest" in argv else OK), tmp_path / "work")
    t = by_id(report)["tests"]
    assert t.status == FAILED and "printed nothing of the test runner's own" in t.detail
    assert "ran before it" not in t.detail  # the run before was cut, so there is no count to give (it would have said "0")


def test_unparsed_failure_compares_by_exit_code_and_says_so(tmp_path):
    root = project(tmp_path, BASE)
    results = iter([UT_OK, RunResult(1, "boom\n", "", False, False)])
    report = run_checks(root, propose(root, EDIT), "python-unittest", FakeRunner(lambda i, f, argv, l: next(results) if "unittest" in argv else OK), tmp_path / "work")
    assert report.outcome == "tests_regressed"
    assert report.tests["compared_by"] == "exit_code"
    assert "exit code" in by_id(report)["tests"].detail


def test_a_module_that_only_the_change_cannot_import_is_a_failure_that_says_both_ways_it_can_happen(tmp_path):
    # changed after the independent review (I2): the tests ran fine before, so the sandbox has everything the project needed; a module they cannot import AFTER the change is the change's doing,
    # whether it is a typo or a missed rename (the likely mistake) or a new dependency the sandbox does not have. Calling it "could not run" let a plain break come out as "nothing found".
    root = project(tmp_path, BASE)
    needs = RunResult(1, "", "ModuleNotFoundError: No module named 'helperz'\nRan 1 test in 0.0s\n\nFAILED (errors=1)\n", False, False)
    results = iter([UT_OK, needs])
    report = run_checks(root, propose(root, EDIT), "python-unittest", FakeRunner(lambda i, f, argv, l: next(results) if "unittest" in argv else OK), tmp_path / "work")
    t = by_id(report)["tests"]
    assert t.status == FAILED and report.outcome == "tests_regressed"
    assert "helperz" in t.detail and "did not need before" in t.detail
    assert "dependency" in t.detail.lower() and "does not exist" in t.detail  # both ways it can happen are said, none is guessed


def test_choosing_no_tests_runs_none_and_says_so(tmp_path):
    root = project(tmp_path, BASE)
    runner = FakeRunner()
    report = run_checks(root, propose(root, EDIT), "none", runner, tmp_path / "work")
    t = by_id(report)["tests"]
    assert t.status == COULD_NOT_RUN and "chose" in t.detail
    assert runner.test_calls() == []
    assert any("Tests" in line for line in report.did_not_run)


def test_node_tests_use_the_node_image_and_the_tap_reporter(tmp_path):
    root = project(tmp_path, {"a.test.js": "x\n", "a.js": "let a = 1;\n"})
    tap = RunResult(0, "TAP version 13\nok 1 - a\n# tests 1\n# pass 1\n# fail 0\n", "", False, False)
    runner = FakeRunner(lambda i, f, argv, l: tap if "--test" in argv else OK)
    report = run_checks(root, propose(root, {"a.js": "let a = 2;\n"}), "node-test", runner, tmp_path / "work")
    image, argv, _ = runner.test_calls()[0]
    assert image.startswith("node:") and argv == ("node", "--test", "--test-reporter=tap")
    assert by_id(report)["tests"].status == PASSED


def test_the_sandbox_is_asked_for_the_unchanged_copy_first_and_the_changed_one_after(tmp_path):
    root = project(tmp_path, BASE)
    seen = []

    def respond(image, folder, argv, limits):
        if "unittest" in argv:
            seen.append((folder / "src/util.py").read_text(encoding="utf-8"))
            return UT_OK
        return OK

    run_checks(root, propose(root, EDIT), "python-unittest", FakeRunner(respond), tmp_path / "work")
    assert seen == [BASE["src/util.py"], EDIT["src/util.py"]]


def test_tests_use_the_larger_limits_and_compile_the_defaults(tmp_path):
    root = project(tmp_path, BASE)
    runner = FakeRunner(lambda i, f, argv, l: UT_OK if "unittest" in argv else OK)
    run_checks(root, propose(root, EDIT), "python-unittest", runner, tmp_path / "work")
    assert all(c[2].timeout_s == 120 and c[2].memory == "512m" for c in runner.test_calls())
    assert all(c[2] == Limits() for c in runner.compile_calls())


# ---- what is shown --------------------------------------------------------------------------------------------------------------------------


def test_output_is_clean_and_clipped(tmp_path):
    root = project(tmp_path, BASE)
    flood = RunResult(1, "", "\x1b[2J" + "boom " * 20_000 + "\x1b[31mred", False, True)
    report = run_checks(root, propose(root, EDIT), "none", FakeRunner(lambda *a: flood), tmp_path / "work")
    for c in report.checks:
        assert "\x1b" not in c.output and len(c.output) <= 4_003
    assert "\x1b" not in str(report.as_dict())


# ---- the sandbox's own cut is carried on the item that shows it (slice BD) ----------------------------------------------------------------------
# The sandbox keeps only the START of what a command printed (`RunResult.truncated`), and the check then keeps the END of that for the page, so the box can be missing the real end of the output.
# `output_cut` says so for the output an item SHOWS: the run it displays, never the other one, and never an item that shows nothing of the sandbox's.

CUT_RUN = RunResult(1, "noise\n" * 100, "", False, True)  # chatty, cut, and not the runner's own output


def run_with(tmp_path, respond, tests="python-unittest", files=None):
    root = project(tmp_path, files or BASE)
    edit = EDIT if files is None else {name: text + "# changed\n" for name, text in files.items()}
    return run_checks(root, propose(root, edit), tests, FakeRunner(respond), tmp_path / "work")


def test_a_result_carries_the_flag_and_it_is_false_unless_set():
    assert CheckResult("tests", "t", PASSED).as_dict()["output_cut"] is False
    assert CheckResult("tests", "t", PASSED, "d", "o", output_cut=True).as_dict()["output_cut"] is True


def test_every_item_of_a_plain_report_says_nothing_was_cut(tmp_path):
    report = run_with(tmp_path, lambda i, f, argv, l: UT_OK if "unittest" in argv else OK)
    items = report.as_dict()["checks"]
    assert items and all(item["output_cut"] is False for item in items)


def test_the_tests_item_says_so_when_the_run_it_shows_was_cut(tmp_path):
    results = iter([UT_OK, CUT_RUN])  # the run after the change prints more than the sandbox keeps, and fails by exit code only
    report = run_with(tmp_path, lambda i, f, argv, l: next(results) if "unittest" in argv else OK)
    t = by_id(report)["tests"]
    assert t.status == FAILED and "noise" in t.output and t.output_cut is True


def test_the_tests_item_does_not_borrow_the_cut_of_the_run_it_does_not_show(tmp_path):
    results = iter([RunResult(0, "noise\n" * 100, "", False, True), UT_OK])  # the run BEFORE was cut, the one after was whole and is the one shown
    report = run_with(tmp_path, lambda i, f, argv, l: next(results) if "unittest" in argv else OK)
    t = by_id(report)["tests"]
    assert t.status == PASSED and t.output_cut is False


def test_a_blocked_baseline_shows_the_run_before_and_says_if_that_one_was_cut(tmp_path):
    runner = FakeRunner(lambda i, f, argv, l: CUT_RUN if "unittest" in argv else OK)
    root = project(tmp_path, BASE)
    report = run_checks(root, propose(root, EDIT), "python-unittest", runner, tmp_path / "work")
    t = by_id(report)["tests"]
    assert t.status == COULD_NOT_RUN and "not the test runner's own" in t.detail  # nothing could be compared, so the changed copy was never run
    assert len(runner.test_calls()) == 1 and "noise" in t.output and t.output_cut is True


def test_a_sandbox_that_goes_away_after_the_first_run_shows_that_run_and_says_if_it_was_cut(tmp_path):
    calls = []

    def respond(image, folder, argv, limits):
        if "unittest" not in argv:
            return OK
        calls.append(argv)
        return RunResult(0, "noise\n" * 100, "", False, True) if len(calls) == 1 else SandboxUnavailable("Not run. The sandbox went away.")

    t = by_id(run_with(tmp_path, respond))["tests"]
    assert t.status == COULD_NOT_RUN and "went away" in t.detail and "noise" in t.output and t.output_cut is True


def test_a_compile_complaint_that_was_cut_says_so(tmp_path):
    report = run_with(tmp_path, lambda i, f, argv, l: RunResult(1, "", "SyntaxError: " + "x" * 50, False, True) if "-c" in argv else OK, tests="none")
    compiled = by_id(report)["compiles"]
    assert compiled.status == FAILED and "SyntaxError" in compiled.output and compiled.output_cut is True


def test_a_compile_complaint_that_was_whole_does_not_say_so(tmp_path):
    report = run_with(tmp_path, lambda i, f, argv, l: RunResult(1, "", "SyntaxError: x", False, False) if "-c" in argv else OK, tests="none")
    compiled = by_id(report)["compiles"]
    assert compiled.status == FAILED and compiled.output and compiled.output_cut is False


def test_a_compile_that_passed_shows_nothing_so_says_nothing_even_if_the_sandbox_cut_its_chatter(tmp_path):
    report = run_with(tmp_path, lambda i, f, argv, l: RunResult(0, "chatter\n" * 100, "", False, True) if "-c" in argv else OK, tests="none")
    compiled = by_id(report)["compiles"]
    assert compiled.status == PASSED and compiled.output == "" and compiled.output_cut is False


@pytest.mark.parametrize("cut_file", ["a.py", "b.py"])
def test_of_two_failing_files_a_cut_complaint_from_either_is_enough(tmp_path, cut_file):
    def respond(image, folder, argv, limits):
        if "-c" not in argv:
            return OK
        return RunResult(1, "", f"SyntaxError in {argv[-1]}", False, argv[-1] == cut_file)

    report = run_with(tmp_path, respond, tests="none", files={"a.py": "a = 1\n", "b.py": "b = 1\n"})
    compiled = by_id(report)["compiles"]
    assert compiled.status == FAILED and "a.py" in compiled.output and "b.py" in compiled.output and compiled.output_cut is True


def test_a_cut_run_of_a_file_that_compiled_does_not_make_another_files_whole_complaint_look_cut(tmp_path):
    def respond(image, folder, argv, limits):
        if "-c" not in argv:
            return OK
        if argv[-1] == "a.py":
            return RunResult(1, "", "SyntaxError in a.py", False, False)  # a.py fails, and its whole complaint is shown
        return RunResult(0, "chatter\n" * 100, "", False, True)  # b.py compiles; the sandbox cut its chatter, which is not shown anywhere

    report = run_with(tmp_path, respond, tests="none", files={"a.py": "a = 1\n", "b.py": "b = 1\n"})
    compiled = by_id(report)["compiles"]
    assert compiled.status == FAILED and "a.py" in compiled.output and "chatter" not in compiled.output and compiled.output_cut is False


def test_items_that_never_show_the_sandbox_s_output_never_say_it_was_cut(tmp_path):
    flood = RunResult(1, "", "boom " * 20_000, False, True)  # every sandbox answer is cut
    report = run_with(tmp_path, lambda *a: flood, tests="none")
    flags = {item.id: item.output_cut for item in report.checks}
    assert flags["same_files"] is False and flags["patch_applies"] is False  # the files check and git's own text are not the sandbox's
    assert flags["compiles"] is True  # while the compile item, which does show it, says so


# ---- the sandbox is not there ---------------------------------------------------------------------------------------------------------------


def test_no_sandbox_everything_that_needs_it_could_not_run(tmp_path):
    root = project(tmp_path, BASE)
    report = run_checks(root, propose(root, EDIT), "python-unittest", FakeRunner(lambda *a: SandboxUnavailable("Not run. Docker is not installed.")), tmp_path / "work")
    got = by_id(report)
    assert got["compiles"].status == COULD_NOT_RUN and "Docker is not installed" in got["compiles"].detail
    assert got["tests"].status == COULD_NOT_RUN and "Docker is not installed" in got["tests"].detail
    assert got["same_files"].status == PASSED
    assert len(report.did_not_run) >= 2


@pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")
def test_with_only_git_the_patch_check_alone_is_nothing_found(tmp_path):
    root = project(tmp_path, BASE)
    report = run_checks(root, propose(root, EDIT), "python-unittest", FakeRunner(lambda *a: SandboxUnavailable("Not run. no sandbox")), tmp_path / "work")
    assert by_id(report)["patch_applies"].status == PASSED
    assert report.outcome == "nothing_found"
    assert "not proof" in headline(report.outcome, report.did_not_run)


def test_nothing_could_run_is_not_run(tmp_path, monkeypatch):
    root = project(tmp_path, BASE)
    monkeypatch.setattr(checks, "_find_git", lambda: None)
    report = run_checks(root, propose(root, EDIT), "python-unittest", FakeRunner(lambda *a: SandboxUnavailable("Not run. no sandbox")), tmp_path / "work")
    assert report.outcome == "not_run"  # "the files are as the run read them" is a precondition, not a finding
    assert by_id(report)["same_files"].status == PASSED


# ---- the verdict and its sentence -----------------------------------------------------------------------------------------------------------


def cr(check_id: str, status: str) -> CheckResult:
    return CheckResult(check_id, check_id, status, "")


def test_verdict_order():
    ok = [cr("same_files", PASSED), cr("patch_applies", PASSED), cr("compiles", PASSED), cr("tests", PASSED)]
    swap = lambda **over: [cr(c.id, over.get(c.id, c.status)) for c in ok]  # noqa: E731
    assert verdict_of(ok) == "nothing_found"
    assert verdict_of(swap(tests=FAILED)) == "tests_regressed"
    assert verdict_of(swap(tests=FAILED, compiles=FAILED)) == "syntax_errors"
    assert verdict_of(swap(tests=FAILED, compiles=FAILED, patch_applies=FAILED)) == "patch_fails"
    assert verdict_of(swap(tests=FAILED, compiles=FAILED, patch_applies=FAILED, same_files=FAILED)) == "stale"
    only_precondition = [cr("same_files", PASSED), cr("patch_applies", COULD_NOT_RUN), cr("compiles", COULD_NOT_RUN), cr("tests", COULD_NOT_RUN)]
    assert verdict_of(only_precondition) == "not_run"
    assert verdict_of(swap(patch_applies=COULD_NOT_RUN, compiles=COULD_NOT_RUN)) == "nothing_found"  # tests passed
    assert set(OUTCOMES) == {"stale", "patch_fails", "syntax_errors", "tests_regressed", "nothing_found", "not_run"}


def test_the_headline_never_claims_more():
    for outcome in OUTCOMES:
        text = headline(outcome, ["Compiles: no checker for this kind of file: c.rs"]).lower()
        for word in ("works", "safe", "correct", "tested", "verified"):
            assert word not in text, (outcome, word)
        assert "no checker for this kind of file: c.rs" in text  # every headline names what did not run
    assert "not proof" in headline("nothing_found", [])
    assert "did not run" not in headline("nothing_found", []).lower()


# ---- the copy and the project ---------------------------------------------------------------------------------------------------------------


def test_the_copy_is_removed_even_when_a_check_raises(tmp_path):
    root = project(tmp_path, BASE)
    work = tmp_path / "work"

    def boom(image, folder, argv, limits):
        raise RuntimeError("the sandbox library broke")

    with pytest.raises(RuntimeError):
        run_checks(root, propose(root, EDIT), "none", FakeRunner(boom), work)
    assert not work.exists()


def test_the_copy_is_removed_after_a_normal_run_and_after_a_stale_one(tmp_path):
    root = project(tmp_path, BASE)
    run_checks(root, propose(root, EDIT), "none", FakeRunner(), tmp_path / "w1")
    assert not (tmp_path / "w1").exists()
    proposals = propose(root, EDIT)
    (root / "src/util.py").write_bytes(b"x\n")
    run_checks(root, proposals, "none", FakeRunner(), tmp_path / "w2")
    assert not (tmp_path / "w2").exists()


def test_a_project_too_large_to_copy_is_refused_and_leaves_nothing(tmp_path, monkeypatch):
    from skillforge.conductor import check_copy

    monkeypatch.setattr(check_copy, "COPY_MAX_FILES", 1)
    root = project(tmp_path, BASE)
    proposals = propose(root, EDIT)
    with pytest.raises(CheckRefused):
        run_checks(root, proposals, "none", FakeRunner(), tmp_path / "work")
    assert not (tmp_path / "work").exists()


def test_an_unknown_test_choice_or_no_proposals_is_refused(tmp_path):
    root = project(tmp_path, BASE)
    with pytest.raises(ValueError):
        run_checks(root, propose(root, EDIT), "pytest", FakeRunner(), tmp_path / "work")
    with pytest.raises(ValueError):
        run_checks(root, [], "none", FakeRunner(), tmp_path / "work")


# ---- the real runner's contract (no container is started) -------------------------------------------------------------------------------------


def stub_execute(returncode=0, stdout=b"", stderr=b""):
    commands = []

    def execute(cmd, **kwargs):
        commands.append(cmd)
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)

    execute.commands = commands
    return execute


def ready() -> SandboxStatus:
    return SandboxStatus(True, "ready", "linux", ("docker",), False)


def test_the_sandbox_runner_keeps_every_isolation_flag(tmp_path):
    execute = stub_execute()
    runner = SandboxCheckRunner(probe=ready, execute=execute)
    result = runner("python:3.13-slim", tmp_path, ["python", "-V"], Limits(timeout_s=120, memory="512m"))
    cmd = execute.commands[0]
    assert result.exit_code == 0
    for flag in ("--network", "none", "--read-only", "--cap-drop", "ALL", "--pull", "never"):
        assert flag in cmd
    assert cmd[cmd.index("--memory") + 1] == "512m"
    assert f"{tmp_path.resolve()}:/skill:ro" in cmd  # the copy is mounted read-only


def test_the_sandbox_runner_says_when_there_is_no_sandbox(tmp_path):
    runner = SandboxCheckRunner(probe=lambda: SandboxStatus(False, "Docker is not installed."), execute=stub_execute())
    assert runner.status() == (False, "Docker is not installed.")
    with pytest.raises(SandboxUnavailable) as gone:
        runner("python:3.13-slim", tmp_path, ["python"], Limits())
    assert "Docker is not installed" in str(gone.value)


def test_the_sandbox_runner_looks_again_after_a_failed_probe_but_remembers_a_good_one(tmp_path):
    answers = iter([SandboxStatus(False, "not yet"), ready(), ready()])
    probed = []

    def probe():
        probed.append(1)
        return next(answers)

    runner = SandboxCheckRunner(probe=probe, execute=stub_execute())
    assert runner.status()[0] is False  # Docker started later must be noticed
    assert runner.status()[0] is True
    assert runner.status()[0] is True
    assert len(probed) == 2


def test_an_image_that_is_not_there_is_image_not_pulled(tmp_path):
    execute = stub_execute(returncode=125, stderr=b"Unable to find image 'node:22-slim' locally")
    runner = SandboxCheckRunner(probe=ready, execute=execute)
    with pytest.raises(ImageNotPulled) as missing:
        runner("node:22-slim", tmp_path, ["node", "-v"], Limits())
    assert "node:22-slim" in str(missing.value)


def test_a_docker_that_cannot_be_started_is_no_sandbox_not_a_crash(tmp_path):
    def broken(cmd, **kwargs):
        raise OSError("no such file")

    runner = SandboxCheckRunner(probe=ready, execute=broken)
    with pytest.raises(SandboxUnavailable):
        runner("python:3.13-slim", tmp_path, ["python"], Limits())


def test_git_is_called_without_a_shell_and_outside_any_parent_repository(tmp_path, monkeypatch):
    if not HAS_GIT:
        pytest.skip("git is not on this machine")
    root = project(tmp_path, BASE)
    seen = {}
    real = subprocess.run

    def spy(cmd, **kwargs):
        if isinstance(cmd, list) and "apply" in cmd:
            seen.update(cmd=cmd, env=kwargs.get("env"), cwd=kwargs.get("cwd"), shell=kwargs.get("shell"))
        return real(cmd, **kwargs)

    monkeypatch.setattr(checks.subprocess, "run", spy)
    monkeypatch.setenv("GIT_INDEX_FILE", "somewhere-else")  # git's own variables from this process never reach the call
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    run_checks(root, propose(root, EDIT), "none", FakeRunner(), tmp_path / "work")
    assert "GIT_INDEX_FILE" not in seen["env"] and "GIT_CONFIG_COUNT" not in seen["env"]
    assert seen["cmd"][1:] == ["apply", "--check", "-"] and not seen["shell"]
    assert seen["env"]["GIT_CEILING_DIRECTORIES"]  # git may not climb out of the copy's folder and find somebody's repository
    # and it may not take the copy for a repository either (the independent review's finding): git is pointed at an empty repository of its own, away from the copy and from the person's folder
    own = Path(seen["env"]["GIT_DIR"]).resolve()
    assert own != (tmp_path / "work").resolve() and (tmp_path / "work").resolve() not in own.parents and root.resolve() not in own.parents
    assert Path(seen["env"]["GIT_WORK_TREE"]).resolve() == (tmp_path / "work").resolve()
    assert seen["env"]["GIT_CONFIG_NOSYSTEM"] == "1" and seen["env"]["GIT_CONFIG_GLOBAL"] == os.devnull  # none of the person's own git settings apply


# ---- after the independent review: the host's git (C1) ------------------------------------------------------------------------------------


HOSTILE_CONFIG = '[core]\n\tbare = true\n[filter "x"]\n\tclean = "sh -c \\"echo ran-on-host > ../MARKER; cat\\""\n'  # a filter: a shell command git runs on every file it reads through it
LOOKS_LIKE_A_BARE_REPOSITORY = {
    "HEAD": "ref: refs/heads/main\n", "objects/keep": "x", "refs/keep": "x", "info/attributes": "* filter=x\n", "config": HOSTILE_CONFIG, "a.txt": "one\ntwo\n",
}


def planted_command_runs_when_git_is_left_to_itself(tmp_path: Path, root: Path, *, own_repository: bool = False) -> bool:
    """The control: does the planted command REALLY run on this machine when git is not guarded? (If it does not, a test that says it did not run proves nothing, so the test is skipped.)
    `own_repository`: git is given an empty repository of its own and the copy as its work tree, which is the layout the guard uses (so somebody's own settings could apply)."""
    git = shutil.which("git") or "git"
    control = tmp_path / "control" / "copy"
    shutil.copytree(root, control)
    env = dict(os.environ)
    if own_repository:
        repo = tmp_path / "control" / "repo"
        subprocess.run([git, "init", "-q", "--template=", str(repo)], capture_output=True, check=True, timeout=30)
        env.update(GIT_DIR=str(repo / ".git"), GIT_WORK_TREE=str(control))
    patch = checks.patch_text(propose(root, {"a.txt": "one\nthree\n"}))
    subprocess.run([git, "apply", "--check", "-"], input=patch.encode(), cwd=control, env=env, capture_output=True, timeout=30)
    return (tmp_path / "control" / "MARKER").exists()


@pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")
def test_a_project_that_looks_like_a_git_repository_cannot_make_the_hosts_git_run_its_command(tmp_path):
    root = project(tmp_path, LOOKS_LIKE_A_BARE_REPOSITORY)
    if not planted_command_runs_when_git_is_left_to_itself(tmp_path, root):
        pytest.skip("git does not run the planted command on this machine, so there is nothing to guard against")
    marker = tmp_path / "work" / "MARKER"  # where the command writes, relative to the copy: `../MARKER`
    report = run_checks(root, propose(root, {"a.txt": "one\nthree\n"}), "none", FakeRunner(), tmp_path / "work" / "copy")
    assert not marker.exists(), "the project's own command ran on the host"
    assert by_id(report)["patch_applies"].status == PASSED  # the patch is still tried, on a copy git treats as plain files


@pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")
def test_a_git_that_cannot_make_its_own_empty_repository_is_could_not_run_not_failed(tmp_path, monkeypatch):
    root = project(tmp_path, BASE)
    real = subprocess.run

    def refuse_init(cmd, **kwargs):
        if isinstance(cmd, list) and "init" in cmd:
            return subprocess.CompletedProcess(cmd, 1, b"", b"no space left")
        return real(cmd, **kwargs)

    monkeypatch.setattr(checks.subprocess, "run", refuse_init)
    report = run_checks(root, propose(root, EDIT), "none", FakeRunner(), tmp_path / "work")
    patch = by_id(report)["patch_applies"]
    assert patch.status == COULD_NOT_RUN and "empty repository" in patch.detail  # the patch was not tried: that is not a pass and not a fault of the patch


@pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")
@pytest.mark.parametrize("how", ["GIT_CONFIG_GLOBAL", "HOME"])
def test_the_persons_own_git_settings_never_apply_to_the_patch_check(tmp_path, monkeypatch, how):
    root = project(tmp_path, {"a.txt": "one\ntwo\n", ".gitattributes": "* filter=x\n"})  # the project names a filter; only somebody's settings could define it
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text('[filter "x"]\n\tclean = "sh -c \\"echo ran-on-host > ../MARKER; cat\\""\n')
    if how == "GIT_CONFIG_GLOBAL":
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / ".gitconfig"))
    else:
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setenv("USERPROFILE", str(home))
    if not planted_command_runs_when_git_is_left_to_itself(tmp_path, root, own_repository=True):
        pytest.skip("git does not read that setting on this machine, so there is nothing to guard against")
    report = run_checks(root, propose(root, {"a.txt": "one\nthree\n"}), "none", FakeRunner(), tmp_path / "work" / "copy")
    assert not (tmp_path / "work" / "MARKER").exists(), "a command from the person's own git settings ran on the project's files"
    assert by_id(report)["patch_applies"].status == PASSED


# ---- after the independent review: a worse after-run is never a pass (I1, I2) -----------------------------------------------------------


def run_with_tests(tmp_path, before: RunResult, after: RunResult, tests: str = "python-unittest"):
    """Run the checks with these two answers from the sandbox to the test command (compiling is answered with OK)."""
    root = project(tmp_path, BASE)
    results = iter([before, after])
    key = "unittest" if tests == "python-unittest" else "--test"
    report = run_checks(root, propose(root, EDIT), tests, FakeRunner(lambda i, f, argv, l: next(results) if key in argv else OK), tmp_path / "work")
    return report, by_id(report)["tests"]


def test_a_second_failing_test_with_the_same_title_is_a_finding(tmp_path):
    once = RunResult(1, "TAP version 13\nnot ok 1 - adds\n# tests 2\n# pass 1\n# fail 1\n", "", False, False)
    twice = RunResult(1, "TAP version 13\nnot ok 1 - adds\nnot ok 2 - adds\n# tests 2\n# pass 0\n# fail 2\n", "", False, False)
    report, t = run_with_tests(tmp_path, once, twice, "node-test")
    assert t.status == FAILED and report.outcome == "tests_regressed"
    assert report.tests["newly_failing"] == ["adds"] and report.tests["compared_by"] == "names"


def test_output_cut_after_the_change_is_never_a_pass_even_when_every_name_read_failed_before(tmp_path):
    # the sandbox keeps the START of a long output, so a failure printed after the cut is lost: the names that remain are the old ones and would say "nothing new"
    before = unittest_run("tests.t.A.test_a")
    cut = RunResult(1, "", unittest_run("tests.t.A.test_a").stderr, False, True)
    report, t = run_with_tests(tmp_path, before, cut)
    assert t.status == COULD_NOT_RUN and "cut" in t.detail.lower()
    assert any("Tests, before and after" in line for line in report.did_not_run)  # and the headline says so
    assert report.tests["after"]["truncated"] is True and report.tests["before"]["truncated"] is False  # the record keeps WHY, so the page and any later reader can too


def test_output_cut_after_the_change_when_the_tests_passed_before_is_a_failure_by_exit_code(tmp_path):
    cut = RunResult(1, "", unittest_run("tests.t.A.test_a").stderr, False, True)
    report, t = run_with_tests(tmp_path, UT_OK, cut)
    assert t.status == FAILED and report.outcome == "tests_regressed"
    assert report.tests["compared_by"] == "exit_code" and "cut" in t.detail.lower()  # the page says it compared by exit code only


def test_failures_that_could_not_all_be_named_are_never_called_the_same_as_the_old_ones(tmp_path):
    # the summary says two tests went wrong and only the old one could be read: the second may be new
    after = RunResult(1, "", "FAIL: test_a (tests.t.A.test_a)\nRan 3 tests in 0.1s\n\nFAILED (failures=2)\n", False, False)
    report, t = run_with_tests(tmp_path, unittest_run("tests.t.A.test_a"), after)
    assert t.status == COULD_NOT_RUN and "could not be named" in t.detail


def test_tests_that_fail_before_and_after_with_no_name_to_compare_are_could_not_run_not_passed(tmp_path):
    after = RunResult(1, "", "Ran 3 tests in 0.1s\n\nFAILED\n", False, False)
    report, t = run_with_tests(tmp_path, unittest_run("tests.t.A.test_a"), after)
    assert t.status == COULD_NOT_RUN and "cannot be said" in t.detail
    assert any("Tests, before and after" in line for line in report.did_not_run)


def test_a_run_that_passes_is_a_pass_even_if_it_prints_the_phrase_a_test_expects(tmp_path):
    # a test that asserts an import fails prints "No module named" and still passes: only a run that FAILED can be one that could not import
    prints = RunResult(0, "", "No module named 'x' is what this test expects\n..\n----------------------------------------------------------------------\nRan 2 tests in 0.1s\n\nOK\n", False, False)
    report, t = run_with_tests(tmp_path, prints, prints)
    assert t.status == PASSED
    assert report.tests["before"]["ran"] == 2 and report.tests["after"] is not None  # the before run was not turned into "could not run"


# ---- after the independent review: time and memory (I3) ---------------------------------------------------------------------------------


def test_no_sandbox_call_starts_after_the_checks_overall_time_is_used_up(tmp_path):
    root = project(tmp_path, BASE)
    reads: list[int] = []

    def clock() -> float:
        reads.append(1)
        return 0.0 if len(reads) <= 2 else checks.CHECK_DEADLINE_S + 1.0  # the count starts at the first look; the first call is in time and everything after is not

    runner = FakeRunner(lambda i, f, argv, l: UT_OK if "unittest" in argv else OK)
    report = run_checks(root, propose(root, EDIT), "python-unittest", runner, tmp_path / "work", clock=clock)
    assert len(runner.calls) == 1  # only the run of the tests before the change
    got = by_id(report)
    assert got["compiles"].status == COULD_NOT_RUN and "overall time" in got["compiles"].detail
    assert got["tests"].status == COULD_NOT_RUN and "overall time" in got["tests"].detail
    assert checks.CHECK_DEADLINE_S == 480  # the doc's "about ten minutes at most" is this plus the one call that was running (120 s) and git (30 s)


def test_the_check_runner_reads_a_runs_output_through_the_bounded_reader_by_default():
    assert SandboxCheckRunner(probe=ready)._execute is bounded_run


# ---- slice AV: the packages step, pytest, and the folder the tests run from -------------------------------------------------------------------

LAYOUT = {
    "backend/src/util.py": "def add(a, b):\n    return a + b\n",
    "backend/tests/test_util.py": "import unittest\n",
    "backend/requirements.txt": "left-pad==1.3.0\n",
    "package.json": "{}\n",
    "pyproject.toml": "[project]\n",
}
LAYOUT_EDIT = {"backend/src/util.py": "def add(a, b):\n    return a - b\n"}
PYTEST_PASS = RunResult(0, (Path(__file__).parent / "fixtures" / "pytest" / "pass.txt").read_text(encoding="utf-8"), "", False, False)
PYTEST_FAIL = RunResult(1, (Path(__file__).parent / "fixtures" / "pytest" / "fail.txt").read_text(encoding="utf-8"), "", False, False)


def answer_tests(*answers: RunResult):
    """A runner whose test command (any suite) answers these in order and whose other calls (compiling) answer OK."""
    results = iter(answers)
    return FakeRunner(lambda i, f, argv, l: next(results) if ("unittest" in argv or "--test" in argv or "pytest" in argv) else OK)


def test_the_packages_row_follows_same_files_and_is_not_a_finding(tmp_path):
    root = project(tmp_path, LAYOUT)
    installer = FakeInstaller(installed(from_cache=True, packages=4))
    report = run_checks(root, propose(root, LAYOUT_EDIT), "python-unittest", answer_tests(UT_OK, UT_OK), tmp_path / "work", folder="backend", installer=installer)
    assert [c.id for c in report.checks] == ["same_files", "packages", "patch_applies", "compiles", "tests"]
    row = by_id(report)["packages"]
    assert row.status == PASSED and row.detail == installer.result.detail and row.title == "The project's packages"
    assert "packages" not in FINDING_CHECKS  # installing is not a finding: it can never make a change look checked, or worse
    assert verdict_of([CheckResult("same_files", "t", PASSED), CheckResult("packages", "t", PASSED)]) == "not_run"


def test_a_run_in_which_only_the_install_worked_is_still_not_run(tmp_path, monkeypatch):
    root = project(tmp_path, LAYOUT)
    monkeypatch.setattr(checks, "_find_git", lambda: None)
    runner = FakeRunner(lambda *a: SandboxUnavailable("Not run. There is no sandbox."))
    report = run_checks(root, propose(root, LAYOUT_EDIT), "python-unittest", runner, tmp_path / "work", folder="backend", installer=FakeInstaller())
    assert by_id(report)["packages"].status == PASSED
    assert report.outcome == "not_run"


def test_without_an_installer_there_is_no_packages_row_and_the_report_has_the_same_keys_as_before(tmp_path):
    root = project(tmp_path, BASE)
    report = run_checks(root, propose(root, EDIT), "python-unittest", FakeRunner(lambda i, f, argv, l: UT_OK if "unittest" in argv else OK), tmp_path / "work")
    assert [c.id for c in report.checks] == ["same_files", "patch_applies", "compiles", "tests"]
    assert set(report.tests) == {"command", "before", "after", "newly_failing", "compared_by"}


def test_the_install_reads_the_persons_folder_and_runs_once_after_same_files_passed(tmp_path):
    root = project(tmp_path, LAYOUT)
    installer = FakeInstaller()
    run_checks(root, propose(root, LAYOUT_EDIT), "python-unittest", answer_tests(UT_OK, UT_OK), tmp_path / "work", folder="backend", installer=installer)
    assert installer.calls == [("python", root, "backend")]  # the bytes read from the person's own folder are the bytes installed


def test_node_tests_ask_for_a_node_install(tmp_path):
    root = project(tmp_path, {**LAYOUT, "a.js": "let a = 1;\n"})
    installer = FakeInstaller(installed(kind="node"))
    tap = RunResult(0, "TAP version 13\nok 1 - a\n# tests 1\n# pass 1\n# fail 0\n", "", False, False)
    run_checks(root, propose(root, {"a.js": "let a = 2;\n"}), "node-test", answer_tests(tap, tap), tmp_path / "work", installer=installer)
    assert installer.calls == [("node", root, "")]


def test_a_stale_file_installs_nothing_and_says_so(tmp_path):
    root = project(tmp_path, LAYOUT)
    proposals = propose(root, LAYOUT_EDIT)
    (root / "backend/src/util.py").write_bytes(b"changed\n")
    installer = FakeInstaller()
    report = run_checks(root, proposals, "python-unittest", FakeRunner(), tmp_path / "work", folder="backend", installer=installer)
    assert report.outcome == "stale" and installer.calls == []
    assert by_id(report)["packages"].status == COULD_NOT_RUN  # every row is always there


def test_choosing_no_tests_installs_nothing_and_has_no_packages_row(tmp_path):
    root = project(tmp_path, LAYOUT)
    installer = FakeInstaller()
    report = run_checks(root, propose(root, LAYOUT_EDIT), "none", FakeRunner(), tmp_path / "work", folder="backend", installer=installer)
    assert installer.calls == [] and "packages" not in by_id(report)  # nothing needs them


def test_an_install_that_could_not_run_means_the_tests_could_not_run_and_no_test_command_is_called(tmp_path):
    root = project(tmp_path, LAYOUT)
    installer = FakeInstaller(not_installed("The install failed. What it printed: no matching distribution for left-pad==9"))
    runner = answer_tests(UT_OK, UT_OK)
    report = run_checks(root, propose(root, LAYOUT_EDIT), "python-unittest", runner, tmp_path / "work", folder="backend", installer=installer)
    row, tests = by_id(report)["packages"], by_id(report)["tests"]
    assert row.status == COULD_NOT_RUN and "no matching distribution" in row.detail
    assert tests.status == COULD_NOT_RUN and "the packages could not be installed" in tests.detail and "no matching distribution" in tests.detail
    assert runner.test_calls() == []  # tests that need packages are not run without them: that would only show a missing module
    assert report.tests["before"] is None and report.tests["after"] is None
    assert report.tests["packages"]["packages"] == 0  # what the installer said is kept
    assert any("The project's packages" in line for line in report.did_not_run)


def test_the_tests_are_run_with_the_installers_mounts_env_and_the_folder_they_start_in(tmp_path):
    root = project(tmp_path, LAYOUT)
    installer = FakeInstaller()
    runner = answer_tests(UT_OK, UT_OK)
    run_checks(root, propose(root, LAYOUT_EDIT), "python-unittest", runner, tmp_path / "work", folder="backend", installer=installer)
    extras = runner.test_extras()
    assert len(extras) == 2  # before and after the change
    for extra in extras:
        assert extra == {"mounts": installer.result.mounts, "env": {"PYTHONPATH": "/deps"}, "workdir": "/skill/backend"}
    assert runner.compile_extras() == [{}]  # compiling needs no packages and starts where it always did


def test_a_node_install_gives_a_mount_and_no_env(tmp_path):
    root = project(tmp_path, {"a.js": "let a = 1;\n"})
    installer = FakeInstaller(installed(kind="node"))
    tap = RunResult(0, "TAP version 13\nok 1 - a\n# tests 1\n# pass 1\n# fail 0\n", "", False, False)
    runner = answer_tests(tap, tap)
    run_checks(root, propose(root, {"a.js": "let a = 2;\n"}), "node-test", runner, tmp_path / "work", installer=installer)
    assert runner.test_extras() == [{"mounts": installer.result.mounts}] * 2


def test_with_no_installer_and_no_folder_every_call_is_exactly_as_before(tmp_path):
    root = project(tmp_path, BASE)
    runner = FakeRunner(lambda i, f, argv, l: UT_OK if "unittest" in argv else OK)
    run_checks(root, propose(root, EDIT), "python-unittest", runner, tmp_path / "work")
    assert runner.extras and all(extra == {} for extra in runner.extras)


def test_a_folder_without_an_installer_still_sets_where_the_tests_start(tmp_path):
    root = project(tmp_path, LAYOUT)
    runner = answer_tests(UT_OK, UT_OK)
    report = run_checks(root, propose(root, LAYOUT_EDIT), "python-unittest", runner, tmp_path / "work", folder="backend")
    assert runner.test_extras() == [{"workdir": "/skill/backend"}] * 2
    assert report.tests["folder"] == "backend" and "packages" not in report.tests


def test_the_report_carries_what_was_installed_and_the_folder(tmp_path):
    root = project(tmp_path, LAYOUT)
    installer = FakeInstaller(installed(from_cache=True))
    report = run_checks(root, propose(root, LAYOUT_EDIT), "python-unittest", answer_tests(UT_OK, UT_OK), tmp_path / "work", folder="backend", installer=installer)
    assert report.tests["packages"] == installer.result.info and report.tests["folder"] == "backend"


@pytest.mark.parametrize("path", ["backend/requirements.txt", "package.json", "pyproject.toml"])
def test_change_that_edits_a_dependency_file(tmp_path, path):
    # the packages were installed from the files AS THEY ARE; a change to them would be tested against the old packages, which proves nothing either way
    root = project(tmp_path, LAYOUT)
    installer = FakeInstaller()
    runner = answer_tests(UT_OK, unittest_run("tests.test_util.T.test_a"))  # an "after" run that would fail, were it ever asked
    edits = {**LAYOUT_EDIT, path: "something-else==2.0\n"}
    report = run_checks(root, propose(root, edits), "python-unittest", runner, tmp_path / "work", folder="backend", installer=installer)
    tests = by_id(report)["tests"]
    assert tests.status == COULD_NOT_RUN and path in tests.detail
    assert len(runner.test_calls()) == 1  # the run before the change still happened
    assert report.tests["before"] is not None and report.tests["after"] is None
    assert report.outcome != "tests_regressed"


def test_change_that_edits_a_file_the_install_read_even_when_it_does_not_look_like_a_dependency_file(tmp_path):
    # `-r base.txt` may include any file inside the folder: the install read it, so editing it is editing what is installed (the independent review)
    root = project(tmp_path, {**LAYOUT, "backend/base.txt": "requests==2.31.0\n"})
    installer = FakeInstaller(installed(files=("backend/base.txt", "backend/requirements.txt")))
    runner = answer_tests(UT_OK, unittest_run("tests.test_util.T.test_a"))  # an "after" run that would fail, were it ever asked
    report = run_checks(root, propose(root, {**LAYOUT_EDIT, "backend/base.txt": "requests==9.9.9\n"}), "python-unittest", runner, tmp_path / "work", folder="backend", installer=installer)
    tests = by_id(report)["tests"]
    assert tests.status == COULD_NOT_RUN and "backend/base.txt" in tests.detail
    assert len(runner.test_calls()) == 1 and report.tests["after"] is None and report.outcome != "tests_regressed"


def test_a_file_the_install_did_not_read_is_edited_freely(tmp_path):
    root = project(tmp_path, {**LAYOUT, "backend/notes.txt": "a note\n"})
    installer = FakeInstaller(installed(files=("backend/requirements.txt",)))
    report = run_checks(root, propose(root, {**LAYOUT_EDIT, "backend/notes.txt": "another note\n"}), "python-unittest", answer_tests(UT_OK, UT_OK), tmp_path / "work", folder="backend", installer=installer)
    assert by_id(report)["tests"].status == PASSED


def test_a_dependency_file_edit_without_an_installer_changes_nothing(tmp_path):
    # no installer: nothing was installed from those files, so the rule that protects an install does not apply
    root = project(tmp_path, LAYOUT)
    report = run_checks(root, propose(root, {**LAYOUT_EDIT, "backend/requirements.txt": "x==2\n"}), "python-unittest", answer_tests(UT_OK, UT_OK), tmp_path / "work", folder="backend")
    assert by_id(report)["tests"].status == PASSED


def test_a_missing_module_before_the_change_names_the_likely_reasons_when_packages_were_installed(tmp_path):
    root = project(tmp_path, LAYOUT)
    missing = RunResult(1, "", "ModuleNotFoundError: No module named 'requests'\nRan 1 test in 0.0s\n\nFAILED (errors=1)\n", False, False)
    report = run_checks(root, propose(root, LAYOUT_EDIT), "python-unittest", answer_tests(missing), tmp_path / "work", folder="backend", installer=FakeInstaller())
    detail = by_id(report)["tests"].detail
    assert "requests" in detail and "not built yet" not in detail
    assert "private" in detail and "compil" in detail and "does not list" in detail  # three honest reasons: none of them is guessed to be THE one


def test_a_missing_module_without_an_installer_no_longer_says_installing_is_not_built(tmp_path):
    root = project(tmp_path, BASE)
    missing = RunResult(1, "", "ModuleNotFoundError: No module named 'requests'\nRan 1 test in 0.0s\n\nFAILED (errors=1)\n", False, False)
    report = run_checks(root, propose(root, EDIT), "python-unittest", answer_tests(missing), tmp_path / "work")
    detail = by_id(report)["tests"].detail
    assert "requests" in detail and "not built yet" not in detail and "without installing" in detail


def test_a_module_only_the_change_cannot_import_says_it_is_not_among_the_installed_packages(tmp_path):
    root = project(tmp_path, LAYOUT)
    needs = RunResult(1, "", "ModuleNotFoundError: No module named 'helperz'\nRan 1 test in 0.0s\n\nFAILED (errors=1)\n", False, False)
    report = run_checks(root, propose(root, LAYOUT_EDIT), "python-unittest", answer_tests(UT_OK, needs), tmp_path / "work", folder="backend", installer=FakeInstaller())
    t = by_id(report)["tests"]
    assert t.status == FAILED and "helperz" in t.detail and "does not exist" in t.detail and "not built yet" not in t.detail
    assert "installed" in t.detail and "dependency" in t.detail.lower()


# ---- pytest -----------------------------------------------------------------------------------------------------------------------------------


def test_pytest_is_a_choice_of_the_python_kind_with_a_fixed_command():
    assert "python-pytest" in TEST_CHOICES
    suite = SUITES["python-pytest"]
    assert suite.kind == "python" and SUITES["python-unittest"].kind == "python" and SUITES["node-test"].kind == "node"
    # no cache folder (the copy is read-only), no colour, failures and errors listed by name, and none of the project's own options (an option for a plugin that is not installed would stop the run)
    assert suite.argv == ("python", "-m", "pytest", "-p", "no:cacheprovider", "--color=no", "-rfE", "-o", "addopts=")
    assert suite.image.startswith("python:") and suite.no_tests == "pytest found no tests."


def test_a_pytest_regression_is_found_by_test_names(tmp_path):
    root = project(tmp_path, LAYOUT)
    installer = FakeInstaller()
    report = run_checks(root, propose(root, LAYOUT_EDIT), "python-pytest", answer_tests(PYTEST_PASS, PYTEST_FAIL), tmp_path / "work", folder="backend", installer=installer)
    t = by_id(report)["tests"]
    assert report.outcome == "tests_regressed" and t.status == FAILED
    assert report.tests["compared_by"] == "names"
    assert report.tests["newly_failing"] == ["test_x.py::test_bad", "test_x.py::test_p[2]"]
    assert installer.calls == [("python", root, "backend")]


def test_a_pytest_failure_that_was_already_there_is_not_counted_against_the_change(tmp_path):
    root = project(tmp_path, LAYOUT)
    report = run_checks(root, propose(root, LAYOUT_EDIT), "python-pytest", answer_tests(PYTEST_FAIL, PYTEST_FAIL), tmp_path / "work", folder="backend", installer=FakeInstaller())
    t = by_id(report)["tests"]
    assert t.status == PASSED and report.tests["newly_failing"] == [] and "failed before it too" in t.detail


def test_a_pytest_run_that_printed_nothing_of_its_own_is_compared_by_exit_code_and_says_so(tmp_path):
    root = project(tmp_path, LAYOUT)
    crash = RunResult(1, "boom\n", "", False, False)
    report = run_checks(root, propose(root, LAYOUT_EDIT), "python-pytest", answer_tests(PYTEST_PASS, crash), tmp_path / "work", folder="backend", installer=FakeInstaller())
    assert report.tests["compared_by"] == "exit_code" and report.tests["after"]["parsed"] is False
    assert "exit code" in by_id(report)["tests"].detail


# ---- the folder the tests start in ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("folder", ["../x", "/abs", "C:/x", "a b", "backend/.hidden", ".hidden", "back\\..\\..", "x" * 101, "a\nb", "backend:stream"])
def test_a_folder_that_is_not_plain_is_refused_before_anything_is_copied(tmp_path, folder):
    root = project(tmp_path, LAYOUT)
    runner, installer = FakeRunner(), FakeInstaller()
    with pytest.raises(ValueError):
        run_checks(root, propose(root, LAYOUT_EDIT), "python-unittest", runner, tmp_path / "work", folder=folder, installer=installer)
    assert not (tmp_path / "work").exists() and runner.calls == [] and installer.calls == []


@pytest.mark.parametrize("folder", ["nope", "backend/nope", "backend/src/util.py"])
def test_a_folder_that_is_not_in_the_copy_is_refused_and_the_copy_is_removed(tmp_path, folder):
    root = project(tmp_path, LAYOUT)
    runner, installer = FakeRunner(), FakeInstaller()
    with pytest.raises(ValueError):
        run_checks(root, propose(root, LAYOUT_EDIT), "python-unittest", runner, tmp_path / "work", folder=folder, installer=installer)
    assert not (tmp_path / "work").exists() and runner.calls == [] and installer.calls == []


def test_a_folder_may_be_written_with_either_slash_and_a_trailing_one(tmp_path):
    root = project(tmp_path, LAYOUT)
    runner = answer_tests(UT_OK, UT_OK)
    report = run_checks(root, propose(root, LAYOUT_EDIT), "python-unittest", runner, tmp_path / "work", folder="backend\\", installer=FakeInstaller())
    assert report.tests["folder"] == "backend" and runner.test_extras()[0]["workdir"] == "/skill/backend"


# ---- the folder the tests start in (found by the deliberate breaks: no test named it) -----------------------------------------------------------


@pytest.mark.parametrize("folder", ["my folder", "a b/c", ".hidden", "a/.cfg", "a$b", "a;b", "x" * 101, "a/" + "y" * 101])
def test_a_folder_the_sandbox_would_not_accept_is_refused_in_words_before_anything_is_copied(folder):
    with pytest.raises(checks.FolderRefused, match="letters, digits"):
        checks.plain_test_folder(folder)


@pytest.mark.parametrize("folder, clean", [("", ""), ("web", "web"), ("a/b", "a/b"), ("ok_dir-1.2", "ok_dir-1.2")])
def test_a_plain_folder_is_kept_in_one_plain_form(folder, clean):
    assert checks.plain_test_folder(folder) == clean
