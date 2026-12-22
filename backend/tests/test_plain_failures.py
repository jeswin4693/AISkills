"""Slice CQ, task 2: no Python class name reaches a person.

A message used to say `Unexpected error (OSError)` or `could not be read (JSONDecodeError)`. A person cannot act on a class name; it belongs in the server's log. `skillforge.plain.what_failed(exc)`
gives a short phrase that never holds a class name, a path or the exception's own text, and a guard reads the whole package with `ast` and fails on a message that builds a class name from
an exception again (a log call may still name it). Offline, no server.
"""

from __future__ import annotations

import ast
import json
import socket
import urllib.error
from pathlib import Path

import pytest

from skillforge.plain import unexpected_error, what_failed

PACKAGE = Path(__file__).resolve().parents[1] / "skillforge"

FAMILIES = [
    (FileNotFoundError("C:\\secret\\a.txt"), "a file was not found"),  # an OSError, but it has its own words: it is checked first
    (PermissionError("C:\\secret\\a.txt"), "this computer refused access"),
    (TimeoutError("slow"), "it took too long"),  # also an OSError
    (ConnectionResetError("gone"), "the network did not answer"),
    (socket.gaierror(11001, "getaddrinfo failed"), "the network did not answer"),
    (urllib.error.URLError("no route"), "the network did not answer"),  # an OSError too
    (OSError(28, "No space left on device"), "the computer could not finish a read or a write"),
    (UnicodeDecodeError("utf-8", b"\xff", 0, 1, "bad start byte"), "the text is not valid UTF-8"),  # a ValueError too: it is checked first
    (json.JSONDecodeError("Expecting value", "{", 1), "the data is not in the expected form"),
    (ValueError("anything"), "the data is not in the expected form"),
    (SyntaxError("invalid syntax"), "the code could not be parsed"),  # not a ValueError: without its own row it would be "something unexpected happened"
    (MemoryError(), "it ran out of memory"),
    (RecursionError(), "it is nested too deeply"),
    (KeyError("token"), "something unexpected happened"),
    (RuntimeError("secret detail"), "something unexpected happened"),
]


@pytest.mark.parametrize("exc, phrase", FAMILIES, ids=[type(e).__name__ for e, _ in FAMILIES])
def test_each_family_of_failure_has_its_own_plain_phrase(exc, phrase):
    assert what_failed(exc) == phrase


@pytest.mark.parametrize("exc, phrase", FAMILIES, ids=[type(e).__name__ for e, _ in FAMILIES])
def test_a_phrase_never_holds_a_class_name_a_path_or_the_exceptions_own_text(exc, phrase):
    said = what_failed(exc)
    assert type(exc).__name__ not in said and "secret" not in said and "C:" not in said
    assert not str(exc) or str(exc) not in said


def test_an_unexpected_error_names_the_kind_only_when_it_is_known():
    assert unexpected_error(OSError(28, "No space left on device")) == "Unexpected error: the computer could not finish a read or a write."
    assert unexpected_error(FileNotFoundError("C:\\secret\\a.txt")) == "Unexpected error: a file was not found."
    assert unexpected_error(RuntimeError("secret detail")) == "Unexpected error."  # not "Unexpected error: something unexpected happened."
    assert "RuntimeError" not in unexpected_error(RuntimeError("x")) and "secret" not in unexpected_error(RuntimeError("secret detail"))


# ---- the guard: a message never builds a class name from an exception ---------------------------------------------------------------------------------

LOG_METHODS = {"debug", "info", "warning", "error", "exception", "critical", "log"}
EXCEPTION_NAMES = {"exc", "e", "err", "error", "ex"}
STANDALONE = ("hookcatalog/scripts/",)  # a script a hook runs on its own: it cannot import skillforge


def class_names_built_from_an_exception(tree: ast.AST) -> list[int]:
    """The line of every `type(exc).__name__` and `exc.__class__.__name__` that is not inside a log call (`log.warning("%s", type(exc).__name__)` is how the type stays in the log)."""
    found: list[int] = []

    def visit(node: ast.AST, in_log: bool) -> None:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in LOG_METHODS:
            in_log = True
        if isinstance(node, ast.Attribute) and node.attr == "__name__" and not in_log:
            inner = node.value
            is_type_call = (
                isinstance(inner, ast.Call) and isinstance(inner.func, ast.Name) and inner.func.id == "type"
                and len(inner.args) == 1 and isinstance(inner.args[0], ast.Name) and inner.args[0].id in EXCEPTION_NAMES
            )
            is_class_attr = isinstance(inner, ast.Attribute) and inner.attr == "__class__" and isinstance(inner.value, ast.Name) and inner.value.id in EXCEPTION_NAMES
            if is_type_call or is_class_attr:
                found.append(node.lineno)
        for child in ast.iter_child_nodes(node):
            visit(child, in_log)

    visit(tree, False)
    return found


def test_the_guard_finds_a_message_that_names_a_class_and_lets_a_log_call_keep_it():
    message = 'def f(exc):\n    return f"Unexpected error ({type(exc).__name__})."\n'
    other = 'def f(e):\n    return "failed: " + e.__class__.__name__\n'
    logged = 'def f(exc):\n    log.warning("could not clean (%s)", type(exc).__name__)\n'
    value = 'def f(value):\n    return type(value).__name__\n'  # not an exception
    assert class_names_built_from_an_exception(ast.parse(message)) == [2]
    assert class_names_built_from_an_exception(ast.parse(other)) == [2]
    assert class_names_built_from_an_exception(ast.parse(logged)) == []
    assert class_names_built_from_an_exception(ast.parse(value)) == []


def test_no_message_in_the_package_names_a_python_exception_class():
    where = []
    for path in sorted(PACKAGE.rglob("*.py")):
        relative = path.relative_to(PACKAGE).as_posix()
        if relative.startswith(STANDALONE):
            continue
        for line in class_names_built_from_an_exception(ast.parse(path.read_text(encoding="utf-8"))):
            where.append(f"{relative}:{line}")
    assert where == [], f"these messages build a Python class name from an exception (use skillforge.plain.what_failed, and keep the type in a log call): {where}"


# ---- the guard: an "Unexpected error" never carries the exception's own text -------------------------------------------------------------------------

def unexpected_errors_built_from_an_exceptions_text(tree: ast.AST) -> list[int]:
    """The line of every f-string that starts with "Unexpected error" and puts an exception (or its text) into it. The exception's own words can hold a path or a class name:
    `skillforge.plain.unexpected_error(exc)` says what KIND of thing failed instead."""
    found: list[int] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.JoinedStr) and node.values and isinstance(node.values[0], ast.Constant) and str(node.values[0].value).startswith("Unexpected error")):
            continue
        for part in node.values:
            if isinstance(part, ast.FormattedValue) and any(isinstance(inner, ast.Name) and inner.id in EXCEPTION_NAMES for inner in ast.walk(part.value)):
                found.append(node.lineno)
    return found


def test_the_second_guard_finds_an_unexpected_error_made_of_the_exceptions_text_and_lets_the_plain_one_pass():
    raw = 'def f(exc):\n    return f"Unexpected error: {str(exc)[:300]}"\n'
    plain = 'def f(exc):\n    return f"{unexpected_error(exc)} The server\'s log has the details."\n'
    other = 'def f(count):\n    return f"Unexpected error: {count} files"\n'  # not an exception
    assert unexpected_errors_built_from_an_exceptions_text(ast.parse(raw)) == [2]
    assert unexpected_errors_built_from_an_exceptions_text(ast.parse(plain)) == []
    assert unexpected_errors_built_from_an_exceptions_text(ast.parse(other)) == []


def test_no_unexpected_error_in_the_package_carries_the_exceptions_own_text():
    where = []
    for path in sorted(PACKAGE.rglob("*.py")):
        relative = path.relative_to(PACKAGE).as_posix()
        if relative.startswith(STANDALONE):
            continue
        for line in unexpected_errors_built_from_an_exceptions_text(ast.parse(path.read_text(encoding="utf-8"))):
            where.append(f"{relative}:{line}")
    assert where == [], f"these messages put an exception's own text after 'Unexpected error' (use skillforge.plain.unexpected_error(exc)): {where}"


# ---- the guard: a plain phrase for a failure of the server's own work comes with a log line ---------------------------------------------------------

SHOWS = {"what_failed", "unexpected_error"}
LOGGERS = {"log", "logger", "logging"}

# A function that shows a plain phrase and logs nothing, and why that is right. Slice CQ review (I3): the documents say "the class name and the traceback are in the server's log", which holds for a failure of the
# server's own work (a file it reads or writes, the network, a model call). It does not hold where the message is about a file of the person's that cannot be parsed: there the message names the file, and the
# class name would only be noise. Each entry is a function, not a file, so a new site in the same file is judged on its own.
NO_LOG_BECAUSE_THE_MESSAGE_NAMES_THE_PERSONS_FILE = "the message names the person's own file and says what is wrong with it; a class name adds nothing"
NO_LOG_ALLOWED: dict[tuple[str, str], str] = {
    ("builder/quality_report.py", "definition_of"): NO_LOG_BECAUSE_THE_MESSAGE_NAMES_THE_PERSONS_FILE,
    ("builder/quality_report.py", "spec_of"): NO_LOG_BECAUSE_THE_MESSAGE_NAMES_THE_PERSONS_FILE,
    ("evidence/model.py", "read_evidence"): NO_LOG_BECAUSE_THE_MESSAGE_NAMES_THE_PERSONS_FILE,
    ("validate/static.py", "_check_scripts_parse"): NO_LOG_BECAUSE_THE_MESSAGE_NAMES_THE_PERSONS_FILE,
    ("graph/extract_python.py", "extract"): "a file of the analysed repository that cannot be parsed: the message holds the file's own parse problem, and one run can meet thousands",
    ("graph/extract_ts.py", "extract"): "a file of the analysed repository that cannot be parsed: the message holds the file's own parse problem, and one run can meet thousands",
    ("graph/extract_generic.py", "extract"): "a file of the analysed repository that cannot be parsed: the message holds the file's own parse problem, and one run can meet thousands",
    ("cli.py", "_check_port_free"): "printed in the window the person started `serve` in, with the operating system's own words for why the port cannot be opened",
}


def _own_calls(function: ast.AST):
    """The calls in a function's own body: a nested function is judged on its own."""
    stack = list(ast.iter_child_nodes(function))
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Call):
            yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            stack.extend(ast.iter_child_nodes(node))


def functions_that_show_a_phrase_without_a_log_line(tree: ast.AST) -> list[str]:
    """The name of every function that calls `what_failed` or `unexpected_error` and has no `log.<method>(...)` call of its own."""
    found = []
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        calls = list(_own_calls(function))
        shows = any(isinstance(c.func, ast.Name) and c.func.id in SHOWS for c in calls)
        logs = any(
            isinstance(c.func, ast.Attribute) and c.func.attr in LOG_METHODS and isinstance(c.func.value, ast.Name) and c.func.value.id in LOGGERS for c in calls
        )
        if shows and not logs:
            found.append(function.name)
    return found


def test_the_third_guard_finds_a_phrase_shown_without_a_log_line_and_lets_a_logged_one_pass():
    quiet = 'def f(exc):\n    return what_failed(exc)\n'
    logged = 'def f(exc):\n    log.warning("failed (%s)", type(exc).__name__)\n    return what_failed(exc)\n'
    nested = 'def f(exc):\n    def g():\n        log.warning("x")\n    return what_failed(exc)\n'  # the nested function's log line is not f's
    no_phrase = 'def f(exc):\n    return str(exc)\n'
    other_object = 'def f(self, exc):\n    self.error("x")\n    return unexpected_error(exc)\n'  # `self.error` is not a logger
    assert functions_that_show_a_phrase_without_a_log_line(ast.parse(quiet)) == ["f"]
    assert functions_that_show_a_phrase_without_a_log_line(ast.parse(logged)) == []
    assert functions_that_show_a_phrase_without_a_log_line(ast.parse(nested)) == ["f"]
    assert functions_that_show_a_phrase_without_a_log_line(ast.parse(no_phrase)) == []
    assert functions_that_show_a_phrase_without_a_log_line(ast.parse(other_object)) == ["f"]


def test_every_function_in_the_package_that_shows_a_plain_phrase_logs_it_or_is_listed_with_its_reason():
    quiet = set()
    for path in sorted(PACKAGE.rglob("*.py")):
        relative = path.relative_to(PACKAGE).as_posix()
        if relative == "plain.py" or relative.startswith(STANDALONE):
            continue
        quiet |= {(relative, name) for name in functions_that_show_a_phrase_without_a_log_line(ast.parse(path.read_text(encoding="utf-8")))}
    assert sorted(quiet - set(NO_LOG_ALLOWED)) == [], "these functions show a plain phrase for a failure and log nothing: add `log.warning(\"... (%s)\", type(exc).__name__)`, or list them with the reason"
    assert sorted(set(NO_LOG_ALLOWED) - quiet) == [], "these entries are not needed any more (the function logs now, or is gone): remove them from NO_LOG_ALLOWED"
