"""Slice CQ, task 2: what a person reads at the places that used to show a Python class name, and what the server's log still holds.

Each test injects one fault where a message used to say `(OSError)`, `(JSONDecodeError)`, `(SyntaxError)` ...: the message now says what KIND of thing failed in plain words (and keeps its next step, where it had
one), and a site that did not log the exception now logs it WITH the type, because the class name moved from the screen to the log. `test_plain_failures.py` holds the package-wide guard. Offline.
"""

from __future__ import annotations

import importlib
import logging
import urllib.error
from pathlib import Path

import pytest

from skillforge.builder import github as gh
from skillforge.builder import quality_report, repository
from skillforge.build.pipeline import sandbox_note
from skillforge.conductor import apply as conductor_apply
from skillforge.builder.errors import UpstreamError
from skillforge.evidence.model import EVIDENCE_FILE, EvidenceError, read_evidence
from skillforge.graph import extract_python
from skillforge.library.plugin import PluginError, _server_summary
from skillforge.settings.envfile import write_env_file
from skillforge.settings.rules import SettingsError

grade = importlib.import_module("skillforge.evaluate.grade")  # `skillforge.evaluate.grade` the name is a function there: ask for the module
URL = "https://codeload.github.com/acme/shop-api/zip/HEAD"


class Opener:
    def __init__(self, error: BaseException) -> None:
        self.error = error

    def open(self, req, timeout=None):
        raise self.error


@pytest.mark.parametrize("error, phrase, logged", [
    (urllib.error.URLError("no route to host 10.0.0.7"), "the network did not answer", "URLError"),
    (TimeoutError("timed out"), "it took too long", "TimeoutError"),
])
def test_github_unreachable_says_what_kind_of_thing_failed_and_the_log_keeps_the_type(error, phrase, logged, caplog):
    with caplog.at_level(logging.WARNING), pytest.raises(UpstreamError) as info:
        gh.download(URL, opener=Opener(error))
    assert str(info.value) == f"Could not reach GitHub ({phrase})."
    assert logged in caplog.text and "10.0.0.7" not in str(info.value)


def test_a_sandbox_probe_that_fails_is_unknown_in_plain_words_and_logged(caplog):
    def probe():
        raise OSError("docker is gone")

    with caplog.at_level(logging.WARNING):
        said = sandbox_note(probe)
    assert said == "unknown (the computer could not finish a read or a write)" and "OSError" in caplog.text


def test_a_check_group_that_cannot_run_says_why_in_plain_words_and_logs_the_type(caplog):
    def run():
        raise MemoryError()

    with caplog.at_level(logging.WARNING):
        rows = quality_report._run_now("static", run)
    assert rows[0]["detail"] == "the checks could not run on this skill (it ran out of memory)" and "MemoryError" in caplog.text


def test_a_definition_that_is_not_text_says_so(tmp_path):
    rows, why = quality_report.definition_of({quality_report.DEFINITION_FILE: b"\xff\xfe\x00"})
    assert rows is None and why.endswith("cannot be read as a skill definition (the text is not valid UTF-8), so these checks cannot run")


def test_a_folder_that_cannot_be_read_says_the_kind_and_the_systems_own_short_reason_but_no_path(caplog):
    with caplog.at_level(logging.WARNING):
        said = repository.read_failure(PermissionError(13, "Permission denied", "C:\\secret\\repo"))
    assert said == "The repository could not be read (this computer refused access: Permission denied)."
    assert "PermissionError" in caplog.text and "secret" not in caplog.text  # the class moved from the screen to the log; the path is in neither
    assert repository.read_failure(ValueError("x")) == "The repository could not be read (the data is not in the expected form)."


def test_a_write_step_that_failed_gives_the_systems_reason_or_else_the_kind_and_the_log_keeps_the_type(caplog):
    with caplog.at_level(logging.WARNING):
        assert conductor_apply._why(OSError(28, "No space left on device")) == "No space left on device"
        assert conductor_apply._why(OSError()) == "the computer could not finish a read or a write"
    assert caplog.text.count("OSError") == 2


def test_a_pattern_that_could_not_be_run_says_the_kind_and_the_log_keeps_the_type(monkeypatch, caplog):
    def boom(*a, **k):
        raise FileNotFoundError("python")

    monkeypatch.setattr(grade.subprocess, "run", boom)
    with caplog.at_level(logging.WARNING):
        result, why = grade._search("abc", "text")
    assert result is None and why == "the pattern abc could not be run (a file was not found)" and "FileNotFoundError" in caplog.text


@pytest.mark.parametrize("data, phrase", [
    (b"\xff\xfe\x00", "the text is not valid UTF-8"),
    (b"{not json", "the data is not in the expected form"),
])
def test_an_evidence_file_that_is_not_valid_json_says_what_is_wrong_with_it(data, phrase):
    with pytest.raises(EvidenceError) as info:
        read_evidence({EVIDENCE_FILE: data})
    assert str(info.value) == f"{EVIDENCE_FILE} is not valid JSON ({phrase})"


def test_an_mcp_server_that_is_not_text_is_refused_in_plain_words_and_the_log_keeps_the_type(caplog):
    with caplog.at_level(logging.WARNING), pytest.raises(PluginError) as info:
        _server_summary("srv", {"server.py": b"\xff"})
    assert str(info.value) == "The MCP server 'srv' cannot be read as a Python server (the text is not valid UTF-8), so it was not used."
    assert "UnicodeDecodeError" in caplog.text


def test_the_env_file_that_cannot_be_read_or_written_says_the_kind_and_keeps_its_next_step(tmp_path, monkeypatch, caplog):
    env = tmp_path / ".env"
    env.write_text("A=1\n", encoding="utf-8")

    def refused(self):
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, "read_bytes", refused)
    with caplog.at_level(logging.WARNING), pytest.raises(SettingsError) as read:
        write_env_file(env, {"A": "2"})
    assert read.value.problems == [{"name": "", "message": "Could not read the .env file (this computer refused access)."}]
    assert "PermissionError" in caplog.text and str(tmp_path) not in caplog.text  # the class is in the log, the folder's path is not
    monkeypatch.undo()
    caplog.clear()

    def no_room(*a, **k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("skillforge.settings.envfile.os.replace", no_room)
    with caplog.at_level(logging.WARNING), pytest.raises(SettingsError) as write:
        write_env_file(env, {"A": "2"})
    assert write.value.problems[0]["message"] == "Could not write the .env file (the computer could not finish a read or a write). Is it read-only, or open in another program?"
    assert "OSError" in caplog.text and "A=2" not in caplog.text and str(tmp_path) not in caplog.text


def test_python_that_does_not_parse_is_reported_as_code_that_could_not_be_parsed():
    _, _, _, err = extract_python.extract("a.py", "def broken(:\n")
    assert err is not None and err.startswith("the code could not be parsed: ") and "SyntaxError" not in err
