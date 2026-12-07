"""The MCP server kind: a folder with a `server.py` (a Python MCP server) that is kept in the library and installs as a folder copy.

This kind only READS a server. SkillForge does not make MCP servers (the owner dropped generation, 2026-12-07): a person brings one
somebody else wrote, the library checks it by reading the code (`validate/mcp.py`) and keeps it with a risk diff on every new
version, and a plugin can carry it. Nothing here is ever run by this app, and installing copies the folder to a place the person
chooses; the README has the one command that adds it to Claude Code.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from ..build.models import RequirementSpec
from ..build.pipeline import BuildError, Round
from ..build.scripts import ScriptRunner
from ..providers.base import LLMProvider
from ..validate.mcp import mcp_name_of
from .base import BuildOutcome, Kind

NOT_MADE = (
    "SkillForge does not make MCP servers. Bring one that is already written: import its Python server.py into the library to have it "
    "checked, and a plugin can carry it from there."
)


class McpKind(Kind):
    key = "mcp"
    label = "MCP server"
    library_dir = "library-mcp"
    definition_file = "server.py"
    personal_label = ""  # nothing is written into Claude's settings: an MCP server is installed into a folder you choose
    install_targets = ("folder",)
    slots = ()
    conversational = False
    not_built_reason = NOT_MADE

    def name_of(self, files: Mapping[str, bytes]) -> str | None:
        return mcp_name_of(files)

    def personal_dir(self) -> Path:
        raise ValueError("An MCP server is installed into a folder you choose; adding it to Claude Code is a command you run.")

    def understand(
        self, provider: LLMProvider, words: str, round_no: int, max_rounds: int, previous: RequirementSpec | None = None,
    ) -> Round:
        raise BuildError(NOT_MADE)

    def build(
        self, spec: dict, provider: LLMProvider, *, out_root: Path, with_scripts: bool, script_runner: ScriptRunner | None,
        sandbox_note: str, calls: int, notes: list[str], progress: Callable[[str], None],
    ) -> BuildOutcome:
        raise BuildError(NOT_MADE)
