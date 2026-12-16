"""Slice CE, task 2: a question the code can answer from the graph is not asked. Offline: made-up facts for the judge, a mock model and a throwaway repository for the plan."""

from __future__ import annotations

import pytest
from test_conductor import reading

from skillforge.conductor import make_plan, render_markdown
from skillforge.conductor.approval import Answers, carry, missing
from skillforge.conductor.models import Gap, GapAsked, Mention, Reach, Settled, TaskPlan
from skillforge.conductor.settle import settle_gaps, tidy
from skillforge.providers import MockProvider

# ---- the judge, on made-up facts ----------------------------------------------------------------------------


def gap(question=None, kind="where_is_code", about="remove_stock", source="model", blocking=True) -> Gap:
    if question is None:  # a question that asks what its label says, and names what `about` names
        question = f"Which file has {about}?" if kind == "where_is_code" else "Which test file should the new test go in?"
    return Gap(question=question, why="w", blocking=blocking, source=source, kind=kind, about=about)


def sym(text="remove_stock", file="inventory.py", line=12, ambiguous=False) -> Mention:
    return Mention(kind="symbol", text=text, target="" if ambiguous else f"{file}::{text}", file="" if ambiguous else file, line=None if ambiguous else line,
                   candidates=2 if ambiguous else 1, ambiguous=ambiguous, source="prompt")


def file_mention(text="src/inventory.py") -> Mention:
    return Mention(kind="file", text=text, target=text, file=text, line=None, candidates=1, ambiguous=False, source="prompt")


def tied(target, *paths) -> Reach:
    return Reach(target=target, files_reached=[], tests_tied=list(paths), risk="low", possible=0)


def test_a_named_thing_that_one_resolved_mention_matches_is_settled_with_its_file_and_line():
    question = "Which file contains the remove_stock function and where should the new test be placed?"
    kept, settled = settle_gaps([gap(question)], [sym()], [], [])
    assert kept == []
    assert len(settled) == 1 and settled[0].question == question and settled[0].kind == "where_is_code"
    for part in ("`remove_stock`", "`inventory.py`", "line 12"):
        assert part in settled[0].answer, part


@pytest.mark.parametrize("about", ["remove_stock", "`remove_stock`", "remove_stock()", "`remove_stock()`", '"Remove_Stock"', " 'remove_stock' ", "REMOVE_STOCK"])
def test_the_name_is_matched_after_backticks_quotes_a_trailing_pair_of_brackets_and_capitals_are_gone(about):
    kept, settled = settle_gaps([gap(about=about)], [sym()], [], [])
    assert kept == [] and len(settled) == 1


def test_a_file_the_person_named_is_settled_with_its_path_and_no_line():
    kept, settled = settle_gaps([gap(about="src/inventory.py")], [file_mention()], [], [])
    assert kept == [] and "`src/inventory.py`" in settled[0].answer and "line" not in settled[0].answer


@pytest.mark.parametrize("what, g, mentions", [
    ("a question labelled other", gap(kind="other"), [sym()]),
    ("an empty name", gap(about=""), [sym()]),
    ("a name no mention has", gap(about="add_stock"), [sym()]),
    ("an ambiguous mention", gap(), [sym(ambiguous=True)]),
    ("two mentions of the same written name", gap(), [sym(), sym(file="stock.py", line=3)]),
    ("a question the code itself raised", gap(source="code"), [sym()]),
])
def test_a_question_stays_when_the_label_or_the_name_does_not_fit(what, g, mentions):
    kept, settled = settle_gaps([g], mentions, [], [])
    assert kept == [g] and settled == [], what


def test_one_file_that_holds_tests_settles_where_the_test_goes():
    question = "Which test file should contain the new test case?"
    kept, settled = settle_gaps([gap(question, kind="where_does_the_test_go", about="")], [], [], ["tests/test_inventory.py"])
    assert kept == [] and settled[0].question == question
    assert "The repository has one file that holds tests" in settled[0].answer and "`tests/test_inventory.py`" in settled[0].answer


@pytest.mark.parametrize("test_files", [[], ["tests/test_a.py", "tests/test_b.py"]])
def test_no_test_file_or_several_keep_the_question(test_files):
    g = gap(kind="where_does_the_test_go", about="")
    assert settle_gaps([g], [], [], test_files) == ([g], [])


def test_among_several_test_files_the_ones_that_call_the_named_code_by_a_proven_link_can_settle_it():
    both = ["tests/test_a.py", "tests/test_b.py"]
    g = gap(kind="where_does_the_test_go", about="")
    kept, settled = settle_gaps([g], [], [tied("remove_stock", "tests/test_a.py"), tied("add_stock", "tests/test_a.py")], both)
    assert kept == [] and "proven link" in settled[0].answer and "`tests/test_a.py`" in settled[0].answer
    assert "reaches" in settled[0].answer and "calls" not in settled[0].answer  # a test that only imports the file counts: the sentence must not say it calls the function
    assert "`remove_stock`" in settled[0].answer and "`add_stock`" in settled[0].answer
    assert settle_gaps([g], [], [tied("remove_stock", *both)], both) == ([g], [])  # two tied test files
    assert settle_gaps([g], [], [tied("remove_stock", "tests/test_a.py"), tied("add_stock", "tests/test_b.py")], both) == ([g], [])  # two, over two names
    assert settle_gaps([g], [], [tied("remove_stock", "tests/conftest.py")], both) == ([g], [])  # a tied file that holds no tests is not counted
    assert settle_gaps([g], [], [], both) == ([g], [])  # nothing tied at all


def test_the_questions_that_stay_keep_their_order_and_a_settled_one_keeps_the_whole_question():
    a = gap("First?", kind="other", about="")
    b = gap("Which file has `remove_stock` and who calls it?", about="remove_stock")
    c = gap("Third?", kind="other", about="", blocking=False)
    kept, settled = settle_gaps([a, b, c], [sym()], [], [])
    assert kept == [a, c] and [s.question for s in settled] == ["Which file has `remove_stock` and who calls it?"]


def test_a_named_target_with_no_proven_test_keeps_the_question_even_when_another_target_has_one():
    # found by the fresh review: `add_order` has no tied test, so a fact about where the tests of `remove_stock` are says nothing about where ITS new test goes
    both = ["tests/test_a.py", "tests/test_b.py"]
    g = gap("Which test file should the new test for add_order go in?", kind="where_does_the_test_go", about="")
    assert settle_gaps([g], [], [tied("remove_stock", "tests/test_a.py"), tied("add_order")], both) == ([g], [])
    kept, settled = settle_gaps([g], [], [tied("remove_stock", "tests/test_a.py"), tied("add_order", "tests/test_a.py")], both)
    assert kept == [] and len(settled) == 1  # every named target is tied, all to the one file: settled


def test_a_question_that_does_not_ask_where_stays_even_with_a_label_that_fits_its_subject():
    # found by the fresh review: a wrong label must not turn a blocking question into a fact about something else
    shaped = gap("Should remove_stock raise ValueError or return False when there is not enough stock?", kind="where_is_code", about="remove_stock")
    framework = gap("Which test framework should the new test use, pytest or unittest?", kind="where_does_the_test_go", about="")
    assert settle_gaps([shaped], [sym()], [], []) == ([shaped], [])
    assert settle_gaps([framework], [], [], ["tests/test_inventory.py"]) == ([framework], [])


def test_the_name_must_be_in_the_question_itself():
    g = gap("Which file holds the stock ledger?", kind="where_is_code", about="remove_stock")  # a label and a name that the question does not ask about
    assert settle_gaps([g], [sym()], [], []) == ([g], [])
    ok = gap("Which file contains the `remove_stock()` function?", kind="where_is_code", about="remove_stock")
    assert settle_gaps([ok], [sym()], [], [])[0] == []


def test_a_settled_question_remembers_whether_it_was_blocking():
    blocking, other = gap(blocking=True), gap(blocking=False)
    _, settled = settle_gaps([blocking, other], [sym()], [], [])
    assert [s.blocking for s in settled] == [True, False]


def test_a_mention_the_person_wrote_with_brackets_matches_the_name_the_model_gave():
    kept, settled = settle_gaps([gap()], [sym(text="remove_stock()")], [], [])
    assert kept == [] and len(settled) == 1


def test_a_question_the_person_already_answered_is_never_settled():
    where = gap("Which test file should contain the new test case?", kind="where_does_the_test_go", about="")
    answered = frozenset({tidy("  which TEST file should contain the new test case? ")})
    assert settle_gaps([where], [], [], ["tests/test_inventory.py"], answered) == ([where], [])
    assert settle_gaps([where], [], [], ["tests/test_inventory.py"], frozenset())[0] == []


def test_the_question_text_is_tidied_the_way_a_plan_made_again_carries_answers():
    from skillforge.conductor.approval import _tidy

    for text in ("Which file?", "  which   FILE?\n", "ÄÖ  Straße"):
        assert tidy(text) == _tidy(text)


# ---- the plan: a mock model, a throwaway repository ---------------------------------------------------------

REQUEST = "Add a test for remove_stock in inventory.py so that taking out more than is in stock is covered by a test."
INVENTORY = "def remove_stock(item, qty):\n    return item - qty\n"
TEST_ONE = "from inventory import remove_stock\n\n\ndef test_remove_stock():\n    assert remove_stock(3, 1) == 2\n"
TEST_TWO = "from inventory import remove_stock\n\n\ndef test_remove_more():\n    assert remove_stock(1, 1) == 0\n"
WHERE_TEST = GapAsked(question="Which test file should contain the new test case?", why="w", blocking=True, kind="where_does_the_test_go", about="")
WHERE_CODE = GapAsked(question="Which file contains the remove_stock function?", why="w", blocking=True, kind="where_is_code", about="remove_stock")
BELOW_ZERO = GapAsked(question="What should happen when the stock goes below zero?", why="w", blocking=True, kind="other", about="")


def plan_of(repo, files, gaps, request=REQUEST) -> TaskPlan:
    return make_plan(request, provider=MockProvider([reading(gaps=gaps)]), repo=repo(files))


# __init__.py and conftest.py have content on purpose: the graph leaves an empty file out, so empty ones would never be counted and the rule that leaves them out would go untested
ONE_TEST = {"inventory.py": INVENTORY, "tests/__init__.py": "VALUE = 1\n", "tests/conftest.py": "import pytest\n", "tests/test_inventory.py": TEST_ONE}


def test_with_one_file_that_holds_tests_the_question_is_settled_and_only_the_real_one_blocks(repo):
    plan = plan_of(repo, ONE_TEST, [WHERE_TEST, BELOW_ZERO])
    assert [g.question for g in plan.reading.gaps] == [BELOW_ZERO.question]
    assert [s.question for s in plan.reading.settled] == [WHERE_TEST.question]
    assert len(missing(plan, Answers({}, {}))) == 1  # the person has one question to answer, not two
    text = render_markdown(plan)
    assert "Answered by the code, not asked" in text and WHERE_TEST.question in text and "`tests/test_inventory.py`" in text
    assert "say so in the request and plan again" in text
    assert text.index("Answered by the code, not asked") < text.index("**Assumptions**")


def test_with_two_files_that_hold_tests_the_question_stays_and_the_page_says_nothing_new(repo):
    plan = plan_of(repo, {**ONE_TEST, "tests/test_more.py": TEST_TWO}, [WHERE_TEST, BELOW_ZERO])
    assert [g.question for g in plan.reading.gaps] == [WHERE_TEST.question, BELOW_ZERO.question]
    assert plan.reading.settled == []
    assert "Answered by the code" not in render_markdown(plan)


def test_with_two_files_that_hold_tests_the_one_that_calls_the_named_code_by_a_proven_link_settles_where_the_test_goes(repo):
    other = {"other.py": "def thing():\n    return 1\n", "tests/test_other.py": "from other import thing\n\n\ndef test_thing():\n    assert thing() == 1\n"}
    plan = plan_of(repo, {**ONE_TEST, **other}, [WHERE_TEST, BELOW_ZERO])
    assert [g.question for g in plan.reading.gaps] == [BELOW_ZERO.question]
    (settled,) = plan.reading.settled
    assert settled.question == WHERE_TEST.question and "proven link" in settled.answer and "`tests/test_inventory.py`" in settled.answer
    assert "test_other" not in settled.answer


def test_a_package_file_and_a_conftest_do_not_count_as_places_for_a_new_test(repo):
    # one real test file next to a non-empty tests/__init__.py and tests/conftest.py: still one place, so the question is settled
    plan = plan_of(repo, ONE_TEST, [WHERE_TEST])
    assert plan.reading.gaps == [] and "The repository has one file that holds tests: `tests/test_inventory.py`" in plan.reading.settled[0].answer


def test_a_named_function_that_the_plan_matched_settles_where_it_is(repo):
    plan = plan_of(repo, ONE_TEST, [WHERE_CODE, BELOW_ZERO])
    assert [s.question for s in plan.reading.settled] == [WHERE_CODE.question]
    assert "`inventory.py`" in plan.reading.settled[0].answer and "line 1" in plan.reading.settled[0].answer


def test_a_name_that_matches_two_places_is_never_settled(repo):
    files = {"inventory.py": INVENTORY, "stock.py": INVENTORY, "tests/test_inventory.py": TEST_ONE}
    plan = plan_of(repo, files, [WHERE_CODE])
    assert plan.reading.settled == []
    assert WHERE_CODE.question in [g.question for g in plan.reading.gaps]


def test_a_question_labelled_other_is_never_touched_even_when_its_words_ask_where(repo):
    ask = GapAsked(question="Where in the file should the new test go?", why="w", blocking=True, kind="other", about="")
    plan = plan_of(repo, ONE_TEST, [ask])
    assert [g.question for g in plan.reading.gaps] == [ask.question] and plan.reading.settled == []


def test_a_plan_made_without_a_model_settles_and_shows_nothing(repo):
    plan = make_plan(REQUEST, repo=repo(ONE_TEST))
    assert plan.reading.settled == [] and "Answered by the code" not in render_markdown(plan)


def test_a_plan_without_a_repository_settles_nothing(repo):
    plan = make_plan(REQUEST, provider=MockProvider([reading(gaps=[WHERE_TEST, WHERE_CODE])]))
    assert plan.reading.settled == [] and len(plan.reading.gaps) == 2


def test_an_old_stored_plan_without_settled_loads_renders_and_counts_as_before(repo):
    stored = plan_of(repo, {**ONE_TEST, "tests/test_more.py": TEST_TWO}, [WHERE_TEST, BELOW_ZERO]).model_dump()
    del stored["reading"]["settled"]
    for g in stored["reading"]["gaps"]:
        del g["kind"], g["about"]
    old = TaskPlan.model_validate(stored)
    assert old.reading.settled == [] and all((g.kind, g.about) == ("other", "") for g in old.reading.gaps)
    assert "Answered by the code" not in render_markdown(old) and len(missing(old, Answers({}, {}))) == 2


def test_an_answer_still_lines_up_when_a_plan_made_again_settles_a_question(repo):
    first = plan_of(repo, {**ONE_TEST, "tests/test_more.py": TEST_TWO}, [WHERE_TEST, BELOW_ZERO])  # two test files: both questions are asked
    answers = Answers({1: "Return zero."}, {})  # the person answered the second one
    again = plan_of(repo, ONE_TEST, [WHERE_TEST, BELOW_ZERO])  # one test file: the first is settled
    carried, questions, _ = carry(first, answers, again)
    assert questions == 1 and carried.questions == {0: "Return zero."} and again.reading.gaps[0].question == BELOW_ZERO.question
    assert missing(again, carried) == []


def test_a_settled_question_is_stored_with_the_plan(repo):
    plan = plan_of(repo, ONE_TEST, [WHERE_TEST])
    assert TaskPlan.model_validate(plan.model_dump()).reading.settled == [Settled(question=WHERE_TEST.question, kind="where_does_the_test_go", answer=plan.reading.settled[0].answer, blocking=True)]


def test_with_two_named_functions_and_a_test_for_only_one_the_question_stays(repo):
    # found by the fresh review: the tests of remove_stock say nothing about where the new test for add_order goes
    orders = {"orders.py": "def add_order(item):\n    return item\n"}  # no test imports this file
    other = {"other.py": "def thing():\n    return 1\n", "tests/test_other.py": "from other import thing\n\n\ndef test_thing():\n    assert thing() == 1\n"}
    request = "Add a test for remove_stock in inventory.py and for add_order in orders.py so that both of them are covered by a test."
    plan = plan_of(repo, {**ONE_TEST, **other, **orders}, [WHERE_TEST], request)
    assert [g.question for g in plan.reading.gaps] == [WHERE_TEST.question] and plan.reading.settled == []


def test_a_question_the_person_answered_on_an_earlier_plan_is_asked_again_not_settled_over_their_answer(repo):
    # found by the fresh review: the answer "a new file" must not sit beside the code's "there is one file that holds tests"
    answer = "Put it in a new file, tests/test_negative.py."
    first = plan_of(repo, {**ONE_TEST, "tests/test_more.py": TEST_TWO}, [WHERE_TEST, BELOW_ZERO])
    again = make_plan(REQUEST, provider=MockProvider([reading(gaps=[WHERE_TEST, BELOW_ZERO])]), repo=repo(ONE_TEST), earlier=[(WHERE_TEST.question, answer)])
    assert [g.question for g in again.reading.gaps] == [WHERE_TEST.question, BELOW_ZERO.question] and again.reading.settled == []
    carried, questions, _ = carry(first, Answers({0: answer}, {}), again)
    assert questions == 1 and carried.questions == {0: answer}


def test_the_markdown_says_when_a_settled_question_was_blocking(repo):
    plan = plan_of(repo, ONE_TEST, [WHERE_TEST])
    assert plan.reading.settled[0].blocking is True
    assert f"- {WHERE_TEST.question} — The repository has one file that holds tests: `tests/test_inventory.py` (was a blocking question)" in render_markdown(plan)
    quiet = GapAsked(question="Which test file should hold it?", why="w", blocking=False, kind="where_does_the_test_go", about="")
    assert "was a blocking question" not in render_markdown(plan_of(repo, ONE_TEST, [quiet]))
