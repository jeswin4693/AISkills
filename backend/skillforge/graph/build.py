"""Build the repository graph: discover, parse (only changed files), resolve, add git history."""

from __future__ import annotations

import posixpath
from collections import Counter
from pathlib import Path

from . import extract_generic, extract_python, extract_ts, history, languages, store, tsconfig
from . import files as discovery  # the module itself, so the size cap in a note is the cap in force
from .files import discover_all, focus_prefix_of, is_test_path, language_of
from .model import Edge, FileRecord, RepoGraph
from .resolve import Resolver

MAX_NAMED = 5  # files named one by one in a note; the rest are counted


def _parse(root: Path, rel: str, size: int, mtime_ns: int) -> FileRecord:
    lang = language_of(rel) or "unknown"
    rec = FileRecord(rel, lang, 0, size, mtime_ns, is_test_path(rel))
    try:
        data = (root / rel).read_bytes()
    except OSError as exc:
        rec.error = f"unreadable: {exc}"
        return rec
    rec.lines = data.count(b"\n") + 1
    if lang == "python":
        text = data.decode("utf-8-sig", errors="replace")
        rec.symbols, rec.imports, rec.refs, rec.error = extract_python.extract(rel, text)
    elif lang in ("typescript", "tsx", "javascript"):
        rec.symbols, rec.imports, rec.refs, rec.error = extract_ts.extract(rel, data, lang)
    else:
        rec.symbols, rec.imports, rec.refs, rec.error = extract_generic.extract(rel, data, lang)
    return rec


def _grammar_missing(rec: FileRecord) -> bool:
    return (rec.error or "").startswith("grammar unavailable")


def _may_be_outside_focus(resolver: Resolver, lang: str, path: str, gap: str, focus_prefix: str) -> bool:
    """True when the file a relative import would have matched lies, or may lie, outside the focus folder: the graph never read it, so "no file" proves nothing.

    Placed by the text alone, never by the disk. Python: the dots count the folders up from the importing file (the resolver's own `_py_relative_dir`), then the
    dotted name. Every other language: the spec joined to the importing file's folder and normalised; above the repository root is outside. A target is certain
    only when it lies STRICTLY inside the folder: for the folder itself, a file `folder.py` or `folder.ts` outside it could be the one meant. (A bare `from . import x`
    asks for a name INSIDE its own folder, so that folder, when it is inside the focus, is certain.) A spec that is not a place (no leading dot) is kept as a gap."""
    if not gap.startswith("."):
        return False
    if lang == "python":
        level = len(gap) - len(gap.lstrip("."))
        module = gap[level:]
        base = resolver._py_relative_dir(path, level)
        if not module:
            return not (base == focus_prefix or base.startswith(focus_prefix + "/"))
        target = posixpath.join(base, module.replace(".", "/"))
    else:
        target = posixpath.normpath(posixpath.join(posixpath.dirname(path), gap))
    return not target.startswith(focus_prefix + "/")


def build_graph(
    root: str | Path,
    *,
    focus: str | None = None,
    use_cache: bool = True,
    with_history: bool = True,
) -> RepoGraph:
    """Parse the repository at `root` into a graph. Writes only to the SkillForge data directory."""
    root = Path(root).resolve()
    if not root.is_dir():
        raise NotADirectoryError(f"Not a directory: {root}")
    cache_file = store.cache_path(root)
    previous = store.load_records(cache_file) if use_cache and not focus else {}

    records: dict[str, FileRecord] = {}
    reused = parsed = 0
    discovered = discover_all(root, focus)
    sources, configs = discovered.sources, discovered.configs
    for rel in sources:
        st = (root / rel).stat()
        old = previous.get(rel)
        if old is not None and old.size == st.st_size and old.mtime_ns == st.st_mtime_ns:
            records[rel] = old
            reused += 1
        else:
            records[rel] = _parse(root, rel, st.st_size, st.st_mtime_ns)
            parsed += 1
    if use_cache and not focus:  # a file we could not parse for lack of a grammar must be retried next time
        store.save_records(cache_file, {p: r for p, r in records.items() if not _grammar_missing(r)})

    graph = RepoGraph(root=str(root), files=records)
    aliases: dict[str, tsconfig.Aliases] = {}
    unusable: list[str] = []
    for rel in configs:  # read again on every build: only the parsed files are cached, so a changed config is never stale
        try:
            found = tsconfig.load(root, rel)
        except ValueError:
            unusable.append(rel)
            continue
        if found is not None:
            aliases[posixpath.dirname(rel)] = found
    resolver = Resolver(records, aliases)
    graph.symbols = resolver.symbols

    for path in records:  # fills resolver.deps and resolver.gaps
        resolver.table(path)
    for src, targets in resolver.deps.items():
        for dst, count in targets.items():
            graph.edges.append(Edge(src, dst, "imports", "resolved", count))
    graph.gaps = dict(resolver.gaps)
    outside = 0  # relative imports dropped from the gaps because the file they point to was never read (only ever more than 0 with a focus)
    focus_prefix = focus_prefix_of(focus)
    if focus_prefix:
        kept: dict[str, list[str]] = {}
        for path, found in resolver.gaps.items():
            still = [gap for gap in found if not _may_be_outside_focus(resolver, records[path].lang, path, gap, focus_prefix)]
            outside += len(found) - len(still)
            if still:
                kept[path] = still
        graph.gaps = kept

    stats: Counter[str] = Counter()
    calls: Counter[tuple[str, str, str]] = Counter()
    for sym in graph.symbols.values():
        for call in sym.calls:
            status, target = resolver.resolve_call(sym, call)
            if status == "builtin":  # counted as external, but the name may still be a method of ours
                status = "external"
                graph.loose_names.add(call.callee)
            stats[status] += 1
            if status in ("guess", "ambiguous"):
                graph.loose_names.add(call.callee)
            if target is not None and target.id != sym.id:
                calls[(sym.id, target.id, status)] += 1
    for (src, dst, conf), count in sorted(calls.items()):
        graph.edges.append(Edge(src, dst, "calls", conf, count))
    graph.call_stats = {k: stats.get(k, 0) for k in ("resolved", "guess", "ambiguous", "external", "unresolved")}

    history_notes: list[str] = []
    if with_history:
        graph.commits, graph.churn, graph.co_change, history_notes = history.collect_with_notes(root, set(records))

    unparsed: dict[str, int] = {}
    why_unparsed: dict[str, str] = {}  # the reason each file was GIVEN: a failed grammar is asked again after a minute, so asking now could answer something else
    for rec in records.values():
        if _grammar_missing(rec):
            unparsed[rec.lang] = unparsed.get(rec.lang, 0) + 1
            why_unparsed.setdefault(rec.lang, (rec.error or "").partition(": ")[2])
    broken = sorted(p for p, r in records.items() if r.error and not _grammar_missing(r))
    graph.notes.append(f"{parsed} files parsed, {reused} reused from the cache.")
    for lang, count in sorted(unparsed.items()):
        graph.notes.append(f"{count} {lang} file(s) were counted but not parsed: {why_unparsed[lang]}.")
    if broken:
        graph.notes.append(f"{len(broken)} file(s) had parse problems (partial or no symbols): {', '.join(broken[:5])}")
    if unusable:
        graph.notes.append(
            f"{len(unusable)} tsconfig or jsconfig file(s) could not be read, so the path aliases in them were not used: {', '.join(unusable[:5])}"
        )
    big = discovered.too_big
    if big:  # a file over the size cap is left out of the graph: say so, so a missing file is never taken for an empty one
        shown = ", ".join(big[:MAX_NAMED]) + (f" and {len(big) - MAX_NAMED} more" if len(big) > MAX_NAMED else "")
        many = len(big) != 1
        graph.notes.append(
            f"{len(big)} source file{'s are' if many else ' is'} over {discovery.MAX_BYTES:,} bytes and {'were' if many else 'was'} not read, "
            f"so {'their' if many else 'its'} functions and imports are missing from the graph: {shown}"
        )
    if outside:  # said, not hidden: the number of gaps is not "none", it is "not checked" for these
        graph.notes.append(f"{outside} relative import(s) point outside the focus folder and were not checked (read the whole repository to know whether they match a file).")
    graph.notes.extend(history_notes)
    return graph
