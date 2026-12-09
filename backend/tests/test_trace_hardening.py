"""Slice BF, independent review: what a hostile task file can make the checker DO and SAY (docs/trace-page.md, "The review").

The files the checker reads are an agent's, and an agent can be talked into anything. The review found that a 14 KB task file made it work for 8 seconds and answer 17 MB (a list scanned once per item: the work grew with the
SQUARE of the size), that a project path over 259 characters on Windows was reported as "nothing to trace yet" (the system said "no such file" and the checker believed it), and that two cuts of a list did not say how many
items they left out. Each test here fails on the code before the fix. Offline: only files in a temporary folder.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path

import pytest
from test_trace_chain import ALLOWED, DESIGN, REQUIREMENTS, RESULTS, TASKS, TEST_FILE, make, row

from skillforge.conductor.suite_assets import trace_chain as tc

SLOW = 8  # seconds: the fixed code needs well under one on these inputs, the old code needed 14 s to hours


def lines_of(refs: list[str], per_line: int = 40) -> str:
    """`Test:` lines of at most `per_line` names each (a line is read only up to 2,000 characters, so a long list is written as several lines)."""
    return "".join("Test: " + ", ".join(refs[i:i + per_line]) + "\n" for i in range(0, len(refs), per_line))


def answer_size(report) -> int:
    return len(json.dumps(tc.as_json(report)))


# ---- the work and the answer are bounded -------------------------------------------------------------------------------------------------


def test_twenty_five_thousand_named_tests_do_not_make_it_slow_or_the_answer_huge(tmp_path):
    refs = [f"tests/test_util.py::test_h{i}" for i in range(25_000)]
    tasks = "## T1: many\nRequirement: R1\nFile: src/util.py\n" + lines_of(refs) + "\n## T2: other\nRequirement: R2\nFile: src/util.py\nTest: tests/test_util.py::test_other_commands_unchanged\n"
    assert len(tasks) < 1_000_000  # under the file limit, so the parser really runs on all of it
    folder, repo = make(tmp_path, tasks=tasks)
    started = time.monotonic()
    report = tc.check(folder, ALLOWED, repo)
    took = time.monotonic() - started
    assert took < SLOW, f"took {took:.1f} s"
    assert answer_size(report) < 1_000_000
    assert report.outcome == "gaps"
    assert any(str(25_000 + 1 - tc.MAX_TESTS) in p and "not looked up" in p for p in report.problems)  # 25,001 distinct names: the ones over the limit are counted, never looked up and never called found
    for rid in ("R1", "R2"):  # a requirement whose tests were not all looked up is not shown as traced
        assert any("some of its tests were not looked up" in p for p in row(report, rid).problems), rid
    assert len(row(report, "R1").tests) == tc.MAX_TESTS and row(report, "R2").tests == []


def test_a_task_folder_may_name_exactly_the_limit_of_tests_and_one_more_is_a_gap_that_says_so(tmp_path):
    def chain(root: Path, n: int):
        names = [f"test_n{i}" for i in range(n)]
        refs = [f"tests/test_util.py::{x}" for x in names]
        tasks = TASKS.replace("Test: tests/test_util.py::test_json_flag\n", lines_of(refs))
        results = RESULTS + "".join(f"{ref}: passed\n" for ref in refs)
        folder, repo = make(root, tasks=tasks, results=results)
        (repo / "tests" / "test_util.py").write_text(TEST_FILE + "".join(f"\n\ndef {x}():\n    pass\n" for x in names), encoding="utf-8")
        return tc.check(folder, ALLOWED, repo)

    at_limit = chain(tmp_path / "a", tc.MAX_TESTS - 1)  # the one test of T2 makes it exactly MAX_TESTS in all
    assert at_limit.outcome == "complete" and at_limit.problems == []
    over = chain(tmp_path / "b", tc.MAX_TESTS)  # one over
    assert over.outcome == "gaps"
    assert [p for p in over.problems if "not looked up" in p] == ["1 named test is over the limit of 1,000 for one task folder and was not looked up"]


def test_one_task_that_serves_the_most_requirements_does_not_multiply_the_answer(tmp_path):
    n_req, n_tests = tc.MAX_REQUIREMENTS, 600  # 500 requirements, each with the same 600 tests
    requirements = "# Requirements\n\n" + "".join(f"## R{i}: r\nR{i}.1: must hold\n\n" for i in range(1, n_req + 1))
    design = "# Design\n\n## Changes per requirement\n" + "".join(f"### R{i}\n- `src/util.py`: x\n" for i in range(1, n_req + 1))
    refs = [f"tests/test_util.py::test_s{i}" for i in range(n_tests)]
    ids = [f"R{i}" for i in range(1, n_req + 1)]
    tasks = "## T1: all\n" + "".join("Requirement: " + ", ".join(ids[i:i + 100]) + "\n" for i in range(0, n_req, 100)) + "File: src/util.py\n" + lines_of(refs)
    names = [f"test_s{i}" for i in range(n_tests)]
    results = "# Results\n" + "".join(f"{ref}: passed\n" for ref in refs)
    folder, repo = make(tmp_path, requirements=requirements, design=design, tasks=tasks, results=results)
    (repo / "tests" / "test_util.py").write_text("".join(f"def {x}():\n    pass\n\n" for x in names), encoding="utf-8")
    started = time.monotonic()
    report = tc.check(folder, ALLOWED, repo)
    took = time.monotonic() - started
    assert took < SLOW, f"took {took:.1f} s"
    assert report.outcome == "complete" and len(report.rows) == n_req and len(row(report, "R7").tests) == n_tests  # all were looked up and all count
    assert answer_size(report) < 2_500_000  # the most it can be: 500 rows of 50 tests (written out in full, 500 rows of 600 tests would be about 30 MB)


def test_a_requirement_shows_at_most_fifty_tests_and_says_how_many_it_left_out(tmp_path):
    names = [f"test_f{i}" for i in range(60)]
    refs = [f"tests/test_util.py::{x}" for x in names]
    folder, repo = make(tmp_path, tasks=TASKS.replace("Test: tests/test_util.py::test_json_flag\n", lines_of(refs)), results=RESULTS + "".join(f"{r}: passed\n" for r in refs))
    (repo / "tests" / "test_util.py").write_text(TEST_FILE + "".join(f"\n\ndef {x}():\n    pass\n" for x in names), encoding="utf-8")
    out = tc.as_json(tc.check(folder, ALLOWED, repo))
    r1, r2 = out["rows"]
    assert len(r1["tests"]) == tc.MAX_ROW_TESTS_SHOWN == 50 and r1["tests_left_out"] == 10
    assert len(r2["tests"]) == 1 and r2["tests_left_out"] == 0  # a short list says nothing was left out: the field is always there


def test_a_design_that_names_forty_thousand_files_is_cut_at_the_limit_and_does_not_make_it_slow(tmp_path):
    names = "".join(f"- `d/f{i}.py`\n" for i in range(40_000))
    design = DESIGN.replace("### R1\n- `src/util.py`: add the flag.\n", "### R1\n" + names)
    assert len(design) < 1_000_000
    folder, repo = make(tmp_path, design=design)
    started = time.monotonic()
    report = tc.check(folder, ALLOWED, repo)
    took = time.monotonic() - started
    assert took < SLOW, f"took {took:.1f} s"
    r1 = row(report, "R1")
    assert len(r1.design_files) == tc.MAX_FILES == 200
    assert report.outcome == "gaps" and "design names more than 200 files (the rest were not read)" in r1.problems


def test_a_task_that_names_forty_thousand_files_is_cut_at_the_limit_and_does_not_make_it_slow(tmp_path):
    names = [f"d/f{i}.py" for i in range(40_000)]
    file_lines = "".join("File: " + ", ".join(names[i:i + 100]) + "\n" for i in range(0, len(names), 100))
    tasks = TASKS.replace("File: src/util.py\nTest: tests/test_util.py::test_json_flag", file_lines + "Test: tests/test_util.py::test_json_flag")
    assert len(tasks) < 1_000_000
    folder, repo = make(tmp_path, tasks=tasks)
    started = time.monotonic()
    report = tc.check(folder, ALLOWED, repo)
    took = time.monotonic() - started
    assert took < SLOW, f"took {took:.1f} s"
    assert report.outcome == "gaps" and "T1 names more than 200 files (the rest were not read)" in report.problems


def test_a_test_named_by_two_tasks_of_one_requirement_is_listed_once_and_counted_once(tmp_path):
    tasks = TASKS + "\n## T3: a second task\nRequirement: R1\nFile: src/util.py\nTest: tests/test_util.py::test_json_flag\n"
    folder, repo = make(tmp_path, tasks=tasks)
    report = tc.check(folder, ALLOWED, repo)
    assert [t.ref for t in row(report, "R1").tests] == ["tests/test_util.py::test_json_flag"] and row(report, "R1").tasks == ["T1", "T3"]
    assert report.outcome == "complete" and report.counts["passed"] == 2


# ---- a cut says how much it left out ---------------------------------------------------------------------------------------------------------


def test_a_requirement_with_more_problems_than_the_limit_says_how_many_it_does_not_list(tmp_path):
    names = [f"test_p{i}" for i in range(30)]
    refs = [f"tests/test_util.py::{x}" for x in names]
    folder, repo = make(tmp_path, tasks=TASKS.replace("Test: tests/test_util.py::test_json_flag\n", lines_of(refs)))  # 30 tests found, none with a result: 30 problems
    (repo / "tests" / "test_util.py").write_text(TEST_FILE + "".join(f"\n\ndef {x}():\n    pass\n" for x in names), encoding="utf-8")
    problems = row(tc.check(folder, ALLOWED, repo), "R1").problems
    assert len(problems) == tc.MAX_ROW_PROBLEMS == 20  # the note takes the last place, so the limit still holds
    assert problems[-1] == "11 more problems are not listed" and "no result reported" in problems[0]


def test_a_report_with_more_problems_than_the_limit_says_how_many_it_does_not_list(tmp_path):
    tasks = "".join(f"## T{i}: x\nFile: src/util.py\nTest: tests/test_util.py::test_json_flag\n\n" for i in range(1, 301))  # 300 tasks that name no requirement
    folder, repo = make(tmp_path, tasks=tasks)
    report = tc.check(folder, ALLOWED, repo)
    assert len(report.problems) == tc.MAX_PROBLEMS == 200
    assert report.problems[-1] == "101 more problems are not listed" and report.problems[0] == "T1 names no requirement"


# ---- a long path on Windows is read, never "missing" --------------------------------------------------------------------------------------------


def long_project(tmp_path: Path) -> tuple[Path, Path, Path]:
    """(the base to delete afterwards, the task folder, the repository) under a path of more than 259 characters, made with the extended-length form that Windows accepts."""
    base = tmp_path / "x"
    deep = base
    while len(str(deep / "repo" / "tests" / "test_util.py")) < 285:
        deep = deep / ("d" * 50)
    folder, repo = deep / "task", deep / "repo"
    for path in (folder, repo / "tests", repo / "src"):
        os.makedirs(tc.long_path(str(path)), exist_ok=True)
    chain = {"01-requirements.md": REQUIREMENTS, "02-design.md": DESIGN, "03-tasks.md": TASKS, "test-results.md": RESULTS}
    for name, text in chain.items():
        Path(tc.long_path(str(folder / name))).write_text(text, encoding="utf-8")
    Path(tc.long_path(str(repo / "tests" / "test_util.py"))).write_text(TEST_FILE, encoding="utf-8")
    return base, folder, repo


@pytest.mark.skipif(os.name != "nt", reason="the 259-character limit is Windows's")
def test_a_task_folder_and_a_repository_under_a_path_over_259_characters_are_read(tmp_path):
    base, folder, repo = long_project(tmp_path)
    try:
        if os.path.exists(str(folder / "01-requirements.md")):
            pytest.skip("this machine reads long paths already (LongPathsEnabled), so the failure cannot be shown here")
        report = tc.check(folder, ALLOWED, repo)
        assert report.outcome == "complete", report.problems  # before the fix: "not_started", the system said "no such file" and the checker believed it
        assert [t.found for r in report.rows for t in r.tests] == [True, True]  # a named test file that is over the limit too is found, not "not found in the repository"
    finally:
        shutil.rmtree(tc.long_path(str(base)), ignore_errors=True)


# ---- a task file that is a link leading out is not read -----------------------------------------------------------------------------------------


def test_a_task_file_that_is_a_link_leading_out_of_the_task_folder_is_not_read(tmp_path):
    folder, repo = make(tmp_path, requirements=None)
    outside = tmp_path / "outside.md"
    outside.write_text(REQUIREMENTS, encoding="utf-8")
    try:
        os.symlink(outside, folder / "01-requirements.md")
    except (OSError, NotImplementedError):
        pytest.skip("this account cannot make a symbolic link (the test below makes the same decision with a pretend answer)")
    report = tc.check(folder, ALLOWED, repo)
    assert report.outcome == "unreadable" and any("a link that leads out of the task folder" in p for p in report.problems)


def test_a_task_file_whose_real_place_is_outside_the_task_folder_is_not_read(tmp_path, monkeypatch):
    folder, repo = make(tmp_path)
    outside = tmp_path / "outside.md"
    outside.write_text(REQUIREMENTS, encoding="utf-8")
    real = os.path.realpath

    def pretend(path, *args, **kwargs):
        return str(outside) if os.fspath(path).endswith("02-design.md") else real(path, *args, **kwargs)  # the design file "is" a link to a place outside the task folder

    monkeypatch.setattr(os.path, "realpath", pretend)
    report = tc.check(folder, ALLOWED, repo)
    assert report.outcome == "unreadable"
    assert "02-design.md cannot be read (it is a folder, is too big, is not UTF-8 text, or is a link that leads out of the task folder)" in report.problems


def test_a_task_file_the_system_cannot_place_is_not_read(tmp_path, monkeypatch):
    """When `realpath` gives an unusual error for a file, the answer is "cannot be read", never a crash and never "inside"."""
    folder, repo = make(tmp_path)
    real = os.path.realpath

    def broken(path, *args, **kwargs):
        if os.fspath(path).endswith("03-tasks.md"):
            raise OSError("the cloud file provider is not running")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os.path, "realpath", broken)
    report = tc.check(folder, ALLOWED, repo)
    assert report.outcome == "unreadable" and any(p.startswith("03-tasks.md cannot be read") for p in report.problems)


def test_a_task_folder_that_is_itself_a_link_still_reads_its_own_files(tmp_path):
    folder, repo = make(tmp_path)
    linked = tmp_path / "linked-task"
    try:
        os.symlink(folder, linked, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this account cannot make a symbolic link")
    assert tc.check(linked, ALLOWED, repo).outcome == "complete"  # the files are inside the folder the link names: that is where "inside" is measured


# ---- the sentence that is true on the page and in the command -----------------------------------------------------------------------------------


def test_nothing_to_trace_says_so_without_a_hint_that_only_the_command_line_can_use(tmp_path):
    folder, repo = make(tmp_path, requirements=None)
    report = tc.check(folder, ALLOWED, repo)
    assert report.outcome == "not_started"
    assert report.problems == ["01-requirements.md does not exist yet, so there is nothing to trace"]
    assert not any(re.search(r"--folder|project folder", p) for p in tc.as_json(report)["problems"])


# ---- a name written twice is kept once (found by the deliberate breaks of the review fixes: nothing checked it) ---------------------------------


def test_a_design_file_named_twice_for_one_requirement_is_listed_once(tmp_path):
    twice = DESIGN.replace("- `src/util.py`: add the flag.", "- `src/util.py`: add the flag.\n- `src/util.py`: and again, as `src/util.py`.\n- `tests/test_util.py`: its test.")
    folder, repo = make(tmp_path, design=twice)
    report = tc.check(folder, ALLOWED, repo)
    assert row(report, "R1").design_files == ["src/util.py", "tests/test_util.py"]
    assert [r["design_files"] for r in tc.as_json(report)["rows"] if r["id"] == "R1"] == [["src/util.py", "tests/test_util.py"]]


def test_a_file_a_task_names_twice_is_kept_once_even_across_lines(tmp_path):
    lines = ["## T1: the flag", "Requirement: R1", "File: src/util.py, src/util.py", "File: src/util.py", "Test: tests/test_util.py::test_json_flag"]
    report = tc.Report(task="x", outcome="")
    (task,) = tc.parse_tasks(lines, report)
    assert task.files == ["src/util.py"]


def test_a_test_a_task_names_twice_is_kept_once_even_across_lines(tmp_path):
    ref = "tests/test_util.py::test_json_flag"
    lines = ["## T1: the flag", "Requirement: R1", "File: src/util.py", f"Test: {ref}, {ref}", f"Test: {ref}"]
    report = tc.Report(task="x", outcome="")
    (task,) = tc.parse_tasks(lines, report)
    assert task.tests == [ref]


def test_the_hint_for_a_folder_with_no_task_files_is_text_for_a_person_and_never_inside_the_json(tmp_path, capsys):
    empty, repo = tmp_path / "task", tmp_path / "repo"
    empty.mkdir()
    repo.mkdir()
    args = ["--folder", str(empty), "--repo", str(repo), "--rules", str(tmp_path / "nope.md")]
    assert tc.main(args) == 1
    assert "(run this from the project folder, or give --folder)" in capsys.readouterr().out
    assert tc.main([*args, "--json"]) == 1
    out = capsys.readouterr().out
    assert json.loads(out)["outcome"] == "not_started"  # the whole output is one JSON document: a hint after it would break every program that reads it
    assert "run this from" not in out
