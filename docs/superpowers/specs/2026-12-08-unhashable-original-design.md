# Slice BA, task 6: a file whose original git refused to hash is not called an edit of the person's (review item M5 of slice AZ)

Short design (a small change). Written 2026-12-08. Source of the problem: the independent review of slice AZ, item 5 in [docs/branch-commit.md](../../branch-commit.md).

## Intent and why

The look compares each edited file's **original** (what it held before the change) with the last commit. It hashes the original "the way git would store it" and, if that is not the last commit's blob, it refuses the file as
"had changes of your own that are not committed". The review said: if git cannot hash the original at all (its example: `core.safecrlf=true` refuses it), the hash is `None`, `None` is "not the last commit's blob", and the person
is told they edited a file nobody says they edited.

**The review's example does not reproduce, and that was found before anything was changed** (real git 2.53, scratch repositories, a scratch home):

- `git hash-object --stdin --path=a.py` **without `-w`** (the only form the look uses: it writes nothing) **never refuses** for `core.safecrlf=true`: CRLF content under `autocrlf=input` and LF content under `autocrlf=true` both exit 0. The same call **with `-w`** exits 128 ("CRLF would be replaced by LF" / "LF would be replaced by CRLF"). git checks the round trip only when it writes.
- A `working-tree-encoding` attribute with content that is not valid in that encoding prints `error: failed to encode ...` and **still exits 0** without `-w` (it exits 128 with `-w`).

So with the settings the review named, `blob_of` returns `None` essentially never in the look, and a real repository cannot reach the false sentence. The logic is still wrong (a refused hash is treated as a difference), and it can be reached by a git that refuses for any other reason, so it is
fixed and tested with a faked answer, the way two earlier breaks (C18, C19 of slice AZ) were, because real git cannot tell the cases apart.

What a person with `core.safecrlf=true` really meets is **different**, and was found by running the whole flow (look, then commit) on real git:

- The look is **clean**: it promises the commit is allowed.
- After the person confirms, the commit's own `hash-object -w` refuses the new content, and the commit fails safely: **no branch, nothing changed, a retry is allowed** (reproduced with `core.autocrlf=true` + a file with a bare LF, and with `core.autocrlf=input` + a file holding CRLF).
- The words were "git could not store 'a.py', so no branch was made.": true, but they did not say why.

## Goals

- A refused hash of the original is **not** called an edit of the person's. The look says that the original could not be prepared, that it therefore cannot be compared with the last commit, and what to do. It keeps the better existing reason when the last commit holds the original exactly as it is (the as-is comparison still goes first).
- The commit step's refusal to store a file names the likely cause (a line-ending setting such as `core.safecrlf`) and what to do, and no other failure's words change.
- No path and nothing git printed is in any of these words.

## Non-goals and anti-goals

- The look does **not** try to foresee a refusal that only happens when git writes an object: it writes nothing, and that promise stays. The late refusal is safe and is now explained.
- No repository is refused up front because it has `core.safecrlf=true`: most of them have consistent files and commit fine.
- No guess about the cause beyond "for example a line-ending setting": the words say "for example", as the sibling sentence for the new content already did.

## Approaches considered

1. **Fix the logic with a faked test, and name the likely cause in the commit's refusal (chosen).** Small, honest about what real git does, and leaves the preview's "writes nothing" rule alone.
2. Make the look foresee the refusal by hashing with `-w` into a **throwaway object folder** (`GIT_OBJECT_DIRECTORY` in the scratch folder with the real objects as an alternate). Faithful, and it would also make the look's blob ids exactly the commit's. But it changes the cleaned environment of every call, and the look would start writing (to the scratch folder). Too large for a Minor item; recorded as a possible later step.
3. Refuse every repository with `core.safecrlf=true` up front. Blocks people whose files are fine.
4. Only document it. Leaves a false claim in the code that a faked-git test shows.

## The design

- `conductor/commit.py`, the look: after the as-is comparison, a new branch for "the original was given, and its hash was refused (`None`)" with its own sentence: *'a.py' as it was before this change could not be prepared the way git would store it (for example a line-ending setting refused it), so it cannot be compared with the repository's last commit and this step cannot tell whether you edited it. Commit it with git itself, or undo this apply.* The own-edit sentence stays for an original that hashed and differed.
- `conductor/commit.py::_object` takes an optional `hint`; only the store step passes one: *" (for example a line-ending setting such as core.safecrlf refused it; commit it with git itself)"*. Every other object failure keeps its plain words, and a test pins both.
- Tests: faked-hash tests in `tests/test_commit_look.py` (the original refused, refused both ways, the as-is equal case, the new content refused, the real edit); a real-git test in `tests/test_commit_make.py` (both strict settings: look clean, commit refused with the cause, nothing written anywhere); and two pure tests of `_object`'s words.

## Left to the builder

The wording; the set of deliberate breaks.

## Result (2026-12-08)

**Built as designed.** 11 new tests (7 in `tests/test_commit_look.py`, 4 in `tests/test_commit_make.py`); the code change is two small edits in `conductor/commit.py`.

- **The review's example was not reproducible, and the doc now says so.** The finding in [docs/branch-commit.md](../../branch-commit.md) said `core.safecrlf=true` makes the original unhashable. With real git 2.53 it does not: the look's read-only hash never refuses. The wrong sentence is therefore reachable only if git refuses for some other reason, and it is tested with a faked refusal (`refusing_hash_of`), the same way C18 and C19 of slice AZ were.
- **What a person really meets with `core.safecrlf=true`** is a clean preview and then a refusal at the commit's write. It was already safe (no branch, nothing changed, a retry is allowed, `started_ref` False) and is now explained: the words name a line-ending setting such as `core.safecrlf` and say to commit with git itself. Two parametrized real-git cases (`autocrlf = true` with a bare LF, `autocrlf = input` with CRLF) check the words, that no path is in them, and that the repository is byte for byte unchanged.
- **The look still writes nothing.** Foreseeing a write-time refusal would need a throwaway object folder (approach 2 above); it is not built, and the limit is written in the doc.
- **An honest note about one guard.** `s.original is not None` in the new branch is redundant for every consistent input (an added file has no original and is refused earlier when the last commit holds it). It is kept because it makes the words true: for an edit with no original git was never asked, so "git refused" must not be said. A test with a deliberately inconsistent `Staged` pins that.

**Deliberate breaks: 15, all caught in the end.** 13 were caught the first time (the refused original called an edit again; every different original called unpreparable; the as-is comparison never or always answering; five wordings; the hint ignored, absent, on every failure, not naming the setting, or in the wrong place). **2 survived and were strengthened:** W3 (the guard above; a new test with an edit that has no original) and W14 (the hint did not say what to do; the real-git test now asserts "commit it with git itself"). Both re-run and caught.

**Not run for this task:** the full backend suite (it is planned once at the end of slice BA), web and browser suites (no frontend code was touched).
