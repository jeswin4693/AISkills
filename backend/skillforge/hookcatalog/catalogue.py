"""The hook catalogue: the only hooks a plugin made by SkillForge can carry.

A hook runs a program on the person's machine every time its event happens, with the person's permissions and outside any sandbox.
So nobody types one and no model writes one: each entry here is a fixed Python script (standard library only, `scripts/`), a fixed
event, matcher and timeout, and a small set of typed **options** that are checked against a strict pattern and handed to the script as
separate command-line arguments (exec form, no shell), so an option can never become code.

A hook is started as `python -I <script> ...`: isolated mode puts neither the script's folder nor any `PYTHON*` variable on Python's
search path, so a `json.py` planted beside a script is never imported in its place (found by an independent review).

A plugin's `hooks/hooks.json` counts as *described* only when every hook in it is one of these entries with exactly the event,
matcher, timeout, command and arguments written here, and the script shipped beside it is the catalogue's script (compared by
SHA-256, line endings ignored). The hash an entry carries is a constant in this file, not "whatever the file on disk is": a script
changed on disk after installation is neither shipped nor accepted. Anything else is shown to the person and warned about, never trusted.

This module imports nothing from the rest of SkillForge so the validator, the composer and the risk diff can all use it.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

SCRIPTS = Path(__file__).parent / "scripts"
PLUGIN_ROOT = "${CLAUDE_PLUGIN_ROOT}"  # Claude Code replaces it with the folder the plugin is installed in
HOOKS_FILE = "hooks/hooks.json"
HOOKS_DIR = "hooks"
START_COMMAND = "python"
ISOLATED = ("-I",)  # python -I: no script folder and no PYTHON* variables on the search path


class CatalogueError(ValueError):
    """A hook or an option that the catalogue does not offer."""


@dataclass(frozen=True)
class Option:
    """One thing the person may choose for a hook. Each value must match `pattern` completely and is passed after `flag`."""

    key: str
    label: str
    help: str
    flag: str
    pattern: re.Pattern[str]
    max_items: int
    max_length: int
    required: bool = False  # the hook cannot be written without a value (the guard of a task suite needs its task)


@dataclass(frozen=True)
class HookEntry:
    id: str
    title: str
    summary: str  # one plain sentence: what it does
    event: str
    matcher: str  # "" means every tool
    effect: str  # "blocks": it can stop what Claude is about to do; "observes": it only looks
    sees: str  # what Claude Code hands it, in plain words
    timeout: int  # seconds
    script: str  # the file in `scripts/`
    sha256: str = ""  # the SHA-256 of the current script (line endings ignored): what "the catalogue's script" means, whatever is on disk
    powers: frozenset[str] = frozenset()  # what the script is allowed to do on the machine: a subset of {"write_files"}, proven by a test
    options: tuple[Option, ...] = ()
    fixed_args: tuple[str, ...] = ()  # arguments every use gets, after the script's path
    revision: int = 1
    earlier: frozenset[str] = field(default_factory=frozenset)  # SHA-256 of earlier revisions of the script that a plugin may still carry
    task_only: bool = False  # made only for the suite of an approved task plan, which carries the data it reads: the plugin composer never offers it (without its data it would stop every file change)
    needs: str = ""  # a file the plugin must carry for the hook to work, with `{task}` standing for the value of the option `task`: the plugin check warns when it is not there

    @property
    def on_failure(self) -> str | None:
        """What Claude Code does when this hook cannot run or exits 1: `"block"` for a hook that guards something (a guard that cannot
        run must not wave the action through), nothing for one that only looks. Checked in Claude Code 2.1.325 on 2026-11-23: with Python
        missing from the PATH, a hook without it let a read of `.env` through and nothing told the person; with it the action was blocked and
        the reason shown. Claude Code before 2.1.295 does not know the key, so there a hook that cannot start still lets the action through."""
        return "block" if self.effect == "blocks" else None

    @property
    def shipped_path(self) -> str:
        """Where the script sits inside a plugin."""
        return f"{HOOKS_DIR}/{self.id}.py"

    @property
    def command_path(self) -> str:
        """How `hooks.json` names the script (`${CLAUDE_PLUGIN_ROOT}` is the plugin's folder)."""
        return f"{PLUGIN_ROOT}/{self.shipped_path}"

    @property
    def head_args(self) -> list[str]:
        """The start of every use of this hook: isolated mode, the script, the fixed arguments."""
        return [*ISOLATED, self.command_path, *self.fixed_args]


# A file name or a pattern with * and ?: it cannot start with a dash (it could be read as a flag) and must hold a letter or a digit
# (a pattern of only wildcards would block every file).
_SECRET_PATTERN = re.compile(r"(?=.*[A-Za-z0-9])[A-Za-z0-9._*?][A-Za-z0-9._*?-]{0,59}")
_TASK_PATTERN = re.compile(r"task-[0-9a-f]{8}")  # the one shape a task suite's name has (matched with fullmatch: `$` would also match before a trailing line break)

CATALOGUE: dict[str, HookEntry] = {
    entry.id: entry
    for entry in (
        HookEntry(
            id="block-secret-files",
            title="Keep secret files out of reach",
            summary=(
                "Stops Claude's file tools (Read, Write, Edit, NotebookEdit) from using files that usually hold secrets: .env files, private keys, "
                "certificates, credential, token and state files. It judges the file's name only. It does not see Grep, Glob or shell commands, "
                "so `cat .env` or a search that prints it is not stopped."
            ),
            event="PreToolUse",
            matcher="Read|Write|Edit|NotebookEdit",
            effect="blocks",
            sees="the name of the tool and the path of the file it is about to use",
            timeout=10,
            script="block_secret_files.py",
            sha256="2c20aa726b4fbcf0442420b887923583c4ec6de8c7c1503e992c15eb34e4a4a6",
            revision=2,  # revision 1 let an event it could not read through (exit 1); it is deliberately not accepted any more
            options=(
                Option(
                    key="also", label="More file names to protect", flag="--also", pattern=_SECRET_PATTERN, max_items=10, max_length=60,
                    help="File names or patterns using * and ? (for example secrets.json or *.token): letters, digits and . _ - * ? only, not starting with a dash, with at least one letter or digit.",
                ),
            ),
        ),
        HookEntry(
            id="block-force-push",
            title="No forced git pushes",
            summary=(
                "Stops Claude from running a git push that forces (--force, -f, --force-with-lease, --mirror, or a +branch), including inside "
                "`bash -c`, a subshell or `powershell -Command`. It reads the command as text: an alias, a script, a variable or an encoded command "
                "that pushes is not seen, and the Monitor tool and background shells are not covered."
            ),
            event="PreToolUse",
            matcher="Bash|PowerShell",
            effect="blocks",
            sees="the name of the tool and the shell command Claude is about to run",
            timeout=10,
            script="block_force_push.py",
            sha256="0966f5e4f4f661773b2eabdc81e2b7ab871a78e2004bde474ac1a5619724a455",
            revision=2,  # revision 1 let an event it could not read through (exit 1) and missed an abbreviated --forc; neither is accepted any more
        ),
        HookEntry(
            id="log-tool-calls",
            title="Keep a log of the tools Claude used",
            summary=(
                "Adds one line (the time and the name of the tool, never what it was given) to tool-calls.log in the plugin's data folder after every "
                "tool call. The log is rotated at 1 MB."
            ),
            event="PostToolUse",
            matcher="",
            effect="observes",
            sees="the name of the tool that was just used",
            timeout=10,
            script="log_tool_calls.py",
            sha256="66df152a16c7ff650c2c7fe0e0d583ba8780a0c2f66e3df6b5d8115f03498d84",
            powers=frozenset({"write_files"}),
        ),
        HookEntry(
            id="enforce-task-files",
            title="Keep an approved task to its allowed files",
            summary=(
                "While an approved task plan is being carried out in a project (its folder .skillforge/tasks/<task>/ exists), stops Claude's file tools (Write, Edit, "
                "NotebookEdit) from changing a file that is not on the plan's allowed list, and from writing a phase's file before the files of the earlier phases exist. "
                "In a suite for a plan with phases the person must approve (the suite then also carries 'Record the person's approval'), it also waits for the person's recorded approval before the next "
                "phase's file and before the plan's own files may be changed, an approved file that changed afterwards no longer counts as approved, and the file tools may not write the approval records themselves. "
                "It judges the file's real path against a list the plugin carries. It does not see shell commands (`sed -i`, `echo > f`, `rm`), other tools or a program Claude starts."
            ),
            event="PreToolUse",
            matcher="Write|Edit|NotebookEdit",
            effect="blocks",
            sees="the name of the tool and the path of the file it is about to change",
            timeout=10,
            script="enforce_task_files.py",
            sha256="2e613ba538d70183147ff317823c2b5f3a069f80f3594d9d7965e2fb2de6860d",
            revision=2,  # revision 1 (slice AQ) reads a format 1 policy and knows no approvals; it is safe and only older, so a suite made before slice BN is still described
            earlier=frozenset({"735b1779aa28dbe4f8b50adb1458fe190633fd12d198a333fc126d4a5d59ae3d"}),
            options=(
                Option(
                    key="task", label="The task", flag="--task", pattern=_TASK_PATTERN, max_items=1, max_length=13, required=True,
                    help="The name of the task suite (task- and 8 lower-case hexadecimal characters). The suite writes it; nobody types it.",
                ),
            ),
            task_only=True,
            needs="skills/{task}/files/task-policy.json",
        ),
        HookEntry(
            id="record-approval",
            title="Record the person's approval of a phase",
            summary=(
                "While an approved task plan is being carried out in a project (its folder .skillforge/tasks/<task>/ exists), notices when the person types exactly `approve <task> <phase>` (the lines an editor extension puts in front of the typed words, such as the open file, are ignored) "
                "and writes a small marker file saying which file they approved (its SHA-256) and when, so the guard can wait for it. It looks at every prompt the person sends and does nothing "
                "unless the prompt holds this task's approval words (a slip in typing them gets one fixed line, and nothing is recorded); only then does it read the plan's policy, the earlier markers and "
                "the file being approved, to fingerprint it. It never blocks anything. It is not a signature: a program Claude starts could write the same file."
            ),
            event="UserPromptSubmit",
            matcher="",
            effect="observes",
            sees="the text of the prompt the person just sent",
            timeout=10,
            script="record_approval.py",
            sha256="2ba78bd11c0940c6af73027e00f1a85146a051a8faac81c0fa7404056a70268d",
            revision=2,  # revision 1 (slice BN) needed the whole prompt to be the phrase, so it recorded nothing in the VS Code extension (slice CH); it is safe and only older, so a suite made before slice CH is still described
            earlier=frozenset({"795f76f9699d2c517f4cfe7e191c0291908c64cd8f5c5098fdff5bc8897d13c9"}),
            powers=frozenset({"write_files"}),
            options=(
                Option(
                    key="task", label="The task", flag="--task", pattern=_TASK_PATTERN, max_items=1, max_length=13, required=True,
                    help="The name of the task suite (task- and 8 lower-case hexadecimal characters). The suite writes it; nobody types it.",
                ),
            ),
            task_only=True,
            needs="skills/{task}/files/task-policy.json",
        ),
    )
}


def get_entry(entry_id: str) -> HookEntry:
    try:
        return CATALOGUE[entry_id]
    except KeyError:
        raise CatalogueError(f"'{entry_id}' is not a hook in the catalogue. It offers: {', '.join(CATALOGUE)}.") from None


def _clean(options: Mapping[str, Sequence[str]] | None, entry: HookEntry) -> dict[str, list[str]]:
    """The options for `entry`, validated, or a CatalogueError that says what is wrong."""
    given = dict(options or {})
    known = {o.key: o for o in entry.options}
    unknown = sorted(set(given) - set(known))
    if unknown:
        raise CatalogueError(f"The hook '{entry.id}' has no option {', '.join(repr(k) for k in unknown)}. It has: {', '.join(known) or 'none'}.")
    out: dict[str, list[str]] = {}
    for key, option in known.items():
        values = given.get(key, [])
        if isinstance(values, str) or not isinstance(values, Sequence):
            raise CatalogueError(f"The option '{key}' of '{entry.id}' must be a list of text values.")
        if len(values) > option.max_items:
            raise CatalogueError(f"The option '{key}' of '{entry.id}' may hold at most {option.max_items} values.")
        if option.required and not values:
            raise CatalogueError(f"The hook '{entry.id}' needs the option '{key}'.")
        for value in values:
            if not isinstance(value, str) or len(value) > option.max_length or not option.pattern.fullmatch(value):
                shown = value[:30] if isinstance(value, str) else type(value).__name__
                raise CatalogueError(f"'{shown}' is not allowed in '{key}' of '{entry.id}'. {option.help}")
        if values:
            out[key] = list(dict.fromkeys(values))  # in the order given, each once
    return out


def render_args(entry: HookEntry, options: Mapping[str, Sequence[str]] | None = None) -> list[str]:
    """The `args` of the hook: `-I`, the script's path, the fixed arguments, then each option as `flag value`. Never joined into one string."""
    clean = _clean(options, entry)
    args = entry.head_args
    for option in entry.options:
        for value in clean.get(option.key, []):
            args += [option.flag, value]
    return args


def parse_args(entry: HookEntry, args: object) -> dict[str, list[str]] | None:
    """The options in `args` when they are exactly what `render_args` writes for this entry, otherwise None."""
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        return None
    head = entry.head_args
    if args[: len(head)] != head:
        return None
    rest = args[len(head):]
    flags = {o.flag: o for o in entry.options}
    options: dict[str, list[str]] = {}
    if len(rest) % 2:
        return None
    for flag, value in zip(rest[::2], rest[1::2]):
        if flag not in flags:
            return None
        options.setdefault(flags[flag].key, []).append(value)
    try:
        clean = _clean(options, entry)
    except CatalogueError:
        return None
    return clean if render_args(entry, clean) == args else None  # same order, no repeats: exactly what would be written


def hook_group(entry: HookEntry, options: Mapping[str, Sequence[str]] | None = None) -> dict:
    """The entry as one matcher group of `hooks.json`."""
    group: dict = {}
    if entry.matcher:
        group["matcher"] = entry.matcher
    hook: dict = {"type": "command", "command": START_COMMAND, "args": render_args(entry, options), "timeout": entry.timeout}
    if entry.on_failure:
        hook["onFailure"] = entry.on_failure
    group["hooks"] = [hook]
    return group


def _normal(data: bytes) -> bytes:
    """Line endings do not change what a script does: a Windows checkout may turn LF into CRLF, so compare with LF."""
    return data.replace(b"\r\n", b"\n")


def script_hash(data: bytes) -> str:
    return hashlib.sha256(_normal(data)).hexdigest()


def script_bytes(entry: HookEntry) -> bytes:
    """The catalogue's script for this entry, as it is shipped in a plugin (LF line endings). It must be the script the entry's hash names:
    a file changed on disk after installation is refused, never shipped."""
    data = _normal((SCRIPTS / entry.script).read_bytes())
    if script_hash(data) != entry.sha256:
        raise CatalogueError(
            f"The script of the hook '{entry.id}' on disk is not the one its pinned hash names, so it was not used: the installation was changed after it was made."
        )
    return data


def accepts(entry: HookEntry, data: bytes) -> bool:
    """Whether `data` is this entry's script: the one its pinned hash names, or an earlier revision still accepted. What is on disk decides nothing."""
    digest = script_hash(data)
    return digest == entry.sha256 or digest in entry.earlier


def entry_for_script_path(path: object) -> HookEntry | None:
    """The catalogue entry whose script a `hooks.json` command path names, if any."""
    if not isinstance(path, str):
        return None
    return next((e for e in CATALOGUE.values() if e.command_path == path), None)


def entry_for_args(args: object) -> HookEntry | None:
    """The catalogue entry a hook's `args` start: isolated mode, then the script's path."""
    if not isinstance(args, list) or len(args) < len(ISOLATED) + 1 or tuple(args[: len(ISOLATED)]) != ISOLATED:
        return None
    return entry_for_script_path(args[len(ISOLATED)])
