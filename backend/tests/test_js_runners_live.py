"""Slice BO, task 7: jest and vitest run for real, through "Check the change" (docs/js-test-runners.md).

Needs the internet AND a Linux sandbox with the Node image (see docs/sandbox-wsl.md): skipped otherwise. Set `SKILLFORGE_LIVE_NETWORK=1` to run it. A real npm makes a real lockfile (in the one
container that has a network), the real installer installs it with `npm ci --ignore-scripts`, and the real runner runs in the real read-only, network-less test box. What the scripted tests of
test_checks_jest.py can only assume (what each runner really prints, and that its report survives a box with a read-only project) is shown here, once for each version that was measured.

The versions are exact so a run is the same tomorrow. vitest 5 runs since slice CB: given no report file it writes `.vitest/json` into the project's own folder and crashes in the read-only box,
so the command names a file on the box's scratch disk (`checks.VITEST_SCRIPT`); 6 and later are refused as untried by `runner_problem` (test_check_request_js.py). vitest 5 is NOT one of the cases
here: the container's npm (10.9.9) crashes in `npm ci` ("Cannot read properties of null (reading 'edgesOut')") on a small lockfile made with the `--legacy-peer-deps` this file needs to make a
lockfile at all (measured twice, 2026-12-15), so vitest 5.1.1 is proved on a lockfile npm made properly, this repository's own frontend (test_check_this_repo_live.py).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from test_checks import by_id, project, propose
from test_install_live import NODE, run_install

from skillforge.conductor.checks import SandboxCheckRunner, run_checks, runner_problem
from skillforge.conductor.install import PackageInstaller
from skillforge.conductor.install_cache import InstallCache
from skillforge.sandbox import probe_sandbox

network = pytest.mark.skipif(os.environ.get("SKILLFORGE_LIVE_NETWORK") != "1", reason="needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it")


@pytest.fixture(scope="module")
def runner():
    sandbox = probe_sandbox()
    if not sandbox.available:
        pytest.skip(f"no Linux sandbox on this machine: {sandbox.reason}")
    return SandboxCheckRunner()


JEST_FILES = {
    "sum.js": "module.exports = { add: (a, b) => a + b, subtract: (a, b) => a - b };\n",
    "sum.test.js": "const { add, subtract } = require('./sum');\ntest('adds', () => { expect(add(1, 2)).toBe(3); });\ntest('subtracts', () => { expect(subtract(3, 1)).toBe(2); });\n",
    "jest.config.js": 'module.exports = { testEnvironment: "node" };\n',
}
JEST_BREAK = {"sum.js": "module.exports = { add: (a, b) => a + b, subtract: (a, b) => a + b };\n"}  # `subtract` now adds: exactly one test fails
JEST_KEEP = {"sum.js": "module.exports = { add: (a, b) => b + a, subtract: (a, b) => a - b };\n"}  # the same answers, written differently: nothing fails

VITEST_FILES = {
    "sum.js": "export const add = (a, b) => a + b;\nexport const subtract = (a, b) => a - b;\n",
    "sum.test.js": "import { test, expect } from 'vitest';\nimport { add, subtract } from './sum.js';\ntest('adds', () => { expect(add(1, 2)).toBe(3); });\ntest('subtracts', () => { expect(subtract(3, 1)).toBe(2); });\n",
    "vitest.config.js": "export default { test: {} };\n",
}
VITEST_BREAK = {"sum.js": "export const add = (a, b) => a + b;\nexport const subtract = (a, b) => a + b;\n"}
VITEST_KEEP = {"sum.js": "export const add = (a, b) => b + a;\nexport const subtract = (a, b) => a - b;\n"}

# (test command, the package the project lists, its exact version, the project's files, a change that breaks one test, a change that breaks none)
CASES = [
    pytest.param("node-jest", "jest", "29.7.0", JEST_FILES, JEST_BREAK, JEST_KEEP, id="jest-29.7.0"),
    pytest.param("node-jest", "jest", "30.5.2", JEST_FILES, JEST_BREAK, JEST_KEEP, id="jest-30.5.2"),
    pytest.param("node-vitest", "vitest", "3.2.4", VITEST_FILES, VITEST_BREAK, VITEST_KEEP, id="vitest-3.2.4"),
    pytest.param("node-vitest", "vitest", "4.1.12", VITEST_FILES, VITEST_BREAK, VITEST_KEEP, id="vitest-4.1.12"),
]


def package_json(package: str, version: str) -> str:
    made = {"name": "fixture", "version": "1.0.0", "private": True, "devDependencies": {package: version}}
    if package == "vitest":
        made["type"] = "module"
    return json.dumps(made) + "\n"


def lockfile(tmp_path: Path, runner, text: str, flags: str = "") -> str:
    """A real lockfile, made by npm itself in the one container that has a network (`--package-lock-only`: nothing is installed, no script runs). `flags` are more npm options."""
    inputs, out = tmp_path / "lock-in", tmp_path / "lock-out"
    inputs.mkdir()
    out.mkdir()
    (inputs / "package.json").write_text(text, encoding="utf-8")
    ask = (
        f"mkdir /tmp/w && cp /in/package.json /tmp/w/ && cd /tmp/w && npm install --package-lock-only {flags} --ignore-scripts --no-audit --no-fund --registry https://registry.npmjs.org/"
        " --userconfig /tmp/none-user --globalconfig /tmp/none-global --cache /tmp/npm-cache && cp package-lock.json /out/package-lock.json"
    )
    asked = run_install(runner, NODE, inputs, out, ask)
    assert asked.result is not None
    assert asked.result.exit_code == 0, asked.result.stderr + asked.result.stdout
    return (out / "package-lock.json").read_text(encoding="utf-8")


def made_project(tmp_path: Path, runner, package: str, version: str, files: dict[str, str]) -> Path:
    text = package_json(package, version)
    # The container's npm (10.9.9) crashes with "Cannot read properties of null (reading 'edgesOut')" while resolving vitest 4's peer dependencies, whatever the version spelling (measured: exact, a
    # range and a real install all fail, only this option works). It affects only the making of the TEST's lockfile: the product reads a lockfile that already exists, with `npm ci`.
    flags = "--legacy-peer-deps" if package == "vitest" else ""
    return project(tmp_path, {"package.json": text, "package-lock.json": lockfile(tmp_path, runner, text, flags), **files})


def skip_if_image_missing(report) -> None:
    packages = by_id(report)["packages"]
    if packages.status != "passed" and "is not on this machine yet" in packages.detail:
        pytest.skip(packages.detail)


@network
@pytest.mark.parametrize("command, package, version, files, breaks, keeps", CASES)
def test_a_change_that_breaks_one_test_is_tests_regressed_by_name_and_one_that_breaks_none_finds_nothing(tmp_path, runner, command, package, version, files, breaks, keeps):
    root = made_project(tmp_path, runner, package, version, files)
    installer = PackageInstaller(InstallCache(tmp_path / "installs"), runner)

    plan = installer.plan("node", root, "")
    assert (package, version) in plan.node_runners, plan  # the project lists the runner, and the lockfile holds the exact version the reader saw
    assert runner_problem(command, plan.node_runners) == ""

    broken = run_checks(root, propose(root, breaks), command, runner, tmp_path / "work" / "one", installer=installer)
    skip_if_image_missing(broken)
    assert by_id(broken)["packages"].status == "passed", by_id(broken)["packages"]
    assert broken.outcome == "tests_regressed", broken.as_dict()
    assert broken.tests["before"]["ran"] == 2 and broken.tests["before"]["failed"] == []
    assert broken.tests["newly_failing"] == ["sum.test.js::subtracts"], broken.tests  # named by file and title, the same way before and after

    kept = run_checks(root, propose(root, keeps), command, runner, tmp_path / "work" / "two", installer=installer)
    assert "Used the saved install" in by_id(kept)["packages"].detail  # the second check sends nothing
    assert kept.outcome == "nothing_found", kept.as_dict()
    assert kept.tests is not None, by_id(kept)["tests"]  # the tests ran and were compared: if not, the check says why in its own words
    assert kept.tests["after"]["ran"] == 2 and kept.tests["newly_failing"] == []


@network
@pytest.mark.parametrize(
    "command, package, version, sentence",
    [("node-jest", "jest", "29.7.0", "jest found no tests."), ("node-vitest", "vitest", "3.2.4", "vitest found no tests.")],
)
def test_a_project_with_the_runner_and_no_test_files_is_could_not_run_and_never_a_pass(tmp_path, runner, command, package, version, sentence):
    root = made_project(tmp_path, runner, package, version, {"sum.js": "module.exports = 1;\n"})
    installer = PackageInstaller(InstallCache(tmp_path / "installs"), runner)
    report = run_checks(root, propose(root, {"sum.js": "module.exports = 2;\n"}), command, runner, tmp_path / "work" / "copy", installer=installer)
    skip_if_image_missing(report)
    tests = by_id(report)["tests"]
    assert tests.status == "could_not_run" and sentence in tests.detail, tests
    assert report.outcome != "tests_regressed"
    assert report.did_not_run, report.as_dict()  # what did not run is listed, never silently dropped (the exact words are pinned in test_checks_jest.py)


# ---- only the tests named for the changed files, in the real box (slice CB) -----------------------------------------------------------------------

OTHER_TEST = {
    "jest": "test('other always fails', () => { expect(1).toBe(2); });\n",
    "vitest": "import { test, expect } from 'vitest';\ntest('other always fails', () => { expect(1).toBe(2); });\n",
}


@network
@pytest.mark.parametrize("command, package, version, files, breaks, keeps", CASES)
def test_only_the_test_file_named_for_the_changed_file_runs_and_a_break_in_it_is_found_by_name(tmp_path, runner, command, package, version, files, breaks, keeps):
    """`--runTestsByPath` for jest and the file names for vitest, in the locked box. A second test file holds a test that FAILS: it is not named for `sum.js`, so it must not run. Were it run, it would
    show among the tests that failed before the change, and the count of tests that ran would be three, not two."""
    root = made_project(tmp_path, runner, package, version, {**files, "other.test.js": OTHER_TEST[package]})
    installer = PackageInstaller(InstallCache(tmp_path / "installs"), runner)
    broken = run_checks(root, propose(root, breaks), command, runner, tmp_path / "work" / "one", installer=installer, scope="changed")
    skip_if_image_missing(broken)
    assert broken.outcome == "tests_regressed", broken.as_dict()
    assert broken.tests["before"]["ran"] == 2 and broken.tests["before"]["failed"] == [], broken.tests  # `other.test.js` did not run
    assert broken.tests["newly_failing"] == ["sum.test.js::subtracts"], broken.tests
    assert broken.tests["selection"]["named"] == ["sum.test.js"] and (broken.tests["selection"]["ran"], broken.tests["selection"]["of"]) == (1, 2)
    assert any("only 1 of 2 test files ran" in line for line in broken.did_not_run), broken.did_not_run
