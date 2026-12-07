# Drop MCP generation (slice AY) Plan

**Decision (the owner, 2026-12-07):** SkillForge does not generate MCP servers any more. The owner asked whether the app could "generate a MCP server for anything I ask in chat", saw that it could not (it made small, text-only, Python or Node tool servers, and a tool that reaches the network could only ever be a DRAFT, because the test box has no network), and asked to drop it and clean up everything MCP-related.

**Goal:** remove everything that *writes* an MCP server (the builders, the box that tests one over the protocol, the two images, the two commands, the whole Node kind) and keep everything that *reads* one: importing a Python MCP server somebody else wrote, the library checks and risk diff for it, and a plugin that carries one.

## The boundary, and why it is here

| Goes | Stays | Why it stays |
|---|---|---|
| `build/mcp.py`, `mcp_pipeline.py`, `mcp_protocol.py` (the Python builder and its protocol runner) | `validate/mcp.py` (the library's reader of a Python server) | A plugin can carry a server from the library (slice 4a: `library/plugin.py`, `validate/plugin.py` import it). The browser suite imports a hand-written server for that step. |
| `build/mcp_node*.py`, `kinds/mcp_node.py`, `validate/mcp_node.py`, `mcpnode/` (the whole `mcp-node` kind) | the `mcp` kind in the registry, as a library-only kind | The kind decides the library folder, the install target and the definition check. It becomes `conversational = False`, the same switch the plugin kind uses, so the Builder refuses it and the page's kind picker drops it by itself. |
| `sandbox-build-mcp` and `sandbox-build-mcp-node` (CLI), `MCP_*` in `sandbox/images.py` | the rest of `sandbox/images.py` | It also holds the runners for skill scripts. |
| the Node branches of `library/risk.py` (`.ts` servers, `_package_changes`) | the Python server's risk diff | same reason as the reader |
| `ResultCard`'s "run over the MCP protocol" text | the composer's MCP picker, the plugin preview | they are about a plugin carrying a server |
| `docs/mcp-builder.md`, `docs/mcp-builder-node.md`, their tests | `docs/plugin-builder.md` (the carrying part) | |

**Why `mcp-node` goes whole and `mcp` stays:** the Node checker (`validate/mcp_node.py`, 1,163 lines) only accepts a server that carries the generator's own pinned lockfile, and Node servers were "not in plugins yet". Without the generator nothing can ever pass it. The Python reader judges any single-file server, whoever wrote it.

**Nothing of the owner's is stranded:** their data folder has no `library-mcp` or `library-mcp-node` folder, and their database holds only 6 skill and 2 agent build sessions (read-only look, 2026-12-07). A saved build session of a removed kind fails in words ("'mcp-node' is not a kind this app builds") when it is touched; it is never listed as a server.

## Steps (each ends with its tests green; one commit per logical step)

1. **Tests first, for what is new:** `GET /api/kinds` lists `skill, agent, plugin, mcp` with `mcp.conversational == false` and no `slots`; a build of kind `mcp` or `mcp-node` is refused with a plain reason before any model is asked; `library import?kind=mcp` still works and still runs the reader; a plugin still carries a server; the CLI has no `sandbox-build-mcp*`; nothing under `skillforge/` imports a removed module.
2. `kinds/mcp.py` becomes library-only (`conversational = False`, `slots = ()`, `understand` and `build` raise `BuildError`); `Kind` gets one optional `not_built_reason` so the Builder's refusal says the true thing for each kind (a plugin is composed; an MCP server is not made here). Remove `McpNodeKind` from the registry.
3. Delete the six builder modules, `kinds/mcp_node.py`, `validate/mcp_node.py`, `mcpnode/`; trim `validate/__init__.py`, `library/risk.py`, `sandbox/images.py`, `cli.py`, `conftest.py`; drop what is dead in `validate/mcp.py` only if nothing else reads it.
4. Delete the seven test files that only tested the generator; trim the others (`test_mcp_kind.py`, `test_names.py`, `test_kinds.py`, `test_api.py`, `test_agent_kind.py`, `test_keep_answered.py`, `test_library_delete_api.py`, `test_repository_api.py`); keep every reader, risk-diff, plugin-carrying and security test.
5. Page: drop the generator text in `ResultCard.tsx`; keep the composer and the library's MCP tab.
6. Docs: delete the two builder docs; note the removal (with the commit that still has the code) in `component-factory.md`, `plugin-builder.md`, `README.md`, `CLAUDE.md`, `docs/roadmap.md`; leave the historical plans and specs as they are.
7. Verify: full backend, web unit tests and typecheck, the browser suite (it covers the plugin-carries-a-server step), a read of every remaining "mcp" mention, and a search that nothing still imports a removed module.

## What is not done, on purpose

- **No independent review:** this slice removes code and adds no new behaviour except one refusal; the checks are the full suites and the search above. Say so in the final message.
- **The old Docker images stay on the owner's machine** (`skillforge-mcp:2.3.0`, `skillforge-mcp-node:*`) if they were ever built; removing them is `docker rmi` and is theirs to run (nothing here touches Docker).

## As built (2026-12-07)

All seven steps are done. Where the work differs from the plan above, and what the checks showed:

- **`docs/mcp-builder.md` was moved, not deleted.** Five other pages (`library.md`, `validate.md`, `plugin-builder.md`, `ui.md`, `component-factory.md`) link to it for what a server's checks look at, and that part stays true. So it became [`docs/mcp-servers.md`](../../mcp-servers.md) (`git mv`, then rewritten for the reading side only) and every link was repointed; the Node guide was deleted. The two history sections in `component-factory.md` and rows R and U in the roadmap are kept and marked as removed, with `git show b40eb3d:docs/...` for the old text.
- **More came out than the plan listed:** the builder's allow-list in `validate/mcp.py` (`SAFE_MODULES`, `allow_list_problems` and the constants only it used; 51 lines, no reader of it was left), the `never_start_a_container_by_accident` fixture in `conftest.py` (it patched a module that no longer exists), and the `_build_image` helper with the `subprocess` import in `cli.py`.
- **`Kind.not_built_reason`** was added as planned. Because the Builder now refuses `mcp` before it looks at a seed, the route no longer reaches `check_seed`'s "Only skills and agents can cite" message, so that guard has its own direct test instead.
- **`test_mcp_kind.py` was rebuilt** around imported servers (it used to drive the generator); its risk-diff tests are untouched.
- **A claim was verified before it was written down:** an old session of kind `mcp-node` can still be read, and answering it ends it as `failed` with "'mcp-node' is not a kind this app builds" and no model call (`test_mcp_library_only.py`).
- **Left in place on purpose:** `ServerFacts.imported` and `.refs` (plain facts the analyzer records; only the removed allow-list read them), and the old Docker images on any machine that built them (`docker rmi`, the owner's to run).

**Numbers.** 53 files changed, 245 lines added and 5,876 removed. Backend 5,842 passed, 12 skipped (was 6,253: 427 tests were in the seven deleted files, 6 were removed from kept files, 22 were added: 6,253 − 427 − 6 + 22 = 5,842). Web 703 and a clean typecheck. Browser suite 182 of 182 on a rebuilt UI (it still covers a hand-written server going into a plugin). **10 deliberate breaks, all caught** (the kind becomes buildable, gets a slot back, loses its refusal wording, the Builder ignores the kind's own reason, a second server kind is registered, a module imports a removed one, a removed command comes back, the reader stops refusing a server that runs commands, the risk diff stops reading tools, an unknown kind falls back to a skill); one pattern in my script did not match at first and was fixed, not a surviving test. No independent review, as planned.
