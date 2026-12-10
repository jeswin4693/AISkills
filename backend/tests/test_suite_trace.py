"""Slice AR (Task Conductor step C4): the trace script inside a suite, and the guides that teach its format. Offline, no model.

A suite with a requirements phase (tiers 2 and 3) ships `scripts/trace_chain.py`; the entry skill says to run it and what it does and does not tell; the guides for the four chain files state
the exact format the script reads (the same strings the checker's own tests write). Tier 0 has neither a requirements nor a test phase, so it gets no script and no mention of one; tier 1 gets the same script for its results check only (slice BK, test_trace_results.py)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_suite import NAME, SKILLS, approval_of, plan_for, root, text  # noqa: F401  (root is a pytest fixture)
from test_suite_enforce import hooked
from test_trace_chain import ALLOWED, DESIGN, FORMAT_SAMPLES, REQUIREMENTS, RESULTS, TASKS, TEST_FILE

from skillforge.conductor.approval import Answers, render_approved
from skillforge.conductor.phase_guides import GUIDES
from skillforge.conductor.suite import Suite, build_suite, check_suite, describe, normalise_newlines
from skillforge.conductor.suite_assets import trace_chain
from skillforge.results import FAILED, NOT_RUN
from skillforge.validate.static import validate_files

SCRIPT = f"skills/{NAME}/scripts/trace_chain.py"
TRACE_NOT_RUN = "the trace script was run"


def plain(plan) -> Suite:
    approval = approval_of(plan)
    return build_suite(plan, render_approved(plan, Answers({}, {}), approval), approval)


# ---- which suites carry it --------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("tier", [2, 3])
def test_a_suite_with_a_requirements_phase_ships_the_fixed_script_byte_for_byte(root, tier):
    suite = plain(plan_for(root, tier))
    assert "requirements" in [p["id"] for p in suite.phases]
    assert suite.files[SCRIPT] == normalise_newlines(Path(trace_chain.__file__).read_bytes())  # LF, the same on every machine; never filled in from a plan


@pytest.mark.parametrize("tier", [0])
def test_a_suite_with_no_requirements_phase_has_no_trace_script_and_does_not_mention_one(root, tier):
    suite = plain(plan_for(root, tier))
    assert SCRIPT not in suite.files and not [p for p in suite.files if "trace_chain" in p]
    assert all("trace_chain" not in text(suite, p) for p in suite.files if p.endswith(".md"))


@pytest.mark.parametrize("tier", [2, 3])
def test_the_entry_skill_says_to_run_it_and_that_it_checks_references_not_the_work(root, tier):
    entry = text(plain(plan_for(root, tier)), f"skills/{NAME}/SKILL.md")
    assert "trace_chain.py" in entry and "references line up" in entry and "not that anything is right" in entry
    assert "safe" not in entry.lower().replace("unsafe", "")
    # a real agent run showed why: at the end of the tasks phase a test named for work not yet done is correctly "not found", and the entry skill must say that is expected
    assert "shows as not found" in entry and "expected" in entry and "again before the report" in entry
    # the independent review: followed literally ("from this skill's folder") the script found nothing, because its defaults are relative to the project; and failed or not-run tests are not gaps
    assert "from the project folder" in entry and "from this skill's folder" not in entry.split("trace_chain.py")[1][:160]
    assert "failed or not run" in entry and "results file is still missing" in entry


def test_the_script_is_listed_in_suite_json_and_shown_as_a_script(root):
    suite = plain(plan_for(root, 2))
    meta = json.loads(text(suite, f"skills/{NAME}/files/suite.json"))
    assert SCRIPT in meta["files"]
    assert {f["path"]: f["role"] for f in describe(suite, check_suite(suite))["files"]}[SCRIPT] == "script"


def test_the_hook_does_not_change_whether_the_script_ships(root):
    assert SCRIPT in hooked(plan_for(root, 2)).files and SCRIPT not in hooked(plan_for(root, 0)).files


# ---- the guides teach exactly the format the script reads --------------------------------------------------------------------------------


def guide_text(*phases: str) -> str:
    return "\n".join(line for phase in phases for line in GUIDES[phase].do)


def test_the_guides_state_the_strings_the_checker_reads():
    taught = guide_text("requirements", "design", "tasks", "test")
    for sample in FORMAT_SAMPLES:
        assert sample in taught, f"no guide teaches {sample!r}, which the trace script reads"


def test_each_guide_teaches_its_own_file(root):
    assert "## R1:" in guide_text("requirements") and "R1.1:" in guide_text("requirements")
    assert "### R1" in guide_text("design") and "Changes per requirement" in guide_text("design")
    tasks = guide_text("tasks")
    assert "## T1:" in tasks and "Requirement: R1" in tasks and "File: " in tasks and "Test: " in tasks and "::" in tasks
    assert ": passed" in guide_text("test") and "not run" in guide_text("test")


def test_the_phase_skills_stay_short(root):
    suite = plain(plan_for(root, 3))
    for phase in suite.phases:
        assert len(text(suite, f"skills/{phase['skill']}/SKILL.md")) < 2900, phase["id"]


# ---- the checks --------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("tier", [0, 1, 2, 3])
def test_the_suite_still_passes_every_check_that_ran_with_the_script_in_it(root, tier):
    suite = plain(plan_for(root, tier))
    assert [c for c in check_suite(suite) if c.status == FAILED] == []
    files = {rel.split("/", 2)[2]: data for rel, data in suite.files.items() if rel.startswith(f"skills/{NAME}/")}
    assert [c for c in validate_files(files, folder=NAME) if c.status == FAILED] == []  # the entry skill's own 13 checks read the new script too


def test_what_did_not_run_is_listed_for_a_suite_that_has_the_script_and_only_for_it(root):
    rows = {c.name: c.status for c in check_suite(plain(plan_for(root, 2)))}
    assert rows[TRACE_NOT_RUN] == NOT_RUN
    assert TRACE_NOT_RUN not in {c.name for c in check_suite(plain(plan_for(root, 0)))}


# ---- the shipped file, run where the suite puts it -----------------------------------------------------------------------------------------


def lay_out(tmp_path: Path, suite: Suite, name: str = NAME) -> tuple[Path, Path]:
    """Unpack the suite as a plugin folder, and make the project the way the entry skill says (the task folder, and the repository's files). Returns (script, project)."""
    plugin, project = tmp_path / "plugin", tmp_path / "project"
    for rel, data in suite.files.items():
        target = plugin / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    task = project / ".skillforge" / "tasks" / name
    task.mkdir(parents=True)
    (project / "tests").mkdir()
    (project / "tests" / "test_util.py").write_text(TEST_FILE, encoding="utf-8")
    for filename, content in (("01-requirements.md", REQUIREMENTS), ("02-design.md", DESIGN), ("03-tasks.md", TASKS), ("test-results.md", RESULTS)):
        (task / filename).write_text(content, encoding="utf-8")
    return plugin / "skills" / name / "scripts" / "trace_chain.py", project


def run_script(script: Path, project: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", str(script), *args], cwd=project, capture_output=True, timeout=30, env={"PATH": "", "SystemRoot": os.environ.get("SystemRoot", "C:\\Windows")})


def test_the_shipped_script_finds_the_chain_and_reads_the_rules_the_suite_wrote(root, tmp_path):
    """Both ends of the format at once: `rules.md` as the SUITE writes it (its "Allowed files" bullets) and the chain as the GUIDES teach it, read by the file the suite ships."""
    suite = plain(plan_for(root, 2))
    script, project = lay_out(tmp_path, suite)
    assert "src/util.py" in trace_chain.read_allowed(text(suite, f"skills/{NAME}/files/rules.md"))
    done = run_script(script, project)
    assert done.returncode == 0, done.stdout.decode() + done.stderr.decode()
    assert b"chain complete" in done.stdout and b"files the plan allows: not checked" not in done.stdout  # it found rules.md where the suite puts it


def test_the_shipped_script_says_gaps_with_exit_two_when_a_task_is_missing(root, tmp_path):
    suite = plain(plan_for(root, 2))
    script, project = lay_out(tmp_path, suite)
    (project / ".skillforge" / "tasks" / NAME / "03-tasks.md").write_text(TASKS.split("## T2")[0], encoding="utf-8")
    done = run_script(script, project)
    assert done.returncode == 2 and b"R2 has no task" in done.stdout and all(b < 128 for b in done.stdout)


def test_the_shipped_script_in_a_suite_with_the_hook_runs_the_same(root, tmp_path):
    suite = hooked(plan_for(root, 2))
    script, project = lay_out(tmp_path, suite)
    assert run_script(script, project).returncode == 0


def test_the_allowed_list_of_the_plan_is_what_the_design_is_held_to(root, tmp_path):
    suite = plain(plan_for(root, 2))
    script, project = lay_out(tmp_path, suite)
    design = project / ".skillforge" / "tasks" / NAME / "02-design.md"
    design.write_text(DESIGN.replace("`src/util.py`: nothing else changes", "`src/not_allowed_at_all.py`: nothing else changes"), encoding="utf-8")
    done = run_script(script, project)
    assert done.returncode == 2 and b"does not allow: src/not_allowed_at_all.py" in done.stdout
    assert ALLOWED[0] in trace_chain.read_allowed(text(suite, f"skills/{NAME}/files/rules.md"))
