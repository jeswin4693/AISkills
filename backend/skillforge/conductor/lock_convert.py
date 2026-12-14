"""Turn a yarn.lock or a pnpm-lock.yaml into the `package-lock.json` npm would have written (slice BP, docs/yarn-pnpm.md).

"Check the change" installs a project's packages with `npm ci --ignore-scripts` in a throwaway container (`install.py`). That one fixed command is the whole install story, and everything around it
(a registry-only rule, an integrity hash on every package, no setup code) is checked on npm's own lockfile in `deps.py`. A project that uses Yarn or pnpm has no such file. Rather than put a second
package manager into the container, our own code reads the other lockfile strictly and writes the npm one. The container, its flags and `npm ci` stay exactly as they were, and the written file goes
through the SAME checks as a lockfile npm made.

This module holds the three pieces that are the same for both:

* the small model of what a lockfile says (`Pkg`, `Edge`, `Graph`): which version of each package, with which address and hash, and which packages it asks for; and, for a project with
  workspaces (slice BR, docs/yarn-pnpm-workspaces.md), the workspace packages (`Importer`), which are folders of the project and are joined to each other by links, never packages;
* `layout`: a lockfile of Yarn or pnpm is a flat list. npm's is a tree of `node_modules` folders, and `npm ci` rebuilds a tree and compares it with the file, so the tree written here must be one npm
  finds consistent: every package, walking up the folders the way Node does, finds each package it asked for at the version it was given. It tries twice (slice BU): the simple rule first and, only if that refuses a path as too long, a shadow-aware one;
* the errors: fixed words only, never a line of the project's file.

Reading the two file formats is in `lock_yarn.py` and `lock_pnpm.py`. Nothing here runs anything of the project and nothing reads a file.
"""

from __future__ import annotations

import copy
import re
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

MAX_PLACES = 20_000  # copies of packages in the tree (deps.MAX_PACKAGES is the same number: the written file is checked against it again)
MAX_BYTES = 12_000_000  # about how large the written lockfile may be (deps.LOCK_MAX is the same number: an npm lockfile cannot be larger, so a converted one may not be either)
_ENTRY_BYTES = 300  # what an entry takes besides its path and its lists: the version, the address, the hash and the keys
MAX_PATH = 300  # characters of a `node_modules/...` path; `deps._check_lock` refuses a longer one, so the layout says so in its own words first
MAX_SECOND_TRY_STEPS = 1_000_000  # what the second try of `layout` may spend (steps of remembering an answer or of asking whether a folder is safe) before it gives up: it bounds its time AND its memory
_MIXED = ""  # in `_Place.needs`: two different packages were answered for one name (never a real key)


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


class _TooDeep(ConvertError):
    """The refusal for a folder path longer than `MAX_PATH`: the one refusal that the second try of `layout` (the shadow-aware rule, slice BU) is started by. Same fixed sentence."""


class _SecondTrySpent(ConvertError):
    """The second try of `layout` spent `MAX_SECOND_TRY_STEPS`. Never shown to a person: `layout` replaces whatever the second try says with what the first try said."""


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


LINK_PREFIX = "ws:"


def link_key(path: str) -> str:
    """The `Edge.key` of a request that a workspace package answers: it names the workspace's folder. It is never a key of `Graph.packages` (a package's key is `name@version` and holds an `@`;
    a workspace folder is made of plain names and never does), so a request for a sibling cannot be mistaken for a package from the registry."""
    return LINK_PREFIX + path


@dataclass(frozen=True)
class Importer:
    """One workspace package of the project: its folder `path` (relative to the folder that holds the lockfile), its `name` (the link is `node_modules/<name>`), the two lists of what it asks for
    (`edges` for dependencies and devDependencies, `optional_edges` for optionalDependencies; an edge whose key is `link_key(folder)` asks for a sibling) and `entry`, the lockfile's entry for
    its folder as the caller wrote it (the layout copies it and adds nothing)."""

    path: str
    name: str
    edges: tuple[Edge, ...] = ()
    optional_edges: tuple[Edge, ...] = ()
    entry: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Member:
    """A workspace package as a reader of a lockfile is told about it: its folder `path`, its `name`, its exact `version` ("" when it has none that can be used) and its `manifest`, the
    package.json as the project wrote it (already parsed). The reader says which of its requests a sibling answers and which the lockfile does."""

    path: str
    name: str
    version: str
    manifest: Mapping[str, Any]


@dataclass(frozen=True)
class Graph:
    """Every package a lockfile holds, by key, and what the project itself asks for: `root` (dependencies and devDependencies) and `root_optional` (optionalDependencies). `importers` are the
    project's workspace packages (none for a project without workspaces)."""

    packages: Mapping[str, Pkg]
    root: tuple[Edge, ...]
    root_optional: tuple[Edge, ...] = ()
    importers: tuple[Importer, ...] = ()


class _Place:
    """A folder in the tree being made. Four kinds: the project itself (`top`, no key), a package in a `node_modules/<name>` folder (`pkg`: `key` is the package), a workspace package's own
    folder (`ws`: below the top, with a `node_modules` of its own for what differs from the top's), and the link to a workspace at `node_modules/<name>` (`link`: it holds nothing).
    `parent` is the place whose `node_modules` it sits in, or the top for a workspace: walking up from code in a workspace meets the workspace's own `node_modules`, then the top's. `needs` is used by the second try of `layout` only (slice BU)."""

    __slots__ = ("key", "name", "parent", "children", "path", "kind", "importer", "needs")

    def __init__(self, key: str | None, name: str, parent: _Place | None, kind: str = "pkg", importer: Importer | None = None) -> None:
        self.key = key
        self.name = name
        self.parent = parent
        self.kind = kind
        self.importer = importer
        self.children: dict[str, _Place] = {}
        self.needs: dict[str, str] = {}  # only the second try fills it: for each name, the key that places in this folder's subtree were answered with, or `_MIXED` when they were answered two different ones
        if kind == "ws":
            assert importer is not None
            self.path = importer.path
        else:
            self.path = "" if parent is None else (f"{parent.path}/node_modules/{name}" if parent.path else f"node_modules/{name}")


def _edges(pkg: Pkg) -> list[Edge]:
    return sorted((*pkg.dependencies, *pkg.optional_dependencies), key=lambda edge: edge.name)


def _required(graph: Graph) -> set[str]:
    """The packages the project needs for certain: reachable from its dependencies through `dependencies` alone. Every other package in the file is there only because something listed it as
    optional, and npm must be told so (`optional: true`), or one that cannot be installed on this machine (a binary for another system) would end the whole install."""
    seen: set[str] = set()
    stack = [edge.key for edge in graph.root]
    stack.extend(edge.key for importer in graph.importers for edge in importer.edges)  # a workspace package is part of the project: what it needs for certain is needed for certain
    while stack:
        key = stack.pop()
        if key in seen or key not in graph.packages:
            continue
        seen.add(key)
        stack.extend(edge.key for edge in graph.packages[key].dependencies)
    return seen


def layout(graph: Graph, *, limit: int = MAX_PLACES, max_bytes: int | None = None) -> dict[str, dict]:
    """The `packages` object of an npm lockfile (without the project's own `""` entry), as a dict sorted by path.

    Two tries (slice BU, docs/yarn-pnpm.md). The first is the simple rule described at `_layout` and gives the answer it always gave. Only if it refuses a path as too long (`_TooDeep`) is the layout made
    again with the shadow-aware rule, and its result is the answer. If the second try fails for any reason (a path, a limit, a request it made unanswerable, its step budget) the FIRST refusal is raised,
    so a graph that was refused before this slice is refused in the same words. Every other refusal of the first try (too many copies, too large a file, a request the lockfile does not answer) is final and
    starts no second try."""
    try:
        return _layout(graph, limit=limit, max_bytes=max_bytes, shadow_aware=False)
    except _TooDeep as first:
        try:
            return _layout(graph, limit=limit, max_bytes=max_bytes, shadow_aware=True)
        except ConvertError:
            raise first from None  # whatever the second try says (its own sentence, a limit, its budget), the person is told what they were always told


def _layout(graph: Graph, *, limit: int, max_bytes: int | None, shadow_aware: bool) -> dict[str, dict]:
    """The `packages` object of an npm lockfile (without the project's own `""` entry), as a dict sorted by path.

    The way npm does it, without the cleverness: packages are placed breadth first, the project's own first, so the versions the project asked for hold the top. A package goes to the top of the
    tree unless a different package of the same name is already on the way up from the one that asks for it; then it gets a folder of its own beside the asker. Walking up from the asker finds
    the right package every time: nothing is placed anywhere that a package already placed would find first, because everything below a package is placed after that package's own folder.

    A package that clashes with the top is copied under every package that asks for it, and each copy lists everything the package needs, so the number of places does not bound the size of the file.
    The size is estimated from the lists BEFORE any entry is written and refused above `max_bytes` (default `MAX_BYTES`), so the work and the output are bounded by the input and by that number.

    `shadow_aware` is the second try (slice BU, docs/yarn-pnpm.md). Packages in one folder see each other, so a clashing copy put beside a DIFFERENT version of something it needs hides it, and in a circle
    the way out is one more level every time round until the path is too long. With the switch on, a clashing copy goes in the lowest folder on the way up (below the one that holds the clashing
    package) where it is safe: nothing at or below that folder has already been answered another package of that name, and nothing on the way up from that folder hides what the copy itself asks for;
    if no folder is safe it goes beside the asker, as before. With the switch off nothing of this runs, so every graph that was laid out before comes out exactly as before. The second try counts its steps and stops with `_SecondTrySpent` at `MAX_SECOND_TRY_STEPS`, so its time and its memory are bounded."""
    packages = graph.packages
    top = _Place(None, "", None, "top")
    count = 0
    placed: list[_Place] = []
    links: dict[str, _Place] = {}  # workspace folder -> its link
    workspaces: list[_Place] = []
    seen_names: set[str] = set()
    for importer in sorted(graph.importers, key=lambda each: each.path):  # npm links every workspace package, whether or not anything asks for it, and the link holds the top's place for its name
        if importer.path in links or importer.name in seen_names:
            raise ConvertError("Two workspace packages have the same name or the same folder.")
        seen_names.add(importer.name)
        link = _Place(link_key(importer.path), importer.name, top, "link")
        top.children[importer.name] = link
        links[importer.path] = link
        workspaces.append(_Place(link_key(importer.path), importer.path, top, "ws", importer))
    queue: deque[_Place] = deque([top, *workspaces])

    def owner_name(place: _Place) -> str:
        if place.kind == "pkg":
            return packages[place.key].name  # type: ignore[index] - a package's place holds its key
        return place.importer.name if place.importer is not None else "the project"

    steps = 0

    def spend(count: int) -> None:
        """Count the work of the second try and stop it when it has spent `MAX_SECOND_TRY_STEPS`."""
        nonlocal steps
        steps += count
        if steps > MAX_SECOND_TRY_STEPS:
            raise _SecondTrySpent("The second way of laying the packages out took too long.")

    def note(asker: _Place, name: str, key: str, home: _Place) -> None:
        """Remember, in every folder from the asker up to (not including) `home`, that something at or below it was answered `key` for `name`: a package put there later would hide that answer."""
        walker: _Place | None = asker
        while walker is not None and walker is not home:
            spend(1)
            known = walker.needs.get(name)
            if known is None:
                walker.needs[name] = key
            elif known != key:
                walker.needs[name] = _MIXED
            walker = walker.parent

    def safe(slot: _Place, edge: Edge, wanted: list[Edge]) -> bool:
        """May this package go into `slot`'s own `node_modules`? Not if something at or below `slot` was already answered a different package for this name, and not if a package that the copy itself
        asks for would be hidden from it on the way up from `slot` (a sibling, or anything above, of another version)."""
        known = slot.needs.get(edge.name)
        if known is not None and known != edge.key:
            return False
        for need in wanted:
            walker: _Place | None = slot
            while walker is not None:
                spend(1)
                found = walker.children.get(need.name)
                if found is not None:
                    if found.key != need.key:
                        return False
                    break
                walker = walker.parent
        return True

    def pick(chain: list[_Place], edge: Edge) -> _Place:
        """The lowest folder of `chain` (the asker's own first) where `safe` holds; the asker's own folder when none is."""
        wanted = _edges(packages[edge.key])
        spend(len(wanted))
        return next((slot for slot in chain if safe(slot, edge, wanted)), chain[0])

    def ensure(asker: _Place, edge: Edge) -> None:
        nonlocal count
        if edge.key.startswith(LINK_PREFIX):  # a request that a workspace package answers
            link = links.get(edge.key[len(LINK_PREFIX) :])
            if link is None:
                raise ConvertError(f"'{owner_name(asker)}' asks for '{edge.name}', which the lockfile does not list. Run the package manager's install again to repair it.")
            if link.name != edge.name:
                raise ConvertError(f"'{owner_name(asker)}' asks for a workspace package under a name that is not its own, which is not supported.")
            walker: _Place | None = asker
            while walker is not None:
                found = walker.children.get(edge.name)
                if found is not None:
                    if found is link:
                        if shadow_aware:
                            note(asker, edge.name, edge.key, walker)
                        return
                    raise ConvertError(f"'{owner_name(asker)}' asks for the workspace package '{edge.name}', but a package of that name from the registry is in the way.")
                walker = walker.parent
            return
        if edge.key not in packages:
            raise ConvertError(f"'{owner_name(asker)}' asks for '{edge.name}', which the lockfile does not list. Run the package manager's install again to repair it.")
        at: _Place | None = asker
        target = top
        chain: list[_Place] = []  # the folders passed on the way up that hold no package of this name, the asker's own first
        held = False  # a different package of this name is already on the way up
        while at is not None:
            hit = at.children.get(edge.name)
            if hit is not None:
                if hit.key == edge.key:
                    if shadow_aware:
                        note(asker, edge.name, edge.key, at)
                    return
                if at is asker:
                    if hit.kind == "link":
                        raise ConvertError(f"'{owner_name(asker)}' asks for '{edge.name}' from the registry, but the project has a workspace package of that name.")
                    raise ConvertError(f"'{owner_name(asker)}' asks for '{edge.name}' twice, at two different versions.")
                target = asker  # a different one is already on the way up: this one gets a folder of its own beside the asker
                held = True
                break
            chain.append(at)
            at = at.parent
        if shadow_aware:
            if held:
                target = pick(chain, edge)  # the second try: the lowest folder where the copy is safe
            note(asker, edge.name, edge.key, target)
        place = _Place(edge.key, edge.name, target)
        if len(place.path) > MAX_PATH:
            raise _TooDeep(f"The packages are nested too deeply to be written as a lockfile (a folder path would be longer than {MAX_PATH} characters).")
        count += 1
        if count > limit:
            raise ConvertError(f"The lockfile needs more than {limit:,} copies of packages to be laid out.")
        target.children[edge.name] = place
        placed.append(place)
        queue.append(place)

    while queue:
        place = queue.popleft()
        if place.kind == "top":
            edges = sorted((*graph.root, *graph.root_optional), key=lambda edge: edge.name)
        elif place.importer is not None:
            edges = sorted((*place.importer.edges, *place.importer.optional_edges), key=lambda edge: edge.name)
        else:
            edges = _edges(packages[place.key])  # type: ignore[index] - a package's place holds its key
        asked: dict[str, str] = {}
        for edge in edges:
            if asked.setdefault(edge.name, edge.key) != edge.key:  # one package asking for one name at two versions: no folder could hold both for it
                raise ConvertError(f"'{owner_name(place)}' asks for '{edge.name}' twice, at two different versions.")
            ensure(place, edge)

    allowed = MAX_BYTES if max_bytes is None else max_bytes
    weight: dict[str, int] = {}
    estimate = sum(len(str(dict(importer.entry))) + MAX_PATH + _ENTRY_BYTES for importer in graph.importers)  # the folders' own entries and links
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
    for importer in graph.importers:
        entries[importer.path] = copy.deepcopy(dict(importer.entry))
        entries[links[importer.path].path] = {"resolved": importer.path, "link": True}
    return dict(sorted(entries.items()))
