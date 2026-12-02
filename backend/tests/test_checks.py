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
    OUTCOMES,
    PASSED,
    SandboxCheckRunner,
    CheckResult,
    headline,
    run_checks,
    verdict_of,
)
from skillforge.sandbox import ImageNotPulled, Limits, RunResult, SandboxStatus, SandboxUnavailable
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

    def status(self) -> tuple[bool, str]:
        return True, "fake"

    def __call__(self, image, folder, argv, limits):
        self.calls.append((image, tuple(argv), limits))
        out = self.respond(image, folder, argv, limits)
        if isinstance(out, Exception):
            raise out
        return out

    def test_calls(self):
        return [c for c in self.calls if "unittest" in c[1] or "--test" in c[1]]

    def compile_calls(self):
        return [c for c in self.calls if "-c" in c[1] or "--check" in c[1]]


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


def test_unparsed_failure_compares_by_exit_code_and_says_so(tmp_path):
    root = project(tmp_path, BASE)
    results = iter([RunResult(0, "fine\n", "", False, False), RunResult(1, "boom\n", "", False, False)])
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
