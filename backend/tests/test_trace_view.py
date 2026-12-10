"""Slice BF: the requirement-to-test chain of an APPROVED plan, for a project folder (docs/trace-page.md).

`conductor/trace_view.py` finds `<project>/.skillforge/tasks/<suite name>/`, gives the checker of slice AR the allowed files the suite's own `rules.md` lists and the project as the repository,
and returns what the checker says, unchanged. These tests write the four files as the phase guides tell an agent to (the ones of `test_trace_chain.py`) and damage them one rule at a time.
Offline: no model, no sandbox, nothing stored."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from test_suite import NAME, approval_of, plan_for, root  # noqa: F401  (root is a pytest fixture: a small repository)
from test_trace_chain import DESIGN, REQUIREMENTS, RESULTS, TASKS, TEST_FILE
from test_trace_review import link_folder

from skillforge.conductor.approval import Answers, render_approved
from skillforge.conductor.suite_assets import trace_chain as tc
from skillforge.conductor.trace_view import TraceRefused, trace_project


def given(plan):
    """What the service hands over for an approved plan: the plan, the approved text and the approval."""
    approval = approval_of(plan)
    return plan, render_approved(plan, Answers({}, {}), approval), approval


def write_chain(project: Path, **files: str | None) -> Path:
    """The task folder of the plan, with the four files as the guides teach them (a file given as None is left out), and the test file they name in the project."""
    task = project / ".skillforge" / "tasks" / NAME
    task.mkdir(parents=True, exist_ok=True)
    (project / "tests").mkdir(exist_ok=True)
    (project / "tests" / "test_util.py").write_text(TEST_FILE, encoding="utf-8")
    chain = {"01-requirements.md": REQUIREMENTS, "02-design.md": DESIGN, "03-tasks.md": TASKS, "test-results.md": RESULTS}
    names = {"requirements": "01-requirements.md", "design": "02-design.md", "tasks": "03-tasks.md", "results": "test-results.md"}
    for key, text in files.items():
        chain[names[key]] = text
    for name, text in chain.items():
        if text is not None:
            (task / name).write_text(text, encoding="utf-8")
    return task


def write_results(project: Path, results: str = RESULTS, **others: str) -> Path:
    """The task folder of a small fix (tier 1): `test-results.md` and, if asked, other files by their names, and the test file the results name."""
    task = project / ".skillforge" / "tasks" / NAME
    task.mkdir(parents=True, exist_ok=True)
    (project / "tests").mkdir(exist_ok=True)
    (project / "tests" / "test_util.py").write_text(TEST_FILE, encoding="utf-8")
    (task / "test-results.md").write_text(results, encoding="utf-8")
    for name, text in others.items():
        (task / name).write_text(text, encoding="utf-8")
    return task


def trace(project: Path, tier: int = 2, folder: object = None, plan=None) -> dict:
    plan, markdown, approval = given(plan if plan is not None else plan_for(project, tier))
    return trace_project(plan, markdown, approval, str(project) if folder is None else folder)


# ---- what it says -----------------------------------------------------------------------------------------------------------------


def test_a_chain_written_as_the_guides_say_is_complete_and_every_check_ran(root):
    write_chain(root)
    out = trace(root)
    assert out["outcome"] == "complete" and out["problems"] == [] and [r["id"] for r in out["rows"]] == ["R1", "R2"]
    assert out["counts"] == {"passed": 2, "failed": 0, "not run": 0, "unreported": 0}
    assert out["suite"] == NAME and out["project"] == root.name
    assert out["checked"] == {"allowed_files": True, "repository": True}  # nothing was left unchecked: `partial` is not what a person sees here


def test_the_page_and_the_command_say_the_same_thing(root):
    """The checker is called unchanged: what `skillforge trace` prints as JSON for the same folder, allowed list and repository is what the page is given."""
    from skillforge.conductor.suite import build_suite
    from skillforge.conductor.suite_assets import trace_chain as tc

    task = write_chain(root)
    plan, markdown, approval = given(plan_for(root, 2))
    rules = build_suite(plan, markdown, approval).files[f"skills/{NAME}/files/rules.md"].decode("utf-8")
    expected = tc.as_json(tc.check(task, tc.read_allowed(rules), root))
    out = trace_project(plan, markdown, approval, str(root))
    assert {k: out[k] for k in expected} == expected


def test_a_gap_in_the_chain_is_said_as_a_gap(root):
    write_chain(root, tasks=TASKS.replace("Test: tests/test_util.py::test_other_commands_unchanged\n", ""))
    out = trace(root)
    assert out["outcome"] == "gaps" and any(not r["traced"] for r in out["rows"])


def test_a_task_folder_the_agent_has_not_made_yet_is_nothing_to_trace_not_an_error(root):
    out = trace(root)
    assert out["outcome"] == "not_started" and out["rows"] == [] and out["suite"] == NAME


def test_a_file_that_is_not_text_is_unreadable_not_a_crash(root):
    task = write_chain(root)
    (task / "01-requirements.md").write_bytes(b"\xff\xfe\x00\x00 not utf-8 \x80")
    assert trace(root)["outcome"] == "unreadable"


# ---- the allowed list and the repository are the plan's and the project's, not the person's ----------------------------------------


def test_the_allowed_files_are_the_ones_the_suites_rules_file_lists(root):
    write_chain(root, design=DESIGN.replace("- `src/util.py`: add the flag.", "- `src/other.py`: add the flag."))
    out = trace(root)
    assert out["outcome"] == "gaps" and any("allow" in p for p in out["problems"] + [q for r in out["rows"] for q in r["problems"]])


def test_the_project_is_the_repository_the_named_tests_are_looked_up_in(root):
    write_chain(root)
    (root / "tests" / "test_util.py").write_text("def test_something_else():\n    pass\n", encoding="utf-8")  # the named tests are no longer in the file
    out = trace(root)
    assert out["outcome"] == "gaps" and any(t["found"] is False for r in out["rows"] for t in r["tests"])


# ---- which plans have files to trace --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("tier,mode", [(1, "results"), (2, "chain"), (3, "chain")])
def test_the_tier_decides_which_check_is_made_and_the_answer_says_which(root, tier, mode):
    write_chain(root)
    out = trace(root, tier)
    assert out["mode"] == mode and out["outcome"] in {"complete", "gaps", "not_started"}


def test_a_plan_of_tier_zero_has_nothing_to_trace_and_is_told_so_in_words_that_are_true_for_it(root):
    """Tier 0 has neither a requirements phase nor a test phase. The words once said it had "no task files", which stopped being exact for tier 1 in slice BK."""
    write_chain(root)
    with pytest.raises(TraceRefused, match="no requirements phase and no test phase") as refused:
        trace(root, 0)
    assert "task files" not in str(refused.value)


def test_a_plan_whose_approval_does_not_match_it_is_refused_in_words(root):
    plan = plan_for(root, 2)
    plan, markdown, approval = given(plan)
    with pytest.raises(TraceRefused, match="tier"):
        trace_project(plan, markdown, {**approval, "tier": 1}, str(root))


# ---- a small fix (tier 1): the results check (slice BL) ----------------------------------------------------------------------------


def test_the_results_of_a_small_fix_are_checked_and_every_check_ran(root):
    write_results(root)
    out = trace(root, 1)
    assert out["mode"] == "results" and out["outcome"] == "complete" and out["rows"] == [] and out["problems"] == [] and out["notes"] == []
    assert out["tests"] == [{"ref": "tests/test_util.py::test_json_flag", "found": True, "status": "passed"}, {"ref": "tests/test_util.py::test_other_commands_unchanged", "found": True, "status": "passed"}]
    assert out["counts"] == {"passed": 2, "failed": 0, "not run": 0, "unreported": 0} and out["suite"] == NAME and out["project"] == root.name
    assert out["checked"] == {"repository": True}  # no allowed-files key: this check does not compare files with the allowed list, so a "did not run" line for it would be untrue


def test_the_page_and_the_command_say_the_same_thing_for_the_results_too(root):
    """The checker is called unchanged: what `skillforge trace --results` gives as JSON for the same folder and repository is what the page is given."""
    task = write_results(root)
    plan, markdown, approval = given(plan_for(root, 1))
    expected = tc.as_json(tc.check_results(task, root))
    out = trace_project(plan, markdown, approval, str(root))
    assert {k: out[k] for k in expected} == expected and expected["mode"] == "results"


def test_a_small_fix_with_no_results_file_yet_is_nothing_to_check_not_an_error_and_not_a_pass(root):
    out = trace(root, 1)
    assert out["mode"] == "results" and out["outcome"] == "not_started" and out["tests"] == [] and out["suite"] == NAME


def test_a_test_the_results_name_that_is_not_in_the_project_is_a_gap(root):
    write_results(root, RESULTS.replace("test_json_flag", "test_no_such_thing"))
    out = trace(root, 1)
    assert out["outcome"] == "gaps" and [t["found"] for t in out["tests"]] == [False, True]
    assert any("test_no_such_thing" in p for p in out["problems"])


def test_a_test_reported_failed_is_named_and_is_not_a_gap(root):
    write_results(root, RESULTS.replace("test_json_flag: passed", "test_json_flag: failed"))
    out = trace(root, 1)
    assert out["outcome"] == "complete" and out["problems"] == [] and out["counts"]["failed"] == 1
    assert out["attention"] == [{"ref": "tests/test_util.py::test_json_flag", "status": "failed"}]


def test_a_small_fix_is_judged_by_its_results_file_alone(root):
    """The chain's files are not read for tier 1: a requirements file that is not even text changes nothing, and the folder is not called a chain."""
    task = write_results(root)
    (task / "01-requirements.md").write_bytes(b"\xff\xfe\x00\x00 not utf-8 \x80")
    out = trace(root, 1)
    assert out["mode"] == "results" and out["outcome"] == "complete"


def test_the_mode_is_never_guessed_a_feature_folder_with_only_its_results_is_nothing_to_trace(root):
    """A tier 2 agent that skipped its requirements, design and tasks must not pass on its results alone, and the command's hint about `--results` is not mixed into the page's answer."""
    write_results(root)
    out = trace(root, 2)
    assert out["mode"] == "chain" and out["outcome"] == "not_started" and out["rows"] == []
    assert "holds only test-results.md" not in json.dumps(out) and "tests" not in out


def test_the_answer_for_a_small_fix_never_holds_the_path_of_the_project(root):
    write_results(root)
    dumped = json.dumps(trace(root, 1))
    assert json.dumps(str(root))[1:-1] not in dumped and str(root) not in dumped and json.dumps(str(root.parent))[1:-1] not in dumped


def test_a_task_folder_that_leads_out_of_the_project_is_refused_for_a_small_fix_too(root, tmp_path):
    outside = tmp_path / "elsewhere"
    write_results(outside)
    link_folder(root / ".skillforge", outside / ".skillforge")
    with pytest.raises(TraceRefused, match="inside"):
        trace(root, 1)


# ---- the folder the person typed -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "typed,words",
    [("", "absolute path"), ("   ", "absolute path"), ("relative/folder", "absolute path"), ("src", "absolute path"),
     ("\\\\server\\share\\project", "Network paths"), ("//server/share/project", "Network paths"),
     ("/\\127.0.0.1\\share\\p", "Network paths"), ("\\/127.0.0.1\\share\\p", "Network paths"), ("\\\\?\\UNC\\host\\share\\p", "Network paths"),
     ("\\\\?\\C:\\code\\project", "usual way"), ("\\\\.\\pipe\\x", "usual way"), ('"relative/folder"', "absolute path"), ("\"" + "C:" + chr(92) + "x", "absolute path")],
)
def test_only_an_absolute_folder_on_this_computer_is_read(root, typed, words):
    """Each kind of refusal says its own thing (a network path is never opened: a break that removes the guard would reach out to a machine, so the WORDS are what the tests hold)."""
    with pytest.raises(TraceRefused, match=words):
        trace(root, folder=typed)


def test_a_file_or_a_folder_that_is_not_there_is_refused_and_the_path_is_not_in_the_words(root):
    write_chain(root)
    missing = str(root / "no-such-folder")
    with pytest.raises(TraceRefused) as gone:
        trace(root, folder=missing)
    with pytest.raises(TraceRefused) as afile:
        trace(root, folder=str(root / "src" / "util.py"))
    assert missing not in str(gone.value) and str(root) not in str(afile.value)


@pytest.mark.parametrize("link", ["https://github.com/acme/shop-api", "http://github.com/acme/shop-api", "github.com/acme/shop-api"])
def test_a_github_link_is_refused_in_its_own_words_and_nothing_is_downloaded(root, monkeypatch, link):
    from skillforge.builder import github

    monkeypatch.setattr(github, "fetch_archive", lambda *_a, **_k: pytest.fail("a link must never be downloaded here"))
    with pytest.raises(TraceRefused, match="own project folder"):
        trace(root, folder=link)


def test_spaces_around_what_was_typed_do_not_matter(root):
    """A path pasted with a space or a line break at either end is the same folder, and a link pasted that way is still a link (a break that stops trimming the text is caught by both)."""
    write_chain(root)
    assert trace(root, folder=f"  {root}\n")["outcome"] == "complete"
    with pytest.raises(TraceRefused, match="own project folder"):
        trace(root, folder="  https://github.com/acme/shop-api \t")


@pytest.mark.parametrize("typed", ["/\\127.0.0.1\\share\\p", "\\/127.0.0.1\\share\\p", "//host/share/p", "\\\\?\\UNC\\host\\share\\p"])
def test_a_network_path_in_any_slashes_is_refused_before_the_system_is_asked_about_it(root, monkeypatch, typed):
    """Windows reads `/\\host\\share` as a share on another machine, and asking about it (`resolve`, `is_dir`) contacts that machine. The words are not enough: nothing may reach the file system first."""
    import skillforge.conductor.trace_view as tv

    def never(*_a, **_k):
        pytest.fail("a network path must be refused before the system is asked about it")

    monkeypatch.setattr(tv, "Path", never)
    with pytest.raises(TraceRefused, match="Network paths"):
        trace(root, folder=typed)


@pytest.mark.parametrize("wrap", ['"{}"', "'{}'", ' "{}" '])
def test_a_path_pasted_in_quotes_is_the_same_folder(root, wrap):
    """Windows' "Copy as path" puts the path in double quotes: one matching pair is taken off, as a person would."""
    write_chain(root)
    assert trace(root, folder=wrap.format(root))["outcome"] == "complete"


@pytest.mark.parametrize("wrap", ['"{}', '{}"', "'{}", "\"{}'", "'{}\""])
def test_a_quote_on_one_side_only_or_two_different_quotes_are_not_taken_off(root, wrap):
    with pytest.raises(TraceRefused, match="absolute path|Not a directory"):  # a quote at the front is not an absolute path; one at the end only is an absolute path that is no folder
        trace(root, folder=wrap.format(root))


def long_project(tmp_path: Path, length: int) -> tuple[Path, Path]:
    """(the base to delete afterwards, a project folder whose own path is `length` characters long), made with the extended-length form that Windows accepts; the task files and the test file are inside it."""
    from skillforge.conductor.suite_assets import trace_chain as tc

    project = tmp_path / "x"
    while len(str(project)) < length - 51:
        project = project / ("d" * 50)
    project = project / ("e" * (length - len(str(project)) - 1))
    task = project / ".skillforge" / "tasks" / NAME
    for folder in (task, project / "tests"):
        os.makedirs(tc.long_path(str(folder)), exist_ok=True)
    chain = {"01-requirements.md": REQUIREMENTS, "02-design.md": DESIGN, "03-tasks.md": TASKS, "test-results.md": RESULTS}
    for name, text in chain.items():
        Path(tc.long_path(str(task / name))).write_text(text, encoding="utf-8")
    Path(tc.long_path(str(project / "tests" / "test_util.py"))).write_text(TEST_FILE, encoding="utf-8")
    assert len(str(project)) == length
    return tmp_path / "x", project


@pytest.mark.skipif(os.name != "nt", reason="the 259-character limit is Windows's")
@pytest.mark.parametrize("length", [237, 280])
def test_a_project_under_a_long_windows_path_is_read_and_never_called_not_started_or_not_a_folder(root, tmp_path, length):
    """The reviewer's case: a project path of 237 characters is a folder, but its files are over the limit, so a plain `stat` said "no such file" and the page said "nothing to trace yet"; at 280 the folder itself was
    "not a directory"."""
    import shutil

    from skillforge.conductor.suite_assets import trace_chain as tc

    base, project = long_project(tmp_path, length)
    try:
        if os.path.exists(str(project / ".skillforge" / "tasks" / NAME / "01-requirements.md")):
            pytest.skip("this machine reads long paths already (LongPathsEnabled), so the failure cannot be shown here")
        out = trace(root, folder=str(project))
        assert out["outcome"] == "complete", out["problems"]
        assert out["project"] == project.name
    finally:
        shutil.rmtree(tc.long_path(str(base)), ignore_errors=True)


def test_a_task_folder_the_system_cannot_examine_is_refused_in_words_not_a_crash(root, monkeypatch):
    """An unusual error from `realpath` (a placeholder file that is not downloaded, a reparse point of another kind) must end as the same kind of refusal as every other bad folder, never a 500."""
    write_chain(root)
    real = os.path.realpath

    def broken(path, *args, **kwargs):
        if os.fspath(path).endswith(NAME):
            raise OSError("the cloud file provider is not running")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os.path, "realpath", broken)
    with pytest.raises(TraceRefused, match="could not be examined") as refused:
        trace(root)
    assert "cloud file provider" not in str(refused.value)  # what the system said is not repeated: it can hold a path


def test_the_answer_never_holds_the_path_of_the_project(root):
    write_chain(root)
    dumped = json.dumps(trace(root))
    escaped = json.dumps(str(root))[1:-1]  # how the path would stand in JSON: on Windows every backslash is doubled, so the plain text would never be found
    assert escaped not in dumped and str(root) not in dumped and json.dumps(str(root.parent))[1:-1] not in dumped


# ---- the task folder must really be inside the project ----------------------------------------------------------------------------


def test_a_task_folder_that_leads_out_of_the_project_is_refused_and_nothing_in_it_is_read(root, tmp_path):
    outside = tmp_path / "elsewhere"
    write_chain(outside)  # a complete chain, but in another folder
    inside = root / ".skillforge"
    link_folder(inside, outside / ".skillforge")
    with pytest.raises(TraceRefused, match="inside"):
        trace(root)


def test_a_link_inside_the_project_that_stays_inside_is_fine(root):
    real = root / "real-skillforge"
    task = write_chain(root)  # made at .skillforge/tasks/<name>
    task.parent.parent.rename(real)
    link_folder(root / ".skillforge", real)
    assert trace(root)["outcome"] == "complete"
