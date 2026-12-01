"""Slice AR (Task Conductor step C4): `skillforge trace`, the command that runs the same checker on a task folder. Offline; the checker's own rules are in test_trace_chain.py."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_trace_chain import TASKS, make

from skillforge.cli import main


def rules(tmp_path: Path, names=("src/util.py", "tests/test_util.py")) -> Path:
    suite = tmp_path / "suite"
    (suite / "skills" / "task-ab12cd34" / "files").mkdir(parents=True)
    (suite / "skills" / "task-ab12cd34" / "files" / "rules.md").write_text("## Allowed files\n\n" + "".join(f"- `{n}`\n" for n in names) + "\n## Rules\n", encoding="utf-8")
    return suite


def test_a_complete_chain_exits_zero_and_prints_the_trace(tmp_path, capsys):
    folder, repo = make(tmp_path)
    assert main(["trace", str(folder), "--repo", str(repo), "--suite", str(rules(tmp_path))]) == 0
    out = capsys.readouterr().out
    assert "chain complete" in out and "R1:" in out and out.strip().splitlines()[-1].startswith("Not checked:")


def test_gaps_exit_two_and_are_named(tmp_path, capsys):
    folder, repo = make(tmp_path, tasks=TASKS.split("## T2")[0])
    assert main(["trace", str(folder), "--repo", str(repo)]) == 2
    out = capsys.readouterr().out
    assert "R2 has no task" in out and "files the plan allows: not checked" in out  # no --suite: said, not hidden


def test_no_requirements_file_exits_one(tmp_path, capsys):
    folder, repo = make(tmp_path, requirements=None)
    assert main(["trace", str(folder), "--repo", str(repo)]) == 1
    assert "nothing to trace" in capsys.readouterr().out


def test_json_is_the_report(tmp_path, capsys):
    folder, repo = make(tmp_path)
    assert main(["trace", str(folder), "--repo", str(repo), "--suite", str(rules(tmp_path)), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["outcome"] == "complete" and [r["id"] for r in data["rows"]] == ["R1", "R2"] and data["not_checked"].startswith("Not checked:")


def test_the_allowed_list_comes_from_the_suites_rules_file(tmp_path, capsys):
    folder, repo = make(tmp_path)
    assert main(["trace", str(folder), "--repo", str(repo), "--suite", str(rules(tmp_path, ["tests/test_util.py"]))]) == 2
    assert "does not allow: src/util.py" in capsys.readouterr().out


@pytest.mark.parametrize("what", ["no folder", "not a folder", "two rules files", "no rules file"])
def test_a_wrong_argument_is_said_in_words_with_exit_one_and_no_traceback(tmp_path, capsys, what):
    folder, repo = make(tmp_path)
    suite = rules(tmp_path)
    args = {
        "no folder": ["trace", str(tmp_path / "nope")],
        "not a folder": ["trace", str(folder / "01-requirements.md")],
        "two rules files": ["trace", str(folder), "--suite", str(_two(suite))],
        "no rules file": ["trace", str(folder), "--suite", str(tmp_path / "empty")],
    }[what]
    (tmp_path / "empty").mkdir(exist_ok=True)
    assert main(args) == 1
    shown = capsys.readouterr()
    assert "Traceback" not in shown.out + shown.err and (shown.err + shown.out).strip() != ""


def _two(suite: Path) -> Path:
    other = suite / "skills" / "task-ef56ab78" / "files"
    other.mkdir(parents=True)
    (other / "rules.md").write_text("## Allowed files\n", encoding="utf-8")
    return suite


def test_it_reads_and_writes_nothing_in_the_folder(tmp_path):
    folder, repo = make(tmp_path)
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    main(["trace", str(folder), "--repo", str(repo)])
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before
