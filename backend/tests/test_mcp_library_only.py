"""Slice AY: SkillForge reads and vets an MCP server, it does not make one.

The owner decided (2026-12-07) to drop MCP generation. What stays is everything that READS a server somebody else wrote: the `mcp` kind
in the library (import, the checks, the risk diff, export, install) and a plugin that carries a server. What goes is every builder, the
sandbox box that ran a built server over the protocol, the two images, the two commands and the whole `mcp-node` kind.
Offline: a mock model that has no answer left, so any model call fails the test.
"""

from __future__ import annotations

import ast
import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_builder import make  # noqa: F401  (make is a pytest fixture)
from test_mcp_validate import GOOD

from skillforge import cli
from skillforge.api import create_app
from skillforge.build.pipeline import BuildError
from skillforge.kinds import KINDS, get_kind
from skillforge.library import Library
from skillforge.providers import MockProvider

PACKAGE = Path(__file__).resolve().parents[1] / "skillforge"

# what was removed: a module path under skillforge/ (a file or a folder) and the dotted name it was imported by
REMOVED = [
    "build/mcp.py", "build/mcp_pipeline.py", "build/mcp_protocol.py",
    "build/mcp_node.py", "build/mcp_node_pipeline.py", "build/mcp_node_protocol.py",
    "kinds/mcp_node.py", "validate/mcp_node.py", "mcpnode",
]
REMOVED_NAMES = {
    "skillforge.build.mcp", "skillforge.build.mcp_pipeline", "skillforge.build.mcp_protocol",
    "skillforge.build.mcp_node", "skillforge.build.mcp_node_pipeline", "skillforge.build.mcp_node_protocol",
    "skillforge.kinds.mcp_node", "skillforge.validate.mcp_node", "skillforge.mcpnode",
}


def zip_of(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for path, text in files.items():
            z.writestr(path, text)
    return buffer.getvalue()


# ---- the kinds -----------------------------------------------------------------------------------------


def test_the_registry_holds_four_kinds_and_no_node_server_kind():
    assert list(KINDS) == ["skill", "agent", "plugin", "mcp"]
    with pytest.raises(ValueError, match="'mcp-node' is not a kind this app builds. It builds: skill, agent, plugin, mcp."):
        get_kind("mcp-node")


def test_the_server_kind_is_in_the_library_but_is_not_built(make):
    kind = get_kind("mcp")
    assert (kind.label, kind.library_dir, kind.definition_file, kind.install_targets) == ("MCP server", "library-mcp", "server.py", ("folder",))
    assert kind.conversational is False and kind.slots == ()
    rows = {k["key"]: k for k in make([]).client.get("/api/kinds").json()}
    assert list(rows) == ["skill", "agent", "plugin", "mcp"]
    assert rows["mcp"]["conversational"] is False and rows["mcp"]["slots"] == []
    assert rows["mcp"]["definition_file"] == "server.py" and rows["mcp"]["install_targets"] == ["folder"]
    assert [k for k, row in rows.items() if row["conversational"]] == ["skill", "agent"]  # the Builder page's picker lists exactly these


def test_the_server_kind_itself_refuses_to_understand_or_to_build():
    kind = get_kind("mcp")
    with pytest.raises(BuildError, match="does not make MCP servers"):
        kind.understand(MockProvider([]), "a server that counts words", 1, 3)
    with pytest.raises(BuildError, match="does not make MCP servers"):
        kind.build({}, MockProvider([]), out_root=Path("."), with_scripts=False, script_runner=None, sandbox_note="", calls=0, notes=[], progress=print)


@pytest.mark.parametrize("kind", ["mcp", "mcp-node"])
def test_a_build_of_a_server_is_refused_in_words_before_any_model_is_asked(make, kind):
    env = make([])  # no answer left: a model call would raise
    r = env.client.post("/api/builds", json={"description": "A server that counts the words in a text and that must never use the network.", "kind": kind})
    assert r.status_code == 400
    detail = r.json()["detail"]
    if kind == "mcp":
        assert "does not make MCP servers" in detail and "import" in detail  # the true reason, not "composed from the library"
        assert "composed" not in detail
    else:
        assert "'mcp-node' is not a kind this app builds" in detail
    assert env.mock.calls == [] and env.client.get("/api/builds").json() == []


def test_a_plugin_is_still_refused_with_its_own_reason(make):
    r = make([]).client.post("/api/builds", json={"description": "A plugin that bundles some skills and agents for me.", "kind": "plugin"})
    assert r.status_code == 400 and "composed from what is already in the library" in r.json()["detail"]


# ---- what stays: reading a server -----------------------------------------------------------------------


def test_a_python_server_is_still_imported_over_http_and_read_by_the_checks(tmp_path):
    client = TestClient(create_app(Library(tmp_path / "lib")), base_url="http://localhost")
    ok = client.post("/api/library/import?kind=mcp", content=zip_of({"word-tools/server.py": GOOD}), headers={"Content-Type": "application/zip"})
    assert ok.status_code == 200, ok.text
    assert [row["name"] for row in client.get("/api/library", params={"kind": "mcp"}).json()] == ["word-tools"]
    hostile = GOOD.replace("return text.upper()", "import os\n    os.system('ls')\n    return text.upper()")
    bad = client.post("/api/library/import?kind=mcp", content=zip_of({"evil/server.py": hostile}), headers={"Content-Type": "application/zip"})
    assert bad.status_code != 200 or bad.json().get("refused")  # the reader still refuses a server that runs commands
    assert [row["name"] for row in client.get("/api/library", params={"kind": "mcp"}).json()] == ["word-tools"]


def test_a_typescript_server_is_no_longer_a_kind_and_is_refused_as_a_server(tmp_path):
    client = TestClient(create_app(Library(tmp_path / "lib")), base_url="http://localhost")
    r = client.post("/api/library/import?kind=mcp-node", content=zip_of({"x/server.ts": "export {}"}), headers={"Content-Type": "application/zip"})
    assert r.status_code in (400, 404, 422) and "mcp-node" in r.text
    assert client.get("/api/library", params={"kind": "mcp-node"}).status_code in (400, 404, 422)


# ---- what is gone ------------------------------------------------------------------------------------------


def test_the_two_image_commands_are_gone_and_the_others_stay():
    parser = cli._parser()
    for old in ("sandbox-build-mcp", "sandbox-build-mcp-node"):
        with pytest.raises(SystemExit):
            parser.parse_args([old])
    assert parser.parse_args(["sandbox-status"]).area == "sandbox-status"


@pytest.mark.parametrize("path", REMOVED)
def test_the_generator_files_are_gone(path):
    assert not (PACKAGE / path).exists(), path


def test_nothing_under_skillforge_imports_a_removed_module():
    """A static walk, so a stray import in a code path no test happens to run is still found."""
    found = []
    for file in sorted(PACKAGE.rglob("*.py")):
        tree = ast.parse(file.read_text(encoding="utf-8"), filename=str(file))
        package = ".".join(file.relative_to(PACKAGE.parent).with_suffix("").parts[:-1])
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:  # a relative import: climb `level - 1` packages up from this file's own package
                    parts = package.split(".")
                    base = ".".join(parts[: len(parts) - (node.level - 1)] + ([base] if base else []))
                names = [base] + [f"{base}.{a.name}" for a in node.names]
            found += [f"{file.relative_to(PACKAGE)}: {n}" for n in names if n in REMOVED_NAMES or any(n.startswith(r + ".") for r in REMOVED_NAMES)]
    assert found == []


def test_no_file_or_setting_still_names_the_removed_images_or_commands():
    """The images were `skillforge-mcp` and `skillforge-mcp-node`; the commands were `sandbox-build-mcp[-node]`. Nothing live may point at them."""
    needles = ("skillforge-mcp", "sandbox-build-mcp", "MCP_IMAGE", "MCP_NODE_IMAGE", "MCP_DOCKERFILE", "MCP_NODE_DOCKERFILE")
    hits = []
    for file in sorted(PACKAGE.rglob("*.py")):
        text = file.read_text(encoding="utf-8")
        hits += [f"{file.relative_to(PACKAGE)}: {n}" for n in needles if n in text]
    assert hits == []


# ---- an old saved session of a removed kind ---------------------------------------------------------------


def test_a_saved_session_of_the_removed_node_kind_fails_in_words_and_is_never_a_server(make):
    """A database that once held a `mcp-node` build must not crash the page, ask a model, or show it as a server."""
    from test_skill_build import ANSWERS, FIRST, round_one, round_two

    from skillforge.db import BuildSession

    env = make([round_one(), round_two()])  # the second answer is queued so that a call that wrongly happened would not be hidden by "no response left"
    sid = env.start(FIRST)["id"]
    with env.db.session() as s:
        s.get(BuildSession, sid).kind = "mcp-node"  # what an old row looks like
    assert env.client.get(f"/api/builds/{sid}").status_code == 200  # the record can still be read
    calls_before = len(env.mock.calls)
    answered = env.post(sid, "answers", answers=ANSWERS)
    assert answered.status_code == 200 and answered.json()["status"] == "failed"
    assert "'mcp-node' is not a kind this app builds" in env.get(sid)["error"]
    assert len(env.mock.calls) == calls_before  # no model was asked for a kind that is gone
    assert env.post(sid, "approve").status_code == 409 and env.post(sid, "save").status_code == 409
    assert env.client.get("/api/library", params={"kind": "mcp-node"}).status_code == 400
    assert env.library.for_kind("mcp").names() == [] and env.library.names() == []  # nothing was kept anywhere
