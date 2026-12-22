# Slice CQ: the last items for local use (design)

Date: 2026-12-22. Owner's scope (CLAUDE.md, 2026-12-08, repeated 2026-12-22): **local use only, on the owner's own computer; no deployment, no use by others.** The owner's request: "finish this project asap".

## Intent and why

Slice CP's close-out showed that the local product has no Blocker. What is left is a short list of things a real person on this one computer can still meet: a server that will not stop on Ctrl+C, messages that show Python's own words, one network blip that makes a grammar look missing for as long as the server runs, a web page on another site that can make the local server run its Docker probe, packages that a fresh install may pull in newer than the tested ones, and one real feature (Agent Builder) never walked with a real model. This slice does those six things in one batch, with one independent review, ONE full `gates.py --live` run and one push. Everything else stays written down as "not started".

## The six items

1. **The grammar list is read again after a failure.** `graph/languages.py` remembers one failed network read of the pack's manifest for the life of the process (`lru_cache` on `_manifest`) and each language's failed download the same way. After this slice a failed read is remembered for **60 seconds** (`MANIFEST_RETRY_S`), then asked again; a good read is kept for good. While it is failed the reason is the true one ("the list of grammars could not be read just now (is the network down?); it is tried again in a minute"), never "has no grammar named 'X'". A failed download expires after the same 60 seconds.
2. **Ctrl+C ends `serve` promptly.** Today a job that is working (a build in a model call, a sandbox run) keeps a non-daemon pool thread alive, and Python waits for it at exit; the shutdown also closes the database under it. After this slice: the job runner's threads are daemon threads (the process can end while one works), `Builder.close(grace_s=5.0)` first sets every job's stop flag (the slice CK machinery), waits up to `grace_s` for the jobs to end, and closes the database only if they did; otherwise it leaves the database for the process end. A job that did not end is already handled by the existing start-up rule (`recover_interrupted` marks every working row failed).
3. **No Python type name reaches a person.** About 25 messages say `(OSError)`, `(ValueError)`, ... One helper, `skillforge/plain.py::what_failed(exc)`, gives a short plain phrase; every message keeps its next step (free space, read-only file, ...). The type name stays in the server's log. A guard test (`ast`) fails on a new `type(<exception>).__name__` in a message.
4. **Another web page cannot make the local server work.** `GET /api/sandbox` starts a Docker probe; a plain request from a page on another site carries no `Origin`, so `security.py` lets it through. A browser marks such a request `Sec-Fetch-Site: cross-site`. In local mode the middleware now answers 403 to a request that is `cross-site` and has no trusted `Origin`, and to a request with an untrusted `Origin` whatever its method. The UI (ports 3000 on both loopback names, the browser suite's side ports through `SKILLFORGE_UI_ORIGINS`), command-line clients (no such header) and the API's own docs page are unaffected. The hosted version is not changed (its Google sign-in comes back as a cross-site navigation).
5. **The packages are fully locked.** `backend/constraints.txt` pins every package of the tested environment (`uv pip freeze` of the venv). The install commands in the README use `-c backend\constraints.txt`, so what sits under the 16 pinned packages is the tested set too. A guard test checks the file: only `==` lines, every package of the two requirements files in it with the same version, and (where installed) each version equal to the installed one.
6. **The sixth walk.** One real Agent Builder run with the real model and the real sandbox, and a real Ctrl+C on a server with a job working. Defects it shows are fixed in the same batch; its record goes to `docs/superpowers/plans/2026-12-22-sixth-walk.md`.

## Non-goals

- Deployment, the hosted version, Google sign-in, per-person keys (untouched).
- The rest of the evaluation's "E" list (a log file, `--version`, install-into-folder on a network path, port 3000 trust, pruning `graphs\`, the `conductor/rules.py` symlink read, the grammar download on first use, the API docs page) and the minors M1 to M7 of the close-out review: they stay "not started" on the roadmap, in words.
- Setting `--fetch-timeout` for the product's own sandbox installs (the failed live runs were a computer asleep, not a slow registry).

## Anti-goals (a failure even if it technically works)

- A stop that leaves a half-written file or a build marked "working" for ever.
- A message made vaguer by losing its type name: a person must still be told what to do.
- The UI or the browser suite refused by the new cross-site rule.
- A constraints file made from anything but the environment the tests ran on.
- A test that passes because it never ran the changed line (every fix is first seen failing, then broken on purpose).

## Approaches considered

| Item | Chosen | Not chosen, and why |
|---|---|---|
| 1 | a 60 s window: retry, no growth | never retry (the bug); retry on every call (each offline call would wait on the network) |
| 2 | daemon threads + stop flags + a short grace | `os._exit` after shutdown (skips the lock release and every `finally`); waiting for jobs (the hang) |
| 3 | one helper and a guard | rewording each message by hand with no guard (it comes back) |
| 4 | `Sec-Fetch-Site` plus `Origin` | a secret token on every request (the UI would have to carry it; no gain for a loopback-only server) |
| 5 | a constraints file used with `-c` | a second full lock (`-r`) that fails on Linux for Windows-only packages; leaving it half locked |

## What is left to the builder

The exact words of each plain phrase (they must not hold a path or a provider text), the tests' names, and the number of a retry window only where it is not named above.
