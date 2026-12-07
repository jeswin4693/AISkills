"""Slice AZ, task 6: putting an applied change on a new branch through the service (`builder/task_commits.py`, docs/branch-commit.md).

The git work is tested in test_commit_*.py; here is what the service adds around it: nothing happens without the person's exact confirmation of exactly this change and this branch, a bad check needs
the same named second confirmation as Apply, two clicks make one commit, the claim is taken under the shared lock and the git calls run OUTSIDE it, a refusal or a failure puts the record back in a
state a page can explain, a crash during the branch call is called what it is (unknown), nothing of the server's own folders or git's variables reaches an answer, and nobody else can see it.
Real git, in a real repository made under a temporary home; the run is the small one of the other task tests.
"""

from __future__ import annotations

import json
import subprocess
import threading

import pytest
from gitkit import HAS_GIT, git, isolate_git, snapshot
from sqlalchemy import update
from test_builder import make  # noqa: F401  (a pytest fixture)
from test_plan_api import leaks, root  # noqa: F401  (root is a pytest fixture: a small repository)
from test_task_applies import manual, set_run
from test_task_applies_write import go, keep, rows, undo
from test_task_checks import checking, working_check

from skillforge.builder import BadRequest, SessionNotFound, WrongState
from skillforge.builder import task_commits as service
from skillforge.conductor.commit import CommitFailed, branch_name, default_subject
from skillforge.db import TaskApply

pytestmark = pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")
SETUP = ("-c", "user.name=Setup", "-c", "user.email=setup@example.com")


def commits(lab):
    return lab.env.builder.task_commits


def applied_lab(make, root, tmp_path, monkeypatch):
    """The run of the small repository, with the folder a real git repository (one commit of the files as they were) and the run's change APPLIED to it."""
    isolate_git(monkeypatch, tmp_path)
    git(root, "-c", "init.defaultBranch=main", "init", "-q")
    git(root, "add", "-A")
    git(root, *SETUP, "commit", "-q", "-m", "first")
    lab = checking(make, root)
    view = go(lab)
    assert view["status"] == "applied", view
    lab.aid = view["id"]
    return lab


def preview(lab, **kw):
    return commits(lab).preview(lab.rid, **kw)


def commit(lab, **kw):
    """The call a page makes: the confirmation, and the fingerprint, branch and subject the person was shown."""
    shown = preview(lab)
    kw.setdefault("confirm_commit", True)
    kw.setdefault("digest", shown["digest"])
    kw.setdefault("branch", shown["branch"])
    kw.setdefault("subject", shown["subject"])
    return commits(lab).commit(lab.rid, **kw)


def row(lab) -> TaskApply:
    with lab.env.db.session() as s:
        return s.get(TaskApply, lab.aid)


def set_row(lab, **values) -> None:
    with lab.env.db.session() as s:
        s.execute(update(TaskApply).where(TaskApply.id == lab.aid).values(**values))


def branches(root) -> list[str]:
    return [b for b in git(root, "branch", "--format=%(refname:short)").split() if b.startswith("skillforge/")]


# ---- what a preview says ---------------------------------------------------------------------------------------------------------------------


def test_preview_of_an_applied_change_is_allowed_and_names_branch_subject_author_files(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    shown = preview(lab)
    assert shown["allowed"] is True and shown["reasons"] == []
    assert shown["run_id"] == lab.rid and shown["local"] is True and shown["apply_status"] == "applied" and shown["commit"] is None
    assert shown["branch"] == branch_name(lab.rid, lab.aid)
    assert shown["subject"] == default_subject(lab.rid)
    assert shown["author"] == {"name": "Pat", "email": "pat@example.com"}
    assert [f["path"] for f in shown["files"]] == ["src/util.py"] and shown["files"][0]["new"] is False
    assert shown["digest"] and shown["check"] is None


def test_preview_reasons_are_all_listed(make, root, tmp_path, monkeypatch, repo):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    working_check(lab)  # a check is still going
    set_row(lab, status="kept")  # the way back was given up
    set_run(lab, repo_ref=str(repo({"x.py": "x = 1\n"})))  # and the folder became another project
    shown = preview(lab)
    assert shown["allowed"] is False
    joined = " | ".join(shown["reasons"])
    assert len(shown["reasons"]) == 3, shown["reasons"]
    assert "check" in joined and "kept" in joined and "made for" in joined
    assert not leaks(root, shown)


@pytest.mark.parametrize(
    ("values", "words"),
    [
        ({"status": "undone"}, "undone"),
        ({"status": "interrupted"}, "interrupted"),
        ({"commit_state": "committing", "commit_branch": "skillforge/x"}, "being made right now"),
        ({"commit_state": "committed", "commit_branch": "skillforge/x", "commit_id": "f" * 40}, "already put on"),
    ],
)
def test_preview_says_why_an_apply_in_another_state_cannot_be_committed(make, root, tmp_path, monkeypatch, values, words):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    set_row(lab, **values)
    shown = preview(lab)
    assert shown["allowed"] is False and len(shown["reasons"]) == 1 and words in shown["reasons"][0], shown["reasons"]


def test_preview_of_a_run_never_applied_says_to_apply_first(make, root, tmp_path, monkeypatch):
    isolate_git(monkeypatch, tmp_path)
    lab = checking(make, root)
    shown = preview(lab)
    assert shown["allowed"] is False and shown["apply_status"] == "" and shown["author"] is None and shown["files"] == []
    assert len(shown["reasons"]) == 1 and "Apply it first" in shown["reasons"][0]


def test_a_github_link_run_gives_one_reason_and_starts_no_git(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    set_run(lab, repo_ref="https://github.com/octo/hello", repo_name="octo/hello")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("git was started")))
    shown = preview(lab)
    assert shown["local"] is False and shown["allowed"] is False and len(shown["reasons"]) == 1 and "GitHub" in shown["reasons"][0]
    assert "github.com" not in json.dumps(shown)


def test_the_persons_own_edit_to_a_touched_file_is_a_reason_naming_it(make, root, tmp_path, monkeypatch):
    isolate_git(monkeypatch, tmp_path)
    git(root, "-c", "init.defaultBranch=main", "init", "-q")
    git(root, "add", "-A")
    git(root, *SETUP, "commit", "-q", "-m", "first")
    util = root / "src" / "util.py"
    util.write_text(util.read_text(encoding="utf-8") + "# my own, uncommitted note\n", encoding="utf-8")  # before the run read it
    lab = checking(make, root)
    lab.aid = go(lab)["id"]
    shown = preview(lab)
    assert shown["allowed"] is False and len(shown["reasons"]) == 1
    assert "'src/util.py'" in shown["reasons"][0] and "your own" in shown["reasons"][0]


def test_preview_writes_nothing_to_the_repository(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    before = snapshot(root)
    preview(lab)
    assert snapshot(root) == before  # HEAD, index, config, refs, every working file and the number of objects
    assert row(lab).commit_state == "" and not (commits(lab).work_root / lab.aid).exists()


# ---- making the commit -----------------------------------------------------------------------------------------------------------------------


def test_a_commit_makes_the_branch_and_records_it(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    before = snapshot(root, ignore=(".git/refs/heads/skillforge/",))
    status = git(root, "status", "--porcelain=v1")
    view = commit(lab, subject="Rename the parser")
    name = branch_name(lab.rid, lab.aid)
    assert view["status"] == "applied" and view["commit"]["state"] == "committed" and view["commit"]["branch"] == name
    stored = row(lab)
    assert stored.commit_state == "committed" and stored.commit_branch == name and stored.committed_at and stored.commit_error == ""
    assert git(root, "rev-parse", f"refs/heads/{name}") == stored.commit_id and view["commit"]["commit_id"] == stored.commit_id[:12]
    assert git(root, "diff-tree", "--no-commit-id", "--name-only", "-r", stored.commit_id) == "src/util.py"
    assert git(root, "log", "-1", "--format=%s", stored.commit_id) == "Rename the parser"
    assert git(root, "status", "--porcelain=v1") == status  # the person's folder shows what it showed before
    after = snapshot(root, ignore=(".git/refs/heads/skillforge/",))
    assert int(after.pop("objects")) > int(before.pop("objects")) and after == before  # the branch is the only thing that was added


def test_without_the_exact_confirmation_nothing_happens(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    shown = preview(lab)
    good = {"digest": shown["digest"], "branch": shown["branch"], "subject": shown["subject"], "confirm_commit": True}

    def boom(*a, **k):
        raise AssertionError("git was started by a refused commit")

    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    for confirm in ("yes", 1, False, None, "true"):
        with pytest.raises(BadRequest):
            commits(lab).commit(lab.rid, **{**good, "confirm_commit": confirm})
    for bad in ("0" * 16, "", None, 5):
        with pytest.raises(WrongState, match="Reload"):
            commits(lab).commit(lab.rid, **{**good, "digest": bad})
    for bad in ("skillforge/other", "main", "", None):
        with pytest.raises(WrongState):
            commits(lab).commit(lab.rid, **{**good, "branch": bad})
    for bad in ("", "   ", "x" * 101, "two\nlines", None, 5):
        with pytest.raises(BadRequest):
            commits(lab).commit(lab.rid, **{**good, "subject": bad})
    assert row(lab).commit_state == "" and row(lab).commit_error == ""  # not a trace in the record


def test_a_bad_check_needs_the_named_second_confirmation(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    manual(lab, "tests_regressed")  # made after the apply, about exactly these proposals
    shown = preview(lab)
    assert shown["check"]["outcome"] == "tests_regressed" and shown["check"]["needs_acknowledge"] is True
    with pytest.raises(BadRequest, match="tests_regressed"):
        commit(lab)
    with pytest.raises(BadRequest):
        commit(lab, acknowledge="syntax_errors")  # the wrong code
    assert row(lab).commit_state == "" and branches(root) == []
    assert commit(lab, acknowledge="tests_regressed")["commit"]["state"] == "committed"  # a bad check asks for a stronger confirmation, it does not block


def test_a_working_check_blocks_the_commit_in_the_preview_and_at_the_claim(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    shown = preview(lab)
    working_check(lab)
    assert preview(lab)["allowed"] is False
    with pytest.raises(WrongState, match="check"):
        commit(lab, digest=shown["digest"], branch=shown["branch"])
    # and the claim looks again by itself, in case the check started between the person's look and the click
    monkeypatch.setattr(service.TaskCommits, "_reasons", lambda self, *a, **k: [])
    with pytest.raises(WrongState, match="check"):
        commits(lab).commit(lab.rid, digest=shown["digest"], confirm_commit=True, branch=shown["branch"], subject=shown["subject"])
    assert row(lab).commit_state == "" and branches(root) == []


def test_two_clicks_make_one_commit(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    shown = preview(lab)
    gate, results = threading.Barrier(2), []

    def worker():
        gate.wait()
        try:
            results.append(("ok", commits(lab).commit(lab.rid, digest=shown["digest"], confirm_commit=True, branch=shown["branch"], subject=shown["subject"])["commit"]["state"]))
        except WrongState as exc:
            results.append(("refused", str(exc)))

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    assert sorted(kind for kind, _ in results) == ["ok", "refused"], results
    assert len(branches(root)) == 1 and row(lab).commit_state == "committed"


# ---- a refusal or a failure after the claim --------------------------------------------------------------------------------------------------


def test_a_refusal_after_the_claim_restores_the_earlier_state(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    (root / "src" / "util.py").write_text("changed by hand after Apply\n", encoding="utf-8")  # only the git step reads the folder, so only it can notice
    with pytest.raises(WrongState, match=r"'src/util.py'"):
        commit(lab)
    assert (row(lab).commit_state, row(lab).commit_error) == ("", "")
    set_row(lab, commit_state="interrupted", commit_error="An earlier try was stopped. It may or may not exist.", commit_branch=branch_name(lab.rid, lab.aid))
    with pytest.raises(WrongState, match=r"'src/util.py'"):
        commit(lab)
    assert (row(lab).commit_state, row(lab).commit_error) == ("interrupted", "An earlier try was stopped. It may or may not exist.")  # still what it was
    assert branches(root) == [] and not any(commits(lab).work_root.iterdir())


def test_a_failure_before_the_branch_exists_allows_a_retry(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    real = service.make_commit

    def failing(*a, **k):
        raise CommitFailed("git could not store 'src/util.py', so no branch was made.")

    monkeypatch.setattr(service, "make_commit", failing)
    view = commit(lab)
    assert view["commit"]["state"] == "" and "no branch was made" in view["commit"]["error"]  # the words are on the apply, for the page
    assert row(lab).commit_state == "" and row(lab).commit_id == ""
    assert row(lab).commit_branch == "" and view["commit"]["branch"] == ""  # git said no, so no branch was made: the record names none
    monkeypatch.setattr(service, "make_commit", real)
    assert commit(lab)["commit"]["state"] == "committed"  # and the error is gone with the next success
    assert row(lab).commit_error == ""


def test_a_failure_after_the_branch_exists_is_interrupted_and_a_retry_with_the_branch_there_is_refused_in_words(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    name = branch_name(lab.rid, lab.aid)
    real = service.make_commit

    def made_then_lost(g, staged, look, *, message, branch):
        git(root, "branch", branch)  # the branch call did its work, and the answer never came back
        raise CommitFailed("git did not finish making the branch.", started_ref=True)

    monkeypatch.setattr(service, "make_commit", made_then_lost)
    view = commit(lab)
    assert view["commit"]["state"] == "interrupted" and view["status"] == "applied"
    error = view["commit"]["error"]
    assert name in error and "may exist" in error and "git log" in error and f"git branch -D {name}" in error and "by hand" in error
    monkeypatch.setattr(service, "make_commit", real)  # the real one again
    with pytest.raises(WrongState, match="already exists"):
        commit(lab)
    assert row(lab).commit_state == "interrupted"
    git(root, "branch", "-D", name)  # the person deleted it, as the words said they could
    assert commit(lab)["commit"]["state"] == "committed"


def test_an_unexpected_error_is_interrupted_and_its_text_is_not_recorded(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)

    def explode(*a, **k):
        raise RuntimeError(f"secret detail at {root}")

    monkeypatch.setattr(service, "make_commit", explode)
    view = commit(lab)
    assert view["commit"]["state"] == "interrupted"
    assert "secret" not in json.dumps(view) and "secret" not in row(lab).commit_error and not leaks(root, view)
    assert branch_name(lab.rid, lab.aid) in row(lab).commit_error


def test_the_scratch_folder_is_always_removed(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    work = commits(lab).work_root
    commit(lab)
    assert not work.exists() or list(work.iterdir()) == []  # after a success
    set_row(lab, commit_state="", commit_id="", committed_at="", commit_branch="")
    git(root, "branch", "-D", branch_name(lab.rid, lab.aid))
    monkeypatch.setattr(service, "make_commit", lambda *a, **k: (_ for _ in ()).throw(CommitFailed("no")))
    commit(lab)
    assert not work.exists() or list(work.iterdir()) == []  # after a failure
    preview(lab)
    assert not work.exists() or list(work.iterdir()) == []  # and after a preview


def test_sweep_removes_leftovers(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    work = commits(lab).work_root
    assert not work.exists() and commits(lab).sweep() == 0  # nothing yet: no folder, no error
    (work / ("a" * 32) / "nohooks").mkdir(parents=True)
    (work / ("b" * 32)).mkdir()
    (work / "stray.txt").write_text("x", encoding="utf-8")
    assert commits(lab).sweep() == 3
    assert list(work.iterdir()) == []


# ---- the other states, and other people ------------------------------------------------------------------------------------------------------


def test_a_commit_after_keep_is_refused_in_words(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    shown = preview(lab)
    keep(lab)
    with pytest.raises(WrongState, match="kept"):
        commit(lab, digest=shown["digest"], branch=shown["branch"])
    assert branches(root) == []


def test_a_commit_after_undo_is_refused_in_words(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    shown = preview(lab)
    undo(lab)
    with pytest.raises(WrongState, match="undone"):
        commit(lab, digest=shown["digest"], branch=shown["branch"])
    assert branches(root) == [] and [r.status for r in rows(lab)] == ["undone"]


def test_another_persons_run_is_a_404_like_a_missing_one(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    shown = preview(lab)
    with pytest.raises(SessionNotFound):
        preview(lab, user="f" * 32)
    with pytest.raises(SessionNotFound):
        commits(lab).commit(lab.rid, digest=shown["digest"], confirm_commit=True, branch=shown["branch"], subject=shown["subject"], user="f" * 32)
    for bad in ("0" * 32, "not-an-id", "", "../x"):
        with pytest.raises(SessionNotFound):
            commits(lab).preview(bad)
    assert branches(root) == []


def test_no_answer_holds_a_path_or_a_git_variable(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    answers = [preview(lab), commit(lab), preview(lab)]
    text = json.dumps(answers)
    assert not any(leaks(root, a) for a in answers)
    assert str(commits(lab).work_root) not in text and "GIT_" not in text and "nohooks" not in text and ".git" not in text.replace("git branch", "")


def test_the_applies_stay_free_of_git(make, root, tmp_path, monkeypatch):
    """Apply, Undo and Keep start no program, before and after this slice: the existing process-counting tests (tests/test_task_applies*.py) still pass, and here a whole apply-and-undo starts none."""
    isolate_git(monkeypatch, tmp_path)
    lab = checking(make, root)
    started = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: started.append(a) or (_ for _ in ()).throw(AssertionError("a process was started")))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: started.append(a) or (_ for _ in ()).throw(AssertionError("a process was started")))
    go(lab)
    undo(lab)
    assert started == []


# ---- guards found by breaking the service on purpose -----------------------------------------------------------------------------------------


def after_the_look(monkeypatch, do):
    """Make something happen AFTER the commit call has looked at the run and BEFORE it takes its claim: the reasons are asked once, in between, and the answer is 'none'."""
    monkeypatch.setattr(service.TaskCommits, "_reasons", lambda self, seen: (do(), [])[1])


def test_a_damaged_run_record_is_a_reason_and_no_branch_is_made(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    set_run(lab, state={"nonsense": 1})  # the checks of this change can no longer be read, so a bad one could not be seen
    shown = preview(lab)
    assert shown["allowed"] is False and len(shown["reasons"]) == 1 and "damaged" in shown["reasons"][0]
    with pytest.raises(WrongState, match="damaged"):
        commit(lab)
    assert branches(root) == [] and row(lab).commit_state == ""


def test_a_damaged_record_of_the_apply_is_a_reason_and_is_refused_after_the_claim(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    set_row(lab, files=[{"path": "a.py"}])
    shown = preview(lab)
    assert shown["allowed"] is False and len(shown["reasons"]) == 1 and "damaged" in shown["reasons"][0] and shown["files"] == []
    with pytest.raises(WrongState, match="damaged"):  # the person's click comes with the page's fingerprint, and only the step that reads the record notices
        commit(lab)
    assert (row(lab).commit_state, row(lab).commit_error) == ("", "") and branches(root) == []


@pytest.mark.parametrize("state", ["committing", "committed"])
def test_a_claim_is_refused_while_a_commit_is_being_made_or_was_made(make, root, tmp_path, monkeypatch, state):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    shown = preview(lab)
    set_row(lab, commit_state=state, commit_branch="skillforge/other", commit_id="e" * 40 if state == "committed" else "")
    monkeypatch.setattr(service.TaskCommits, "_reasons", lambda self, seen: [])  # the click looked before the other commit started: only the claim itself can refuse
    with pytest.raises(WrongState):
        commits(lab).commit(lab.rid, digest=shown["digest"], confirm_commit=True, branch=shown["branch"], subject=shown["subject"])
    assert (row(lab).commit_state, row(lab).commit_branch) == (state, "skillforge/other") and branches(root) == []


def test_a_claim_refuses_when_the_fingerprint_moved_between_the_look_and_the_click(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    shown = preview(lab)
    after_the_look(monkeypatch, lambda: set_row(lab, digest="f" * 64))
    with pytest.raises(WrongState, match="Reload"):
        commits(lab).commit(lab.rid, digest=shown["digest"], confirm_commit=True, branch=shown["branch"], subject=shown["subject"])
    assert row(lab).commit_state == "" and branches(root) == []


def test_a_claim_refuses_when_the_apply_was_undone_between_the_look_and_the_click(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    shown = preview(lab)
    after_the_look(monkeypatch, lambda: undo(lab))
    with pytest.raises(WrongState, match="Reload"):
        commits(lab).commit(lab.rid, digest=shown["digest"], confirm_commit=True, branch=shown["branch"], subject=shown["subject"])
    assert row(lab).commit_state == "" and branches(root) == []


def test_a_claim_refuses_when_the_apply_was_redone_between_the_look_and_the_click(make, root, tmp_path, monkeypatch):
    """The same change applied again is a different apply: the person confirmed the branch of the first one, and its name holds the first one's id."""
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    shown = preview(lab)

    def redo():
        undo(lab)
        lab.aid = go(lab)["id"]

    after_the_look(monkeypatch, redo)
    with pytest.raises(WrongState, match="Reload"):
        commits(lab).commit(lab.rid, digest=shown["digest"], confirm_commit=True, branch=shown["branch"], subject=shown["subject"])
    assert row(lab).commit_state == "" and branches(root) == []  # the new apply is untouched


def test_a_folder_that_became_another_project_after_the_look_is_refused_after_the_claim(make, root, tmp_path, monkeypatch, repo):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    shown = preview(lab)
    set_run(lab, repo_ref=str(repo({"x.py": "x = 1\n"})))  # the folder the person gave is now another project: only the step that finds the folder again can notice
    with pytest.raises(WrongState, match="made for"):
        commits(lab).commit(lab.rid, digest=shown["digest"], confirm_commit=True, branch=shown["branch"], subject=shown["subject"])
    assert (row(lab).commit_state, row(lab).commit_error) == ("", "") and branches(root) == [] and not any(commits(lab).work_root.iterdir())


def test_after_keep_the_preview_gives_one_reason_and_does_not_read_a_backup_that_is_gone(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    keep(lab)  # the backup is removed: reading the files against it would add a reason for every file
    shown = preview(lab)
    assert len(shown["reasons"]) == 1 and "kept" in shown["reasons"][0], shown["reasons"]


def test_after_a_commit_the_preview_gives_one_reason_and_not_one_about_its_own_branch(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    commit(lab)
    shown = preview(lab)
    assert len(shown["reasons"]) == 1 and "already put on" in shown["reasons"][0], shown["reasons"]
    assert shown["commit"]["state"] == "committed" and shown["commit"]["branch"] == branch_name(lab.rid, lab.aid)


def test_while_the_branch_is_being_made_the_record_says_so_and_shows_no_earlier_error(make, root, tmp_path, monkeypatch):
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    name = branch_name(lab.rid, lab.aid)
    set_row(lab, commit_state="interrupted", commit_branch="skillforge/old-try", commit_error="An earlier try was stopped.")
    seen = {}

    def during(*a, **k):
        stored = row(lab)
        seen["row"] = (stored.commit_state, stored.commit_branch, stored.commit_error)
        seen["reasons"] = preview(lab)["reasons"]
        with pytest.raises(WrongState, match="being made"):
            undo(lab)  # the branch is being made from exactly these files
        raise CommitFailed("stopped for this test")

    monkeypatch.setattr(service, "make_commit", during)
    view = commit(lab, branch=name)
    assert seen["row"] == ("committing", name, "")
    assert len(seen["reasons"]) == 1 and "being made right now" in seen["reasons"][0]
    assert view["commit"]["state"] == "" and view["can_undo"] is True  # and it is free again afterwards


def test_a_stale_fingerprint_is_answered_before_anything_else_is_asked(make, root, tmp_path, monkeypatch):
    """A page that shows an old change is told to reload FIRST: the check it would be asked to acknowledge may belong to the change it never saw."""
    lab = applied_lab(make, root, tmp_path, monkeypatch)
    manual(lab, "tests_regressed")
    shown = preview(lab)
    with pytest.raises(WrongState, match="Reload"):
        commits(lab).commit(lab.rid, digest="0" * 64, confirm_commit=True, branch=shown["branch"], subject=shown["subject"])  # no `acknowledge`: it would be a BadRequest if asked
    assert row(lab).commit_state == "" and branches(root) == []
