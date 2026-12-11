"""The strict reader of `pnpm-workspace.yaml` (slice BR, docs/yarn-pnpm-workspaces.md).

pnpm takes the folders of a workspaces project from `packages:` in this file, and unlike `pnpm-lock.yaml` (which pnpm writes) it is written BY HAND: a list indented or not, entries quoted or not,
comments, and other settings beside it (`catalog`, `overrides`, `onlyBuiltDependencies`, ...). So the reader is tolerant of what people write and strict about what it acts on:

* only the `packages` list is read, and only its plain forms (a block list of plain or quoted entries, or a one-line `[...]`; a trailing `# comment` is allowed);
* every other key is SKIPPED, never evaluated: what a setting decides is already in the lockfile, and a `catalog:` request is refused where the packages are read (it is not a plain range);
* anything else (an anchor, an alias, a tag, a block scalar, an escape, a nested structure, a tab, a control or invisible character, a second `packages`, none at all) is refused by its line number.

A refusal never repeats a line of the file. The entries come back as the raw strings; `workspaces.read_patterns` judges them with the same rules as npm's list. YAML is a large language, so PyYAML is
not used: its loader would read things nothing here wants (anchors that expand without limit, tags, a duplicate key silently winning).
"""

from __future__ import annotations

import re

from .workspaces import WorkspaceRefused

MAX_BYTES = 200_000  # a real file is a few hundred bytes; a long `catalog` is the biggest thing it holds
MAX_LINE = 2_000
MAX_ENTRIES = 200  # entries in `packages` (`read_patterns` accepts 50; this only bounds what is built before it looks)
_NOT_PLAIN = re.compile("[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u206f\ufeff]")  # control, bidirectional and invisible characters (a newline is not in it)
_KEY = re.compile(r"""^(?:"([^"\\]*)"|'([^']*)'|([A-Za-z0-9_.@/-]+))[ ]*:(?:[ ]+(.*))?\Z""")
_SINGLE = re.compile(r"^'((?:[^']|'')*)'[ ]*(?:#.*)?\Z")
_DOUBLE = re.compile(r'^"([^"\\]*)"[ ]*(?:#.*)?\Z')
_NAME = "pnpm-workspace.yaml"


def _bad(number: int) -> WorkspaceRefused:
    return WorkspaceRefused([f"'{_NAME}' line {number} is a line this reader does not understand (only a plain list of folders under 'packages' is read)."])


def _scalar(text: str, number: int) -> str:
    """One entry, quoted or plain, with an optional comment after it. A quoted one is never decoded (an escape is refused); a plain one may not start with anything YAML would act on."""
    text = text.strip()
    if text.startswith("'"):
        found = _SINGLE.match(text)
        if not found:
            raise _bad(number)
        return found.group(1).replace("''", "'")
    if text.startswith('"'):
        found = _DOUBLE.match(text)
        if not found:
            raise _bad(number)
        return found.group(1)
    comment = text.find(" #")
    plain = (text[:comment] if comment != -1 else text).strip()
    if plain == "" or plain[0] in "&*!|>%@`{[,]}#?" or plain == "-" or plain.startswith("- ") or ": " in plain or plain.endswith(":") or plain[0] == ":":
        raise _bad(number)
    return plain


def _flow(text: str, number: int) -> list[str]:
    """`[a, 'b', "c"]` on one line (after the key): the entries, split on the commas that are outside quotes."""
    inner_start = text.index("[") + 1
    quote = ""
    pieces: list[str] = []
    start = inner_start
    end = -1
    index = inner_start
    while index < len(text):
        char = text[index]
        if quote:
            if char == quote:
                if quote == "'" and text[index + 1 : index + 2] == "'":
                    index += 1
                else:
                    quote = ""
        elif char in "'\"":
            quote = char
        elif char == ",":
            pieces.append(text[start:index])
            start = index + 1
        elif char == "]":
            end = index
            break
        elif char in "[{":
            raise _bad(number)
        index += 1
    if end == -1:
        raise _bad(number)
    last = text[start:end]
    after = text[end + 1 :].strip()
    if after and not after.startswith("#"):
        raise _bad(number)
    if last.strip() == "" and not pieces:
        return []
    pieces.append(last)
    return [_scalar(piece, number) for piece in pieces]


def read_packages(data: bytes) -> tuple[str, ...]:
    """The entries of `packages` in a `pnpm-workspace.yaml`, as written. Raises `WorkspaceRefused` in words."""
    if len(data) > MAX_BYTES:
        raise WorkspaceRefused([f"'{_NAME}' is larger than {MAX_BYTES:,} bytes."])
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise WorkspaceRefused([f"'{_NAME}' is not plain text."]) from None
    text = text.replace("\r\n", "\n")
    if text.startswith("\ufeff"):
        text = text[1:]  # how some editors save a file
    if _NOT_PLAIN.search(text):
        raise WorkspaceRefused([f"'{_NAME}' is not plain text (it holds control or invisible characters)."])
    entries: list[str] | None = None
    state = ""  # "packages" while the lines being read belong to the list, "other" while they belong to a key that is skipped
    for number, line in enumerate(text.split("\n"), 1):
        if len(line) > MAX_LINE:
            raise WorkspaceRefused([f"'{_NAME}' line {number} is longer than {MAX_LINE:,} characters."])
        body = line.lstrip(" ")
        if body == "" or body.startswith("#"):
            continue
        indent = len(line) - len(body)
        top_level = indent == 0 and not (body == "-" or body.startswith("- "))
        if top_level:
            if body == "---" or body.startswith("--- #"):
                continue
            found = _KEY.match(body.rstrip())
            if not found:
                raise _bad(number)
            key = found.group(1) if found.group(1) is not None else found.group(2) if found.group(2) is not None else found.group(3)
            rest = (found.group(4) or "").strip()
            if rest.startswith("#"):
                rest = ""
            if key != "packages":
                state = "other"
                continue
            if entries is not None:
                raise WorkspaceRefused([f"'{_NAME}' has 'packages' more than once."])
            if rest == "":
                entries, state = [], "packages"
            elif rest.startswith("["):
                entries, state = _flow(rest, number), "other"
            else:
                raise _bad(number)
            continue
        if state != "packages":
            continue  # a line that belongs to another key: skipped, never read
        if not (body.startswith("- ") and body[2:].strip()):
            raise _bad(number)
        assert entries is not None
        entries.append(_scalar(body[2:], number))
        if len(entries) > MAX_ENTRIES:
            raise WorkspaceRefused([f"'{_NAME}' lists more than {MAX_ENTRIES} entries under 'packages'."])
    if entries is None:
        raise WorkspaceRefused([f"'{_NAME}' has no 'packages' list (pnpm then takes every folder, which is not read)."])
    if len(entries) > MAX_ENTRIES:
        raise WorkspaceRefused([f"'{_NAME}' lists more than {MAX_ENTRIES} entries under 'packages'."])
    if not entries:
        raise WorkspaceRefused([f"'{_NAME}' lists no folder under 'packages'."])
    return tuple(entries)
