"""Turn a yarn.lock or a pnpm-lock.yaml into the `package-lock.json` npm would have written (slice BP, docs/yarn-pnpm.md).

"Check the change" installs a project's packages with `npm ci --ignore-scripts` in a throwaway container (`install.py`). That one fixed command is the whole install story, and everything around it
(a registry-only rule, an integrity hash on every package, no setup code) is checked on npm's own lockfile in `deps.py`. A project that uses Yarn or pnpm has no such file. Rather than put a second
package manager into the container, our own code reads the other lockfile strictly and writes the npm one. The container, its flags and `npm ci` stay exactly as they were, and the written file goes
through the SAME checks as a lockfile npm made.

This module holds the three pieces that are the same for both:

* the small model of what a lockfile says (`Pkg`, `Edge`, `Graph`): which version of each package, with which address and hash, and which packages it asks for;
* `layout`: a lockfile of Yarn or pnpm is a flat list. npm's is a tree of `node_modules` folders, and `npm ci` rebuilds a tree and compares it with the file, so the tree written here must be one npm
  finds consistent: every package, walking up the folders the way Node does, finds each package it asked for at the version it was given;
* the errors: fixed words only, never a line of the project's file.

Reading the two file formats is in `lock_yarn.py` and `lock_pnpm.py`. Nothing here runs anything of the project and nothing reads a file.
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass

MAX_PLACES = 20_000  # copies of packages in the tree (deps.MAX_PACKAGES is the same number: the written file is checked against it again)
MAX_BYTES = 12_000_000  # about how large the written lockfile may be (deps.LOCK_MAX is the same number: an npm lockfile cannot be larger, so a converted one may not be either)
_ENTRY_BYTES = 300  # what an entry takes besides its path and its lists: the version, the address, the hash and the keys
MAX_PATH = 300  # characters of a `node_modules/...` path; `deps._check_lock` refuses a longer one, so the layout says so in its own words first


# The strict patterns every reader of a lockfile shares (`deps.py` uses the same ones for npm's own file). Each is anchored with `\\Z`, not `$`, so a trailing line break is not accepted.
PACKAGE = r"(?:@[A-Za-z0-9_][A-Za-z0-9._~-]{0,213}/)?[A-Za-z0-9_][A-Za-z0-9._~-]{0,213}"
PACKAGE_NAME = re.compile(rf"^{PACKAGE}\Z")
# A version npm looks up in the REGISTRY: a range or a tag. The characters leave out every way of naming somewhere else to fetch from: `:` (a URL, `git+`, `file:`, `link:`, `workspace:`), `/` (a
# path or `user/repo`), `#` (a git commit), `%`, `@` and a leading `.` (a folder).
# A name that ends in `.tgz`, `.tar` or `.tar.gz` is read by npm as a local FILE, never as a tag, so it is not a registry request either (the lookahead at the start says so, in any case).
RANGE = r"(?!.*(?i:\.(?:tgz|tar(?:\.gz)?))\Z)[A-Za-z0-9*^~<>=][A-Za-z0-9 .+*^~<>=|_-]{0,99}"
PLAIN_RANGE = re.compile(rf"^{RANGE}\Z")
ALIAS = re.compile(rf"^npm:{PACKAGE}(?:@{RANGE})?\Z")  # `npm:string-width@^4.2.0`: another registry package under this name
INTEGRITY = re.compile(r"^sha(?:1|256|384|512)-[A-Za-z0-9+/]{20,130}={0,2}\Z")
EXACT_VERSION = re.compile(r"^[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}(?:-[0-9A-Za-z.-]{1,50})?(?:\+[0-9A-Za-z.-]{1,50})?\Z")  # what a lockfile writes for an installed package: never a range, a tag or an address
MAX_LINE = 2_000  # characters of one line of a lockfile that Yarn or pnpm wrote (real lines stay under about 600)
MAX_LINES = 1_000_000


class ConvertError(Exception):
    """The lockfile cannot be turned into an npm one. The message is fixed words; the only text of the project in it is a package name that already matched the strict name pattern."""


@dataclass(frozen=True)
class Edge:
    """One thing a package (or the project) asks for: the folder name it is installed under (`name`), the package that answers (`key`, a key of `Graph.packages`) and the version
    text it asked with (`spec`, written into the entry: a range for Yarn, an exact version for pnpm, `npm:real@range` for a package installed under another name)."""

    name: str
    key: str
    spec: str


@dataclass(frozen=True)
class Pkg:
    """One resolved package. `name` is the registry's name (the folder name can differ: an alias). `resolved` and `integrity` are already in npm's spelling (the strict readers made them)."""

    name: str
    version: str
    resolved: str
    integrity: str
    dependencies: tuple[Edge, ...] = ()
    optional_dependencies: tuple[Edge, ...] = ()
    os: tuple[str, ...] = ()
    cpu: tuple[str, ...] = ()
    libc: tuple[str, ...] = ()
    has_install_script: bool = False


@dataclass(frozen=True)
class Graph:
    """Every package a lockfile holds, by key, and what the project itself asks for: `root` (dependencies and devDependencies) and `root_optional` (optionalDependencies)."""

    packages: Mapping[str, Pkg]
    root: tuple[Edge, ...]
    root_optional: tuple[Edge, ...] = ()


class _Place:
    """A folder `node_modules/<name>` in the tree being made. `key` is the package in it (None for the project itself); `parent` the place whose `node_modules` it sits in."""

    __slots__ = ("key", "name", "parent", "children", "path")

    def __init__(self, key: str | None, name: str, parent: _Place | None) -> None:
        self.key = key
        self.name = name
        self.parent = parent
        self.children: dict[str, _Place] = {}
        self.path = "" if parent is None else (f"{parent.path}/node_modules/{name}" if parent.path else f"node_modules/{name}")


def _edges(pkg: Pkg) -> list[Edge]:
    return sorted((*pkg.dependencies, *pkg.optional_dependencies), key=lambda edge: edge.name)


def _required(graph: Graph) -> set[str]:
    """The packages the project needs for certain: reachable from its dependencies through `dependencies` alone. Every other package in the file is there only because something listed it as
    optional, and npm must be told so (`optional: true`), or one that cannot be installed on this machine (a binary for another system) would end the whole install."""
    seen: set[str] = set()
    stack = [edge.key for edge in graph.root]
    while stack:
        key = stack.pop()
        if key in seen or key not in graph.packages:
            continue
        seen.add(key)
        stack.extend(edge.key for edge in graph.packages[key].dependencies)
    return seen


def layout(graph: Graph, *, limit: int = MAX_PLACES, max_bytes: int | None = None) -> dict[str, dict]:
    """The `packages` object of an npm lockfile (without the project's own `""` entry), as a dict sorted by path.

    The way npm does it, without the cleverness: packages are placed breadth first, the project's own first, so the versions the project asked for hold the top. A package goes to the top of the
    tree unless a different package of the same name is already on the way up from the one that asks for it; then it gets a folder of its own beside the asker. Walking up from the asker finds
    the right package every time: nothing is placed anywhere that a package already placed would find first, because everything below a package is placed after that package's own folder.

    A package that clashes with the top is copied under every package that asks for it, and each copy lists everything the package needs, so the number of places does not bound the size of the file.
    The size is estimated from the lists BEFORE any entry is written and refused above `max_bytes` (default `MAX_BYTES`), so the work and the output are bounded by the input and by that number."""
    packages = graph.packages
    top = _Place(None, "", None)
    count = 0
    placed: list[_Place] = []
    queue: deque[_Place] = deque([top])

    def owner_name(place: _Place) -> str:
        return packages[place.key].name if place.key is not None else "the project"

    def ensure(asker: _Place, edge: Edge) -> None:
        nonlocal count
        if edge.key not in packages:
            raise ConvertError(f"'{owner_name(asker)}' asks for '{edge.name}', which the lockfile does not list. Run the package manager's install again to repair it.")
        at: _Place | None = asker
        target = top
        while at is not None:
            hit = at.children.get(edge.name)
            if hit is not None:
                if hit.key == edge.key:
                    return
                if at is asker:
                    raise ConvertError(f"'{owner_name(asker)}' asks for '{edge.name}' twice, at two different versions.")
                target = asker  # a different one is already on the way up: this one gets a folder of its own beside the asker
                break
            at = at.parent
        place = _Place(edge.key, edge.name, target)
        if len(place.path) > MAX_PATH:
            raise ConvertError(f"The packages are nested too deeply to be written as a lockfile (a folder path would be longer than {MAX_PATH} characters).")
        count += 1
        if count > limit:
            raise ConvertError(f"The lockfile needs more than {limit:,} copies of packages to be laid out.")
        target.children[edge.name] = place
        placed.append(place)
        queue.append(place)

    while queue:
        place = queue.popleft()
        if place.key is None:
            edges = sorted((*graph.root, *graph.root_optional), key=lambda edge: edge.name)
        else:
            edges = _edges(packages[place.key])
        for edge in edges:
            ensure(place, edge)

    allowed = MAX_BYTES if max_bytes is None else max_bytes
    weight: dict[str, int] = {}
    estimate = 0
    for place in placed:
        if place.key not in weight:
            owned = packages[place.key]  # type: ignore[index] - every placed place holds a key
            weight[place.key] = sum(len(edge.name) + len(edge.spec) + 8 for edge in (*owned.dependencies, *owned.optional_dependencies))  # type: ignore[index]
        estimate += weight[place.key] + len(place.path) + _ENTRY_BYTES  # type: ignore[index]
        if estimate > allowed:
            raise ConvertError(f"The packages would need a lockfile of more than {allowed:,} bytes to be written (some package is needed in many places at once, each with its own copy of everything it asks for).")

    required = _required(graph)
    lists: dict[str, tuple[dict, dict]] = {}  # each package's two sorted lists, made once and copied into every place the package is
    entries: dict[str, dict] = {}
    for place in placed:
        pkg = packages[place.key]  # type: ignore[index] - every placed place holds a key
        entry: dict = {}
        if place.name != pkg.name:
            entry["name"] = pkg.name
        entry["version"] = pkg.version
        entry["resolved"] = pkg.resolved
        entry["integrity"] = pkg.integrity
        if place.key not in lists:
            lists[place.key] = (  # type: ignore[index]
                {edge.name: edge.spec for edge in sorted(pkg.dependencies, key=lambda e: e.name)},
                {edge.name: edge.spec for edge in sorted(pkg.optional_dependencies, key=lambda e: e.name)},
            )
        required_list, optional_list = lists[place.key]  # type: ignore[index]
        if required_list:
            entry["dependencies"] = dict(required_list)
        if optional_list:
            entry["optionalDependencies"] = dict(optional_list)
        if place.key not in required:
            entry["optional"] = True
        for field, values in (("os", pkg.os), ("cpu", pkg.cpu), ("libc", pkg.libc)):
            if values:
                entry[field] = list(values)
        if pkg.has_install_script:
            entry["hasInstallScript"] = True
        entries[place.path] = entry
    return dict(sorted(entries.items()))
