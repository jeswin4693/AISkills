"""Slice CP: guards on docs/run-every-gate.md ("Skips: a reason nobody listed is unclear").

Each one reads the sentence or the number from the CODE (the gates tool, the grammar helper, the command line) and checks that the document says the same, so a change in the code that the document
does not follow fails a test. Read-only: they open files under the repository and nothing else.
"""

from __future__ import annotations

from pathlib import Path

import gateskit
import grammarkit

core = gateskit.load("gates_core")
skips = gateskit.load("gates_skips")
run = gateskit.load("gates_run")

DOC = (Path(__file__).resolve().parents[2] / "docs" / "run-every-gate.md").read_text(encoding="utf-8")
TEXT = " ".join(DOC.split())  # the document with every line break and run of spaces made one space: a sentence broken over two lines is still found


def test_the_doc_quotes_the_sentence_the_gate_says_for_an_unknown_skip():
    sentence = core._unknown_skips_sentence([("<the reason>", 3)])
    assert sentence in TEXT, "docs/run-every-gate.md must show the sentence the gate says (core._unknown_skips_sentence)"
    assert "scripts/gates_skips.py" in sentence  # the sentence points at the file the document names


def test_the_doc_says_how_many_different_reasons_are_read():
    assert f"up to {core.MAX_SKIP_REASONS} different ones per report" in TEXT


def test_the_doc_names_the_command_that_fixes_a_missing_grammar_and_the_command_exists():
    sentence = grammarkit.explain("java", "x")
    command = sentence.split("run: ", 1)[1]
    assert f"`{command}`" in TEXT, "the document must name the command the skip reason names"
    from skillforge import cli

    args = cli._parser().parse_args(command.removeprefix("python -m skillforge ").split())
    assert args.download_all is True  # the flag is real, so the advice cannot be stale


def test_what_the_doc_says_is_not_on_the_list_really_is_not():
    # "a missing program (git, node), a missing package, an image that was not pulled, a grammar that could not be downloaded, a git older than a test needs"
    for claim in ("a missing program (git, node)", "an image that was not pulled", "a grammar that could not be downloaded", "a git older than a test needs", "a missing package"):
        assert claim in TEXT, claim
    for reason in ("git is not on this machine", "node is not installed here", "pre-pull the image first: docker pull python:3.13-slim", grammarkit.explain("java", "offline"),
                   "GIT_NO_LAZY_FETCH needs git 2.45 or newer", "could not import 'yaml': No module named 'yaml'"):
        assert not skips.is_known(reason), reason


def test_what_the_doc_says_is_on_the_list_really_is():
    for claim in ("symbolic link", "Windows file-name rules", "the opt-in switch of the real-network tests", "no Linux sandbox", "an IPv6 address the machine does not have"):
        assert claim in TEXT, claim
    for reason in ("this account cannot create symbolic links", "Windows file names cannot hold a trailing space, a tab, a quote, a backslash or a line break",
                   "needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it", "no Linux sandbox on this machine: Docker is not running", "this machine has no IPv6"):
        assert skips.is_known(reason), reason


def test_the_limit_the_doc_states_about_the_web_gate_and_the_way_the_linux_gate_reads_its_reasons_is_true():
    assert "Only the web tests give no reasons" in TEXT
    assert core.read_junit(gateskit.junit_with_skips([("Windows has no execute bit", 2)])).skip_reasons == (("Windows has no execute bit", 2),)  # a JUnit report gives reasons
    assert core.read_vitest_json(gateskit.vitest_json(pending=2)).skip_reasons == ()  # vitest gives none
    assert core.read_pytest_summary("5 passed, 2 skipped in 1.0s").skip_reasons == ()  # the last line alone gives none...
    linux = "SKIPPED [2] tests/a.py:3: Windows has no execute bit\n5 passed, 2 skipped in 1.0s\n"
    assert core.read_linux_counts(linux).skip_reasons == (("Windows has no execute bit", 2),)  # ...the SKIPPED lines of `-rs` do
    assert "the `SKIPPED` lines" in TEXT and "-rfEs" in TEXT and "add up to the skipped count" in TEXT
    assert "-rfEs" in (Path(__file__).resolve().parents[2] / "docs" / "linux-tests.md").read_text(encoding="utf-8")


def test_the_doc_puts_the_new_rule_in_the_order_of_the_judge_and_in_the_states_table():
    assert "0 tests; all skipped; a live skip; a skip for a reason the project does not know; passed." in TEXT
    assert "a test was skipped for a reason the project does not know" in TEXT
    # the order is true in the code: a live skip is judged before an unknown one, and a failure before both
    switch = "needs the internet: set SKILLFORGE_LIVE_NETWORK=1 to run it"
    both = core.Counts(total=10, failed=0, skipped=2, skip_reasons=((switch, 1), ("node is not installed here", 1)))
    assert "did not run live" in core.judge(0, both, live=True).detail
    assert "does not know" in core.judge(0, both).detail


def test_the_doc_names_the_one_scoped_exception_and_the_code_has_exactly_it():
    assert '`gates=("linux",)`' in TEXT and "no Node and no git-lfs on purpose" in TEXT
    scoped = [entry for entry in skips.KNOWN_SKIPS if entry.gates]
    assert sorted(entry.sample for entry in scoped) == sorted(["node is not installed here", "git-lfs is not installed on this machine, so there is no trusted LFS filter to test"])
    assert all(entry.gates == ("linux",) for entry in scoped), "a new scoped entry is a new exception: say it in docs/run-every-gate.md and here"


def test_the_suite_carries_no_xfail_marker_and_the_doc_says_why():
    """A strict `xfail` shows in the JUnit report as a skip whose reason is the marker's own sentence: the backend gate then says `unclear`. Real calls only, read with `ast`."""
    import ast
    from pathlib import Path

    found = []
    for path in sorted(Path(__file__).resolve().parent.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Attribute) and node.attr == "xfail":
                found.append(f"{path.name}:{node.lineno}")
    assert not found, f"these tests use xfail, which makes the backend gate unclear: {found}"
    doc = (Path(__file__).resolve().parents[2] / "docs" / "run-every-gate.md").read_text(encoding="utf-8")
    assert "the suite carries no `xfail` marker at all" in doc and "so the backend gate would be unclear" in doc


def test_the_doc_says_the_junit_reasons_must_add_up_to_the_skipped_count_and_the_code_does_it():
    assert "the reasons must add up to the report's own skipped count, or the gate is unclear" in TEXT
    counts = core.read_junit('<testsuites><testsuite name="pytest" errors="0" failures="0" skipped="2" tests="3">'
                             '<testcase classname="t" name="a"/><testcase classname="t" name="b"><skipped message="no docker here"/></testcase><testcase classname="t" name="c"/></testsuite></testsuites>')
    assert (core.UNLISTED_SKIPS, 1) in counts.skip_reasons


def test_the_readme_says_how_many_skip_reasons_the_table_shows_and_where_all_of_them_are():
    readme = (Path(__file__).resolve().parents[2] / "README.md").read_text(encoding="utf-8")
    assert core.MAX_SKIP_NOTES_SHOWN == 3
    assert "shows every skip reason" not in readme
    assert "shows the three most common skip reasons under each gate, `summary.json` has all of them" in readme


def test_the_doc_says_the_screen_stays_on_because_asking_for_the_system_alone_does_not_stop_modern_standby():
    flags = []
    with run.keep_awake(windows=True, setter=flags.append):
        pass
    assert flags[0] & run.ES_DISPLAY_REQUIRED, "the code must ask for the display too"
    assert "the screen stays on" in TEXT and "Modern Standby" in TEXT
    assert "Asking for the system alone is not enough" in TEXT, "the doc must say why the display is asked for"
