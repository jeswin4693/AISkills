"""Slice BJ: `plan --again PLAN.json --answers FILE.json` makes a Task Plan again from the answers on the command line, as the Task Plan page's "Plan again with my answers" does.

Offline: a mock model and small repositories in a temp folder. The reading of the answers (a quote may come from one, a name in backticks is measured) is slice AO's and is
tested in test_replan.py; here is only what the command adds: the files it reads, the request it takes from the saved plan, what it refuses and before what."""

from __future__ import annotations

import json

import pytest
from test_conductor import PROMPT, SMALL, model_for
from test_github_link import LINK, served  # noqa: F401  (`served` is a pytest fixture: the archive GitHub "serves", and a count of the downloads)

from skillforge import cli
import skillforge.conductor.again as plan_again
from skillforge.conductor import approval, make_plan
from skillforge.conductor.models import GapAsked

Q = "Which file formats must it read?"  # the question `model_for` makes the first plan ask
ANSWER = "CSV and JSON files only."


@pytest.fixture
def root(repo):
    return repo(SMALL)


def run(capsys, *argv) -> tuple[int, str, str]:
    code = cli.main(["plan", *argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def use_model(monkeypatch, provider) -> None:
    monkeypatch.setattr(cli, "provider_from_env", lambda: provider)


def no_model_asked(monkeypatch) -> None:
    def boom():
        raise AssertionError("a model was asked for before the command refused")

    monkeypatch.setattr(cli, "provider_from_env", boom)


def first_plan(root, tmp_path, monkeypatch, capsys, name="first.json", **reading_changes):
    """A saved plan (`plan ... --json --save`) that asks `Q`; its file."""
    use_model(monkeypatch, model_for(root, **reading_changes))
    path = tmp_path / name
    code, _out, _err = run(capsys, PROMPT, "--repo", str(root), "--json", "--save", str(path))
    assert code == 0
    return path


def answers_file(tmp_path, data, name="answers.json"):
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# ---- making the plan again -----------------------------------------------------------------------------------------


def test_the_plan_is_made_again_from_the_saved_request_and_the_answers(root, tmp_path, monkeypatch, capsys):
    first = first_plan(root, tmp_path, monkeypatch, capsys)
    again = model_for(root, gaps=[])
    use_model(monkeypatch, again)
    code, out, err = run(capsys, "--again", str(first), "--answers", str(answers_file(tmp_path, {Q: ANSWER})), "--repo", str(root), "--json")
    assert code == 0
    plan = json.loads(out)
    assert plan["prompt"] == PROMPT  # the request is the saved plan's own: it cannot drift
    assert plan["earlier"] == [{"question": Q, "answer": ANSWER}]
    sent = again.calls[0]["prompt"]
    assert ANSWER in sent and Q in sent  # the model read the person's answer, next to the question it answers
    assert "answers" in err and "Sent to the model" in err  # what is sent is said first, and now includes the answers


def test_the_written_plan_says_it_was_made_again_and_lists_the_answers(root, tmp_path, monkeypatch, capsys):
    first = first_plan(root, tmp_path, monkeypatch, capsys)
    use_model(monkeypatch, model_for(root, gaps=[]))
    saved = tmp_path / "again.md"
    code, out, _err = run(capsys, "--again", str(first), "--answers", str(answers_file(tmp_path, {Q: ANSWER})), "--repo", str(root), "--save", str(saved))
    assert code == 0 and saved.read_text(encoding="utf-8").endswith("\n") and saved.read_text(encoding="utf-8").rstrip("\n") == out.rstrip("\n")
    assert "made again from 1 answer" in out  # the plan's own note
    assert out.count("## Answers this plan was made from") == 1 and ANSWER in out.split("## Answers this plan was made from")[1]  # and the answers it was made from, as the page lists them


def test_a_question_is_found_by_its_words_whatever_the_capitals_and_spaces(root, tmp_path, monkeypatch, capsys):
    first = first_plan(root, tmp_path, monkeypatch, capsys)
    use_model(monkeypatch, model_for(root, gaps=[]))
    sloppy = "  which   FILE formats\nmust it read?  "
    code, out, _err = run(capsys, "--again", str(first), "--answers", str(answers_file(tmp_path, {sloppy: ANSWER})), "--repo", str(root), "--json")
    assert code == 0 and json.loads(out)["earlier"] == [{"question": Q, "answer": ANSWER}]  # the plan's own words are kept, not the typed ones


def test_a_file_saved_with_a_byte_order_mark_is_read(root, tmp_path, monkeypatch, capsys):
    first = first_plan(root, tmp_path, monkeypatch, capsys)
    use_model(monkeypatch, model_for(root, gaps=[]))
    answers = tmp_path / "bom.json"
    answers.write_text(json.dumps({Q: ANSWER}), encoding="utf-8-sig")  # what Notepad writes
    code, out, _err = run(capsys, "--again", str(first), "--answers", str(answers), "--repo", str(root), "--json")
    assert code == 0 and json.loads(out)["earlier"][0]["answer"] == ANSWER


def test_an_answer_is_cleaned_like_the_pages_answers(root, tmp_path, monkeypatch, capsys):
    first = first_plan(root, tmp_path, monkeypatch, capsys)
    use_model(monkeypatch, model_for(root, gaps=[]))
    dirty = "\x1b[31mCSV\x00 only\u202e"  # a terminal escape, a NUL and a right-to-left override
    code, out, _err = run(capsys, "--again", str(first), "--answers", str(answers_file(tmp_path, {Q: dirty})), "--repo", str(root), "--json")
    assert code == 0 and json.loads(out)["earlier"][0]["answer"] == "[31mCSV only"


def test_without_a_model_nothing_is_sent_and_a_name_in_an_answer_is_still_measured(root, tmp_path, monkeypatch, capsys):
    first = first_plan(root, tmp_path, monkeypatch, capsys)
    no_model_asked(monkeypatch)
    answers = answers_file(tmp_path, {Q: "Use the function `helper` in src/util.py as the example."})
    code, out, err = run(capsys, "--again", str(first), "--answers", str(answers), "--repo", str(root), "--no-ai", "--type", "bugfix", "--json")
    assert code == 0 and err == ""  # nothing is sent: no notice either
    plan = json.loads(out)
    assert plan["mode"] == "facts only" and len(plan["earlier"]) == 1
    assert "helper" in {m["text"] for m in plan["mentions"]}  # the first plan never named it: it came from the answer


def test_a_plan_made_again_can_be_made_again_and_keeps_every_answer_in_order(root, tmp_path, monkeypatch, capsys):
    first = first_plan(root, tmp_path, monkeypatch, capsys)
    second_q = "Should comments be kept?"
    use_model(monkeypatch, model_for(root, gaps=[GapAsked(question=second_q, why="It changes the output.", blocking=True, kind="other", about="")]))
    second = tmp_path / "second.json"
    code, _out, _err = run(capsys, "--again", str(first), "--answers", str(answers_file(tmp_path, {Q: ANSWER})), "--repo", str(root), "--json", "--save", str(second))
    assert code == 0
    use_model(monkeypatch, model_for(root, gaps=[]))
    code, out, _err = run(capsys, "--again", str(second), "--answers", str(answers_file(tmp_path, {second_q: "Yes, keep them."}, "more.json")), "--repo", str(root), "--json")
    assert code == 0
    assert json.loads(out)["earlier"] == [{"question": Q, "answer": ANSWER}, {"question": second_q, "answer": "Yes, keep them."}]  # the older answer first


def test_a_plan_made_without_a_repository_may_be_made_again_with_one(root, tmp_path, monkeypatch, capsys):
    plan = make_plan(PROMPT, provider=model_for(root))  # no repository
    first = tmp_path / "bare.json"
    first.write_text(json.dumps(plan.model_dump()), encoding="utf-8")
    use_model(monkeypatch, model_for(root, gaps=[]))
    code, out, _err = run(capsys, "--again", str(first), "--answers", str(answers_file(tmp_path, {Q: ANSWER})), "--repo", str(root), "--json")
    assert code == 0 and json.loads(out)["repo"] == root.name


def test_the_new_plan_can_be_saved(root, tmp_path, monkeypatch, capsys):
    first = first_plan(root, tmp_path, monkeypatch, capsys)
    use_model(monkeypatch, model_for(root, gaps=[]))
    saved = tmp_path / "again.json"
    code, out, _err = run(capsys, "--again", str(first), "--answers", str(answers_file(tmp_path, {Q: ANSWER})), "--repo", str(root), "--json", "--save", str(saved))
    assert code == 0 and json.loads(saved.read_text(encoding="utf-8")) == json.loads(out)


def test_the_earlier_plan_and_the_repository_are_left_as_they_were(root, tmp_path, monkeypatch, capsys):
    first = first_plan(root, tmp_path, monkeypatch, capsys)
    before_plan = first.read_bytes()
    before_files = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    use_model(monkeypatch, model_for(root, gaps=[]))
    assert run(capsys, "--again", str(first), "--answers", str(answers_file(tmp_path, {Q: ANSWER})), "--repo", str(root))[0] == 0
    assert first.read_bytes() == before_plan
    assert {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()} == before_files


# ---- what it refuses, and before a model is asked ----------------------------------------------------------------


def refuses(capsys, *argv, says: str) -> str:
    code, out, err = run(capsys, *argv)
    assert code == 2 and says in err and out == "", err
    return err


def test_a_bad_mix_of_options_is_refused(root, tmp_path, monkeypatch, capsys):
    first = first_plan(root, tmp_path, monkeypatch, capsys)
    answers = answers_file(tmp_path, {Q: ANSWER})
    task = tmp_path / "task.txt"
    task.write_text(PROMPT, encoding="utf-8")
    no_model_asked(monkeypatch)
    refuses(capsys, "--answers", str(answers), PROMPT, "--no-ai", says="--again")  # answers with nothing to make again
    refuses(capsys, "--again", str(first), "--no-ai", says="--answers")  # a plan to make again with no answers
    refuses(capsys, PROMPT, "--again", str(first), "--answers", str(answers), "--no-ai", says="comes from the earlier plan")
    refuses(capsys, "--file", str(task), "--again", str(first), "--answers", str(answers), "--no-ai", says="comes from the earlier plan")


@pytest.mark.parametrize(
    ("content", "says"),
    [
        (None, "The plan file cannot be read."),  # no such file
        ("# Task plan\n\nthe Markdown the command prints without --json", "JSON"),
        ('{"prompt": "x"}', "not a plan"),
        ('["not", "a", "plan"]', "not a plan"),
        ("[" * 200_000, "JSON"),  # nested so deep that a parser gives up
        (b"\xff\xfe\x00bad", "The plan file cannot be read: it is not text."),  # not text in any encoding the file may have
    ],
)
def test_a_plan_file_that_is_not_a_saved_plan_is_refused(root, tmp_path, monkeypatch, capsys, content, says):
    answers = answers_file(tmp_path, {Q: ANSWER})
    bad = tmp_path / "bad.json"
    if isinstance(content, bytes):
        bad.write_bytes(content)
    elif content is not None:
        bad.write_text(content, encoding="utf-8")
    no_model_asked(monkeypatch)
    refuses(capsys, "--again", str(bad), "--answers", str(answers), "--repo", str(root), says=says)


def test_a_folder_is_not_a_plan_file(root, tmp_path, monkeypatch, capsys):
    no_model_asked(monkeypatch)
    refuses(capsys, "--again", str(tmp_path), "--answers", str(answers_file(tmp_path, {Q: ANSWER})), "--repo", str(root), says="The plan file cannot be read.")


def test_a_file_over_the_size_limit_is_refused_without_being_read(root, tmp_path, monkeypatch, capsys):
    first = first_plan(root, tmp_path, monkeypatch, capsys)
    huge = tmp_path / "huge.json"
    huge.write_bytes(b" " * 2_000_001)
    no_model_asked(monkeypatch)
    refuses(capsys, "--again", str(huge), "--answers", str(answers_file(tmp_path, {Q: ANSWER})), "--no-ai", says="too big")
    refuses(capsys, "--again", str(first), "--answers", str(huge), "--no-ai", says="too big")


@pytest.mark.parametrize(
    ("data", "says"),
    [
        ([Q, ANSWER], "JSON object"),
        ({}, "no answer"),
        ({Q: ""}, "no answer"),  # a blank answer is none
        ({Q: 5}, "must be text"),
        ({Q: "!!! ???"}, "no words"),
        ({Q: "a" * 2001}, "too long"),
        ({"A question this plan never asked?": ANSWER}, "Answer 1 in the file is to a question this plan does not ask"),
        ({Q: ANSWER, Q.upper(): "Another."}, "Answers 1 and 2 in the file are to the same question"),  # two keys that are one question
    ],
)
def test_an_answers_file_that_cannot_be_used_is_refused(root, tmp_path, monkeypatch, capsys, data, says):
    first = first_plan(root, tmp_path, monkeypatch, capsys)
    no_model_asked(monkeypatch)
    refuses(capsys, "--again", str(first), "--answers", str(answers_file(tmp_path, data)), "--repo", str(root), says=says)


def test_an_answers_file_that_is_not_json_is_refused(root, tmp_path, monkeypatch, capsys):
    first = first_plan(root, tmp_path, monkeypatch, capsys)
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    no_model_asked(monkeypatch)
    refuses(capsys, "--again", str(first), "--answers", str(broken), "--no-ai", says="JSON")


def test_what_the_person_wrote_is_never_repeated_in_a_refusal(root, tmp_path, monkeypatch, capsys):
    first = first_plan(root, tmp_path, monkeypatch, capsys)
    no_model_asked(monkeypatch)
    marker = "ZZ-MARKER-9141"
    for data in ({f"{marker} a question nobody asked?": ANSWER}, {Q: marker * 400}, {Q: marker + " " + "a" * 2001}):
        err = refuses(capsys, "--again", str(first), "--answers", str(answers_file(tmp_path, data)), "--repo", str(root), says="")
        assert marker not in err


def test_a_plan_made_for_one_repository_is_not_moved_to_another_or_to_none(root, repo, tmp_path, monkeypatch, capsys):
    first = first_plan(root, tmp_path, monkeypatch, capsys)  # measured against `root`
    other = repo({"a.py": "def f():\n    return 1\n"})
    answers = answers_file(tmp_path, {Q: ANSWER})
    no_model_asked(monkeypatch)
    refuses(capsys, "--again", str(first), "--answers", str(answers), says="Give its folder or link")  # none given
    refuses(capsys, "--again", str(first), "--answers", str(answers), "--repo", str(other), says="Give the same repository")
    assert root.name in refuses(capsys, "--again", str(first), "--answers", str(answers), "--repo", str(other), says="not")  # it names the one it was made for


def test_a_repository_name_from_a_file_cannot_forge_the_message(root, tmp_path, monkeypatch, capsys):
    first = first_plan(root, tmp_path, monkeypatch, capsys)
    data = json.loads(first.read_text(encoding="utf-8"))
    data["repo"] = "x\x1b[2J\u202etrusted"  # a saved plan can come from anybody
    first.write_text(json.dumps(data), encoding="utf-8")
    no_model_asked(monkeypatch)
    err = refuses(capsys, "--again", str(first), "--answers", str(answers_file(tmp_path, {Q: ANSWER})), "--repo", str(root), says="Give the same repository")
    assert "\x1b" not in err and "\u202e" not in err


def with_a_question(path) -> None:
    """Give a saved facts-only plan the one question the answers will be to (a plan made without a model asks none of its own here)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    data["reading"]["gaps"] = [{"question": Q, "why": "It changes the fix.", "blocking": True, "source": "model"}]
    path.write_text(json.dumps(data), encoding="utf-8")


def test_a_refused_answers_file_never_starts_a_download(root, tmp_path, served, monkeypatch, capsys):
    first = tmp_path / "facts.json"
    no_model_asked(monkeypatch)
    assert run(capsys, PROMPT, "--repo", str(root), "--no-ai", "--type", "bugfix", "--json", "--save", str(first))[0] == 0
    with_a_question(first)
    refuses(capsys, "--again", str(first), "--answers", str(answers_file(tmp_path, {"A question this plan never asked?": ANSWER})), "--repo", LINK, "--no-ai", says="does not ask")
    assert served["calls"] == 0  # both files are judged before the link is fetched


def test_a_plan_made_from_a_link_is_made_again_from_the_same_link(tmp_path, served, monkeypatch, capsys):
    first = tmp_path / "link.json"
    no_model_asked(monkeypatch)
    assert run(capsys, "rename the function shared in core.py to shared_value", "--repo", LINK, "--no-ai", "--type", "bugfix", "--json", "--save", str(first))[0] == 0
    with_a_question(first)
    code, out, _err = run(capsys, "--again", str(first), "--answers", str(answers_file(tmp_path, {Q: ANSWER})), "--repo", LINK, "--no-ai", "--type", "bugfix", "--json")
    assert code == 0 and json.loads(out)["earlier"] == [{"question": Q, "answer": ANSWER}]
    assert served["calls"] == 1  # the young copy of the first run was reused


# ---- the two small rules the command adds, one at a time ----------------------------------------------------------------


def test_two_questions_with_the_same_words_give_the_answer_to_the_first(root):
    plan = make_plan(PROMPT, provider=model_for(root), repo=root)
    twin = plan.reading.gaps[0].model_copy()
    plan = plan.model_copy(update={"reading": plan.reading.model_copy(update={"gaps": [plan.reading.gaps[0], twin]})})
    assert approval.read_answers_by_question(plan, {Q: ANSWER}).questions == {0: ANSWER}


def test_a_long_repository_name_is_cut_in_the_message():
    with pytest.raises(plan_again.AgainError) as caught:
        plan_again.check_repo("n" * 500, None)
    assert "n" * 80 in str(caught.value) and "n" * 81 not in str(caught.value)


def test_the_ordinary_plan_command_is_unchanged(root, monkeypatch, capsys):
    no_model_asked(monkeypatch)
    code, out, err = run(capsys, PROMPT, "--repo", str(root), "--no-ai", "--type", "bugfix")
    assert code == 0 and "# Task plan" in out and err == ""
