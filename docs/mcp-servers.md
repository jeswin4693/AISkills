# MCP servers in the library (read and checked, not made)

**SkillForge does not make MCP servers.** It used to: a Python builder (Component Factory Phase 3) and a Node one (Phase 3b). The owner
dropped generation on 2026-12-07 (slice AY, [plan](superpowers/plans/2026-12-07-drop-mcp-generation.md)), after seeing that the
builders made only small, text-only tool servers, and that a tool which reaches the network could only ever be a DRAFT (the test box has
no network).

What stays is everything that **reads** a server somebody else wrote. A server is code that you run on your own machine, with no
sandbox, once you add it to Claude Code, so reading it before you do is worth keeping.

| Stays | Where |
|---|---|
| The `mcp` kind in the library: import, versions, rescan, rollback, export, install, delete | `kinds/mcp.py` (`library-mcp`, definition file `server.py`, installs into a folder only) |
| The library reader that checks a Python `server.py` by reading it (nothing runs) | `validate/mcp.py` |
| The risk diff on every new version of a server | `library/risk.py` |
| A plugin that carries a server from the library | `library/plugin.py`, [plugin-builder.md](plugin-builder.md) |

| Gone | Why |
|---|---|
| The Python builder and the box that started a built server over the real MCP protocol (`build/mcp*.py`) | Nothing makes a server any more |
| The whole `mcp-node` kind (`build/mcp_node*.py`, `kinds/mcp_node.py`, `validate/mcp_node.py`, `mcpnode/`) | Its checker accepted only a server that carried the generator's own pinned lockfile, so without the generator nothing could pass it; Node servers were never in plugins |
| `python -m skillforge sandbox-build-mcp` and `sandbox-build-mcp-node`, the two images (`skillforge-mcp:2.3.0`, `skillforge-mcp-node:*`) | They only built the test boxes for generated servers. The images stay on a machine that built them until `docker rmi` is run; nothing here touches Docker |
| The Builder page's "MCP server" choice | The `mcp` kind is `conversational = False`, the same switch the plugin kind uses, so the Builder refuses it and the page's picker leaves it out |

The old code is in git: the last commit that still has it is `b40eb3d` (`git show b40eb3d:docs/mcp-builder.md` reads the old guide,
`git show b40eb3d:docs/mcp-builder-node.md` the Node one). A request to build a server now fails at once, before any model is asked:
*"SkillForge does not make MCP servers. Bring one that is already written: import its Python server.py into the library to have it
checked, and a plugin can carry it from there."* An old saved build session of the removed kind `mcp-node` can still be read, but when it
is answered it ends as **failed** with *"'mcp-node' is not a kind this app builds"*, asks no model, and nothing is kept as a server
(`test_mcp_library_only.py`).

## Bringing a server in

On the Library page choose the **MCP servers** tab and import a `.zip` of the server's folder (or `POST /api/library/import?kind=mcp` with the zip as the
body). The folder holds a `server.py`; a zip's single top folder is unwrapped. The import is **checked first** and refused if a check fails;
the library is not touched. The kept version is the next `v<N>`, with a risk diff against the one before it.

**Install** copies the folder to a place you choose, and never replaces one without `force` (a backup is made first). Then run the
command that adds it to Claude Code yourself: it changes your settings, so the app never runs it:
`claude mcp add <name> -e KEY=value -- python <path>\server.py` (from `claude mcp add --help`, CLI 2.1.325).

## The checks (all by code, none by asking a model)

The library reader (`validate/mcp.py`) runs for every server kept or imported. It reads `server.py` with `ast`, by syntax. It resolves
imports and aliases first (`from os import system`, `import os as o`, `importlib`, `builtins`), then classifies every name the code
touches, **the import itself included**: it is the import that is flagged, not only the call.

| Fails | Warns |
|---|---|
| it does not parse; no `MCPServer`, no tool, no `mcp.run()`, more than one server; the folder name differs from the server name | a tool without a description |
| it starts programs (`subprocess`, `os.system`, `os.exec*`, `asyncio` subprocesses, `mcp.client`, `posix`, `nt` ...) | it can reach the network (`socket`, `urllib.request`, `ssl`, `asyncio.open_connection` ...) |
| code built from text or reaching Python's internals (`eval`, `exec`, `__import__`, `importlib`, `builtins`, `pickle`, `ctypes`, `globals`, `vars`, `getattr` with a computed name, dunder attributes, `.sys` / `.modules`) | it can write or delete files (any spelling of `open` with a writing or unknown mode, `os.write`, `shutil`, `sqlite3`, `tempfile`, `Path.write_text` ...) |
| a key written in the code, **also in pieces, as bytes or built with `+`** (OpenAI, Google, GitHub, GitLab, Slack, AWS, Stripe, PyPI, Hugging Face, npm, private keys, bearer and signed tokens); the report never repeats it | a package outside the standard library and `mcp`; an environment variable read by a computed name; a name used but never defined |
| an **encoding declaration or byte-order mark** that changes how Python reads the file (the checks would read something other than what runs) | `requirements.txt` naming a package other than `mcp==<version>` |
| **any other code beside `server.py`** (`colorsys.py`, `mcp/__init__.py`, `sitecustomize.py`, `.pth`, `.so`, `scripts/`, `bin/`): `python server.py` imports its neighbours first, and the checks never read them | |
| `requirements.txt` with an option, a URL or a VCS line (`--extra-index-url`, `git+https://...`) | |

**It cannot prove a file safe.** It is a best-effort reading by syntax, and someone determined may still hide something from it. Read a
server you did not write before you add it.

**Not run is never passed.** Nothing here starts a server, so there is no "it works" result for one: passing the checks says the file was
read and nothing on the list was found.

## The risk diff

`library diff` (and the page) compares two versions of a server by reading both: a changed `server.py` is called "code that runs on your
machine"; a new capability (network, writes, commands) is **riskier**; a new tool is "something to look at"; a new environment variable is
**riskier**; a construct the analysis cannot follow is **riskier** when it first appears; a removed tool or variable is safer. A new code
file beside `server.py` is riskier too, even if `server.py` did not change. Aliases are followed, so a renamed import cannot hide a new
capability.

## Facts settled by a real install (2026-11-20, `pip install mcp` in a scratch venv)

These shape what the reader looks for.

- The official package is **`mcp` 2.3.0**. `FastMCP` is gone in 2.x: the class is **`MCPServer`**, `from mcp.server.mcpserver import MCPServer` (1.x had `mcp.server.fastmcp.FastMCP`).
- `MCPServer("name", instructions=...)`, `@mcp.tool()` (the docstring is the description; the type hints become the input schema), `mcp.run()` serves over stdio.
- `ToolAnnotations(read_only_hint, destructive_hint, idempotent_hint, open_world_hint, title)`, all defaulting to `None`.
- **A server started through `stdio_client` does not inherit the caller's environment.** A secret reaches it only if passed by name in `env`.

## Limits (honest)

- **A server from outside cannot be proven safe by reading it.** The reader is best-effort; read what you add.
- **Python only, one file.** There is no reader for TypeScript or other servers, and a server with code beside `server.py` fails.
- **Tools registered in another way** are followed only for the usual `mcp.tool()(fn)` form.
- Passing the checks is not proof the server does what its description says.
