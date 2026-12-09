"""What a person typed as a folder, judged as TEXT before the system is asked about it (slice BF, independent review; used by the task-file check and by the Repository page).

Windows reads a path that starts with two slashes as a share on ANOTHER machine, and the slashes may be of either kind: `\\host\\share`, `//host/share`, `/\\host\\share` and `\\/host\\share` all name one. Asking the
system about such a path (`resolve`, `is_dir`) contacts that machine, and on Windows that can send the person's sign-in to it. So the test is on the text, it ignores which slash is which, and it runs before any call
that touches the disk. The extended forms (`\\\\?\\C:\\...`, `\\\\.\\pipe\\...`) are not network paths, but they are not a folder a person types either: they are refused in their own words, never as "network".
"""

from __future__ import annotations

BACKSLASH = chr(92)


def _backslashes(text: str) -> str:
    return text.replace("/", BACKSLASH)


def is_device_path(text: str) -> bool:
    """A path that starts with two slashes and a question mark or a dot (the extended-length and device forms). `\\\\?\\UNC\\host\\share` is NOT one: it names another machine, see `is_network_path`."""
    t = _backslashes(text)
    return t.startswith((BACKSLASH * 2 + "?" + BACKSLASH, BACKSLASH * 2 + "." + BACKSLASH)) and not is_network_path(text)


def is_network_path(text: str) -> bool:
    """A path that names a share on another machine, in any mix of slashes, including the extended `UNC` form."""
    t = _backslashes(text)
    if t.upper().startswith(BACKSLASH * 2 + "?" + BACKSLASH + "UNC" + BACKSLASH):
        return True
    return t.startswith(BACKSLASH * 2) and not t.startswith((BACKSLASH * 2 + "?" + BACKSLASH, BACKSLASH * 2 + "." + BACKSLASH))


def unquoted(text: str) -> str:
    """The text with ONE matching pair of quotes taken off, as a person would (Windows' "Copy as path" puts the path in double quotes). A quote on one side only stays, and then the text is not a path."""
    t = text.strip()
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'":
        return t[1:-1].strip()
    return t
