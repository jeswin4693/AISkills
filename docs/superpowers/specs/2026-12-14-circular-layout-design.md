# Slice BU: lay out circular multi-version packages (design)

**Size: a small change, written short.** Audit item **A12**, the first of the audit-driven gaps (the order is in [the roadmap](../../roadmap.md); A6 was slice BT). The owner asked for it on 2026-12-14 and
said "work on your own which is best": the approach below is **my call**, chosen by measurement, not agreed line by line.

## Why

When a project is locked by Yarn 1 or pnpm, "Check the change" turns the lockfile into an npm one ([yarn-pnpm.md](../../yarn-pnpm.md)). That needs a **layout**: a tree of `node_modules` folders in which
every package, walking up the folders the way Node does, finds each package it asked for at the right version (`lock_convert.layout`). Today a graph in which packages need each other **in a circle and
several versions of one package exist** can be refused as "nested too deeply", although a valid tree exists. The refusal is safe (nothing is installed, the person is told) but false.

## What was found (measured, not guessed; throwaway scripts, nothing in the repo)

- **The smallest failing graph has six packages** (`a`, `b`, `d`, two versions each; `d@2 → b@2 → d@1 → a@2 → d@2` is the circle).
- **The cause is a sibling shadow.** Packages in one `node_modules` folder see each other. Today a clashing copy always goes directly under the package that asks for it. In a circle that puts
  `d@2` beside `b@1`, which hides the `b@2` that `d@2` itself needs, so `d@2` needs a copy of `b@2` of its own, which brings its own clashes, and every trip round the circle is one more level until
  the path passes 300 characters. Put one level higher (beside `a@2` instead of inside it), the same graph lays out in 7 places and is valid (checked by hand and by a walk of the tree).
- **One kind can never be laid out, by anyone:** a package that asks for another version of **its own name** (`b@1` needs `b@2` and `b@2` needs `b@1`). Of 59 refusals in a first random run, 55 were
  this kind, so the audit's "45 of 300" very likely counts them. They stay refused.
- **Rules tried** on 400 small and 600 dense random circular graphs (seed 11; every tree written was checked by an independent walk, and **none was invalid**):

| Rule | Refused: 400 small | 300 dense (6 names x 3 versions) | 300 dense (8 x 3) |
|---|---|---|---|
| Today (nearest folder) | 9 | 72 | 76 |
| Highest folder that is safe | 6 | 79 | 84 |
| Lowest folder whose own needs are not hidden, checked **only in that folder** | 7 | 68 | 69 |
| Lowest folder whose own needs are not hidden, checked **the whole way up** | **4** | **55** | **58** |
| ... and then also the highest-folder rule | 4 | 54 | 58 |

- A brute-force search over every folder choice found a valid tree for **6 of the 9** small graphs that are refused today (none was proved impossible; 3 hit the search limit). On the dense graphs
  it could not decide (limit), and trying the highest folder first found fewer (4 of 9). So a plain search is slow and finds about as many as the rule (the rule lays out 5 of the 9 small graphs, the search 6; I did not check that the rule's 5 are among the search's 6).
- **Real frequency is not known.** No real lockfile has been seen failing; the fixtures and the real Yarn and pnpm files all lay out. This slice is about closing a measured false refusal, not a seen one.

## Goals / non-goals / anti-goals

- **Goal:** every project that is laid out today gets **byte for byte the same lockfile** (today's rule runs first and is not touched).
- **Goal:** when today's rule fails **only** with "nested too deeply", the layout is tried once more with the shadow-aware rule, and the result is used if it works.
- **Goal:** the work stays bounded: the second try is the same walk, so a hostile lockfile costs at most twice what it costs now, and the limits (20,000 places, 12,000,000 bytes, 300-character paths) apply to it too.
- **Non-goal:** matching npm's exact layout (it was never the goal: a valid one is). No search, no new library, no change to the container or `npm ci --ignore-scripts`. No second extra rule (it adds almost nothing).
- **Non-goal:** same-name circles; the sentence stays. The words say "nested too deeply" and that is still true of them.
- **Anti-goal:** a tree that is written but gives some package the wrong version. A package placed higher can hide a request that an already-placed package resolved further up, so the rule remembers
  what each folder's subtree has already asked for and never places a copy where it would change that answer.
- **Anti-goal:** the fallback hiding a different error. Only the path-length refusal triggers it; "more than N copies", "a lockfile of more than N bytes", "asks twice at two versions" and the
  workspace errors are final.

## Approaches

1. **Retry with a shadow-aware rule (picked).** Smallest change, deterministic, bounded, keeps every working project identical. Cost: about 60 lines in `lock_convert.layout`; it does not fix every
   graph (4 of 9 small and about 55 of 300 dense ones stay refused; some of those have no tree at all).
2. **A search over folder choices.** Finds a few more (6 of 9 small) but is slow in Python with a re-check at every step, has an exponential worst case that needs its own budget, and is far more
   code in a converter that reads hostile files. Rejected for now; the rule above can be a first move of it if it is ever needed.
3. **Do nothing and say it better.** Cheapest, and reasonable if circles like this never happen in real projects. Not chosen: the fix is small, safe and measured, and the limit stays documented.

## The design

- `layout` becomes a small wrapper over an inner function with a switch `shadow_aware`. Today's call runs with it off (the code path is today's code). If it raises the path-length refusal (a private
  subclass of `ConvertError`, same words), the inner function runs again with it on and its result or its refusal is the answer.
- **With it on,** when a request clashes (a different package of that name is on the way up), the candidate folders are the asker's own folder and each folder above it, **below** the one that holds the
  clashing package. The copy goes in the **lowest** candidate that is safe:
  1. no package already placed below that folder (or the folder's own occupant) has resolved the same name to a **different** key (each place keeps `needs: name -> keys` for itself and its ancestors
     up to where the name was found, filled whenever a request is resolved, including requests that a workspace link answers); and
  2. for every package **the copy itself asks for**, walking up from that folder finds either nothing yet or the right key (so nothing in that folder or above hides it).
  If no candidate is safe, the asker's own folder is used, as today.
- The workspace kinds (`ws`, `link`) keep working as they do: a workspace folder is a candidate like any other, a link holds nothing.

## Tests and checks

- The six-package graph above lays out and every request finds its package at the right version (the Node-style walk in `tests/test_lock_convert.py`); today's rule alone is shown to refuse it.
- The same-name circle is still refused with "too deeply"; "too many copies" and "too many bytes" are still refused and **do not** retry (a test that counts calls).
- Every graph that lays out today gives an **identical** result (the existing tests plus a seeded random sweep comparing both ways).
- A seeded random sweep of circular multi-version graphs: every tree written passes the walk; the fallback refuses **fewer** than today (numbers pinned from this design).
- Deliberate breaks, as every slice does (drop the `needs` rule, drop the whole-way-up check, retry on every error, retry first instead of second, forget the link answers): each must be caught.
- Docs: the limit in [yarn-pnpm.md](../../yarn-pnpm.md) and [yarn-pnpm-workspaces.md](../../yarn-pnpm-workspaces.md) says what is now laid out and what still is not; the roadmap row; no migration, no new library.

## Limits that stay (to be written in the docs)

- Some circular multi-version graphs are still refused as "nested too deeply": the same-name kind (no tree exists) and others a single fixed rule does not reach (about 4 of 400 small random graphs).
- Random graphs are not real lockfiles; the measured gain is on synthetic graphs. A pass is still evidence, not proof, and "installed" never means "safe".
