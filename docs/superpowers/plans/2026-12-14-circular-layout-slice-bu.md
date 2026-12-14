# Slice BU: lay out circular multi-version packages: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** a Yarn or pnpm lockfile whose packages need each other in a circle, with several versions of one package, is no longer refused as "nested too deeply" when a valid `node_modules` tree exists.

**Architecture:** `lock_convert.layout` keeps today's rule as the first try. Only when that fails with the path-length refusal, the same layout runs again with a *shadow-aware* rule for where a clashing copy goes (the lowest folder on the way up where nothing already placed would change its answer and nothing would hide what the copy itself needs). No search, no new library.

**Tech Stack:** Python 3.13, pytest (`-n 6` for the full run). Only `backend/skillforge/conductor/lock_convert.py` changes in the product.

**Spec:** [docs/superpowers/specs/2026-12-14-circular-layout-design.md](../specs/2026-12-14-circular-layout-design.md) (read its "What was found" table: the numbers 9 to 4 and 72 to 55 come from it).

**How to run tests** (from `backend/`; bare `python` has no pytest): `$py = "C:\dev\venvs\aiskills\Scripts\python.exe"` then `& $py -m pytest <files> -q`. The lockfile files are `tests/test_lock_convert.py tests/test_lock_convert_workspaces.py tests/test_lock_yarn.py tests/test_lock_pnpm.py tests/test_lock_yarn_workspaces.py tests/test_lock_pnpm_workspaces.py tests/test_deps_lockfiles.py` (call this set LOCKFILES).

## Global Constraints

- Every project that is laid out today gets **byte for byte the same lockfile**: today's rule is not touched and runs first.
- Only the path-length refusal (`MAX_PATH`, "nested too deeply") starts the second try. "more than N copies", "a lockfile of more than N bytes", "asks twice at two different versions", "does not list" and the workspace errors are final.
- Work stays bounded: the second try is one more walk with the same `limit`, `max_bytes` and `MAX_PATH`; no search. No new library, no migration, no change to `install.py`, `deps.py` or the container.
- Errors are fixed words: the new subclass of `ConvertError` carries the same sentence as today.
- Tests are offline, never write outside `tmp_path`, are safe under `-n 6`, and use seeded `random.Random` only.
- Docs and README say what is NOT laid out (same-name circles, about 4 of 400 small random graphs); never "fixed".

## Review Focus

1. A circle in a project with workspaces: a registry copy placed where it hides a workspace link (the sibling answer) must never happen. Pinned in Task 2 (`..._never_hides_a_link`).
2. Two versions of one name that need each other (`b@1 <-> b@2`): no tree exists, so it stays refused, never an endless loop or a wrong tree. Pinned in Task 2.
3. A graph that lays out today: identical output, not just "also valid". Pinned in Task 1 (sweep), guarding Task 2.
4. A limit refusal (`limit=`, `max_bytes=`) must not be turned into a retry that then answers with a different sentence. Pinned in Task 1.
5. A path that is too long for every folder choice (long names) stays refused in words, not a crash. Pinned in Task 1.

---

## File Structure

- Modify `backend/skillforge/conductor/lock_convert.py`: `_TooDeep`, `_layout` (today's `layout` body plus the switch and the rule), `layout` (the wrapper).
- Modify `backend/tests/test_lock_convert.py`: helpers `_graph_from`, `circle_graph`, `random_circular_graph`, `assert_valid`; new tests.
- Modify `backend/tests/test_lock_convert_workspaces.py`: one new test.
- Modify docs: `docs/yarn-pnpm.md`, `docs/yarn-pnpm-workspaces.md`, `README.md`, `docs/roadmap.md`.

### Task 1: the second try, without the new rule yet

**Files:** Modify `backend/skillforge/conductor/lock_convert.py`, `backend/tests/test_lock_convert.py`.

**Interfaces:**
- Produces: `class _TooDeep(ConvertError)` (same message as today's path refusal); `_layout(graph: Graph, *, limit: int, max_bytes: int | None, shadow_aware: bool) -> dict[str, dict]`; `layout(graph: Graph, *, limit: int = MAX_PLACES, max_bytes: int | None = None) -> dict[str, dict]` unchanged signature.
- Test helpers produced (in `tests/test_lock_convert.py`): `_graph_from(asks: dict[str, tuple[str, ...]], roots: tuple[str, ...]) -> tuple[Graph, tuple[Edge, ...]]` (keys are `"name@n"`, version `f"{n}.0.0"`, `edge(name, key, f"{n}.0.0")`); `circle_graph()` = `_graph_from({"a@1": (), "a@2": ("b@1", "d@2"), "b@1": (), "b@2": ("a@1", "d@1"), "d@1": ("a@2",), "d@2": ("b@2",)}, ("d@2",))`; `assert_valid(tree, top)` (every entry's `dependencies` found by the existing `_resolve` at exactly that version, and every top edge at `node_modules/<name>` with `edge.spec` as version); `random_circular_graph(rng: random.Random, names: list[str], versions: int, max_asks: int, roots: int) -> tuple[Graph, tuple[Edge, ...]]`.

- [ ] **Step 1: write the helpers and the failing tests.** Add `from skillforge.conductor import lock_convert` and `MAX_PLACES, _TooDeep, _layout` to the imports. `random_circular_graph` must consume the generator in exactly this order (the spec's numbers depend on it):

```python
keys = [f"{n}@{v}" for n in names for v in range(1, versions + 1)]
asks = {}
for key in keys:
    picked, seen = [], set()
    for other in rng.sample(keys, rng.randint(0, max_asks)):
        name = other.split("@")[0]
        if name not in seen and name != key.split("@")[0]:  # never another version of its own name
            seen.add(name)
            picked.append(other)
    asks[key] = tuple(picked)
roots_picked, seen = [], set()
for other in rng.sample(keys, roots):
    if other.split("@")[0] not in seen:
        seen.add(other.split("@")[0])
        roots_picked.append(other)
return _graph_from(asks, tuple(roots_picked))
```

  Tests (a `spy(monkeypatch) -> list[bool]` helper wraps `lock_convert._layout` and appends each call's `shadow_aware`):
  - `test_a_layout_that_works_the_first_time_is_not_tried_again`: two-package graph; `layout(g)`; `seen == [False]`.
  - `test_the_limits_never_start_a_second_try`: a 3-package chain graph; `layout(g, limit=1)` raises `ConvertError` and `seen == [False]`; same for `max_bytes=1`. The raised error is not `_TooDeep`.
  - `test_the_path_refusal_starts_one_second_try_and_stays_refused_when_every_folder_is_too_long`: names `"n" * 150 + str(i)` (i = 0..2) in the shape of the existing `test_a_path_longer_than_the_lockfile_check_allows...` graph (a clash that must be nested under a 150-character name: `node_modules/<150>/node_modules/<150>` is 327 characters, over `MAX_PATH`); `pytest.raises(ConvertError, match="too deeply")`; `seen == [False, True]`.
  - `test_a_graph_that_lays_out_today_comes_out_identical` (parametrized over the two sweep configs of Task 2): for every graph where `_layout(g, limit=MAX_PLACES, max_bytes=None, shadow_aware=False)` succeeds, `layout(g) == that result`. This passes at once; it guards Task 2.

- [ ] **Step 2: run them to see them fail.** `& $py -m pytest tests/test_lock_convert.py -q`. Expected: the new spy tests fail (`_layout` / `_TooDeep` not defined), the others error at import.
- [ ] **Step 3: implement.** Rename today's `layout` body to `_layout` with the extra keyword `shadow_aware: bool` (unused for now) and `limit`/`max_bytes` required keywords; the path refusal raises `_TooDeep` (same sentence). `layout` calls `_layout(..., shadow_aware=False)`, and on `_TooDeep` only, calls it again with `shadow_aware=True`; the second call's result or error is the answer. Update `layout`'s docstring to say there are two tries.
- [ ] **Step 4: run LOCKFILES.** Expected: all pass (the new rule does not exist yet, so the second try changes nothing).
- [ ] **Step 5: commit.** `git add backend/skillforge/conductor/lock_convert.py backend/tests/test_lock_convert.py`, message `feat: slice BU: layout tries a second time when the first refuses a path as too long`, ending with the trailer `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

### Task 2: the shadow-aware rule

**Files:** Modify `backend/skillforge/conductor/lock_convert.py`, `backend/tests/test_lock_convert.py`, `backend/tests/test_lock_convert_workspaces.py`.

**Interfaces:**
- Consumes: `_layout`, `_TooDeep`, `circle_graph`, `assert_valid`, `random_circular_graph` from Task 1.
- Produces: `_Place.needs: dict[str, set[str]]` (a new slot, empty at creation); inside `_layout` three nested functions, used only when `shadow_aware` is true: `note(asker: _Place, name: str, key: str, home: _Place) -> None`, `safe(slot: _Place, edge: Edge, wanted: list[Edge]) -> bool`, `pick(chain: list[_Place], edge: Edge) -> _Place`.

- [ ] **Step 1: write the failing tests.**
  - `test_the_six_package_circle_is_refused_by_the_first_rule_and_laid_out_by_the_second`: `pytest.raises(_TooDeep)` on `_layout(g, limit=MAX_PLACES, max_bytes=None, shadow_aware=False)`; then `tree = layout(g)`; `list(tree) == ["node_modules/a", "node_modules/b", "node_modules/b/node_modules/d", "node_modules/b/node_modules/d/node_modules/a", "node_modules/b/node_modules/d/node_modules/a/node_modules/b", "node_modules/b/node_modules/d/node_modules/d", "node_modules/d"]` (7 places, measured); `assert_valid(tree, top)`.
  - `test_two_versions_of_one_name_that_need_each_other_are_still_refused`: `_graph_from({"b@1": ("b@2",), "b@2": ("b@1",)}, ("b@2",))`; `pytest.raises(ConvertError, match="too deeply")`.
  - `test_a_sweep_of_circular_graphs_refuses_fewer_and_every_tree_written_is_valid`, parametrized `(names, versions, max_asks, roots, count, today, now)`: `("abcde", 2, 3, 3, 400, 9, 4)` and `("abcdef", 3, 4, 3, 300, 72, 55)`, `rng = random.Random(11)`. Count graphs where the first rule raises `_TooDeep` (`today`) and graphs where `layout` raises `ConvertError` (`now`); every tree `layout` returns goes through `assert_valid`. If the numbers differ, the generator was ported wrongly: fix the port, do not loosen the numbers.
  - In `test_lock_convert_workspaces.py`, `test_the_second_rule_never_puts_a_package_from_the_registry_where_it_would_hide_a_link`. Graph: packages `p1a` (name `p1`, 1.0.0, needs `edge("a","a1","1.0.0")` and `edge("s","sreg","1.0.0")`), `p1b` (`p1` 2.0.0), `sreg` (name `s`, 1.0.0, needs `edge("a","a2","2.0.0")`), `a1`, `a2` (name `a`, 1.0.0 and 2.0.0); top `(edge("p1","p1b","2.0.0"), edge("a","a2","2.0.0"))`; importers `importer("packages/w", "w", (edge("p1","p1a","1.0.0"), sibling("packages/s", "s")))` and `importer("packages/s", "s")`. Call `_layout(..., shadow_aware=True)`; assert the workspace's `s` (`resolve(tree, "packages/w", "s")`) is a link, `resolve(tree, "packages/w/node_modules/p1", "s")` is the registry `s` 1.0.0, and every non-link, non-importer entry finds each dependency at the version it asked (as the existing sweep in this file does).
- [ ] **Step 2: run them to see them fail** (`-k "six_package or each_other or sweep_of_circular or hide_a_link"`). Expected: the six-package test and the sweep fail (still refused), the workspace test may fail or pass by luck; the same-name test passes already.
- [ ] **Step 3: implement the rule in `_layout`.** In `ensure`'s registry branch collect `chain` while walking up (every place visited that has no child of that name, asker first). Today's choice stays when `shadow_aware` is false. When it is true and a different package holds the name somewhere up (`holder` found), `target = pick(chain, edge)`; with no holder the target is the top, as today. `pick` returns the first place in `chain` (lowest first) for which `safe` holds, else `chain[0]` (the asker). `safe(slot, edge, wanted)` holds when (1) every key in `slot.needs.get(edge.name, ())` equals `edge.key`, and (2) for each request in `wanted` (the placed package's own `_edges`), walking up from `slot` through `.parent`, the first place that has a child of that name has the requested key (no such place yet is fine). `note(asker, name, key, home)` adds `key` to `needs[name]` of each place from `asker` up to but **not including** `home`; call it (only when `shadow_aware`) after a request is resolved in all three ways: found a package with the right key (home = the place holding it), found the workspace link (home = the place holding the link), and a new copy placed (home = the target). Update the module and `layout` docstrings in two sentences each.
- [ ] **Step 4: run LOCKFILES.** Expected: all pass, including the existing long-path tests (`test_a_path_longer_than_the_lockfile_check_allows_is_refused_in_words_by_the_layout`, the workspace one) with no edits.
- [ ] **Step 5: commit** `feat: slice BU: a shadow-aware second rule lays out circular multi-version packages (A12)` with `git add` of the three files and the trailer.

### Task 3: deliberate breaks

**Files:** none kept (a temporary edit of `lock_convert.py`, restored each time with `git checkout -- backend/skillforge/conductor/lock_convert.py`; Task 2 is committed first).

- [ ] **Step 1: for each break below, edit, run LOCKFILES with `-x -q`, record which test failed (or "SURVIVED"), restore.** Breaks: (1) `safe` ignores `needs`; (2) `safe` checks only `slot.children` for the copy's own requests, not the way up; (3) `safe` always true; (4) `pick` takes the highest safe place instead of the lowest; (5) `layout` retries on every `ConvertError`; (6) the second try runs first; (7) `note` skipped for the workspace-link answer; (8) `note` skipped when a package is found; (9) `note` skipped when a copy is placed; (10) `pick` falls back to the top instead of the asker; (11) the no-holder case also uses `pick`; (12) the second try is called with `shadow_aware=False`.
- [ ] **Step 2: every break must be caught.** For a survivor, write the smallest test that kills it (add it to the file that owns the code), re-run, commit as `test: slice BU: ...`. If a break is equivalent to correct code, say so with the reason.
- [ ] **Step 3: record the count** (broken, caught, survived-then-killed) for the docs.

### Task 4: docs, full run, review

**Files:** Modify `docs/yarn-pnpm.md`, `docs/yarn-pnpm-workspaces.md`, `README.md`, `docs/roadmap.md`.

- [ ] **Step 1: docs.** `docs/yarn-pnpm.md`: add a short section "Circles with several versions (slice BU)" (what was refused, the sibling shadow in two sentences, the second try, the measured table, what stays refused) and replace the limit bullet that says "Not fixed in this slice" (near "A graph where packages need each other in a circle") with what is true now; `docs/yarn-pnpm-workspaces.md`: the bullet "a circular multi-version graph can be refused as 'nested too deeply'" says what is refused now; `README.md`: the Limits sentence "a few graphs where packages need each other in a circle ... although npm could lay them out" says the same; `docs/roadmap.md` row D2: the first cell ("Next: the audit-driven gaps (A12, then A5; ...") now says A12 is built in slice BU and A5 is next; "slices BC to BT are built" becomes "BC to BU"; add a "Slice BU is built too (...)" sentence after the slice BT one in the same style (what, numbers from the sweep, break count, what was not run, limits). Use exact-once edits; these rows are single very long lines.
- [ ] **Step 2: full backend run** `& $py -m pytest -n 6` from `backend/` in the background with a Monitor on its output (about 6½ minutes; do not edit docs while it runs, some tests read repo files). Expected: no failures; skips are the Docker/Linux ones. Record the counts. If anything outside LOCKFILES fails, run it alone before looking for a bug.
- [ ] **Step 3: web tests are not touched** (no frontend change); say "not run" in the roadmap sentence rather than claim them.
- [ ] **Step 4: one fresh reviewer** (`pr-review-toolkit:code-reviewer` agent) on `git diff b4aaea2..HEAD -- backend`, given the spec, with the question "can this write a tree where some package finds the wrong version, or change the output of a graph that works today?". Fix what is real; say what was not.
- [ ] **Step 5: commit docs** `docs: slice BU is built: circular multi-version packages in Yarn and pnpm layouts`, with the trailer. **Do not push**: report and ask first (the owner approves pushes).
