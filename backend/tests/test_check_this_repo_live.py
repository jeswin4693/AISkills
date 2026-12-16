"""Slice CB: "Check the change" checks THIS repository, for real (docs/check-this-repo.md).

Opt-in: it needs the internet (the project's packages are installed from the real registry), a Linux sandbox with the Python and Node images (docs/sandbox-wsl.md) and a git on the machine, and it
takes a few minutes. Set `SKILLFORGE_LIVE_NETWORK=1` to run it. Nothing is written into the repository: the check works on a throwaway copy, and the "break" is only a proposal.

Each half breaks one file on purpose and asks for "only the tests named for the changed files". What is pinned is what the owner cares about: the check is not refused for size, the packages
install (this repository's own lockfile and requirement files), exactly the test files named for the changed file run, the break is found by the name of the test it broke, and the headline says how
many test files were left out. The frontend half is also the proof that vitest 5.1.1 (the version this repository pins) runs in the box, on a lockfile npm made properly.

If a break below stops applying because the source moved on, the test says so in words: pick another line of the same file that a test of the same name covers.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from gitkit import HAS_GIT

from skillforge.conductor.actions import make_proposal
from skillforge.conductor.checks import SandboxCheckRunner, headline, run_checks
from skillforge.conductor.install import PackageInstaller
from skillforge.conductor.install_cache import InstallCache
from skillforge.sandbox import probe_sandbox

pytestmark = pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")  # the check's `git apply --check` runs on the host's git
network = pytest.mark.skipif(os.environ.get("SKILLFORGE_LIVE_NETWORK") != "1", reason="needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it")

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def runner():
    sandbox = probe_sandbox()
    if not sandbox.available:
        pytest.skip(f"no Linux sandbox on this machine: {sandbox.reason}")
    return SandboxCheckRunner()


def broken(rel: str, old: str, new: str):
    """A proposal that changes `old` to `new` in `rel` (the file keeps its own line endings), read from this repository."""
    raw = (REPO / rel).read_bytes().decode("utf-8")
    crlf = "\r\n" in raw
    text = raw.replace("\r\n", "\n")
    assert text.count(old) == 1, f"{rel}: the text this test breaks occurs {text.count(old)} times now (it must occur once): choose another line of the file that one of its tests covers"
    text = text.replace(old, new)
    return make_proposal(REPO, rel, text.replace("\n", "\r\n") if crlf else text)


def check(tmp_path, runner, tests, folder, proposal):
    installer = PackageInstaller(InstallCache(tmp_path / "installs"), runner)
    report = run_checks(REPO, [proposal], tests, runner, tmp_path / "work" / "copy", folder=folder, installer=installer, scope="changed")
    packages = next(c for c in report.checks if c.id == "packages")
    if packages.status != "passed" and "is not on this machine yet" in packages.detail:
        pytest.skip(packages.detail)
    return report


@network
def test_a_break_in_this_repositorys_backend_is_found_by_the_tests_named_for_the_file(tmp_path, runner):
    """pytest in `backend`: `check_parse.py` keeps the START of a long output instead of its end. `test_check_parse.py` and `test_check_parse_jest.py` are named for it, and one test says so."""
    report = check(tmp_path, runner, "python-pytest", "backend", broken("backend/skillforge/conductor/check_parse.py", 'return "..." + kept[-limit:] if len(kept) > limit else kept', 'return "..." + kept[:limit] if len(kept) > limit else kept'))
    assert report.outcome == "tests_regressed", report.as_dict()
    assert report.tests["newly_failing"] == ["tests/test_check_parse.py::test_clean_output_keeps_the_end_and_says_it_cut"], report.tests
    selection = report.tests["selection"]
    assert selection["named"] == ["tests/test_check_parse.py", "tests/test_check_parse_jest.py"] and selection["ran"] == 2 and selection["of"] > 100, selection
    assert report.tests["before"]["failed"] == [] and report.tests["before"]["ran"] == report.tests["after"]["ran"] > 100, report.tests
    assert report.tests["scope"] == "changed"
    assert f"only 2 of {selection['of']} test files ran" in headline(report.outcome, report.did_not_run)


@network
def test_a_break_in_this_repositorys_frontend_is_found_by_the_tests_named_for_the_file_with_vitest_5(tmp_path, runner):
    """vitest 5.1.1 in `frontend`: `outcomeTone` calls "no problem found" bad. `src/lib/taskCheck.test.ts` (plain Node) is named for `taskCheck.ts`. The jsdom component tests (`*.test.tsx`) are never
    run here: they cannot start a worker in the box (docs/check-this-repo.md), and no file of theirs is named for `taskCheck.ts`."""
    lock = (REPO / "frontend" / "package-lock.json").read_text(encoding="utf-8")
    assert '"node_modules/vitest": {\n      "version": "5.' in lock.replace("\r\n", "\n"), "this repository's frontend no longer pins vitest 5: update this test with the version it pins now"
    report = check(tmp_path, runner, "node-vitest", "frontend", broken("frontend/src/lib/taskCheck.ts", '    case "nothing_found":\n      return "ok";', '    case "nothing_found":\n      return "bad";'))
    assert report.outcome == "tests_regressed", report.as_dict()
    assert len(report.tests["newly_failing"]) == 1 and report.tests["newly_failing"][0].startswith("frontend/src/lib/taskCheck.test.ts::"), report.tests
    selection = report.tests["selection"]
    assert selection["named"] == ["src/lib/taskCheck.test.ts"] and selection["ran"] == 1 and selection["of"] > 20, selection
    assert report.tests["before"]["failed"] == [] and report.tests["before"]["ran"] == report.tests["after"]["ran"] > 20, report.tests
    assert f"only 1 of {selection['of']} test files ran" in headline(report.outcome, report.did_not_run)
