"""Slice CB: "Only the tests named for the changed files" in `run_checks` (docs/check-this-repo.md).

The sandbox is scripted with the real shapes of pytest (the captured outputs in `tests/fixtures/pytest`) and of jest and vitest. What is tested: that the same list of files is given to the run
before the change and to the run after it (plus the test files the change makes), that the report and the headline say how many test files ran out of how many, that no named test file is
"could not run" and never a pass, and that a check that did not ask for this runs exactly as before.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from test_check_parse_jest import case, report, suite
from test_checks import OK, FakeInstaller, FakeRunner, by_id, installed, not_installed, project, propose

from gitkit import HAS_GIT

from skillforge.conductor.check_copy import SCOPED_COMMANDS
from skillforge.conductor.check_parse import REPORT_MAX, parse_jest_json
from skillforge.conductor.checks import (
    COULD_NOT_RUN, FAILED, PASSED, SUITES, TEST_LIMITS, VITEST_REPORT, CheckResult, _partial_run, headline, run_checks,
)
from skillforge.sandbox import RunResult
from skillforge.sandbox.docker import KEEP_BYTES

pytestmark = pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")  # `run_checks` asks the host's git whether the patch applies

FIXTURES = Path(__file__).parent / "fixtures" / "pytest"
PASS = RunResult(0, (FIXTURES / "pass.txt").read_text(encoding="utf-8"), "", False, False)
FAIL = RunResult(1, (FIXTURES / "fail.txt").read_text(encoding="utf-8"), "", False, False)

PY_FILES = {"src/util.py": "def add(a, b):\n    return a + b\n", "tests/test_util.py": "x = 1\n", "tests/test_other.py": "x = 1\n", "src/lonely.py": "y = 1\n"}
PY_EDIT = {"src/util.py": "def add(a, b):\n    return a - b\n"}


class Box(FakeRunner):
    """A scripted sandbox that answers each run of a test command with the next of `answers`; every other call (the compile check) is fine."""

    def __init__(self, *answers: RunResult) -> None:
        self.answers = list(answers)
        super().__init__(self._answer)

    def _answer(self, image, folder, argv, limits):
        return self.answers.pop(0) if self.is_test(argv) else OK

    @staticmethod
    def is_test(argv) -> bool:
        return "pytest" in argv or any("jest.js" in part or "vitest.mjs" in part for part in argv)

    def runs(self):
        """(the command, what it was given beyond the four) of each run of a test command."""
        return [(c[1], e) for c, e in zip(self.calls, self.extras) if self.is_test(c[1])]


def py_check(tmp_path, edits=PY_EDIT, *answers: RunResult, scope: str = "changed", files=PY_FILES, folder: str = ""):
    root = project(tmp_path, files)
    box = Box(*(answers or (PASS, PASS)))
    got = run_checks(root, propose(root, edits), "python-pytest", box, tmp_path / "work", folder=folder, scope=scope)
    return got, box


# ---- the same list before and after ----------------------------------------------------------------------------------------------------------


def test_the_run_before_and_the_run_after_are_given_the_same_named_test_files(tmp_path):
    got, box = py_check(tmp_path)
    base = SUITES["python-pytest"].argv
    assert [argv for argv, _ in box.runs()] == [(*base, "tests/test_util.py"), (*base, "tests/test_util.py")]  # test_other.py is not named for util.py
    assert by_id(got)["tests"].status == PASSED


def test_a_test_file_the_change_makes_runs_after_the_change_only(tmp_path):
    edits = {**PY_EDIT, "tests/test_util_more.py": "x = 2\n"}
    _, box = py_check(tmp_path, edits)
    base = SUITES["python-pytest"].argv
    assert [argv for argv, _ in box.runs()] == [(*base, "tests/test_util.py"), (*base, "tests/test_util.py", "tests/test_util_more.py")]


def test_a_test_that_fails_only_after_the_change_is_still_found_by_name_with_a_selection(tmp_path):
    got, _ = py_check(tmp_path, PY_EDIT, PASS, FAIL)
    assert by_id(got)["tests"].status == FAILED and got.outcome == "tests_regressed"
    assert got.tests["compared_by"] == "names" and got.tests["newly_failing"]


# ---- what the report says --------------------------------------------------------------------------------------------------------------------


def test_the_report_says_which_scope_was_asked_and_how_many_test_files_ran_out_of_how_many(tmp_path):
    got, _ = py_check(tmp_path)
    assert got.tests["scope"] == "changed"
    assert got.tests["selection"] == {"named": ["tests/test_util.py"], "ran": 1, "of": 2, "new": 0, "outside": 0, "cut": 0, "unplain": 0, "unnamed": []}


def test_a_partial_run_is_listed_among_what_did_not_run_so_every_headline_says_so(tmp_path):
    got, _ = py_check(tmp_path)
    assert any("only 1 of 2 test files ran" in line and "the other 1 was not run" in line for line in got.did_not_run)
    assert "only 1 of 2 test files ran" in headline(got.outcome, got.did_not_run)
    assert got.outcome == "nothing_found"  # evidence, as always: the headline says what was and was not run


def test_a_selection_that_is_every_test_file_says_nothing_about_a_partial_run(tmp_path):
    files = {"src/util.py": "a = 1\n", "tests/test_util.py": "x = 1\n"}
    got, _ = py_check(tmp_path, {"src/util.py": "a = 2\n"}, files=files)
    assert got.tests["selection"]["ran"] == got.tests["selection"]["of"] == 1
    assert not any("test files ran" in line for line in got.did_not_run)


def test_a_check_that_did_not_ask_for_a_selection_runs_exactly_as_before(tmp_path):
    got, box = py_check(tmp_path, scope="all")
    assert [argv for argv, _ in box.runs()] == [SUITES["python-pytest"].argv] * 2
    assert "scope" not in got.tests and "selection" not in got.tests  # the report keeps the shape it had before this slice: `test_checks.py` pins the keys
    assert not any("test files ran" in line for line in got.did_not_run)


def test_a_changed_file_that_no_test_is_named_for_is_said_among_what_did_not_run(tmp_path):
    got, _ = py_check(tmp_path, {**PY_EDIT, "src/lonely.py": "y = 2\n"})
    assert got.tests["selection"]["unnamed"] == ["src/lonely.py"]
    assert any("No test is named for: src/lonely.py" in line for line in got.did_not_run)


def test_every_command_that_takes_file_names_has_a_selection_and_the_other_way_round():
    assert {name for name, suite in SUITES.items() if suite.file_args is not None} == SCOPED_COMMANDS
    assert SUITES["node-jest"].file_args == ("--runTestsByPath",) and SUITES["python-pytest"].file_args == SUITES["node-vitest"].file_args == ()


# ---- nothing is named ------------------------------------------------------------------------------------------------------------------------


def test_when_no_test_file_is_named_for_the_change_nothing_is_run_and_it_is_not_a_pass(tmp_path):
    got, box = py_check(tmp_path, {"src/lonely.py": "y = 2\n"})
    tests = by_id(got)["tests"]
    assert box.runs() == []  # no run, before or after
    assert tests.status == COULD_NOT_RUN and "No test file is named for the changed files" in tests.detail
    assert got.outcome == "nothing_found"  # the patch and the compile checks passed, as ever; what did not run is what the headline then names
    assert "No test file is named for the changed files" in headline(got.outcome, got.did_not_run)
    assert got.tests["scope"] == "changed" and got.tests["selection"]["ran"] == 0


def test_when_only_new_test_files_are_named_there_is_nothing_to_run_before_and_nothing_to_compare(tmp_path):
    got, box = py_check(tmp_path, {"src/lonely.py": "y = 2\n", "tests/test_lonely.py": "x = 1\n"})
    tests = by_id(got)["tests"]
    assert box.runs() == [] and tests.status == COULD_NOT_RUN and "new ones" in tests.detail and "nothing to compare" in tests.detail


def test_nothing_is_installed_when_no_test_is_going_to_run(tmp_path):
    root = project(tmp_path, {**PY_FILES, "requirements.txt": "pytest\n"})
    box = Box()
    packages = FakeInstaller()
    got = run_checks(root, propose(root, {"src/lonely.py": "y = 2\n"}), "python-pytest", box, tmp_path / "work", scope="changed", installer=packages)
    assert packages.calls == [] and box.runs() == []  # an install sends the package names to a registry: not for tests that will not run
    assert "no package was installed" in by_id(got)["tests"].detail
    assert "packages" not in {c.id for c in got.checks}


# ---- other runners and a folder --------------------------------------------------------------------------------------------------------------

JS_FILES = {
    "frontend/package.json": "{}\n", "frontend/src/sum.js": "module.exports = (a, b) => a + b;\n", "frontend/src/sum.test.js": "test('x', () => {});\n", "frontend/src/other.test.js": "test('y', () => {});\n",
}
JS_EDIT = {"frontend/src/sum.js": "module.exports = (a, b) => a - b;\n"}


def js_report() -> RunResult:
    return RunResult(0, report(suite("/skill/frontend/src/sum.test.js", case("sum adds"))), "", False, False)


@pytest.mark.parametrize(("tests", "extra"), [("node-vitest", ()), ("node-jest", ("--runTestsByPath",))])
def test_vitest_and_jest_are_given_the_named_files_from_the_folder_the_tests_start_in(tmp_path, tests, extra):
    root = project(tmp_path, JS_FILES)
    box = Box(js_report(), js_report())
    got = run_checks(
        root, propose(root, JS_EDIT), tests, box, tmp_path / "work", folder="frontend", scope="changed", installer=FakeInstaller(installed(kind="node", files=("package.json",))),
    )
    expected = (*SUITES[tests].argv, *extra, "src/sum.test.js")  # relative to `frontend`, where the box starts them
    assert [argv for argv, _ in box.runs()] == [expected, expected]
    assert all(e.get("workdir") == "/skill/frontend" for _, e in box.runs())
    assert got.tests["selection"]["ran"] == 1 and got.tests["selection"]["of"] == 2


# ---- a request that makes no sense -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("tests", ["python-unittest", "node-test", "none"])
def test_a_selection_is_refused_for_a_command_that_takes_no_file_names(tmp_path, tests):
    root = project(tmp_path, PY_FILES)
    with pytest.raises(ValueError, match="takes no file names"):  # the check's own refusal, not the later "no selection exists" of `select_tests`
        run_checks(root, propose(root, PY_EDIT), tests, Box(), tmp_path / "work", scope="changed")
    assert not (tmp_path / "work").exists()  # refused before any copy was made (found by a deliberate break of the guard)


def test_an_unknown_scope_is_refused(tmp_path):
    root = project(tmp_path, PY_FILES)
    with pytest.raises(ValueError, match="scope"):
        run_checks(root, propose(root, PY_EDIT), "python-pytest", Box(), tmp_path / "work", scope="some")


# ---- the box and the report: vitest 5 and a thousand tests (slice CB) ----------------------------------------------------------------------------


def test_vitest_sends_its_report_to_the_scratch_disk_and_prints_it_with_its_own_exit_code():
    argv = SUITES["node-vitest"].argv
    script = argv[2]
    assert argv[:2] == ("sh", "-c") and argv[3] == "sh"
    assert f"--outputFile={VITEST_REPORT}" in script and VITEST_REPORT.startswith("/tmp/")  # the box's scratch disk: the project's own folder is read-only, and vitest 5 crashes writing there
    assert "code=$?" in script and f"cat {VITEST_REPORT}" in script and script.endswith("exit $code")  # printed last, so it is still the last line of output; vitest's own exit code is kept
    assert '"$@"' in script  # the names of the test files, handed over as they are and never read by the shell as anything else
    assert not any("/skill/" in part for part in argv)  # nothing is aimed at the project's folder (`/skill/` is where the box mounts it)


def test_the_box_keeps_enough_output_for_the_report_of_a_thousand_tests_and_the_reader_accepts_it():
    cases = [case(f"a describe block with a long name {n:04d} it does something rather specific with {'x' * 100}") for n in range(1016)]  # this repo's frontend has 1,016
    text = report(suite("/skill/frontend/src/many.test.ts", *cases))
    assert 400_000 < len(text) < TEST_LIMITS.max_output_bytes < KEEP_BYTES  # under KEEP_BYTES, or a longer output could not be seen to be cut
    assert REPORT_MAX >= TEST_LIMITS.max_output_bytes
    read = parse_jest_json(text)
    assert read.parsed and read.ran == 1016


# ---- the independent review of slice CB: what a selection claims ------------------------------------------------------------------------------

PULL_FILES = {
    "frontend/package.json": "{}\n", "frontend/sum.js": "module.exports = (a, b) => a + b;\n", "frontend/sum.test.js": "test('x', () => {});\n", "frontend/my-sum.test.js": "test('z', () => {});\n",
    "frontend/other.test.js": "test('y', () => {});\n",
}
PULL_EDIT = {"frontend/sum.js": "module.exports = (a, b) => a - b;\n"}


def vitest_check(tmp_path, *answers: RunResult, files=JS_FILES, edits=JS_EDIT, scope: str = "changed"):
    root = project(tmp_path, files)
    box = Box(*answers)
    got = run_checks(
        root, propose(root, edits), "node-vitest", box, tmp_path / "work", folder="frontend", scope=scope, installer=FakeInstaller(installed(kind="node", files=("package.json",))),
    )
    return got, box


def test_files_vitest_runs_because_a_name_is_part_of_their_path_are_counted_and_said(tmp_path):
    """The name `sum.test.js` is a filter on the path, so `my-sum.test.js` runs too (measured with the real vitest). "Only 1 of 3 test files ran" would then have been false."""
    got, box = vitest_check(tmp_path, js_report(), js_report(), files=PULL_FILES, edits=PULL_EDIT)
    selection = got.tests["selection"]
    assert [argv[-1] for argv, _ in box.runs()] == ["sum.test.js", "sum.test.js"]  # what is passed on is still only the named file
    assert selection["named"] == ["sum.test.js"] and selection["ran"] == 2 and selection["of"] == 3 and selection["pulled"] == 1
    assert any("1 more test file ran too, because vitest reads a name as part of a longer path" in line for line in got.did_not_run)
    assert any("only 2 of 3 test files ran" in line for line in got.did_not_run)


def test_a_selection_that_pulls_nothing_in_keeps_the_report_it_had(tmp_path):
    got, _ = vitest_check(tmp_path, js_report(), js_report())
    assert "pulled" not in got.tests["selection"]


FILTER_FILES = {**JS_FILES, "frontend/src/Panel.test.tsx": "test('old, and already failing in the box', () => {});\n"}
FILTER_EDIT = {**JS_EDIT, "frontend/src/Panel.test.ts": "test('new', () => {});\n"}


def test_vitest_is_given_the_same_names_before_and_after_because_a_name_is_a_filter_on_a_path(tmp_path):
    """The final review of slice CB (verified with a probe): vitest keeps every file whose path CONTAINS a name, so the name of a test file the change makes (`Panel.test.ts`) also picks the one
    beside it that already exists (`Panel.test.tsx`). Given only to the run after the change, that file ran after and not before, and a test in it that already failed counted AGAINST the change
    (`tests_regressed`, for a file the change never touched). Both runs get the same names; a name that matches no file yet runs nothing."""
    got, box = vitest_check(tmp_path, js_report(), js_report(), files=FILTER_FILES, edits=FILTER_EDIT)
    expected = (*SUITES["node-vitest"].argv, "src/sum.test.js", "src/Panel.test.ts")
    assert [argv for argv, _ in box.runs()] == [expected, expected]
    assert got.tests["selection"]["new"] == 1 and got.tests["selection"]["pulled"] == 1  # the new file and the one it pulls in are both said


def test_vitest_with_only_new_test_files_named_still_runs_nothing_before_the_change(tmp_path):
    """The names of new files go to the run before the change for vitest, but they are no test file that exists: with nothing else named there is still nothing to run and to compare."""
    got, box = vitest_check(tmp_path, files=JS_FILES, edits={"frontend/src/fresh.test.ts": "test('new', () => {});\n"})
    tests = by_id(got)["tests"]
    assert box.runs() == [] and tests.status == COULD_NOT_RUN and "new ones" in tests.detail


def test_jest_and_pytest_are_given_whole_paths_so_a_new_file_stays_out_of_the_run_before_the_change(tmp_path):
    root = project(tmp_path, FILTER_FILES)
    box = Box(js_report(), js_report())
    run_checks(
        root, propose(root, FILTER_EDIT), "node-jest", box, tmp_path / "work", folder="frontend", scope="changed", installer=FakeInstaller(installed(kind="node", files=("package.json",))),
    )
    base = (*SUITES["node-jest"].argv, "--runTestsByPath")
    assert [argv for argv, _ in box.runs()] == [(*base, "src/sum.test.js"), (*base, "src/sum.test.js", "src/Panel.test.ts")]  # a path pulls nothing in, so the new one is for the run after only


def failed_to_load() -> RunResult:
    """What vitest prints when a test file cannot even start (measured for a jsdom component test in the box): a report with one failed file and no test at all."""
    return RunResult(1, report(suite("/skill/frontend/src/sum.test.js", status="failed", message="Failed to start forks worker")), "", False, False)


@pytest.mark.parametrize("scope", ["changed", "all"])
def test_a_run_before_the_change_in_which_no_test_ran_because_a_file_could_not_load_is_could_not_run_not_a_pass(tmp_path, scope):
    """The review's second finding: both runs ended with the same `(suite failed)`, so "it failed before it too" made it a pass, though no test had run at all."""
    got, box = vitest_check(tmp_path, failed_to_load(), failed_to_load(), scope=scope)
    tests = by_id(got)["tests"]
    assert tests.status == COULD_NOT_RUN
    assert "No test ran before the change" in tests.detail and "src/sum.test.js (suite failed)" in tests.detail
    assert len(box.runs()) == 1  # nothing to compare with, so no run after the change
    assert any("No test ran before the change" in line for line in got.did_not_run)


def test_a_failing_test_that_ran_before_the_change_is_still_compared_by_name(tmp_path):
    """The rule above is about a run in which NO test ran. One test that ran and failed before is the ordinary comparison."""
    red = RunResult(1, report(suite("/skill/frontend/src/sum.test.js", case("sum adds", "failed"))), "", False, False)
    got, _ = vitest_check(tmp_path, red, red)
    assert by_id(got)["tests"].status == PASSED and "failed before it too" in by_id(got)["tests"].detail


def test_when_the_only_named_test_files_have_names_that_are_not_passed_on_the_report_says_so(tmp_path):
    files = {"src/util.py": "a = 1\n", "tests/test_util_a b.py": "x = 1\n"}
    got, box = py_check(tmp_path, {"src/util.py": "a = 2\n"}, files=files)
    assert box.runs() == []
    text = " ".join(got.did_not_run)
    assert "1 test file named for the changed files has a name the check does not pass on" in text  # not "no test file is named": one is, and it was left out


def test_a_failed_install_leaves_no_run_and_the_report_does_not_claim_one(tmp_path):
    root = project(tmp_path, PY_FILES)
    box = Box()
    got = run_checks(root, propose(root, PY_EDIT), "python-pytest", box, tmp_path / "work", scope="changed", installer=FakeInstaller(not_installed()))
    assert box.runs() == []
    assert got.tests["before"] is None and got.tests["after"] is None
    assert got.tests["selection"]["ran"] == 1  # the number ASKED for: the page words it so when there was no run (see taskCheck.test.ts)
    assert not any("test files ran" in line for line in got.did_not_run)


def selection_info_of(**over):
    base = {"named": [], "ran": 1, "of": 3, "new": 0, "outside": 0, "cut": 0, "unplain": 0, "unnamed": []}
    return {"selection": {**base, **over}}


def result_row(status: str = PASSED) -> list[CheckResult]:
    return [CheckResult("tests", "Tests", status, "")]


@pytest.mark.parametrize(
    ("over", "said"),
    [
        ({}, "only 1 of 3 test files ran, the ones named for the changed files; the other 2 were not run."),
        ({"new": 2}, "2 test files the change makes ran after it only."),
        ({"cut": 3}, "3 test files named for the changed files were left out, because the check passes on at most 200 test files"),
        ({"unplain": 1}, "1 test file named for the changed files has a name the check does not pass on"),
        ({"unplain": 2}, "2 test files named for the changed files have a name the check does not pass on"),
        ({"outside": 2}, "2 changed files are outside the folder the tests start in, so no test was chosen for them."),
        ({"outside": 1}, "1 changed file is outside the folder the tests start in, so no test was chosen for it."),
        ({"pulled": 2}, "2 more test files ran too, because vitest reads a name as part of a longer path"),
        ({"unnamed": ["src/a.py"]}, "No test is named for: src/a.py."),
    ],
)
def test_every_part_of_a_selection_that_was_left_out_is_said_in_the_line_that_reaches_the_headline(over, said):
    assert said in _partial_run(result_row(), selection_info_of(**over))


def test_a_selection_that_ran_everything_and_a_run_that_did_not_happen_have_nothing_to_add():
    assert _partial_run(result_row(), selection_info_of(ran=3)) == ""
    assert _partial_run(result_row(COULD_NOT_RUN), selection_info_of()) == ""  # its own reason is already in the report
    assert _partial_run(result_row(), {}) == ""  # no selection was asked for
