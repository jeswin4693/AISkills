# Slice BA, task 7: in a project that is a sub-folder, name the other path the way the project does (review item M6 of slice AZ)

Short design (a small change). Written 2026-12-08. Source of the problem: the independent review of slice AZ, item 6 in [docs/branch-commit.md](../../branch-commit.md).

## Intent and why

A person can open a **sub-folder** of a git repository as their project (for example `repo/sub/`). Every file the commit step talks about is named **from the project's folder** (`guide.md`), because that is
what the person sees on the page. But two sentences also name a **second** path, and that one came straight from the walk that starts at the **top of the repository**:

- *a case-only clash*: "'guide.md' differs only by upper and lower case from **'sub/Guide.md'**, which the repository already holds ..."
- *a link or submodule in the way*: "'linked/new.py' is inside **'sub/linked'**, which the repository holds as a link ..."

So one sentence used two spellings of one place, and the second was a name the person's project never uses (they would look for `sub/Guide.md` inside `sub/`). It is a wording problem only: the refusal itself is
correct. It is never an absolute path (a test pins that).

Reproduced first with real git (a project folder `sub` and one two levels deep, `a/b`): the failing tests show exactly the sentences above.

## Goals

- Inside the project, the other path is named **the way the project knows it**, quoted like the file: `'Guide.md'`, `'linked'`.
- A path that is **not inside the project** (the folder the project sits in, or one above it: for example the repository holds a file named `sub` where the project's folder is) has no project name. It keeps the
  repository's spelling and the sentence says from where it is counted: `'sub' (counted from the top of the repository)`.
- The words of an ordinary repository (the project is the repository: no prefix) are exactly what they were.

## Non-goals and anti-goals

- No change to which files are refused, or to any other sentence (the file the sentence is about was already named from the project).
- Never an absolute path, and never what git printed.
- No change to `_locate`: it must keep walking from the top (every git call runs from the top), and `detail` stays a path from the top; only the **words** change.

## Approaches considered

1. **A small pure helper that names a path from the top the project's way (chosen).** One rule, used by both sentences, unit-testable on its own and by real git. The sentence shape is unchanged.
2. Make `_locate` return a project-relative path. Wrong place: the walk is from the top on purpose, and a place above the project has no project-relative form at all.
3. Name every path from the top in every sentence (the file too). Then the person sees `sub/guide.md` in a list where the page shows `guide.md`. Worse for the person, and it changes every sentence.
4. Only document it. The doc already did; it is a mild confusion that is cheap to remove.

## The design

`conductor/commit.py::_as_the_project_names_it(path, prefix)`: if `path` starts with the project's prefix (`sub/`), return the rest, quoted. Otherwise return the path as given, quoted, followed by
` (counted from the top of the repository)`. The match is exact, case included (the prefix is a real folder name that git reported; a folder that merely begins with the same letters is not the project). With
no prefix every path starts with it, so nothing is cut and nothing is added (no special case is needed). The case-clash and the link-in-the-way sentences call it for the second path; the file in each sentence is
unchanged.

Tests (all in `tests/test_commit_look.py`): real git for a case clash on a file and on a folder, and for a link, at one and two levels deep; an ordinary-repository control with the exact words; a real-git test where
the repository holds a **file** named like the project's own folder (the "above the project" form); and a pure test of the rule (no prefix, one and two levels, the project's own folder, a folder that only begins
with the same letters, a different letter case).

## Left to the builder

The wording of the note; the set of deliberate breaks.

## Result (2026-12-08)

**Built as designed.** 7 new tests, all in `tests/test_commit_look.py`: six with real git (a case clash on a file and on a folder, and a link, each at one level and two levels deep; the ordinary-repository control; the "above the project" form) and one pure test of the rule. The code change is one small helper and two call sites in `conductor/commit.py`.

- **Watched failing first.** Six of the seven failed before the change, each for the reason in the review: `'guide.md' differs only by upper and lower case from 'sub/Guide.md'` and `'linked/new.py' is inside 'sub/linked'`. The control passes before and after on purpose, because it pins what must not change.
- **One branch was deleted before the breaks were run.** The first version of the helper had `if not prefix: return ...`. With no prefix every path starts with it and nothing is cut, so the branch gave the same answer as the general one and no break could tell them apart. It is gone, and the docstring says why.
- **A split sentence is pinned.** The case sentence became two string pieces; a break that drops the space between them is caught because two tests assert the whole ending ("... on every computer. Rename it by hand.").

**Deliberate breaks: 15, all caught the first time** (a path inside the project never recognised, nothing cut, one character too many, the prefix matched without regard to case or without its slash, a place above the project losing its note, naming the wrong place or losing its quotes, each of the two sentences going back to the repository's spelling or naming the file from the top, and the lost space).

**Not run for this task:** the full backend suite (planned once at the end of slice BA), the web and browser suites (no frontend code was touched; the page shows these sentences as plain text).
