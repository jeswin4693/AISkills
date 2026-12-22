"""Plain words for a failure: what a person may read instead of a Python class name.

A message such as `Unexpected error (OSError)` tells a person nothing they can act on, and the class name is the program's word, not theirs. `what_failed(exc)` gives a short phrase for the
KIND of thing that failed. It never holds the class name, a path, or the exception's own text (which can hold a path, a key or a provider's words), so it is safe to show. The details stay
where they belong, in the server's log: a site that shows the phrase for a failure of the server's own work also logs the exception (`log.exception(...)`, or `log.warning("...(%s)", type(exc).__name__)`).
Where the message is about a file of the person's that cannot be parsed, it names the file and says what is wrong with it and nothing is logged; each such function is listed, with its reason, in
`NO_LOG_ALLOWED`. Guard tests (`tests/test_plain_failures.py`) fail on any message in the package that builds a class name from an exception, and on a function that shows a phrase and does neither.
"""

from __future__ import annotations

import socket
import ssl
import urllib.error

# The first row that matches wins, so a narrow family must come BEFORE the wide one it belongs to: FileNotFoundError, PermissionError and TimeoutError are OSErrors, a URLError is an OSError,
# and a UnicodeDecodeError is a ValueError. A test (test_each_family_of_failure_has_its_own_plain_phrase) fails when the order is wrong.
_PHRASES: tuple[tuple[tuple[type[BaseException], ...], str], ...] = (
    ((FileNotFoundError,), "a file was not found"),
    ((PermissionError,), "this computer refused access"),
    ((TimeoutError,), "it took too long"),
    ((ConnectionError, socket.gaierror, urllib.error.URLError, ssl.SSLError), "the network did not answer"),
    ((OSError,), "the computer could not finish a read or a write"),
    ((UnicodeDecodeError,), "the text is not valid UTF-8"),
    ((SyntaxError,), "the code could not be parsed"),  # not a ValueError: without its own row it would be "something unexpected happened"
    ((ValueError,), "the data is not in the expected form"),  # json.JSONDecodeError is a ValueError too
    ((MemoryError,), "it ran out of memory"),
    ((RecursionError,), "it is nested too deeply"),
)

UNEXPECTED = "something unexpected happened"


def what_failed(exc: BaseException) -> str:
    """A short phrase for the kind of thing that failed, for a person to read. Never a class name, a path or the exception's own text."""
    for classes, phrase in _PHRASES:
        if isinstance(exc, classes):
            return phrase
    return UNEXPECTED


def unexpected_error(exc: BaseException) -> str:
    """The first words of a failure nobody planned for: "Unexpected error." when the kind is not known, "Unexpected error: the network did not answer." when it is. A site adds its own next step after it."""
    phrase = what_failed(exc)
    return "Unexpected error." if phrase == UNEXPECTED else f"Unexpected error: {phrase}."
