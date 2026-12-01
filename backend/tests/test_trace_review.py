"""What the independent review of slice AR found in the trace checker, as tests. Each one failed before its fix (the review reproduced every one by script).

Two families. A FALSE "COMPLETE": the report says the chain holds while something it claims to check is missing (a mention taken for a criterion, a later `failed` ignored, a result for another
path, a test with no name, text in a code fence or a comment, a link that lets it read outside the repository). And HONESTY of the surfaces: "complete" when two of five checks never ran, a usage
mistake that exits like a gap, an instruction that fails when followed literally."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from test_trace_chain import ALLOWED, DESIGN, REQUIREMENTS, RESULTS, TASKS, TEST_FILE, make, row, rules_md

from skillforge.conductor.suite_assets import trace_chain as tc

WINDOWS = os.name == "nt"


def problems(report, rid: str) -> str:
    return " | ".join(row(report, rid).problems)


# ---- C1: a criterion is a line that STARTS with the id, not a mention ------------------------------------------------------------------------


@pytest.mark.parametrize("line", [
    "No criterion yet. (R1.1 TBD)", "see R1.1", "R1.1:", "R1.1", "(R1.1: in brackets)", "Not R1.1: a mention after words", "R1.1text with no separator", "R11.1: another requirement's",
])
def test_a_line_that_only_mentions_a_criterion_id_is_not_a_criterion(tmp_path, line):
    folder, repo = make(tmp_path, requirements=f"## R1: x\n{line}\n## R2: y\nR2.1: ok\n")
    assert "no criterion" in problems(tc.check(folder, ALLOWED, repo), "R1")


@pytest.mark.parametrize("line", ["R1.1: the output is JSON", "- R1.1: in a list", "* **R1.1**: bold id", "> R1.1: quoted", "R1.1 - after a dash", "1. R1.1) numbered", "R1.1. with a full stop", "**R1.1:** bold with colon"])
def test_the_usual_ways_of_writing_a_criterion_are_criteria(tmp_path, line):
    folder, repo = make(tmp_path, requirements=f"## R1: x\n{line}\n## R2: y\nR2.1: ok\n")
    assert row(tc.check(folder, ALLOWED, repo), "R1").criteria == 1, line


# ---- I3: text in a code fence or a comment is not the document ---------------------------------------------------------------------------


@pytest.mark.parametrize("wrapper", ["```\n{}\n```", "~~~\n{}\n~~~", "<!--\n{}\n-->", "<!-- {} -->"])
def test_a_criterion_in_a_fence_or_a_comment_does_not_count(tmp_path, wrapper):
    inside = wrapper.format("R1.1: hidden")
    folder, repo = make(tmp_path, requirements=f"## R1: x\n{inside}\n## R2: y\nR2.1: ok\n")
    assert "no criterion" in problems(tc.check(folder, ALLOWED, repo), "R1")


@pytest.mark.parametrize("wrapper", ["```\n{}\n```", "<!--\n{}\n-->"])
def test_a_requirement_a_design_section_or_a_task_in_a_fence_or_a_comment_does_not_count(tmp_path, wrapper):
    hidden_requirement = REQUIREMENTS + wrapper.format("## R3: hidden\nR3.1: hidden")
    assert [r.id for r in tc.check(*make(tmp_path / "a", requirements=hidden_requirement)[:1], ALLOWED, make(tmp_path / "ar")[1]).rows] == ["R1", "R2"]
    design = DESIGN.replace("### R2\n- `src/util.py`: nothing else changes.\n", wrapper.format("### R2\n- `src/util.py`: hidden"))
    folder, repo = make(tmp_path / "b", design=design)
    assert "no design section" in problems(tc.check(folder, ALLOWED, repo), "R2")
    folder, repo = make(tmp_path / "c", tasks=TASKS.split("## T2")[0] + wrapper.format("## T2: hidden\nRequirement: R2\nFile: src/util.py\nTest: tests/test_util.py::test_other_commands_unchanged"))
    assert "has no task" in problems(tc.check(folder, ALLOWED, repo), "R2")


def test_a_result_pasted_in_a_fence_counts_because_that_is_where_real_test_output_is_pasted_but_one_in_a_comment_does_not(tmp_path):
    pasted = "## Result\n```\ntests/test_util.py::test_json_flag PASSED [ 50%]\ntests/test_util.py::test_other_commands_unchanged FAILED [100%]\n```\n"
    report = tc.check(*make(tmp_path / "a", results=pasted)[:1], ALLOWED, make(tmp_path / "ar")[1])
    assert [t.status for r in report.rows for t in r.tests] == ["passed", "failed"]
    commented = "<!--\ntests/test_util.py::test_json_flag: passed\n-->\ntests/test_util.py::test_other_commands_unchanged: passed\n"
    folder, repo = make(tmp_path / "b", results=commented)
    assert "no result reported" in problems(tc.check(folder, ALLOWED, repo), "R1")


# ---- I10: the design section is found by a heading that STARTS with the phrase ------------------------------------------------------------


def test_an_earlier_heading_that_merely_mentions_the_phrase_does_not_take_over_the_section(tmp_path):
    design = "## How the changes per requirement are ordered\nBy risk.\n" + DESIGN
    folder, repo = make(tmp_path, design=design)
    assert tc.check(folder, ALLOWED, repo).outcome == "complete"


def test_a_title_that_contains_the_phrase_does_not_turn_the_rest_of_the_file_into_the_section(tmp_path):
    design = "# Design: changes per requirement\n## Approach\nx\n### R1\n- `src/util.py`\n### R2\n- `src/util.py`\n"
    folder, repo = make(tmp_path, design=design)
    assert all("no design section" in problems(tc.check(folder, ALLOWED, repo), rid) for rid in ("R1", "R2"))


@pytest.mark.parametrize("heading", ["## Changes per requirement", "## 2. Changes per requirement", "## CHANGES PER REQUIREMENT"])
def test_the_usual_forms_of_the_design_heading_are_found(tmp_path, heading):
    folder, repo = make(tmp_path, design=DESIGN.replace("## Changes per requirement", heading))
    assert tc.check(folder, ALLOWED, repo).outcome == "complete"


# ---- I5: a test is a path AND a name that is a real identifier ----------------------------------------------------------------------------------


@pytest.mark.parametrize("test", ["src/util.py", "tests/test_util.py", "tests/test_util.py::[x]", "tests/test_util.py::-", "tests/test_util.py::.", "tests/test_util.py::1abc"])
def test_a_test_with_no_name_or_a_name_that_is_not_an_identifier_is_a_gap_and_is_not_looked_up(tmp_path, test):
    folder, repo = make(tmp_path, tasks=TASKS.replace("tests/test_util.py::test_json_flag", test))
    report = tc.check(folder, ALLOWED, repo)
    assert report.outcome == "gaps" and row(report, "R1").tests == [] and "path/to/test_file.py::test_name" in problems(report, "R1")


def test_a_class_qualified_test_is_looked_up_by_its_last_name_and_reported_by_the_same_text(tmp_path):
    ref = "tests/test_util.py::TestFlag::test_json_flag"
    folder, repo = make(tmp_path, tasks=TASKS.replace("tests/test_util.py::test_json_flag", ref), results=RESULTS.replace("tests/test_util.py::test_json_flag", ref))
    report = tc.check(folder, ALLOWED, repo)
    assert report.outcome == "complete" and [(t.ref, t.found, t.status) for t in row(report, "R1").tests] == [(ref, True, "passed")]


# ---- I4: what is a file in a design, and the hints ---------------------------------------------------------------------------------------------


def test_a_dotted_word_that_is_not_a_file_is_not_a_design_file(tmp_path):
    design = DESIGN.replace("- `src/util.py`: add the flag.", "- `json.dumps`, `self.name`, `os.path`, `R1.1`, `3.8`, `--json`, `parse_config`: no files here.\n- `src/util.py`: add the flag.")
    report = tc.check(*make(tmp_path, design=design)[:1], ALLOWED, make(tmp_path / "r")[1])
    assert row(report, "R1").design_files == ["src/util.py"] and report.outcome == "complete"
    only_words = DESIGN.replace("- `src/util.py`: add the flag.", "- `json.dumps` and `os.path`.")
    folder, repo = make(tmp_path / "b", design=only_words)
    assert "names no file" in problems(tc.check(folder, None, repo), "R1")  # with no list of allowed files it used to be "traced" with 1 design file


@pytest.mark.parametrize("written", ["src/util.py:12", "src/util.py:12-20", "src/util.py::parse_config", "./src/util.py", "src\\util.py"])
def test_the_natural_ways_of_naming_a_file_with_a_line_or_a_function_or_the_other_slash_are_read_as_the_file(tmp_path, written):
    folder, repo = make(tmp_path, design=DESIGN.replace("- `src/util.py`: add the flag.", f"- `{written}`: add the flag."))
    assert row(tc.check(folder, ALLOWED, repo), "R1").design_files == ["src/util.py"], written


def test_a_file_named_in_a_way_that_is_not_plain_says_what_to_write(tmp_path):
    folder, repo = make(tmp_path, design=DESIGN.replace("- `src/util.py`: add the flag.", "- `tests/*.py`: add the flag."))
    shown = problems(tc.check(folder, ALLOWED, repo), "R1")
    assert "not plain text" in shown and "in backticks" in shown


def test_a_task_that_is_not_a_t_heading_says_how_to_write_one(tmp_path):
    folder, repo = make(tmp_path, tasks=TASKS.replace("## T1:", "## Task 1:"))
    assert "## T1: title" in problems(tc.check(folder, ALLOWED, repo), "R1")


def test_a_test_with_no_result_says_how_to_write_one(tmp_path):
    folder, repo = make(tmp_path, results=RESULTS.replace("tests/test_util.py::test_json_flag: passed\n", ""))
    assert "path::name: passed" in problems(tc.check(folder, ALLOWED, repo), "R1")


# ---- the tasks file: ids, requirement lines, duplicates ----------------------------------------------------------------------------------------


def test_a_task_defined_twice_is_a_gap(tmp_path):
    folder, repo = make(tmp_path, tasks=TASKS + "\n## T1: again\nRequirement: R1\nFile: src/util.py\nTest: tests/test_util.py::test_json_flag\n")
    assert any("T1" in p and "more than once" in p for p in tc.check(folder, ALLOWED, repo).problems)


@pytest.mark.parametrize("line", ["Requirement: none, R2 is not served", "Requirement: R1-R3", "Requirement: R1 because the plan says so"])
def test_a_requirement_line_that_holds_more_than_ids_is_a_gap(tmp_path, line):
    folder, repo = make(tmp_path, tasks=TASKS.replace("Requirement: R2", line, 1) if "R2" in line else TASKS.replace("Requirement: R1", line, 1))
    assert any("Requirement line" in p and "more than requirement ids" in p for p in tc.check(folder, ALLOWED, repo).problems)


@pytest.mark.parametrize("line", ["Requirement: R1, R2", "Requirement: R1 and R2", "**Requirement:** R1; R2", "Requirements: R1 & R2"])
def test_the_usual_ways_of_naming_several_requirements_are_fine(tmp_path, line):
    folder, repo = make(tmp_path, tasks=TASKS.replace("Requirement: R1", line, 1))
    assert not any("Requirement line" in p for p in tc.check(folder, ALLOWED, repo).problems), line


FILE_KEYS = {"01-requirements.md": "requirements", "03-tasks.md": "tasks", "02-design.md": "design"}
STARTS_WITH_DATA = {
    "01-requirements.md": REQUIREMENTS.split("\n", 2)[2],  # begins with `## R1: ...`: a mark glued to it would hide the heading (a title line first would hide nothing)
    "03-tasks.md": TASKS.split("\n", 2)[2],  # begins with `## T1: ...`
    "02-design.md": "## Changes per requirement\n" + DESIGN.split("## Changes per requirement\n", 1)[1],  # begins with the heading the design section is found by
}


@pytest.mark.parametrize("name", list(FILE_KEYS))
def test_a_utf8_byte_order_mark_does_not_hide_the_first_line(tmp_path, name):
    """PowerShell 5.1 writes one with `Set-Content -Encoding UTF8`. (The results file needs no such test: a test name is found wherever it stands on a line.)"""
    content = STARTS_WITH_DATA[name]
    folder, repo = make(tmp_path, **{FILE_KEYS[name]: content})
    path = folder / name
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    assert path.read_bytes().startswith(b"\xef\xbb\xbf" + content.split("\n", 1)[0].encode("utf-8"))
    assert tc.check(folder, ALLOWED, repo).outcome == "complete"


def test_a_test_shared_by_two_tasks_of_one_requirement_is_listed_once(tmp_path):
    folder, repo = make(tmp_path, tasks=TASKS + "\n## T3: more\nRequirement: R1\nFile: src/util.py\nTest: tests/test_util.py::test_json_flag\n")
    report = tc.check(folder, ALLOWED, repo)
    assert [t.ref for t in row(report, "R1").tests] == ["tests/test_util.py::test_json_flag"] and report.counts["passed"] == 2


# ---- I1, I2: the results ---------------------------------------------------------------------------------------------------------------------------


def test_two_different_results_for_one_test_are_a_gap_and_never_a_pass(tmp_path):
    for index, order in enumerate((("passed", "failed"), ("failed", "passed"))):
        results = f"tests/test_util.py::test_json_flag: {order[0]}\ntests/test_util.py::test_json_flag: {order[1]}\ntests/test_util.py::test_other_commands_unchanged: passed\n"
        folder, repo = make(tmp_path / f"case{index}", results=results)
        report = tc.check(folder, ALLOWED, repo)
        assert report.outcome == "gaps" and "conflicting results" in problems(report, "R1") and report.counts["passed"] == 1 and report.counts["unreported"] == 1


def test_the_same_result_written_twice_is_not_a_conflict(tmp_path):
    folder, repo = make(tmp_path, results=RESULTS + "tests/test_util.py::test_json_flag: passed\n")
    assert tc.check(folder, ALLOWED, repo).outcome == "complete"


def test_a_result_for_the_same_name_under_another_path_is_not_a_result(tmp_path):
    results = "other/tests/test_util.py::test_json_flag: passed\nfrontend/tests/test_util.py::test_other_commands_unchanged: passed\n"
    folder, repo = make(tmp_path, results=results)
    report = tc.check(folder, ALLOWED, repo)
    assert report.outcome == "gaps" and report.counts["unreported"] == 2


def test_a_result_with_backslashes_or_a_leading_dot_slash_is_the_same_test(tmp_path):
    results = "tests\\test_util.py::test_json_flag: passed\n./tests/test_util.py::test_other_commands_unchanged: passed\n"
    folder, repo = make(tmp_path, results=results)
    assert tc.check(folder, ALLOWED, repo).outcome == "complete"


# ---- C2: it never reads outside the repository --------------------------------------------------------------------------------------------------


def link_folder(link: Path, target: Path) -> None:
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        if not WINDOWS:
            pytest.skip("this account may not create symbolic links")
        done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        if done.returncode != 0:
            pytest.skip("this account may create neither a symbolic link nor a junction")


def test_a_link_inside_the_repository_does_not_let_a_test_be_looked_up_outside_it(tmp_path):
    folder, repo = make(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret_test.py").write_text("def test_secret_name():\n    pass\n", encoding="utf-8")
    link_folder(repo / "linkdir", outside)
    ref = "linkdir/secret_test.py::test_secret_name"
    folder2, _ = make(tmp_path / "b", tasks=TASKS.replace("tests/test_util.py::test_json_flag", ref), results=RESULTS.replace("tests/test_util.py::test_json_flag", ref))
    report = tc.check(folder2, ALLOWED, repo)
    assert row(report, "R1").tests[0].found is False and "not found in the repository" in problems(report, "R1")


def test_a_test_file_that_is_not_utf8_is_still_searched_and_one_that_is_too_big_is_said_to_be_unreadable(tmp_path):
    folder, repo = make(tmp_path)
    (repo / "tests" / "test_util.py").write_bytes(b"# caf\xe9 comment in latin-1\ndef test_json_flag():\n    pass\n\ndef test_other_commands_unchanged():\n    pass\n")
    assert tc.check(folder, ALLOWED, repo).outcome == "complete"
    (repo / "tests" / "test_util.py").write_bytes(b"#" * 1_000_001)
    assert "cannot be read" in problems(tc.check(folder, ALLOWED, repo), "R1") and "name not found" not in problems(tc.check(folder, ALLOWED, repo), "R1")


def test_a_chain_file_that_is_a_folder_or_cannot_be_opened_as_a_plain_file_is_unreadable_not_a_hang(tmp_path):
    folder, repo = make(tmp_path, tasks=None)
    (folder / "03-tasks.md").mkdir()
    assert tc.check(folder, ALLOWED, repo).outcome == "unreadable"


# ---- I7: "complete" means every check ran --------------------------------------------------------------------------------------------------------------


def test_with_no_list_of_allowed_files_or_no_repository_the_most_it_says_is_that_the_checks_that_ran_found_no_gap(tmp_path):
    folder, repo = make(tmp_path)
    assert tc.check(folder, ALLOWED, repo).outcome == "complete"
    assert tc.check(folder, None, repo).outcome == "partial" and tc.check(folder, ALLOWED, None).outcome == "partial" and tc.check(folder, None, None).outcome == "partial"
    shown = tc.render(tc.check(folder, None, None))
    assert "chain complete" not in shown and "did not run" in shown and "found not checked" in shown and "found 0" not in shown


def test_the_exit_code_for_a_partial_answer_is_its_own(tmp_path, capsys):
    folder, repo = make(tmp_path)
    assert tc.main(["--folder", str(folder), "--rules", str(tmp_path / "nope.md"), "--repo", str(repo)]) == 3
    assert tc.EXIT == {"complete": 0, "partial": 3, "gaps": 2, "not_started": 1, "unreadable": 1}
    capsys.readouterr()


def test_a_gap_beats_a_partial_answer(tmp_path):
    folder, repo = make(tmp_path, tasks=TASKS.split("## T2")[0])
    assert tc.check(folder, None, None).outcome == "gaps"


# ---- I8: failed and not-run tests are named ---------------------------------------------------------------------------------------------------------


def test_the_tests_reported_failed_or_not_run_are_listed_by_name_in_the_text_and_in_the_json(tmp_path):
    results = RESULTS.replace("test_json_flag: passed", "test_json_flag: failed").replace("test_other_commands_unchanged: passed", "test_other_commands_unchanged: not run")
    folder, repo = make(tmp_path, results=results)
    report = tc.check(folder, ALLOWED, repo)
    shown = tc.render(report)
    assert "Reported failed or not run: tests/test_util.py::test_json_flag (failed)" in shown and "tests/test_util.py::test_other_commands_unchanged (not run)" in shown
    assert tc.as_json(report)["attention"] == [{"ref": "tests/test_util.py::test_json_flag", "status": "failed"}, {"ref": "tests/test_util.py::test_other_commands_unchanged", "status": "not run"}]


def test_what_it_does_not_check_also_says_a_found_test_is_only_a_name_in_a_file():
    assert "appears in its file" in tc.NOT_CHECKED and "meets its requirement" in tc.NOT_CHECKED and "really run" in tc.NOT_CHECKED


# ---- speed and size: an agent wrote these files --------------------------------------------------------------------------------------------------------


def test_thousands_of_tests_and_a_long_results_file_are_read_in_one_pass_not_once_per_test(tmp_path):
    count = 900  # (an id has at most three digits, so a task file holds at most 999 tasks)
    tasks = "".join(f"## T{i}: t\nRequirement: R1\nFile: src/util.py\nTest: tests/test_big.py::test_n{i}\n" for i in range(1, count + 1))
    folder, repo = make(tmp_path, tasks=tasks, results="".join(f"tests/test_big.py::test_n{i}: passed\n" for i in range(1, count + 1)) + "filler line\n" * 60_000)
    (repo / "tests" / "test_big.py").write_text("".join(f"def test_n{i}():\n    pass\n" for i in range(1, count + 1)), encoding="utf-8")
    started = time.monotonic()
    report = tc.check(folder, ALLOWED, repo)
    assert time.monotonic() - started < 5, "it took " + str(time.monotonic() - started)
    assert report.counts["passed"] == count


def test_each_test_file_is_read_once_however_many_tests_it_holds(tmp_path, monkeypatch):
    names = [f"test_n{i}" for i in range(1, 41)]
    tasks = "".join(f"## T{i}: t\nRequirement: R1\nFile: src/util.py\nTest: tests/test_util.py::{n}\n" for i, n in enumerate(names, 1))
    folder, repo = make(tmp_path, tasks=tasks)
    (repo / "tests" / "test_util.py").write_text("".join(f"def {n}():\n    pass\n" for n in names), encoding="utf-8")
    reads: list[str] = []
    real = tc.read_lines
    monkeypatch.setattr(tc, "read_lines", lambda path, strict=True: reads.append(os.path.basename(path)) or real(path, strict))
    tc.check(folder, ALLOWED, repo)
    assert reads.count("test_util.py") == 1


def test_more_requirements_than_the_cap_are_said_not_silently_dropped(tmp_path):
    folder, repo = make(tmp_path, requirements="".join(f"## R{i}: x\nR{i}.1: y\n" for i in range(1, 521)))
    report = tc.check(folder, ALLOWED, repo)
    assert len(report.rows) == 500 and any("more than 500 requirements" in p for p in report.problems)


def test_a_huge_number_of_requirements_is_capped_in_what_is_shown_and_says_so(tmp_path):
    requirements = "".join(f"## R{i}: x\nR{i}.1: y\n" for i in range(1, 451))
    folder, repo = make(tmp_path, requirements=requirements)
    shown = tc.render(tc.check(folder, ALLOWED, repo))
    assert shown.count("\nR") <= 220 and "more requirements are not shown" in shown and len(shown) < 60_000


# ---- the surfaces ------------------------------------------------------------------------------------------------------------------------------------


def run_script(script: Path, cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", str(script), *args], cwd=cwd, capture_output=True, timeout=30, env={"PATH": "", "SystemRoot": os.environ.get("SystemRoot", "C:\\Windows")})


def shipped_layout(tmp_path: Path) -> tuple[Path, Path, Path]:
    """(the script, the project, the task folder) laid out as a suite puts them."""
    task = "task-ab12cd34"
    plugin, project = tmp_path / "plugin", tmp_path / "project"
    (plugin / "skills" / task / "scripts").mkdir(parents=True)
    (plugin / "skills" / task / "files").mkdir(parents=True)
    script = plugin / "skills" / task / "scripts" / "trace_chain.py"
    script.write_bytes(Path(tc.__file__).read_bytes())
    (plugin / "skills" / task / "files" / "rules.md").write_text(rules_md(tmp_path).read_text(encoding="utf-8"), encoding="utf-8")
    folder, repo = make(tmp_path / "made")
    (project / ".skillforge" / "tasks").mkdir(parents=True)
    os.replace(folder, project / ".skillforge" / "tasks" / task)
    for rel in ("tests", "src"):
        os.replace(repo / rel, project / rel)
    return script, project, project / ".skillforge" / "tasks" / task


def test_run_from_a_folder_below_the_project_it_still_finds_the_task_and_the_repository(tmp_path):
    """The model can `cd src`: the default folder is looked for in this folder and the ones above it, and the repository is the folder that holds `.skillforge`."""
    script, project, _ = shipped_layout(tmp_path)
    done = run_script(script, project / "src")
    assert done.returncode == 0, done.stdout.decode() + done.stderr.decode()
    assert b"chain complete" in done.stdout


def test_run_from_somewhere_that_is_not_the_project_it_says_where_to_run_it(tmp_path):
    script, _project, _ = shipped_layout(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    done = run_script(script, elsewhere)
    assert done.returncode == 1 and b"run this from the project folder" in done.stdout and b"--folder" in done.stdout
    assert str(elsewhere).encode() not in done.stdout


def test_a_usage_mistake_in_the_command_exits_one_never_two(tmp_path, capsys):
    from skillforge.cli import main

    for args in (["trace"], ["trace", "x", "--bogus"], ["trace", "x", "--repo"]):
        with pytest.raises(SystemExit) as stopped:
            main(args)
        assert stopped.value.code == 1, args
    assert "Traceback" not in capsys.readouterr().err


def test_the_command_says_partial_with_exit_three_when_it_was_given_no_suite_or_no_repository(tmp_path, capsys):
    from skillforge.cli import main

    folder, repo = make(tmp_path)
    assert main(["trace", str(folder), "--repo", str(repo)]) == 3
    assert "did not run" in capsys.readouterr().out


# (the entry skill's own wording is held to the review's findings in test_suite_trace.py, where the repository fixture is)
