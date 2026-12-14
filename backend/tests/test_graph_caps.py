"""What the graph leaves out is said, not silent: slice BX, item 3 of the audit of documented limits (docs/superpowers/plans/2026-12-14-limits-audit.md).

Three limits cut the graph's input and told nobody: a source file over 1 MB is skipped (`graph/files.py`), history stops at the newest 1,500 commits, and only the
4,000 strongest pairs of files that change together are kept (`graph/history.py`). A person who reads "no hidden coupling" or "this file is not in the graph" had no way
to know that it could be the limit and not the repository. Each cut now adds a line to the graph's notes, which every page and command already shows.
"""

from __future__ import annotations

import pytest
from conftest import commit_all, git, write_files
from gitkit import HAS_GIT, isolate_git

from skillforge.graph import files as graph_files
from skillforge.graph import history
from skillforge.graph.build import build_graph

needs_git = pytest.mark.skipif(not HAS_GIT, reason="git is not on this machine")

SMALL = "def f():\n    return 1\n"
TINY = "x = 1"  # 5 bytes: under a cap lowered to 10 in a test, where SMALL (23 bytes) would itself be too big


def notes_with(g, *words):
    return [n for n in g.notes if all(w in n for w in words)]


# ---- a source file over the size cap -----------------------------------------------------------------


def test_a_source_file_over_the_cap_is_named_in_the_notes(graph):
    g = graph({"ok.py": SMALL, "big.py": "# padding\n" * 120_000})  # about 1.2 MB
    assert "big.py" not in g.files and "ok.py" in g.files
    assert notes_with(g, "1 source file", "big.py", "1,000,000 bytes", "not read")


def test_a_file_exactly_at_the_cap_is_read_and_one_byte_over_is_not(graph, monkeypatch):
    monkeypatch.setattr(graph_files, "MAX_BYTES", 100)
    g = graph({"at.py": "#" * 100, "over.py": "#" * 101})  # no line ends: the same bytes on every system
    assert "at.py" in g.files and "over.py" not in g.files
    assert notes_with(g, "over.py") and not notes_with(g, "at.py")


def test_the_note_for_exactly_one_file_is_worded_for_one(graph, monkeypatch):
    monkeypatch.setattr(graph_files, "MAX_BYTES", 10)
    g = graph({"ok.py": TINY, "big.py": "#" * 11})
    assert "1 source file is over 10 bytes and was not read, so its functions and imports are missing from the graph: big.py" in g.notes


def test_the_note_for_several_files_is_worded_for_several(graph, monkeypatch):
    monkeypatch.setattr(graph_files, "MAX_BYTES", 10)
    g = graph({f"f{i}.py": "#" * 11 for i in range(7)})
    assert ("7 source files are over 10 bytes and were not read, so their functions and imports are missing from the graph: "
            "f0.py, f1.py, f2.py, f3.py, f4.py and 2 more") in g.notes


@needs_git
def test_in_a_git_repository_only_a_big_file_that_would_have_been_read_is_named(tmp_path, monkeypatch):
    # the list comes from `git ls-files`, which holds a tracked node_modules file, so the skipped-folder rule must be applied to it too; an ignored file is not listed at all
    isolate_git(monkeypatch, tmp_path)
    monkeypatch.setattr(graph_files, "MAX_BYTES", 10)
    root = write_files(tmp_path / "g", {
        "ok.py": TINY, "src/big.py": "#" * 11, "node_modules/lib/big.py": "#" * 11, "ignored.py": "#" * 11, ".gitignore": "ignored.py\n",
    })
    git(root, "init", "-q")
    commit_all(root, "first")
    g = build_graph(root, use_cache=False, with_history=False)
    assert "1 source file is over 10 bytes and was not read, so its functions and imports are missing from the graph: src/big.py" in g.notes


def test_at_most_five_files_are_named_and_the_rest_are_counted(graph, monkeypatch):
    monkeypatch.setattr(graph_files, "MAX_BYTES", 10)
    g = graph({f"f{i}.py": "#" * 11 for i in range(7)})
    [line] = notes_with(g, "were not read")
    assert line.startswith("7 source files") and "f0.py" in line and "f4.py" in line and "f5.py" not in line and "and 2 more" in line


def test_a_big_file_outside_the_focus_is_not_named(graph, monkeypatch):
    monkeypatch.setattr(graph_files, "MAX_BYTES", 10)
    g = graph({"a/ok.py": TINY, "b/big.py": "#" * 11}, focus="a")
    assert not notes_with(g, "not read")


def test_a_big_file_in_a_folder_that_is_skipped_anyway_is_not_named(graph, monkeypatch):
    monkeypatch.setattr(graph_files, "MAX_BYTES", 10)
    g = graph({"ok.py": TINY, "node_modules/lib/big.py": "#" * 11})  # a vendored bundle is not part of the project
    assert not notes_with(g, "not read")


def test_a_big_file_that_is_not_source_is_not_named(graph, monkeypatch):
    monkeypatch.setattr(graph_files, "MAX_BYTES", 10)
    g = graph({"ok.py": TINY, "data.json": "1" * 50})
    assert not notes_with(g, "not read")


def test_a_repository_with_nothing_over_the_cap_has_no_such_note(graph):
    assert not notes_with(graph({"ok.py": SMALL}), "not read")


def test_the_files_parsed_line_stays_the_first_note(graph, monkeypatch):
    monkeypatch.setattr(graph_files, "MAX_BYTES", 10)
    g = graph({"ok.py": TINY, "big.py": "#" * 11})
    assert g.notes[0].endswith("reused from the cache.")  # the cache tests read the first note


def test_the_lists_discover_gives_are_the_ones_it_always_gave(repo, monkeypatch):
    monkeypatch.setattr(graph_files, "MAX_BYTES", 10)
    folder = repo({"ok.py": TINY, "big.py": "#" * 11, "web/tsconfig.json": "{}"})
    assert graph_files.discover(folder) == ["ok.py"]
    assert graph_files.discover_with_configs(folder) == (["ok.py"], ["web/tsconfig.json"])
    assert graph_files.discover_all(folder).too_big == ["big.py"]


# ---- history: the newest commits only ----------------------------------------------------------------


def history_repo(tmp_path, monkeypatch, commits: int):
    """A real repository in which `a.py` and `b.py` change together in each of `commits` commits (the first one makes them)."""
    isolate_git(monkeypatch, tmp_path)
    root = write_files(tmp_path / "h", {"a.py": "def a():\n    return 0\n", "b.py": "def b():\n    return 0\n"})
    git(root, "init", "-q")
    commit_all(root, "first")
    for i in range(1, commits):
        write_files(root, {"a.py": f"def a():\n    return {i}\n", "b.py": f"def b():\n    return {i}\n"})
        commit_all(root, f"change {i}")
    return root


@needs_git
def test_history_cut_at_the_newest_commits_says_so_and_counts_only_those(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "MAX_COMMITS", 3)
    g = build_graph(history_repo(tmp_path, monkeypatch, 5), use_cache=False)
    assert g.commits == 3 and g.churn == {"a.py": 3, "b.py": 3}  # the newest three, not four: the extra commit that proved there are more is not counted
    assert notes_with(g, "newest 3 commits", "more", "older")


@needs_git
def test_history_that_just_fits_the_cap_has_no_such_note(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "MAX_COMMITS", 3)
    g = build_graph(history_repo(tmp_path, monkeypatch, 3), use_cache=False)
    assert g.commits == 3 and not notes_with(g, "newest")  # exactly as many commits as the cap is not a cut


@needs_git
def test_a_short_history_has_no_such_note(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "MAX_COMMITS", 3)
    g = build_graph(history_repo(tmp_path, monkeypatch, 2), use_cache=False)
    assert g.commits == 2 and not notes_with(g, "newest")


@needs_git
def test_the_history_reader_gives_the_same_three_values_as_before_and_the_notes_beside_them(tmp_path, monkeypatch):
    root = history_repo(tmp_path, monkeypatch, 3)
    commits, churn, co, notes = history.collect_with_notes(root, {"a.py", "b.py"})
    assert (commits, churn, co, notes) == (3, {"a.py": 3, "b.py": 3}, [("a.py", "b.py", 3, 1.0)], [])
    assert history.collect(root, {"a.py", "b.py"}) == (commits, churn, co)


# ---- history: a shallow clone is cut short by the clone, not by us -------------------------------------


@needs_git
def test_a_shallow_clone_says_its_history_is_cut_short(tmp_path, monkeypatch):
    # the review of slice BX: `git clone --depth 2` of 4 commits gave commits=2 and no note, so "no hidden coupling" could mean "no history here"
    source = history_repo(tmp_path, monkeypatch, 4)
    git(tmp_path, "clone", "-q", "--depth", "2", source.as_uri(), "clone")
    g = build_graph(tmp_path / "clone", use_cache=False)
    assert g.commits == 2
    assert notes_with(g, "shallow clone", "history stops where the clone does")


@needs_git
def test_a_whole_repository_has_no_shallow_note(tmp_path, monkeypatch):
    g = build_graph(history_repo(tmp_path, monkeypatch, 4), use_cache=False)
    assert g.commits == 4 and not notes_with(g, "shallow")


# ---- history: only the strongest pairs ---------------------------------------------------------------


def pairs_repo(tmp_path, monkeypatch):
    """Three pairs that changed together at least twice. The first commit holds all three files, so it counts for each pair: (a, b) is in 4 commits, (a, c) in 3 and (b, c) in 2."""
    isolate_git(monkeypatch, tmp_path)
    root = write_files(tmp_path / "p", {n: f"def {n[0]}():\n    return 0\n" for n in ("a.py", "b.py", "c.py")})
    git(root, "init", "-q")
    commit_all(root, "first")
    for i, names in enumerate((("a.py", "b.py"), ("a.py", "b.py"), ("a.py", "b.py", "c.py"), ("a.py", "c.py")), start=1):
        write_files(root, {n: f"def {n[0]}():\n    return {i}\n" for n in names})
        commit_all(root, f"change {i}")
    return root


@needs_git
def test_more_pairs_than_the_cap_are_counted_and_only_the_strongest_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "MAX_PAIRS", 2)
    g = build_graph(pairs_repo(tmp_path, monkeypatch), use_cache=False)
    assert [(a, b) for a, b, *_ in g.co_change] == [("a.py", "b.py"), ("a.py", "c.py")]  # the strongest two
    assert notes_with(g, "3 pairs", "only the strongest 2")


@needs_git
def test_exactly_as_many_pairs_as_the_cap_is_not_a_cut(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "MAX_PAIRS", 3)
    g = build_graph(pairs_repo(tmp_path, monkeypatch), use_cache=False)
    assert len(g.co_change) == 3 and not notes_with(g, "only the strongest")
