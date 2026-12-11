"""The strict reader of a Yarn 1 `yarn.lock` (slice BP, docs/yarn-pnpm.md).

The file is the project's, so nothing in it is trusted. Only the exact shapes Yarn 1 writes are accepted (a key line, a few scalar fields, two blocks of dependencies); every token is matched against
the same strict patterns an npm lockfile's are (`lock_convert.py`); a package that is not a plain registry package with an integrity hash is refused; and a refusal never repeats a line of the
file: it says a line number, or a package name that already matched the strict name pattern.

What comes out is a `Graph` (which version of what, with npm's spelling of its address and hash). `lock_convert.layout` turns it into npm's tree, and `deps.py` checks the result with the very checks
an npm lockfile gets. Yarn 2 and later (Berry) is refused: its checksum is of Yarn's own archive, not an npm integrity hash, so no npm lockfile can be made from it.

Workspaces (slice BR, docs/yarn-pnpm-workspaces.md): a yarn.lock lists registry packages only. A request that a workspace of that name answers is not in the file at all, so `read_yarn` decides as
Yarn 1 does, workspace first: a request `name@range` is a link to the workspace of that name when the workspace's exact version satisfies the range (`semver.satisfies`, which says "no" to anything it
does not understand), and otherwise a package that the file must list.

Known limits, all refusals in words: `resolutions` (the file already holds their outcome, but a pattern they rewrote is not found), git, file, link and URL packages, a registry other than npm's.
Whether a package has an install script is not in `yarn.lock`, so the count is not known (nothing runs it anyway: `npm ci --ignore-scripts`).
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from collections.abc import Mapping, Sequence
from typing import Any

from .lock_convert import (
    ALIAS,
    EXACT_VERSION,
    INTEGRITY,
    MAX_LINE,
    MAX_LINES,
    PACKAGE_NAME,
    PLAIN_RANGE,
    ConvertError,
    Edge,
    Graph,
    Importer,
    Member,
    Pkg,
    link_key,
)
from .semver import satisfies

MAX_PACKAGES = 20_000  # entries in a lockfile (deps.MAX_PACKAGES is the same number)
HEADER = "# yarn lockfile v1"
_NOT_PLAIN = re.compile("[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u206f\ufeff]")  # control, bidirectional and invisible characters (a newline is not in it)
_SPEC = r'(?:"[^"\\\n]{1,300}"|[^\s",:\\]{1,300})'
_KEY_LINE = re.compile(rf"^({_SPEC}(?:, {_SPEC})*):\Z")
_BLOCK = re.compile(r"^  ([A-Za-z]{1,30}):\Z")
_FIELD = re.compile(r"^  ([A-Za-z]{1,30})(?: (.{1,2000}))?\Z")
_DEP = re.compile(r'^    ("[^"\\]{1,300}"|[^\s"\\]{1,300}) ("[^"\\]{1,300}"|[^\s"\\]{1,300})\Z')
_QUOTED = re.compile(r'^"([^"\\]*)"\Z')
_RESOLVED = re.compile(r"^https://registry\.(?:yarnpkg\.com|npmjs\.org)/([^#?\s]+)(?:#([0-9a-f]{40}))?\Z")
_SCALARS = ("version", "resolved", "integrity")
_BLOCKS = ("dependencies", "optionalDependencies")


def _label(name: str) -> str:
    """A package name for a sentence: only a name that matched the strict pattern is ever shown."""
    return name if len(name) <= 220 and PACKAGE_NAME.match(name) else "a package"


def _unquote(text: str) -> str:
    found = _QUOTED.match(text)
    return found.group(1) if found else text


def _words(text: bytes) -> list[str]:
    """The file as lines: plain text only, Windows line endings read as Unix ones, and the bounds."""
    try:
        decoded = text.decode("utf-8")
    except UnicodeDecodeError:
        raise ConvertError("'yarn.lock' is not plain text.") from None
    decoded = decoded.replace("\r\n", "\n")
    if decoded.startswith("\ufeff"):
        decoded = decoded[1:]  # a byte-order mark at the very start is how some editors save a file; npm's own lockfile is read the same way
    if _NOT_PLAIN.search(decoded):
        raise ConvertError("'yarn.lock' is not plain text (it holds control or invisible characters).")
    lines = decoded.split("\n")
    if len(lines) > MAX_LINES:
        raise ConvertError(f"'yarn.lock' has more than {MAX_LINES:,} lines.")
    return lines


def _check_header(lines: list[str]) -> None:
    """Yarn 1's own first lines. A Yarn 2 or later file is told apart, so its refusal says why it cannot be used."""
    top = [line for line in lines if line.strip() != ""]
    leading: list[str] = []
    for line in top:
        if not line.startswith("#"):
            break
        leading.append(line)
    first_entry = next((line for line in top if not line.startswith("#")), "")
    if first_entry.startswith("__metadata:"):
        raise ConvertError(
            "'yarn.lock' was written by Yarn 2 or later. Its checksums are of Yarn's own archives, not npm's integrity hashes, so an npm lockfile cannot be made from it "
            "(only Yarn 1 lockfiles are supported)."
        )
    if HEADER not in leading:
        raise ConvertError("'yarn.lock' is not a Yarn 1 lockfile (it does not start with the '# yarn lockfile v1' line).")


@dataclass
class _Entry:
    line: int
    specs: list[tuple[str, str]]  # (name, range) of each key
    fields: dict[str, str]
    deps: dict[str, list[tuple[str, str]]]


def _bad(number: int) -> ConvertError:
    return ConvertError(f"'yarn.lock' line {number} is a line this reader does not understand (only the shapes Yarn 1 writes are read).")


def _scan(lines: list[str]) -> list[_Entry]:
    """The entries, by the strict line shapes. Blank lines and comments are skipped; anything else that is not one of the four shapes is refused by its line number."""
    entries: list[_Entry] = []
    current: _Entry | None = None
    block: str | None = None
    for number, line in enumerate(lines, 1):
        if len(line) > MAX_LINE:
            raise ConvertError(f"'yarn.lock' line {number} is longer than {MAX_LINE:,} characters.")
        if line == "" or line.startswith("#"):
            continue
        if line[0] != " ":
            found = _KEY_LINE.match(line)
            if not found:
                raise _bad(number)
            specs = [_split_spec(_unquote(part), number) for part in re.findall(_SPEC, found.group(1))]
            current = _Entry(number, specs, {}, {})
            entries.append(current)
            if len(entries) > MAX_PACKAGES:
                raise ConvertError(f"'yarn.lock' lists more than {MAX_PACKAGES:,} packages; the most is {MAX_PACKAGES:,}.")
            block = None
            continue
        if current is None:
            raise _bad(number)
        if line.startswith("    "):
            dep = _DEP.match(line)
            if block is None or not dep:
                raise _bad(number)
            current.deps[block].append((_unquote(dep.group(1)), _unquote(dep.group(2))))
            continue
        header = _BLOCK.match(line)
        if header:
            kind = header.group(1)
            if kind not in _BLOCKS or kind in current.deps:
                raise _bad(number)
            block = kind
            current.deps[kind] = []
            continue
        field = _FIELD.match(line)
        if not field or field.group(1) not in _SCALARS or field.group(2) is None or field.group(1) in current.fields:
            raise _bad(number)
        current.fields[field.group(1)] = _unquote(field.group(2))
        block = None
    return entries


def _split_spec(spec: str, number: int) -> tuple[str, str]:
    """`name@range` into its two parts, each checked. The range is a plain range, a tag, or `npm:real@range`: nothing that names another place to fetch from."""
    at = spec.find("@", 1)
    if at == -1:
        raise ConvertError(f"'yarn.lock' line {number} has a key without a version.")
    name, wanted = spec[:at], spec[at + 1 :]
    if not PACKAGE_NAME.match(name):
        raise ConvertError(f"'yarn.lock' line {number} has a key whose name is not a plain package name.")
    if not (PLAIN_RANGE.match(wanted) or ALIAS.match(wanted)):
        raise ConvertError(f"'yarn.lock' lists '{name}' by an address or in a form that is not a plain version range; only registry packages can be installed.")
    return name, wanted


def _real_name(name: str, wanted: str) -> str:
    """The registry's name of what a key asks for: the name itself, or the part after `npm:` for a package installed under another name."""
    if not wanted.startswith("npm:"):
        return name
    rest = wanted[4:]
    at = rest.find("@", 1)
    return rest if at == -1 else rest[:at]


def _address(real: str, version: str, resolved: str | None, integrity: str | None) -> tuple[str, str]:
    """(npm's spelling of the address, the integrity): the address must be the registry's standard one for this name and version, on the registry or its old Yarn mirror."""
    label = _label(real)
    if resolved is None:
        raise ConvertError(f"'{label}' has no address (resolved) in 'yarn.lock'.")
    found = _RESOLVED.match(resolved)
    if not found:
        raise ConvertError(f"'{label}' does not come from the public npm registry (only https://registry.npmjs.org, or Yarn's mirror of it, can be installed).")
    base = real.split("/")[-1]
    if found.group(1) != f"{real}/-/{base}-{version}.tgz":
        raise ConvertError(f"The address of '{label}' does not match its name and version, so it is not installed.")
    if integrity is not None:
        if not INTEGRITY.match(integrity):
            raise ConvertError(f"'{label}' has an integrity value that is not a sha hash.")
        hashed = integrity
    elif found.group(2):
        hashed = "sha1-" + base64.b64encode(bytes.fromhex(found.group(2))).decode("ascii")
    else:
        raise ConvertError(f"'{label}' has no integrity hash.")
    return f"https://registry.npmjs.org/{found.group(1)}", hashed


def _edges(owner: str, items: list[tuple[str, str]], table: dict[str, str]) -> list[Edge]:
    found: list[Edge] = []
    seen: set[str] = set()
    for name, wanted in items:
        if not PACKAGE_NAME.match(name):
            raise ConvertError(f"'{owner}' asks for a package whose name is not a plain package name.")
        if not (PLAIN_RANGE.match(wanted) or ALIAS.match(wanted)):
            raise ConvertError(f"'{owner}' asks for '{name}' by an address or in a form that is not a plain version range; only registry packages can be installed.")
        if name in seen:
            raise ConvertError(f"'{owner}' asks for '{name}' twice in 'yarn.lock'.")
        seen.add(name)
        key = table.get(f"{name}@{wanted}")
        if key is None:
            raise ConvertError(f"'{owner}' asks for '{name}', which 'yarn.lock' does not list. Run yarn install again to repair it.")
        found.append(Edge(name, key, wanted))
    return found


def _resolution_names(key: str) -> set[str]:
    """The package names a `resolutions` key of Yarn 1 mentions: `name`, `**/name`, `parent/name`, `parent/**/name`, `@scope/name` and `name@range` (a scope is kept with its name, a range is dropped). The names
    are compared exactly with the workspace packages' (a part of a longer name is not the name: `b` is not in `is-number`)."""
    found: set[str] = set()
    parts = key.split("/")
    index = 0
    while index < len(parts):
        part = parts[index]
        if part.startswith("@") and index + 1 < len(parts):
            part = f"{part}/{parts[index + 1]}"
            index += 1
        index += 1
        at = part.rfind("@")
        found.add(part[:at] if at > 0 else part)  # an `@` at the very start is a scope's, not a range's
    return found


def _requests(package: Mapping[str, Any], table: dict[str, str], siblings: Mapping[str, Member], root: bool) -> tuple[list[Edge], list[Edge]]:
    """What one package.json asks for, as edges: (dependencies and devDependencies, optionalDependencies). `peerDependencies` are not asked for: Yarn 1 does not install them. A request is a link to a
    workspace package when one of that name has a version that satisfies the range (Yarn picks the workspace first), else the package the file lists for it. The project's own is judged as it always
    was; a workspace package's is also held to the strict name and range patterns here, because this reader is handed the manifests and does not rely on its caller (`deps`) having checked them."""
    required: list[Edge] = []
    optional: list[Edge] = []
    for field, target in (("dependencies", required), ("devDependencies", required), ("optionalDependencies", optional)):
        asked = package.get(field)
        if not isinstance(asked, dict):
            continue
        for name, wanted in asked.items():
            named = isinstance(name, str) and isinstance(wanted, str)
            if not root and not (named and PACKAGE_NAME.match(name) and (PLAIN_RANGE.match(wanted) or ALIAS.match(wanted))):  # type: ignore[arg-type] - `named` says both are text
                raise ConvertError("A workspace package asks for a package by a name or a version that is not a plain one (only plain names with a plain version range are installed).")
            sibling = siblings.get(name) if named else None
            if sibling is not None and satisfies(sibling.version, wanted):
                target.append(Edge(name, link_key(sibling.path), wanted))
                continue
            key = table.get(f"{name}@{wanted}") if named else None
            if key is None:
                if root:
                    raise ConvertError(
                        f"package.json asks for '{_label(name) if isinstance(name, str) else 'a package'}' at a version that 'yarn.lock' does not list. Run yarn install again to repair it "
                        "(if package.json has 'resolutions', they are not applied here)."
                    )
                raise ConvertError(f"A workspace package asks for '{_label(name)}' at a version that 'yarn.lock' does not list. Run yarn install again to repair it.")
            target.append(Edge(name, key, wanted))
    return required, optional


def read_yarn(data: bytes, package: dict[str, Any], members: Sequence[Member] = ()) -> Graph:
    """The packages `data` (a `yarn.lock`) holds and what `package` (the project's parsed package.json) asks for, and what each of `members` (the project's workspace packages, slice BR) asks for.
    Raises `ConvertError` in words."""
    lines = _words(data)
    _check_header(lines)
    entries = _scan(lines)

    table: dict[str, str] = {}  # "name@range" -> the package's key ("real@version")
    prepared: dict[str, dict[str, Any]] = {}
    for item in entries:
        names = {_real_name(name, wanted) for name, wanted in item.specs}
        if len(names) != 1:
            raise ConvertError(f"'yarn.lock' line {item.line} has keys that name different packages under one entry.")
        real = names.pop()  # a plain package name: the key's own name was checked in `_split_spec`, and an alias's real name by the alias pattern
        version = item.fields.get("version")
        if version is None or not EXACT_VERSION.match(version):
            raise ConvertError(f"'{_label(real)}' has a version that is not an exact version.")
        resolved, integrity = _address(real, version, item.fields.get("resolved"), item.fields.get("integrity"))
        key = f"{real}@{version}"
        content = {"resolved": resolved, "integrity": integrity, "deps": item.deps.get("dependencies", []), "optional": item.deps.get("optionalDependencies", []), "name": real, "version": version}
        for name, wanted in item.specs:
            spec = f"{name}@{wanted}"
            if spec in table:
                raise ConvertError(f"'yarn.lock' line {item.line} is a key that is listed twice (an earlier entry has the same name and version range).")
            table[spec] = key
        if key in prepared:
            if {k: v for k, v in prepared[key].items() if k != "owner"} != content:
                raise ConvertError(f"'yarn.lock' has two entries for '{_label(real)}' {version} that disagree.")
        else:
            prepared[key] = {**content, "owner": real}

    packages: dict[str, Pkg] = {}
    for key, item in prepared.items():
        owner = item["owner"]
        required = _edges(owner, item["deps"], table)
        optional = _edges(owner, item["optional"], table)
        if {e.name for e in required} & {e.name for e in optional}:
            raise ConvertError(f"'{owner}' lists a package as both required and optional in 'yarn.lock'.")
        packages[key] = Pkg(item["name"], item["version"], item["resolved"], item["integrity"], tuple(required), tuple(optional))

    siblings: dict[str, Member] = {}
    for each in members:
        if each.name in siblings:
            raise ConvertError("Two workspace packages have the same name, so a request for one of them cannot be answered.")
        siblings[each.name] = each
    resolutions = package.get("resolutions")
    if siblings and isinstance(resolutions, dict) and any(isinstance(key, str) and _resolution_names(key) & siblings.keys() for key in resolutions):
        # shown with real Yarn 1.22.22 (tests/fixtures/lockfiles/yarn1-resolutions-sibling): a resolution is applied BEFORE a workspace is linked, so a request the workspace satisfies still got the registry's package
        # (`siblings and` above only saves the work for a project with no workspace packages: the answer would be the same without it, so no test can tell the two apart)
        raise ConvertError(
            "package.json has 'resolutions' that name a workspace package. Yarn applies a resolution before it links a workspace package, so 'yarn.lock' may hold a registry package where this reader "
            "would link the workspace, and the project is not installed."
        )
    root, root_optional = _requests(package, table, siblings, True)
    importers: list[Importer] = []
    for each in sorted(members, key=lambda m: m.path):
        required, optional = _requests(each.manifest, table, siblings, False)
        importers.append(Importer(each.path, each.name, tuple(required), tuple(optional)))
    return Graph(packages, tuple(root), tuple(root_optional), tuple(importers))
