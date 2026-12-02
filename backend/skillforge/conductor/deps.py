"""The strict readers of what a check may install (slice AV, docs/install-packages.md).

A check can install a project's packages so its tests can run. Everything these readers accept is sent to a public registry by a container that has a network, so they accept very little:
no setup code runs at install (Python wheels only, npm with `--ignore-scripts`; those two flags are the install container's, not decided here), only public registries, and none of the project's
own pip or npm settings. This module is the HOST side of that: it reads the project's files and either returns a small, canonical, checked form of them or refuses in words. What it returns is
what the install container is given. It never hands over the project's own bytes: a requirements file is written again from the parts that were understood, and an npm lockfile is written again
from the parsed JSON (so a duplicate key or an odd spelling that two parsers read differently cannot reach npm).

Refusals name a file and a line and use fixed words; the only project text they ever show is a token that already matched a strict pattern (a package name, an option's name), never a line, so a
hostile file cannot put terminal escapes or a lookalike sentence on the page.

Python: `read_python` reads every top-level `requirements*.txt` in the chosen folder (and the files they include with `-r`, inside the folder, at most three levels deep).
Node: `read_node` reads `package.json` and `package-lock.json` (lockfile version 2 or 3) and checks that every package is a registry package with an integrity hash.
`edits_dependencies` names the files of a proposed change that would change what is installed.
"""

from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass
from itertools import islice
from pathlib import Path, PurePosixPath
from typing import Any, Iterable
from urllib.parse import unquote

from .actions import Refused, check_inside, plain_relative

REQ_FILE_MAX = 200_000  # bytes of one requirements file
PACKAGE_JSON_MAX = 1_000_000  # bytes of package.json
LOCK_MAX = 12_000_000  # bytes of package-lock.json
MAX_LINE = 1_000  # characters of one requirement, after continuation lines are joined
MAX_REQUIREMENTS = 2_000  # distinct requirements in all
MAX_REQ_FILES = 20  # requirements files read in all, counting a file once for every time it is included
MAX_INCLUDE_DEPTH = 3  # `-r` inside `-r` inside `-r` inside a top-level file
MAX_PACKAGES = 20_000  # packages in a lockfile
MAX_JSON_DEPTH = 64  # nesting of containers in package.json or package-lock.json (real files stay under about 10)
MAX_REASONS = 10  # reasons kept in a refusal; the rest are counted

# ---- the refusal ------------------------------------------------------------------------------------------------------------------------------


class DepsRefused(Exception):
    """The files cannot be installed as they are. `reasons` is what to tell the person: at most ten, then a line counting the rest."""

    def __init__(self, reasons: Iterable[str]) -> None:
        items = [str(reason) for reason in reasons] or ["These files cannot be installed."]
        if len(items) > MAX_REASONS:
            items = items[:MAX_REASONS] + [f"and {len(items) - MAX_REASONS} more problems"]
        super().__init__("; ".join(items))
        self.reasons: tuple[str, ...] = tuple(items)


class _Bad(Exception):
    """One line (or entry) that is not allowed; the message is fixed words."""


# ---- reading a file from the person's own folder ----------------------------------------------------------------------------------------------


def _folder(root: Path, folder: str) -> str:
    """The chosen folder in one plain form ("" is the project folder itself). A path that leaves the folder, goes through a link or is not plain is refused."""
    try:
        clean = plain_relative(folder, folder=True)
        check_inside(root, clean)
    except Refused as exc:
        raise DepsRefused([str(exc)]) from None
    return clean


def _read(root: Path, rel: str, limit: int, hint: str = "") -> bytes:
    """The bytes of one file inside the folder: not a link, not a folder, not a second name for a file elsewhere (a hard link), and no larger than `limit` (checked before it is read)."""
    clean = plain_relative(rel)
    path = check_inside(root, clean)
    if not os.path.lexists(path):
        raise Refused(f"'{clean}' does not exist.{hint}", policy=False)
    try:
        info = os.stat(path)
        if not stat.S_ISREG(info.st_mode):
            raise Refused(f"'{clean}' is not a file.", policy=False)
        if info.st_nlink > 1:
            raise Refused(f"'{clean}' has more than one name on disk (a hard link), so it may be a file from outside the folder and is not read.")
        if info.st_size > limit:
            raise Refused(f"'{clean}' is too large ({info.st_size:,} bytes; the most is {limit:,}).", policy=False)
        with open(path, "rb") as handle:
            data = handle.read(limit + 1)
    except OSError as exc:
        raise Refused(f"'{clean}' could not be read.", policy=False) from exc
    if len(data) > limit:  # it grew while it was being read
        raise Refused(f"'{clean}' is too large (the most is {limit:,} bytes).", policy=False)
    return data


# ---- Python: requirements files ---------------------------------------------------------------------------------------------------------------

_REQ_FILE = re.compile(r"(?i)^requirements[A-Za-z0-9_.-]{0,60}\.txt\Z")
_COMMENT = re.compile(r"(?:^|\s)#.*\Z")  # pip's own rule: a # that starts the line or follows a space
_NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}"
_REQUIREMENT = re.compile(rf"^({_NAME})\s*(?:\[([^\]]*)\])?\s*(.*)\Z")
_NAME_ONLY = re.compile(rf"^{_NAME}\Z")
_CLAUSE = re.compile(r"^(==|!=|<=|>=|~=|<|>) ?([A-Za-z0-9][A-Za-z0-9._*+!-]{0,49})\Z")  # `===` (any string) is not here on purpose
_MARKER = re.compile(r"^[A-Za-z0-9 ._'\"()<>=!~,*+-]{1,200}\Z")
_HASH = re.compile(r"^--hash=sha256:([0-9A-Fa-f]{64})\Z")
_INCLUDE = re.compile(r"^(?:-r|--requirement)(?: |=)(\S.*)\Z")
_SEGMENT = r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}"
_INCLUDE_PATH = re.compile(rf"^{_SEGMENT}(?:/{_SEGMENT}){{0,9}}\Z")
_OPTION = re.compile(r"-{1,2}[A-Za-z][A-Za-z0-9-]{0,30}")


@dataclass(frozen=True)
class PythonDeps:
    """What the requirements files ask for, in one spelling: `text` is one requirement per line, sorted, names in their canonical form and no comments; `packages` counts the lines;
    `floating` is true when any line is not fixed by an exact version or hashes (so what it installs changes over time); `has_pytest` when pytest is among the names; `files` the files read."""

    text: str
    packages: int
    floating: bool
    has_pytest: bool
    files: tuple[str, ...]


@dataclass(frozen=True)
class _Req:
    line: str
    name: str
    exact: str  # the version, when the requirement is `==` one version with no wildcard
    marker: bool
    hashed: bool


def _logical_lines(text: str) -> list[tuple[int, str]]:
    """The lines as pip reads them: any line ending, a trailing backslash joins the next line (except on a comment line). The number is the physical line the logical line starts on."""
    physical = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines: list[tuple[int, str]] = []
    i = 0
    while i < len(physical):
        start, line = i + 1, physical[i]
        while line.endswith("\\") and not line.lstrip().startswith("#") and i + 1 < len(physical):
            i += 1
            line = line[:-1] + " " + physical[i]
        if line.endswith("\\"):  # a continuation with nothing after it
            line = line[:-1]
        lines.append((start, line))
        i += 1
    return lines


def _canonical_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _option_name(text: str) -> str:
    found = _OPTION.match(text)
    return found.group(0) if found else "given"


def _parse_requirement(text: str) -> _Req:
    """One requirement line (comments gone, white space collapsed) as `name[extras]limits ; marker --hash=...`, or a refusal in fixed words."""
    head, separator, tail = text.partition(" --")
    hashes: list[str] = []
    if separator:
        for token in ("--" + tail).split(" "):
            found = _HASH.match(token)
            if not found:
                raise _Bad(f"the option {_option_name(token)} after a requirement is not allowed (only --hash=sha256:<64 hex digits>)")
            hashes.append(found.group(1).lower())
    requirement, semicolon, marker = head.partition(";")
    marker = marker.strip()
    if semicolon and not _MARKER.match(marker):
        raise _Bad("the environment marker after ';' is empty or holds characters that are not allowed")
    found = _REQUIREMENT.match(requirement.strip())
    if not found:
        if "://" in text or "@" in text or text.startswith(("git+", "svn+", "hg+", "bzr+", "file:")):
            raise _Bad("a package from an address or a path is not allowed (public registries only)")
        raise _Bad("this is not a plain requirement (a package name, optional extras, version limits and an environment marker)")
    name, extras_text, rest = found.group(1), found.group(2), found.group(3).strip()
    extras = ""
    if extras_text is not None:
        names = [part.strip() for part in extras_text.split(",")]
        if not names or not all(_NAME_ONLY.match(part) for part in names):
            raise _Bad("the extras in [ ] must be package-style names separated by commas")
        extras = "[" + ",".join(sorted({_canonical_name(part) for part in names})) + "]"
    clauses: list[tuple[str, str]] = []
    if rest:
        for piece in rest.split(","):
            clause = _CLAUSE.match(piece.strip())
            if not clause:
                raise _Bad("the version limits must be comma-separated pieces like >=1.2 or ==2.0 (=== and other forms are not allowed)")
            clauses.append((clause.group(1), clause.group(2)))
    exact = clauses[0][1] if len(clauses) == 1 and clauses[0][0] == "==" and "*" not in clauses[0][1] else ""
    canonical = _canonical_name(name) + extras + ",".join(op + version for op, version in clauses)
    if marker:
        canonical += " ; " + " ".join(marker.split())
    for digest in sorted(set(hashes)):
        canonical += f" --hash=sha256:{digest}"
    return _Req(canonical, _canonical_name(name), exact, bool(marker), bool(hashes))


class _PythonReader:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.problems: list[str] = []
        self.entries: dict[str, _Req] = {}
        self.files: set[str] = set()
        self.reads = 0

    def load(self, rel: str, depth: int, stack: tuple[str, ...], where: str) -> None:
        prefix = f"{where}: " if where else ""
        self.reads += 1
        if self.reads > MAX_REQ_FILES:
            if self.reads == MAX_REQ_FILES + 1:
                self.problems.append(f"{prefix}more than {MAX_REQ_FILES} requirements files would be read (counting the files they include)")
            return
        try:
            text = _read(self.root, rel, REQ_FILE_MAX).decode("utf-8-sig")
        except Refused as exc:
            self.problems.append(prefix + str(exc))
            return
        except UnicodeDecodeError:
            self.problems.append(f"{prefix}'{rel}' is not UTF-8 text.")
            return
        self.files.add(rel)
        for number, raw in _logical_lines(text):
            try:
                self._line(rel, number, raw, depth, stack)
            except _Bad as exc:
                self.problems.append(f"{rel} line {number}: {exc}")

    def _line(self, rel: str, number: int, raw: str, depth: int, stack: tuple[str, ...]) -> None:
        if len(raw) > MAX_LINE:
            raise _Bad(f"the line is longer than {MAX_LINE} characters")
        text = _COMMENT.sub("", raw)
        if any(not (char.isprintable() or char == "\t") for char in text):
            raise _Bad("the line holds a control or invisible character")
        text = " ".join(text.split())
        if not text:
            return
        if text.startswith("-"):
            found = _INCLUDE.match(text)
            if not found:
                raise _Bad(f"the option {_option_name(text)} is not allowed (only -r, to include another file inside the folder)")
            self._include(rel, number, found.group(1), depth, stack)
            return
        requirement = _parse_requirement(text)
        self.entries[requirement.line] = requirement

    def _include(self, rel: str, number: int, given: str, depth: int, stack: tuple[str, ...]) -> None:
        path = given.replace("\\", "/")
        if not _INCLUDE_PATH.match(path):
            raise _Bad("an included file must be a plain relative path inside the folder (letters, digits, . _ - and /)")
        target = (PurePosixPath(rel).parent / path).as_posix()
        if target.lower() in {item.lower() for item in stack}:
            raise _Bad("a file includes itself, directly or through other files")
        if depth + 1 > MAX_INCLUDE_DEPTH:
            raise _Bad(f"files are included more than {MAX_INCLUDE_DEPTH} levels deep")
        self.load(target, depth + 1, stack + (target,), f"{rel} line {number}")


def read_python(root: Path, folder: str = "") -> PythonDeps:
    """Every top-level `requirements*.txt` of `folder` (and what they include), merged into one canonical text; or a refusal that says what is wrong and where."""
    root = Path(root)
    base = _folder(root, folder)
    try:
        listing = islice((entry.name for entry in os.scandir(check_inside(root, base)) if _REQ_FILE.match(entry.name)), MAX_REQ_FILES + 1)
        names = sorted(listing)
    except OSError:
        names = []
    if not names:
        raise DepsRefused(["There is no requirements*.txt file in the chosen folder."])
    if len(names) > MAX_REQ_FILES:
        raise DepsRefused([f"There are more than {MAX_REQ_FILES} requirements files in the chosen folder."])
    reader = _PythonReader(root)
    for name in names:
        rel = f"{base}/{name}" if base else name
        reader.load(rel, 0, (rel,), "")
    if len(reader.entries) > MAX_REQUIREMENTS:
        reader.problems.append(f"The files list more than {MAX_REQUIREMENTS:,} requirements.")
    elif not reader.entries and not reader.problems:
        reader.problems.append("The requirements files list no packages.")
    pins: dict[str, set[str]] = {}
    for requirement in reader.entries.values():
        if requirement.exact and not requirement.marker:
            pins.setdefault(requirement.name, set()).add(requirement.exact)
    for name in sorted(pins):
        if len(pins[name]) > 1:
            reader.problems.append(f"two different versions of {name} are pinned ({' and '.join(sorted(pins[name]))})")
    if reader.problems:
        raise DepsRefused(reader.problems)
    entries = [reader.entries[line] for line in sorted(reader.entries)]
    return PythonDeps(
        text="".join(item.line + "\n" for item in entries),
        packages=len(entries),
        floating=any(not item.hashed and not item.exact for item in entries),
        has_pytest=any(item.name == "pytest" for item in entries),
        files=tuple(sorted(reader.files)),
    )


# ---- Node: package.json and package-lock.json -------------------------------------------------------------------------------------------------

_PACKAGE = r"(?:@[A-Za-z0-9_][A-Za-z0-9._~-]{0,213}/)?[A-Za-z0-9_][A-Za-z0-9._~-]{0,213}"
_LOCK_KEY = re.compile(rf"^node_modules/{_PACKAGE}(?:/node_modules/{_PACKAGE})*\Z")
_REGISTRY_URL = re.compile(r"(?i)^https://registry\.npmjs\.org/([A-Za-z0-9._~%@+/-]+)(?:#[0-9a-f]{40})?\Z")
_INTEGRITY = re.compile(r"^sha(?:1|256|384|512)-[A-Za-z0-9+/]{20,130}={0,2}\Z")
_LOCK_TOP = ("name", "version", "lockfileVersion", "requires", "packages")  # the legacy `dependencies` section of a v2 lockfile is not shipped: npm reads `packages`


@dataclass(frozen=True)
class NodeDeps:
    """The two files npm needs, each written again from the parsed JSON (compact, only what was checked); `packages` counts the lockfile's packages (not the project's own entry);
    `install_scripts` how many of them have an install script (which is NOT run: `npm ci --ignore-scripts`); `files` the files read."""

    package_json: bytes
    lock: bytes
    packages: int
    install_scripts: int
    files: tuple[str, ...]


def _too_deep(value: Any, limit: int = MAX_JSON_DEPTH) -> bool:
    """Whether containers nest deeper than `limit`. Walks with a list, not by calling itself, so a deeply nested file cannot exhaust the stack."""
    stack: list[tuple[Any, int]] = [(value, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > limit:
            return True
        children = node.values() if isinstance(node, dict) else node
        stack.extend((child, depth + 1) for child in children if isinstance(child, (dict, list)))
    return False


def _no_constant(name: str) -> Any:
    raise ValueError(name)  # NaN and Infinity are not JSON


def _parse_json(data: bytes, rel: str) -> Any:
    try:
        value = json.loads(data.decode("utf-8-sig"), parse_constant=_no_constant)
    except RecursionError:
        raise Refused(f"'{rel}' is nested too deeply to read.", policy=False) from None
    except ValueError:
        raise Refused(f"'{rel}' is not valid JSON text.", policy=False) from None
    if isinstance(value, (dict, list)) and _too_deep(value):
        raise Refused(f"'{rel}' is nested too deeply to read.", policy=False)
    return value


def _dump(value: Any) -> bytes:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def _registry_url(value: Any) -> bool:
    """Exactly `https://registry.npmjs.org/<plain path>`: the host is matched as a whole (no port, no user, nothing after it but a slash) and the path may not climb or be empty."""
    if not isinstance(value, str) or len(value) > 2_000:
        return False
    found = _REGISTRY_URL.match(value)
    if not found:
        return False
    return all(segment and unquote(segment) not in (".", "..") for segment in found.group(1).split("/"))


def _label(key: str) -> str:
    return key if len(key) <= 300 and _LOCK_KEY.match(key) else "a package with an unusual path"


def _check_lock(lock: Any, problems: list[str]) -> tuple[int, int]:
    """Check the lockfile; add one problem per fault; return (packages, packages with an install script)."""
    if not isinstance(lock, dict):
        problems.append("'package-lock.json' is not a lockfile (it is not a JSON object).")
        return 0, 0
    version = lock.get("lockfileVersion")
    if type(version) is not int or version not in (2, 3):
        shown = f"lockfile version {version}" if type(version) is int else "an unknown lockfile version"
        problems.append(f"'package-lock.json' is {shown}; only versions 2 and 3 can be installed (npm install with a recent npm writes one).")
    packages = lock.get("packages")
    if not isinstance(packages, dict):
        problems.append("'package-lock.json' lists no packages (it needs a 'packages' object).")
        return 0, 0
    own = packages.get("")
    if own is not None and (not isinstance(own, dict) or "workspaces" in own):
        problems.append("'package-lock.json' describes a project with workspaces (or a project entry that is not an object); that is not supported.")
    count = len(packages) - (1 if "" in packages else 0)
    if count > MAX_PACKAGES:
        problems.append(f"'package-lock.json' lists {count:,} packages; the most is {MAX_PACKAGES:,}.")
        return count, 0
    scripts = 0
    for key, entry in packages.items():
        if key == "":
            continue
        label = _label(key)
        if len(key) > 300 or not _LOCK_KEY.match(key):
            problems.append(f"{label} is not a plain node_modules path.")
            continue
        if not isinstance(entry, dict):
            problems.append(f"{label} is not an object.")
            continue
        if entry.get("link"):
            problems.append(f"{label} is a link to a folder, which is not installed.")
        bundled = entry.get("inBundle") is True  # inside another package's tarball: npm needs no address or hash for it
        if "resolved" not in entry:
            if not bundled:
                problems.append(f"{label} has no address (resolved).")
        elif not _registry_url(entry["resolved"]):
            problems.append(f"{label} does not come from https://registry.npmjs.org (public registry only).")
        if "integrity" not in entry:
            if not bundled:
                problems.append(f"{label} has no integrity hash.")
        elif not (isinstance(entry["integrity"], str) and _INTEGRITY.match(entry["integrity"])):
            problems.append(f"{label} has an integrity value that is not a sha hash.")
        if entry.get("hasInstallScript") is True:
            scripts += 1
    return count, scripts


def read_node(root: Path, folder: str = "") -> NodeDeps:
    """`package.json` and `package-lock.json` of `folder`, checked. A project with no lockfile, a lockfile of version 1, workspaces, links, git or file or http packages, a package from any
    host but registry.npmjs.org, or a package without an integrity hash is refused with the reasons. A `.npmrc` beside them is never read."""
    root = Path(root)
    base = _folder(root, folder)
    prefix = f"{base}/" if base else ""
    problems: list[str] = []
    parsed: dict[str, Any] = {}
    for name, limit, hint in (
        ("package.json", PACKAGE_JSON_MAX, ""),
        ("package-lock.json", LOCK_MAX, " A project can only be installed from its lockfile (npm install writes one)."),
    ):
        try:
            parsed[name] = _parse_json(_read(root, prefix + name, limit, hint), prefix + name)
        except Refused as exc:
            problems.append(str(exc))
    package = parsed.get("package.json")
    if "package.json" in parsed:
        if not isinstance(package, dict):
            problems.append("'package.json' is not a JSON object.")
        elif "workspaces" in package:
            problems.append("'package.json' declares workspaces; a project with workspaces is not supported.")
    packages = scripts = 0
    if "package-lock.json" in parsed:
        packages, scripts = _check_lock(parsed["package-lock.json"], problems)
    if problems:
        raise DepsRefused(problems)
    lock = parsed["package-lock.json"]
    shipped = {key: lock[key] for key in _LOCK_TOP if key in lock}
    return NodeDeps(_dump(package), _dump(shipped), packages, scripts, (prefix + "package.json", prefix + "package-lock.json"))


# ---- the files a proposed change must not touch -----------------------------------------------------------------------------------------------

_DEPENDENCY_FILES = frozenset(
    {"pyproject.toml", "setup.py", "setup.cfg", "pipfile", "pipfile.lock", "poetry.lock", "package.json", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", ".npmrc", "pip.conf"}
)
_DEPENDENCY_LISTS = re.compile(r"^(?:requirements|constraints)[a-z0-9_.-]*\.txt\Z")


def edits_dependencies(paths: Iterable[str]) -> list[str]:
    """The paths that name a file deciding what gets installed (a requirements or constraints list, a lockfile, a project file, an install setting), in any folder and any letter case. A
    change that edits one is tested with what was installed for the files as they are, so the check says its 'after' tests could not run."""
    found: set[str] = set()
    for path in paths:
        if not isinstance(path, str):
            continue
        name = re.split(r"[\\/]", path)[-1].rstrip(" .").lower()
        if name in _DEPENDENCY_FILES or _DEPENDENCY_LISTS.match(name):
            found.add(path)
    return sorted(found)
