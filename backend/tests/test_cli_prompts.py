"""Slice BB task 4 (the first end-to-end walk): the command line never ends in a Python traceback because a person's input ended.

The walk ran `skillforge build "..."` in a terminal that reports itself as interactive but has nothing behind it. The first question was asked and then `input()` found the end of the
input and the command died with `EOFError` and a page of traceback. A real person gets the same by pressing Ctrl-Z (Windows) or Ctrl-D at a question or at the approval, and Ctrl-C ends
any long command with a traceback too. Now: input that ends at a question is treated as "no terminal" (the message that says how to answer in a file), input that ends at the approval says
to run again with --yes, and Ctrl-C prints one line and exits 130 (the usual code for it). Offline: the real `cli.main` runs with a scripted model."""

from __future__ import annotations

import pytest
from test_skill_build import FIRST, draft, round_one, round_two

from skillforge import cli
from skillforge.providers import MockProvider


class Terminal:
    """A terminal that says it is interactive and has a script of what the person types; when the script is used up, the input ends (Ctrl-D)."""

    def __init__(self, typed: list[str] | None = None) -> None:
        self.typed = list(typed or [])

    def isatty(self) -> bool:
        return True

    def readline(self) -> str:
        return self.typed.pop(0) + "\n" if self.typed else ""  # "" is what input() takes as the end of the input

    def read(self, *_a) -> str:
        return ""


def run(capsys, *argv: str):
    code = cli.main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


@pytest.fixture()
def model(monkeypatch):
    mock = MockProvider([round_one(), round_two(), draft()])
    monkeypatch.setattr(cli, "provider_from_env", lambda: mock)
    return mock


def test_input_that_ends_at_a_question_says_how_to_answer_in_a_file(capsys, monkeypatch, tmp_path, model):
    monkeypatch.setattr("sys.stdin", Terminal([]))
    code, out, err = run(capsys, "build", FIRST, "--out", str(tmp_path))
    assert code == 2 and "Traceback" not in err and "EOFError" not in err
    assert "--answers FILE.json" in err and "[constraints]" in err  # the questions are listed so they can be answered in a file


def test_input_that_ends_halfway_through_the_questions_is_the_same(capsys, monkeypatch, tmp_path, model):
    monkeypatch.setattr("sys.stdin", Terminal(["It must never edit files."]))  # the first of three answers, then the end
    code, out, err = run(capsys, "build", FIRST, "--out", str(tmp_path))
    assert code == 2 and "Traceback" not in err and "--answers FILE.json" in err


def test_input_that_ends_at_the_approval_says_to_run_again_with_yes(capsys, monkeypatch, tmp_path, model):
    answers = ["It must never edit files.", "It works when every duplicate pair is listed with its file and line.", "If the path is not readable it stops and says so."]
    monkeypatch.setattr("sys.stdin", Terminal(answers))
    code, out, err = run(capsys, "build", FIRST, "--out", str(tmp_path))
    assert code == 2 and "Traceback" not in err and "--yes" in err
    assert not any(tmp_path.iterdir())  # nothing was built without an approval


def test_a_person_who_answers_everything_and_approves_gets_the_skill(capsys, monkeypatch, tmp_path, model):
    answers = ["It must never edit files.", "It works when every duplicate pair is listed with its file and line.", "If the path is not readable it stops and says so.", "y"]
    monkeypatch.setattr("sys.stdin", Terminal(answers))
    code, out, err = run(capsys, "build", FIRST, "--out", str(tmp_path))
    assert code == 0 and (tmp_path / "duplicate-function-finder" / "SKILL.md").is_file()


@pytest.mark.parametrize("argv", [("languages",), ("sandbox-status",)])
def test_control_c_ends_any_command_with_one_line_and_exit_130(capsys, monkeypatch, argv):
    def stopped(_args):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_run_languages", stopped)
    monkeypatch.setattr(cli, "_run_sandbox_status", stopped)
    code, out, err = run(capsys, *argv)
    assert code == 130 and out == ""
    assert err.strip() == "Stopped (Ctrl-C)." and "Traceback" not in err
