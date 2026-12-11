"""The strict reader of a pnpm `pnpm-lock.yaml`, lockfile version 9.0 (pnpm 9 and 10) (slice BP, docs/yarn-pnpm.md).

Like `lock_yarn.py`, this reads a hostile file: only what pnpm writes is accepted, every token goes through the strict patterns an npm lockfile's go through, a package that is not a plain registry
package with an integrity hash is refused, and a refusal never repeats a line of the file.

YAML is a large language and PyYAML's loader would read things nothing here wants (anchors and aliases that expand without limit, tags, a duplicate key silently winning, a number where a version was
written). So this module does not use it. `_parse` reads the small subset pnpm's own writer produces, and refuses everything else with the line's number: block mappings and sequences indented by two
spaces, `key: value` lines, and one-line `{...}` and `[...]` collections of plain or quoted scalars. No anchor, alias, tag, block scalar, multi-line scalar, tab, or duplicate key. A quoted string
is never decoded (a backslash stays a backslash and fails the strict pattern of whatever field it was in).

pnpm's lockfile has no download address: a package is `name@version` plus an integrity hash, and the address is the registry's standard one. It is written that way, for the registry npm uses.
It does carry `os`, `cpu` and `libc` for packages that are for one system, which are kept so npm skips the others.

A project with workspaces (slice BR) has one importer per workspace package, written as `specifier: workspace:*` and `version: link:../b` for a sibling: the folders under `importers:` must be exactly
the project's workspace packages, and a link must be the plain relative path of one of them, to a package of that name, with a specifier npm can be told as a plain version range.

Refused, in words: any other lockfile version, importers that are not the project's workspace packages, patched dependencies, a package whose resolution is anything but an integrity hash, a package that pnpm names by
an `id`, `name` or `version` of its own (a non-registry one), and a lockfile that is out of step with package.json.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .lock_convert import EXACT_VERSION, INTEGRITY, MAX_LINES, PACKAGE_NAME, ConvertError, Edge, Graph, Importer, Member, Pkg, link_key
from .semver import satisfies, workspace_range

MAX_PACKAGES = 20_000
MAX_LINE = 4_000  # characters of one line (a long peer-dependency suffix makes a long key; real lines stay under about 1,500)
MAX_DEPTH = 12  # nesting of mappings and sequences (real files stay under 6)
VERSION = "9.0"
_NOT_PLAIN = re.compile("[\x00-\x09\x0b-\x1f\x7f-\x9f  ​-‏‪-‮⁠-⁤⁦-⁯﻿]")
_DOUBLE = re.compile(r'"(?:[^"\\\n]|\\.)*"')
_SINGLE = re.compile(r"'(?:[^'\n]|'')*'")
_PLAIN_KEY = re.compile(r"[A-Za-z0-9_.][^\s:'\"#]*")
_ITEM = re.compile(r"- (.+)\Z")
_TOKEN = re.compile(r"!?[A-Za-z0-9_.-]{1,40}\Z")  # one entry of an os, cpu or libc list
_SNAPSHOT = re.compile(r"^(" + r"(?:@[A-Za-z0-9_][A-Za-z0-9._~-]{0,213}/)?[A-Za-z0-9_][A-Za-z0-9._~-]{0,213}" + r")@([0-9][A-Za-z0-9.+-]{0,99})(\([A-Za-z0-9@/._~+()-]{1,3000}\))?\Z")
_PLAIN_VERSION_AT_START = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+")


@dataclass
class _Line:
    number: int
    indent: int
    text: str


def _bad(number: int) -> ConvertError:
    return ConvertError(f"'pnpm-lock.yaml' line {number} is a line this reader does not understand (only the shapes pnpm writes are read).")


def _balanced(suffix: str | None) -> bool:
    """The peer suffix of a key (`(react@18.2.0)(react-dom@18.2.0(react@18.2.0))`) is a run of bracketed groups: every `(` closed, nothing between two groups. One pattern for the whole run cannot do this
    without being able to cut `(a)(a)(a)...` in 2^n ways (it froze the server for minutes on 60 groups), so the pattern takes it as one piece and this loop pairs the brackets, in one pass."""
    depth = 0
    for char in suffix or "":
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                return False
        elif depth == 0:
            return False
    return depth == 0


def _match(key: str) -> re.Match[str] | None:
    found = _SNAPSHOT.match(key)
    return found if found and _balanced(found.group(3)) else None


def _lines(data: bytes) -> list[_Line]:
    try:
        decoded = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ConvertError("'pnpm-lock.yaml' is not plain text.") from None
    decoded = decoded.replace("\r\n", "\n")
    if decoded.startswith("\ufeff"):
        decoded = decoded[1:]  # a byte-order mark at the very start is how some editors save a file
    if _NOT_PLAIN.search(decoded):
        raise ConvertError("'pnpm-lock.yaml' is not plain text (it holds control or invisible characters).")
    raw = decoded.split("\n")
    if len(raw) > MAX_LINES:
        raise ConvertError(f"'pnpm-lock.yaml' has more than {MAX_LINES:,} lines.")
    found: list[_Line] = []
    for number, line in enumerate(raw, 1):
        if len(line) > MAX_LINE:
            raise ConvertError(f"'pnpm-lock.yaml' line {number} is longer than {MAX_LINE:,} characters.")
        body = line.lstrip(" ")
        if body == "" or body.startswith("#"):
            continue
        indent = len(line) - len(body)
        if indent % 2:
            raise _bad(number)
        found.append(_Line(number, indent, body))
    return found


# ---- scalars and one-line collections ---------------------------------------------------------------------------------------------------------


def _scalar(text: str, number: int) -> str:
    """One scalar, quoted or plain. A plain one may not start with a character that makes YAML do something else (an anchor, an alias, a tag, a block scalar, a directive, a collection), may not hold a
    comment, and may not hold `: ` (that would be a mapping on one line)."""
    if text.startswith("'"):
        if not _SINGLE.fullmatch(text):
            raise _bad(number)
        return text[1:-1].replace("''", "'")
    if text.startswith('"'):
        if not _DOUBLE.fullmatch(text):
            raise _bad(number)
        return text[1:-1]  # not decoded: see the module's words
    if text[0] in "&*!|>%@`{[,]}#" or " #" in text or ": " in text or text.endswith(":"):
        raise _bad(number)
    return text


def _split_flow(inner: str, number: int) -> list[str]:
    """The top-level pieces of `a, b: c, d` (a flow collection's inside): commas count only outside quotes and brackets."""
    pieces: list[str] = []
    depth = 0
    start = 0
    quote = ""
    i = 0
    while i < len(inner):
        char = inner[i]
        if quote:
            if char == quote:
                if quote == "'" and inner[i + 1 : i + 2] == "'":
                    i += 1
                else:
                    quote = ""
            elif char == "\\" and quote == '"':
                i += 1
        elif char in "'\"":
            quote = char
        elif char in "{[":
            depth += 1
        elif char in "}]":
            depth -= 1
            if depth < 0:
                raise _bad(number)
        elif char == "," and depth == 0:
            pieces.append(inner[start:i].strip())
            start = i + 1
        i += 1
    last = inner[start:].strip()  # an unclosed quote or bracket leaves a piece that `_scalar` or `_value` refuses
    if last or pieces:
        pieces.append(last)
    if any(piece == "" for piece in pieces):
        raise _bad(number)
    return pieces


def _split_key(text: str, number: int) -> tuple[str, str | None]:
    """`key: value` or `key:` into the key (quoted or plain) and the rest (None when there is none)."""
    if text[0] in "'\"":
        found = (_SINGLE if text[0] == "'" else _DOUBLE).match(text)
        if not found:
            raise _bad(number)
        key = _scalar(found.group(0), number)
        rest = text[found.end() :]
    else:
        found = _PLAIN_KEY.match(text)
        if not found:
            raise _bad(number)
        key, rest = found.group(0), text[found.end() :]
    if rest == ":":
        return key, None
    if rest.startswith(": ") and rest[2:].strip():
        return key, rest[2:].strip()
    raise _bad(number)


def _value(text: str, number: int, depth: int = 0) -> Any:
    """The value on a `key: value` line: a scalar, `{...}` or `[...]` (of scalars and, one level down, of those again)."""
    if depth > MAX_DEPTH:
        raise _bad(number)
    if text.startswith("{"):
        if not text.endswith("}"):
            raise _bad(number)
        found: dict[str, Any] = {}
        for piece in _split_flow(text[1:-1], number):
            key, rest = _split_key(piece, number)
            if rest is None or key in found:
                raise _bad(number)
            found[key] = _value(rest, number, depth + 1)
        return found
    if text.startswith("["):
        if not text.endswith("]"):
            raise _bad(number)
        return [_value(piece, number, depth + 1) for piece in _split_flow(text[1:-1], number)]
    return _scalar(text, number)


# ---- block structure --------------------------------------------------------------------------------------------------------------------------


def _parse(lines: list[_Line]) -> dict[str, Any]:
    """The whole document as nested dicts, lists and strings."""
    if not lines:
        return {}
    position = 0

    def block(indent: int, depth: int) -> Any:
        nonlocal position
        if depth > MAX_DEPTH:
            raise _bad(lines[position].number)
        first = lines[position]
        if _ITEM.match(first.text):
            items: list[Any] = []
            while position < len(lines) and lines[position].indent == indent:
                line = lines[position]
                found = _ITEM.match(line.text)
                if not found:
                    raise _bad(line.number)
                items.append(_scalar(found.group(1), line.number))
                position += 1
            return items
        mapping: dict[str, Any] = {}
        while position < len(lines) and lines[position].indent == indent:
            line = lines[position]
            key, rest = _split_key(line.text, line.number)  # a `- item` line is not a key: `_split_key` refuses it
            if key in mapping:
                raise _bad(line.number)
            position += 1
            if rest is not None:
                mapping[key] = _value(rest, line.number)
            elif position < len(lines) and lines[position].indent == indent + 2:
                mapping[key] = block(indent + 2, depth + 1)
            else:
                raise _bad(line.number)  # a key with nothing under it (YAML's null) is not something pnpm writes
        return mapping

    result = block(0, 1)
    if position != len(lines) or not isinstance(result, dict):
        raise _bad(lines[min(position, len(lines) - 1)].number)
    return result


# ---- the lockfile -----------------------------------------------------------------------------------------------------------------------------


def _label(name: object) -> str:
    return name if isinstance(name, str) and len(name) <= 220 and PACKAGE_NAME.match(name) else "a package"


def _snapshot_key(folder: str, version: object) -> tuple[str, str, str]:
    """(snapshot key, the registry name, the exact version) for what a dependency says: `1.2.3` or `1.2.3(peer@1.0.0)` under its own name, or `real@1.2.3` for a package under another name."""
    if not isinstance(version, str):
        raise ConvertError(f"'pnpm-lock.yaml' gives '{_label(folder)}' a version that is not text.")
    key = version if not _PLAIN_VERSION_AT_START.match(version) else f"{folder}@{version}"
    found = _match(key)
    if not found:
        raise ConvertError(f"'pnpm-lock.yaml' gives '{_label(folder)}' a version that is not a registry version (a link, a folder, a repository or an address cannot be installed).")
    name, exact = found.group(1), found.group(2)
    if not EXACT_VERSION.match(exact):
        raise ConvertError(f"'pnpm-lock.yaml' gives '{_label(folder)}' a version that is not an exact version.")
    return key, name, exact


def _dependency_map(value: Any, owner: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise ConvertError(f"'pnpm-lock.yaml': the dependencies of '{owner}' are not a list of names and versions.")
    found: dict[str, str] = {}
    for name, version in value.items():
        if not PACKAGE_NAME.match(name):
            raise ConvertError(f"'pnpm-lock.yaml': '{owner}' asks for a package whose name is not a plain package name.")
        if not isinstance(version, str):
            raise ConvertError(f"'pnpm-lock.yaml' gives '{_label(name)}' a version that is not text.")
        found[name] = version
    return found


def _platform(entry: dict[str, Any], field: str, owner: str) -> tuple[str, ...]:
    value = entry.get(field)
    if value is None:
        return ()
    if not isinstance(value, list) or len(value) > 20 or not all(isinstance(item, str) and _TOKEN.match(item) for item in value):
        raise ConvertError(f"'pnpm-lock.yaml': '{owner}' has a '{field}' list that is not a plain list of names.")
    return tuple(value)


def _link_target(folder: str, version: str, by_path: Mapping[str, Member]) -> Member | None:
    """The workspace package that `link:../b`, written by pnpm in the importer at `folder`, goes to; None when it is not exactly the path pnpm writes for one of them, which is the SHORTEST relative
    path (a way round, a trailing slash, an absolute path and a folder that is no workspace package are all refused: only the one spelling is ever written)."""
    relative = version[len("link:") :]
    where = posixpath.normpath(posixpath.join(folder, relative))
    found = by_path.get(where)
    return found if found is not None and posixpath.relpath(where, folder) == relative else None


def _written_for_npm(wanted: str, member: Member) -> str | None:
    """What npm is told a request for a sibling asked for: `workspace:*` is the sibling's exact version, `workspace:^` and `workspace:~` the sign and the version, `workspace:<range>` the range (only when
    the sibling is in it); a plain range is itself (pnpm links it when the sibling satisfies it, and npm links it only when the sibling does). None for anything else (an alias, a path, a tag)."""
    if wanted.startswith("workspace:"):
        return workspace_range(wanted, member.version)
    return wanted if satisfies(member.version, wanted) else None


def _requests(
    entry: Any, package: Mapping[str, Any], folder: str, root: bool, pkgs: Mapping[str, Pkg], by_path: Mapping[str, Member]
) -> tuple[list[Edge], list[Edge]]:
    """What one importer of the file (the project's, or a workspace package's) says it asks for, held against what its own package.json asks for: (dependencies and devDependencies, optionalDependencies)."""
    who = "the project" if root else "a workspace package"
    if not isinstance(entry, dict):
        raise ConvertError(f"'pnpm-lock.yaml' has an importer for {who} that is not a mapping.")
    if "dependenciesMeta" in entry:
        raise ConvertError(f"'pnpm-lock.yaml' has 'dependenciesMeta' for {who} (injected packages), which is not supported.")
    required: list[Edge] = []
    optional: list[Edge] = []
    for field, target in (("dependencies", required), ("devDependencies", required), ("optionalDependencies", optional)):
        locked = entry.get(field, {})
        if not isinstance(locked, dict):
            raise ConvertError(f"'pnpm-lock.yaml': {who}'s '{field}' are not a list of names.")
        asked = package.get(field)
        asked = asked if isinstance(asked, dict) else {}
        if set(locked) != set(asked):
            raise ConvertError(f"'pnpm-lock.yaml' is out of step with package.json (the '{field}' differ). Run pnpm install again to repair it.")
        for name in sorted(locked):
            item = locked[name]
            if not isinstance(item, dict) or set(item) != {"specifier", "version"}:
                raise ConvertError(f"'pnpm-lock.yaml' has an entry for '{_label(name)}' that is not a specifier and a version.")
            wanted = asked[name]
            if item["specifier"] != wanted:
                raise ConvertError(f"'pnpm-lock.yaml' is out of step with package.json ('{_label(name)}' is asked for at a different version). Run pnpm install again to repair it.")
            version = item["version"]
            if by_path and isinstance(version, str) and version.startswith("link:"):  # a project with no workspace packages keeps its old refusal (a link is not a registry version)
                sibling = _link_target(folder, version, by_path)
                if sibling is None:
                    raise ConvertError(
                        f"'pnpm-lock.yaml' links '{_label(name)}' to a place that is not the plain relative folder of one of the project's workspace packages (a link to anywhere else cannot be installed)."
                    )
                if sibling.name != name:
                    raise ConvertError(f"'pnpm-lock.yaml' links '{_label(name)}' to a workspace package under a name that is not its own.")
                written = _written_for_npm(wanted, sibling) if isinstance(wanted, str) else None
                if written is None:
                    raise ConvertError(
                        f"'{_label(name)}' is a workspace package here, but package.json's request for it cannot be written as a plain version range that the workspace package satisfies, "
                        "so npm would not link it."
                    )
                target.append(Edge(name, link_key(sibling.path), written))
                continue
            if isinstance(wanted, str) and wanted.startswith("workspace:"):
                raise ConvertError(f"package.json asks for '{_label(name)}' as a workspace package, but 'pnpm-lock.yaml' resolves it from the registry. Run pnpm install again to repair it.")
            key, real, exact = _snapshot_key(name, version)
            if key not in pkgs:
                raise ConvertError(f"package.json asks for '{_label(name)}', which 'pnpm-lock.yaml' does not list. Run pnpm install again to repair it.")
            target.append(Edge(name, key, wanted))
    return required, optional


def read_pnpm(data: bytes, package: Mapping[str, Any], members: Sequence[Member] = ()) -> Graph:
    """The packages `data` (a `pnpm-lock.yaml` of version 9.0) holds, what `package` (the project's parsed package.json) asks for and what each of `members` (the project's workspace packages, slice BR)
    asks for. Raises `ConvertError` in words."""
    document = _parse(_lines(data))
    version = document.get("lockfileVersion")
    if version != VERSION:
        raise ConvertError(
            f"'pnpm-lock.yaml' is not lockfile version {VERSION} (written by pnpm 9 and 10). Only that version can be read; run a current pnpm install to write one."
        )
    if "patchedDependencies" in document:
        raise ConvertError("'pnpm-lock.yaml' lists patched dependencies; the patches would not be applied, so it is not installed.")
    importers = document.get("importers")
    if not isinstance(importers, dict) or "." not in importers:
        raise ConvertError("'pnpm-lock.yaml' has no importer for the project itself.")
    by_path: dict[str, Member] = {}
    for each in members:
        if each.path in by_path or each.path == ".":
            raise ConvertError("Two workspace packages are in one folder, or one is the project itself.")
        by_path[each.path] = each
    if set(importers) != {"."} | set(by_path):
        raise ConvertError(
            "'pnpm-lock.yaml' has projects that are not the workspace packages of this project (it must have one for each of them and no other). Run pnpm install again to repair it."
        )
    packages_meta = document.get("packages", {})
    snapshots = document.get("snapshots", {})
    if not isinstance(packages_meta, dict) or not isinstance(snapshots, dict):
        raise ConvertError("'pnpm-lock.yaml' has 'packages' or 'snapshots' that is not a list.")
    if len(snapshots) > MAX_PACKAGES or len(packages_meta) > MAX_PACKAGES:
        raise ConvertError(f"'pnpm-lock.yaml' lists more than {MAX_PACKAGES:,} packages; the most is {MAX_PACKAGES:,}.")

    pkgs: dict[str, Pkg] = {}
    parsed: dict[str, tuple[str, str]] = {}
    for key in snapshots:
        found = _match(key)
        if not found:
            raise ConvertError("'pnpm-lock.yaml' lists a package that is not a registry package (a link, a folder, a repository or an address cannot be installed).")
        if not EXACT_VERSION.match(found.group(2)):
            raise ConvertError(f"'pnpm-lock.yaml' lists '{_label(found.group(1))}' with a version that is not an exact version.")
        parsed[key] = (found.group(1), found.group(2))

    for key, (name, exact) in parsed.items():
        snapshot = snapshots[key]
        if not isinstance(snapshot, dict):
            raise ConvertError(f"'pnpm-lock.yaml': the entry for '{_label(name)}' is not a mapping.")
        meta = packages_meta.get(f"{name}@{exact}")
        if not isinstance(meta, dict):
            raise ConvertError(f"'pnpm-lock.yaml' has no description (integrity hash) of '{_label(name)}' {exact}.")
        for refused in ("id", "patched"):
            if refused in snapshot:
                raise ConvertError(f"'pnpm-lock.yaml' marks '{_label(name)}' as '{refused}', which means it is not a plain registry package.")
        for refused in ("name", "version"):
            if refused in meta:
                raise ConvertError(f"'pnpm-lock.yaml' describes '{_label(name)}' with a '{refused}' of its own, which means it is not a plain registry package.")
        resolution = meta.get("resolution")
        if not isinstance(resolution, dict) or set(resolution) != {"integrity"}:
            raise ConvertError(f"'{_label(name)}' does not come from the public npm registry (its resolution is not just an integrity hash).")
        integrity = resolution["integrity"]
        if not isinstance(integrity, str) or not INTEGRITY.match(integrity):
            raise ConvertError(f"'{_label(name)}' has an integrity value that is not a sha hash.")
        edges: dict[str, list[Edge]] = {}
        for field in ("dependencies", "optionalDependencies"):
            built: list[Edge] = []
            if field in snapshot:
                for folder, wanted in _dependency_map(snapshot[field], name).items():
                    target, real, exact_dep = _snapshot_key(folder, wanted)
                    if target not in parsed:
                        raise ConvertError(f"'{_label(name)}' asks for '{_label(folder)}', which 'pnpm-lock.yaml' does not list. Run pnpm install again to repair it.")
                    built.append(Edge(folder, target, exact_dep if real == folder else f"npm:{real}@{exact_dep}"))
            edges[field] = built
        if {e.name for e in edges["dependencies"]} & {e.name for e in edges["optionalDependencies"]}:
            raise ConvertError(f"'{_label(name)}' is listed as both required and optional in 'pnpm-lock.yaml'.")
        base = name.split("/")[-1]
        pkgs[key] = Pkg(
            name, exact, f"https://registry.npmjs.org/{name}/-/{base}-{exact}.tgz", integrity,
            tuple(edges["dependencies"]), tuple(edges["optionalDependencies"]),
            _platform(meta, "os", name), _platform(meta, "cpu", name), _platform(meta, "libc", name),
            meta.get("requiresBuild") == "true",
        )

    root, root_optional = _requests(importers["."], package, ".", True, pkgs, by_path)
    found: list[Importer] = []
    for each in sorted(members, key=lambda m: m.path):
        required, optional = _requests(importers[each.path], each.manifest, each.path, False, pkgs, by_path)
        found.append(Importer(each.path, each.name, tuple(required), tuple(optional)))
    return Graph(pkgs, tuple(root), tuple(root_optional), tuple(found))
