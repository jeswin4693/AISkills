"""A focused read does not call an import a gap when the file it points to was never read (slice CO, found by the fifth end-to-end walk).

`--focus backend/skillforge/validate` reads only that folder. A relative import that leaves the folder (`from ..results import R`) points at a
file that exists but was left out on purpose, so the resolver found no file and recorded a gap: the same repository read whole had one real gap,
the focused read said seven, and `suggest --focus` showed a model that wrong fact, which then wrote a confident idea to "fix broken imports".

Now, with a focus, a gap whose place lies outside the focus folder is dropped (the graph cannot know whether the file is there) and ONE note says
how many were not checked. A gap inside the folder stays. Without a focus nothing changes. Each test says in a `Fails if:` line what it catches.

The placing is lexical (no disk): for Python the dots count the folders up from the importing file; for TypeScript and the other languages the
spec is joined to the importer's folder and normalised. Only a target STRICTLY inside the folder (`focus/...`) is certain: for `focus` itself a
file `focus.py` or `focus.ts` outside the folder could be the one meant.
"""

from __future__ import annotations

import pytest

from conftest import write_files
from skillforge import cli
from skillforge.graph import query
from skillforge.graph.build import build_graph
from skillforge.graph.files import discover_all

NOTE = "{n} relative import(s) point outside the focus folder and were not checked (read the whole repository to know whether they match a file)."


def outside_notes(g) -> list[str]:
    return [n for n in g.notes if "point outside the focus folder" in n]


# ---- Python ----------------------------------------------------------------------------------------------------------------------------------------------


PY_UP = {"pkg/a/x.py": "from ..results import R\n", "pkg/results.py": "class R:\n    pass\n"}


def test_a_python_import_that_leaves_the_focus_for_a_file_that_exists_is_no_gap(graph):
    # Fails if: the focus filter is removed (the import is counted as a gap again), or the note is not added.
    g = graph(PY_UP, focus="pkg/a")
    assert g.gaps == {} and query.stats(g)["unresolved_imports"] == 0
    assert outside_notes(g) == [NOTE.format(n=1)]


def test_a_python_import_that_leaves_the_focus_is_not_checked_even_if_the_file_is_missing(graph):
    # The graph cannot know: the folder above was not read. The note says so; read whole, the same import IS a gap (the control).
    # Fails if: the filter is removed, or it keeps a gap only when the target is missing.
    files = {"pkg/a/x.py": "from ..results import R\n"}
    focused = graph(files, focus="pkg/a")
    assert focused.gaps == {} and outside_notes(focused) == [NOTE.format(n=1)]
    whole = graph(files)
    assert whole.gaps == {"pkg/a/x.py": ["..results"]} and query.stats(whole)["unresolved_imports"] == 1
    assert outside_notes(whole) == []  # no focus: no such note


def test_a_missing_sibling_inside_the_focus_stays_a_gap_and_says_nothing_about_outside(graph):
    # Fails if: the filter drops every gap under a focus, or the note is added when nothing was dropped.
    g = graph({"pkg/a/x.py": "from .missing import y\n"}, focus="pkg/a")
    assert g.gaps == {"pkg/a/x.py": [".missing"]} and query.stats(g)["unresolved_imports"] == 1
    assert outside_notes(g) == []


def test_an_import_that_goes_up_and_comes_back_into_the_focus_stays_a_gap(graph):
    # `..a.nothere` from pkg/a/x.py is pkg/a/nothere: inside the folder that WAS read, so a missing file there is a real gap.
    # Fails if: the target is taken for "outside" because the import starts with `..`.
    g = graph({"pkg/a/x.py": "from ..a.nothere import y\n"}, focus="pkg/a")
    assert g.gaps == {"pkg/a/x.py": ["..a.nothere"]} and outside_notes(g) == []


def test_from_dot_import_of_a_missing_name_inside_the_focus_stays_a_gap(graph):
    # Fails if: the bare `from . import x` (gap ".") is dropped, or placed one folder too high.
    g = graph({"pkg/a/x.py": "from . import nothere\n"}, focus="pkg/a")
    assert g.gaps == {"pkg/a/x.py": ["."]} and outside_notes(g) == []


def test_from_dot_import_of_a_name_that_is_there_is_no_gap_with_or_without_focus(graph):
    files = {"pkg/a/x.py": "from . import y\n", "pkg/a/y.py": "VALUE = 1\n"}
    assert graph(files, focus="pkg/a").gaps == {} and graph(files).gaps == {}


def test_from_dotdot_import_of_a_name_leaves_the_focus_and_is_dropped(graph):
    # `from .. import x` in pkg/a is the folder pkg: nothing in it was read.
    # Fails if: the bare-dots form is placed at the importer's own folder instead of the folder `level - 1` steps up.
    g = graph({"pkg/a/x.py": "from .. import nothere\n"}, focus="pkg/a")
    assert g.gaps == {} and outside_notes(g) == [NOTE.format(n=1)]


def test_a_python_import_of_the_focus_folder_by_its_own_name_cannot_be_checked(graph):
    # `..a` from pkg/a is pkg/a.py or pkg/a/__init__.py: the first lies outside the folder, so a missing __init__.py proves nothing.
    # Fails if: a target equal to the focus folder is treated as certain.
    g = graph({"pkg/a/x.py": "from ..a import y\n"}, focus="pkg/a")
    assert g.gaps == {} and outside_notes(g) == [NOTE.format(n=1)]


def test_a_python_import_that_climbs_above_the_repository_is_dropped_and_counted(graph):
    # Six dots from pkg/a/x.py climb past the top: the resolver stops at the repository root, which is outside pkg/a.
    # Fails if: the climb is clamped to the focus folder, or such a gap is kept.
    g = graph({"pkg/a/x.py": "from ...... import up\nfrom ......up import z\n"}, focus="pkg/a")
    assert g.gaps == {} and outside_notes(g) == [NOTE.format(n=2)]


# ---- TypeScript and the other languages ------------------------------------------------------------------------------------------------------------------


TS = (
    'import { u } from "../lib/util";\n'
    'import { n } from "./nothere";\n'
    'import { z } from "@/alias/x";\n'
    'import { p } from "left-pad";\n'
)


def test_a_typescript_import_that_leaves_the_focus_is_dropped_and_one_inside_stays(graph):
    # Fails if: the TypeScript spec is not joined to the importer's folder, or the filter keeps everything / drops everything.
    # `@/alias/x` and a bare package are not places on disk and never were gaps: they are neither kept as one nor counted as dropped.
    files = {"pkg/a/x.ts": TS}
    whole = graph(files)
    assert {path: sorted(found) for path, found in whole.gaps.items()} == {"pkg/a/x.ts": ["../lib/util", "./nothere"]}  # the parser's own order inside a file is not part of the contract
    focused = graph(files, focus="pkg/a")
    assert focused.gaps == {"pkg/a/x.ts": ["./nothere"]}
    assert outside_notes(focused) == [NOTE.format(n=1)]


def test_a_typescript_import_of_a_file_outside_the_focus_that_exists_is_not_a_gap_either(graph):
    g = graph({"pkg/a/x.ts": 'import { u } from "../lib/util";\n', "pkg/lib/util.ts": "export const u = 1;\n"}, focus="pkg/a")
    assert g.gaps == {} and outside_notes(g) == [NOTE.format(n=1)]


def test_a_typescript_import_that_climbs_above_the_repository_is_dropped_and_counted(graph):
    # pkg/a/../../../../up is `../../up`: above the repository root, so outside the focus.
    # Fails if: a normalised target starting with `..` is not taken as outside.
    g = graph({"pkg/a/x.ts": 'import { u } from "../../../../up";\n'}, focus="pkg/a")
    assert g.gaps == {} and outside_notes(g) == [NOTE.format(n=1)]


def test_a_typescript_import_of_the_focus_folder_itself_cannot_be_checked(graph):
    # "../a" from pkg/a/x.ts is pkg/a: could be pkg/a.ts outside the folder.
    g = graph({"pkg/a/x.ts": 'import { u } from "../a";\n'}, focus="pkg/a")
    assert g.gaps == {} and outside_notes(g) == [NOTE.format(n=1)]


def test_another_language_uses_its_import_as_a_path_too(graph):
    # Ruby's require_relative is a relative file: the same rule. Fails if: only Python and TypeScript are filtered.
    # (The Ruby reader writes the spec as `./` + what was written, so the gap names are `./../lib/util` and `././nothere`.)
    files = {"pkg/a/x.rb": 'require_relative "../lib/util"\nrequire_relative "./nothere"\n'}
    whole = graph(files)
    assert sorted(whole.gaps["pkg/a/x.rb"]) == ["./../lib/util", "././nothere"]
    focused = graph(files, focus="pkg/a")
    assert focused.gaps == {"pkg/a/x.rb": ["././nothere"]} and outside_notes(focused) == [NOTE.format(n=1)]


# ---- the note, the counts, the focus spelling -------------------------------------------------------------------------------------------------------------


def test_one_note_counts_every_dropped_import_in_every_file(graph):
    # Fails if: the note is added once per file, or counts files instead of imports.
    files = {
        "pkg/a/x.py": "from ..r1 import A\nfrom ..r2 import B\n",
        "pkg/a/y.py": "from ..r1 import A\nfrom .nothere import C\n",
        "pkg/a/z.ts": 'import { q } from "../../lib/q";\n',
    }
    g = graph(files, focus="pkg/a")
    assert outside_notes(g) == [NOTE.format(n=4)]
    assert g.gaps == {"pkg/a/y.py": [".nothere"]}  # the one real gap stays; the files with nothing left have no entry, not an empty list


def test_the_note_does_not_move_the_files_parsed_note_from_the_top(graph):
    # Other code (and tests) read the first note as "N files parsed, M reused".
    g = graph(PY_UP, focus="pkg/a")
    assert g.notes[0].endswith("files parsed, 0 reused from the cache.") and g.notes.index(NOTE.format(n=1)) > 0


@pytest.mark.parametrize("spelling", ["pkg/a", "pkg\\a", "pkg/a/", "/pkg/a", "  pkg/a  ", "pkg\\a\\"])
def test_every_spelling_of_the_focus_that_discovery_accepts_gives_the_same_gaps(repo, spelling):
    # The filter uses the SAME normalisation as `graph/files.py::discover_all`. Fails if: a spelling reads the files but the filter does not place them
    # (the dropped gaps would then come back), or the other way round.
    files = {"pkg/a/x.py": "from ..results import R\nfrom .missing import y\n", "pkg/b/z.py": "from .elsewhere import w\n"}
    root = repo(files)
    reference = build_graph(root, focus="pkg/a", with_history=False, use_cache=False)
    g = build_graph(root, focus=spelling, with_history=False, use_cache=False)
    assert sorted(g.files) == sorted(reference.files) == ["pkg/a/x.py"]
    assert discover_all(root, spelling).sources == ["pkg/a/x.py"]
    assert g.gaps == reference.gaps == {"pkg/a/x.py": [".missing"]} and outside_notes(g) == [NOTE.format(n=1)]


def test_a_focus_that_reads_everything_drops_nothing_and_says_nothing(graph):
    # `/` and blanks mean "no folder": discovery reads the whole repository, so there is nothing outside.
    # Fails if: an empty prefix is treated as a folder that excludes everything.
    files = {"pkg/a/x.py": "from ..results import R\n"}
    for spelling in ("/", "   ", ""):
        g = graph(files, focus=spelling)
        assert g.gaps == {"pkg/a/x.py": ["..results"]} and outside_notes(g) == [], repr(spelling)


def test_a_focus_on_one_file_checks_nothing_beyond_that_file(graph):
    # The focus can be a single file: its siblings were not read either.
    files = {"pkg/a/x.py": "from .sibling import y\n", "pkg/a/sibling.py": "y = 1\n"}
    g = graph(files, focus="pkg/a/x.py")
    assert g.gaps == {} and outside_notes(g) == [NOTE.format(n=1)]


# ---- without a focus nothing changes ---------------------------------------------------------------------------------------------------------------------


def test_a_whole_repository_read_keeps_every_gap_and_has_no_outside_note(graph):
    # Fails if: the filter runs without a focus (gaps vanish) or the note is added without one.
    files = {
        "web/layout.tsx": 'import "./globals.css";\nimport { a } from "../lib/missing";\nimport { b } from "./ok";\n',
        "web/ok.ts": "export const b = 1;\n",
        "pkg/a/x.py": "from ..results import R\n",
    }
    g = graph(files)
    assert {path: sorted(found) for path, found in g.gaps.items()} == {"web/layout.tsx": ["../lib/missing", "./globals.css"], "pkg/a/x.py": ["..results"]}
    stats = query.stats(g)
    assert stats["unresolved_imports"] == 3
    assert stats["unresolved_examples"] == ["pkg/a/x.py: ..results", "web/layout.tsx: ../lib/missing", "web/layout.tsx: ./globals.css"]
    assert outside_notes(g) == []


def test_a_focus_on_the_whole_tree_by_its_top_folder_still_checks_what_is_inside(graph):
    files = {"src/a/x.py": "from ..b import y\n", "src/b/__init__.py": "", "src/b/y.py": "y = 1\n", "src/a/z.py": "from ..nothere import q\n"}
    g = graph(files, focus="src")
    assert g.gaps == {"src/a/z.py": ["..nothere"]} and outside_notes(g) == []


# ---- what the command prints -----------------------------------------------------------------------------------------------------------------------------


def test_graph_stats_with_a_focus_prints_zero_and_the_note(tmp_path, monkeypatch, capsys):
    # Fails if: the number the command prints still counts the imports that leave the focus.
    monkeypatch.setenv("SKILLFORGE_DATA_DIR", str(tmp_path / "data"))
    root = write_files(tmp_path / "repo", PY_UP | {"pkg/a/y.py": "from .missing import q\n"})
    assert cli.main(["graph", "stats", str(root), "--focus", "pkg/a", "--no-cache", "--no-history"]) == 0
    out = capsys.readouterr().out
    assert "Unresolved relative imports: 1 (pkg/a/y.py: .missing)." in out  # the one real gap, named
    assert NOTE.format(n=1) in out.splitlines()
    assert "..results" not in out


def test_graph_stats_with_a_focus_and_no_real_gap_prints_none(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SKILLFORGE_DATA_DIR", str(tmp_path / "data"))
    root = write_files(tmp_path / "repo", PY_UP)
    assert cli.main(["graph", "stats", str(root), "--focus", "pkg/a", "--no-cache", "--no-history"]) == 0
    out = capsys.readouterr().out
    assert "Unresolved relative imports: 0. Files with parse problems: 0" in out
    assert NOTE.format(n=1) in out.splitlines()


def test_graph_stats_without_a_focus_is_the_same_as_before(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SKILLFORGE_DATA_DIR", str(tmp_path / "data"))
    root = write_files(tmp_path / "repo", {"pkg/a/x.py": "from ..results import R\n"})
    assert cli.main(["graph", "stats", str(root), "--no-cache", "--no-history"]) == 0
    out = capsys.readouterr().out
    assert "Unresolved relative imports: 1 (pkg/a/x.py: ..results)." in out and "point outside the focus folder" not in out
