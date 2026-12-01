"""SkillForge hook: enforce-task-files.

Runs before Claude's file tools (Write, Edit, NotebookEdit) while an approved task plan is being carried out, and stops a change to a file that is not on the plan's
allowed list. It also stops a phase's file from being written before the files of the earlier phases exist. It reads one JSON event on stdin and exits 2 (which blocks)
with the reason on stderr, or 0 (which says nothing).

WHEN IT IS ON: only while the folder `.skillforge/tasks/<task>/` exists in the project folder. A plugin's hooks run in every project while the plugin is enabled, so a guard
that was always on would stop every file change everywhere. Without that folder it lets everything through. The task is named by `--task task-xxxxxxxx` (written by the suite).
The project folder is `CLAUDE_PROJECT_DIR`; where that is missing, the event's working folder, or the nearest folder above it that holds the task folder.
"The folder is not there" is the only answer that switches it off: if the system gives any other answer, the guard BLOCKS (a path longer than 259 characters on Windows made
`os.path.isdir` say no, and the guard was off without a word: found by an independent review).

WHAT IT READS: a data file in the plugin, `skills/<task>/files/task-policy.json`: the allowed files and the phase files in order. It is parsed, never evaluated, and checked
strictly: a policy that is missing, damaged or for another task BLOCKS (a guard that cannot see its list does not wave things through). It writes no file, uses no network and
starts no program. If it cannot be started at all (python is not on the PATH), the hooks file says onFailure "block". It needs Python 3.8 or newer: before that,
`os.path.realpath` does not follow links and junctions on Windows, so it blocks.

HOW IT JUDGES: the file's real path is worked out (`..`, links and junctions followed) and made relative to the project folder; that is compared with the list EXACTLY, with no
folding of case at all. For a file that exists, the real path already carries the name the system holds it under, so `SRC\\UTIL.PY` is the listed `src/util.py` on Windows; for a
file that does not exist yet the case must match the list (a folder can be case-sensitive even on Windows, and then another spelling is another file). An allow-list needs no
knowledge of aliases: a spelling that is not on the list does not match and is blocked.

WHAT IT DOES NOT SEE: Bash and PowerShell commands (`sed -i`, `echo > file`, `rm`, `git checkout`), any other tool, and a program that Claude starts. It is a policy aid, not a
security boundary.

WHAT IT SAYS: one line of plain ASCII, whatever a file is called. A name is echoed only if it is made of plain characters (a name is text somebody chose, and the message is read
by a model); a path outside the project is not echoed at all.
"""

import json
import os
import re
import stat
import sys

NAME = "enforce-task-files"
SETUP_FILES = ("00-plan.md", "rules.md", "token-plan.json")  # the files the entry skill copies into the task folder
PATH_KEYS = ("file_path", "notebook_path", "path")
POLICY_KEYS = {"format", "task", "allowed", "phase_files"}
MAX_POLICY_BYTES = 1000000
MAX_ALLOWED = 5000
MAX_PHASES = 20
MAX_PATH = 200  # the longest name the policy may hold
MAX_INPUT_PATH = 4096  # the longest path it will work out: `realpath` is quadratic in the number of parts, and a path of thousands of parts is not a real one
MAX_LEVELS_UP = 64
TASK = re.compile(r"task-[0-9a-f]{8}")
# One part of a path: plain characters, never "." or ".." as a whole part, and never ending in a dot (Windows drops a trailing dot, so such a name would be another file).
_SEGMENT = r"(?!\.\.?(?:/|\Z))[A-Za-z0-9_.@+-]*[A-Za-z0-9_@+-]"
PLAIN_PATH = re.compile(_SEGMENT + "(?:/" + _SEGMENT + ")*")
PLAIN_MD = re.compile(r"[A-Za-z0-9_.@+-]+\.md")
TOOL_NAME = re.compile(r"[A-Za-z]{1,40}")
NOT_PLAIN = "(a name that is not plain text)"
NO_PROJECT = "it cannot tell which project folder this is (CLAUDE_PROJECT_DIR is missing or not a full path, and the event has no working folder). It blocked this to be safe."


def shown(text, limit=80):
    """A name as it may be printed: in quotes if it is plain, otherwise only a note that it is not. Plain ASCII, one line, shortened."""
    text = str(text)
    if PLAIN_PATH.fullmatch(text) is None:
        return NOT_PLAIN
    return "'" + (text if len(text) <= limit else text[:limit] + "...") + "'"


def say(reason):
    sys.stderr.write(NAME + ": " + reason + "\n")
    return 2


def fail(reason):
    return say(reason + " It blocked this to be safe.")


def extended(path):
    """The form Windows accepts for a path longer than 259 characters (the extended-length form, which Node and so Claude Code uses); other systems need nothing."""
    if os.name != "nt":
        return path
    path = os.path.abspath(path)
    if path.startswith("\\\\?\\"):
        return path
    if path.startswith("\\\\"):
        return "\\\\?\\UNC\\" + path[2:]
    return "\\\\?\\" + path


def kind_of(path):
    """"dir", "file", "other" or "missing"; None when the system gives any other answer, which means it could not be examined (never "missing")."""
    try:
        mode = os.stat(extended(path)).st_mode
    except (FileNotFoundError, NotADirectoryError):
        return "missing"
    except (OSError, ValueError):
        return None
    if stat.S_ISDIR(mode):
        return "dir"
    return "file" if stat.S_ISREG(mode) else "other"


def load_policy(root, task):
    """(the policy, "") or (None, why not). Strict: the keys, the types, the sizes and the names are all checked. The policy comes back with its allowed names as a set."""
    path = os.path.join(root, "skills", task, "files", "task-policy.json")
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_POLICY_BYTES + 1)
    except OSError:
        return None, "it is missing"
    if len(data) > MAX_POLICY_BYTES:
        return None, "it is too big"
    try:
        policy = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None, "it is not JSON"
    if not isinstance(policy, dict) or set(policy) != POLICY_KEYS:
        return None, "it does not have the keys it should"
    if type(policy["format"]) is not int or policy["format"] != 1:
        return None, "it is not a format this guard reads"
    if policy["task"] != task:
        return None, "it is for another task"
    allowed, phases = policy["allowed"], policy["phase_files"]
    if not isinstance(allowed, list) or len(allowed) > MAX_ALLOWED:
        return None, "its list of files is not a list, or is too long"
    for name in allowed:
        if not isinstance(name, str) or len(name) > MAX_PATH or PLAIN_PATH.fullmatch(name) is None:
            return None, "a file name in its list is not a plain relative name"
    if not isinstance(phases, list) or len(phases) > MAX_PHASES:
        return None, "its list of phase files is not a list, or is too long"
    seen = set(SETUP_FILES)
    for name in phases:
        if not isinstance(name, str) or len(name) > MAX_PATH or PLAIN_MD.fullmatch(name) is None or name in seen:
            return None, "a phase file in its list is not a plain, new .md name"
        seen.add(name)
    policy["allowed_set"] = frozenset(allowed)
    return policy, ""


def find_project(event, env, task):
    """(the project folder, "") or (None, why not). The variable Claude Code sets; a variable that is set but is not a full path is not replaced by a guess. Where it is missing, the
    event's working folder, or the nearest folder above it that holds the task folder (the model can `cd` into a subfolder)."""
    value = env.get("CLAUDE_PROJECT_DIR")
    if value is not None:
        if isinstance(value, str) and value and os.path.isabs(value):
            return os.path.realpath(value), ""
        return None, NO_PROJECT
    cwd = event.get("cwd") if isinstance(event, dict) else None
    if not (isinstance(cwd, str) and cwd and os.path.isabs(cwd)):
        return None, NO_PROJECT
    here = folder = os.path.realpath(cwd)
    for _ in range(MAX_LEVELS_UP):
        state = kind_of(os.path.join(folder, ".skillforge", "tasks", task))
        if state is None:
            return None, "it cannot tell whether the task " + task + " is active here (a folder above the working folder could not be examined). It blocked this to be safe."
        if state == "dir":
            return folder, ""
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    return here, ""


def paths_of(event):
    """(the file paths this tool call names, "") or (None, what is wrong with its input)."""
    if not isinstance(event, dict) or not isinstance(event.get("tool_input"), dict):
        return None, "has no usable file path in it."
    tool_input = event["tool_input"]
    found = []
    for name in PATH_KEYS:
        if name in tool_input:
            value = tool_input[name]
            if not isinstance(value, str) or not value or "\x00" in value:
                return None, "has no usable file path in it."
            if len(value) > MAX_INPUT_PATH:
                return None, "has a file path that is too long to be judged (more than " + str(MAX_INPUT_PATH) + " characters)."
            found.append(value)
    return (found, "") if found else (None, "has no usable file path in it.")


def judge_one(path, base, project, task, policy):
    """"" when this file may be changed, otherwise the reason."""
    target = os.path.realpath(path if os.path.isabs(path) else os.path.join(base, path))
    try:
        rel = os.path.relpath(target, project)
    except ValueError:  # another drive
        rel = ".."
    if rel == ".." or rel.startswith(".." + os.sep) or os.path.isabs(rel):
        return "a path outside this project folder is not one the approved plan " + task + " lets you change: it lets you change only files in it."
    rel = rel.replace(os.sep, "/")
    parts = rel.split("/")
    if parts[:3] == [".skillforge", "tasks", task]:
        rest = parts[3:]
        if len(rest) == 1:
            if rest[0] in SETUP_FILES:
                return ""
            phases = policy["phase_files"]
            for index, phase in enumerate(phases):
                if phase == rest[0]:
                    for earlier in phases[:index]:
                        if kind_of(os.path.join(project, ".skillforge", "tasks", task, earlier)) != "file":
                            return "the phase file " + shown(phase) + " cannot be written before " + shown(earlier) + ", which an earlier phase writes, exists. Do the earlier phase first, or ask the person."
                    return ""
        return shown(rel) + " is not a file the task folder of " + task + " may hold: only " + ", ".join(SETUP_FILES) + " and the phase files."
    if rel != "." and rel in policy.get("allowed_set", policy["allowed"]):
        return ""
    return shown(rel) + " is not one of the files the approved plan " + task + " lets you change. Do not look for another way to change it. Ask the person, who can make the plan again with this file named."


def judge(event, env, root, task, policy=None):
    """"" to let the tool call through, otherwise the reason to block it. `root` is the plugin's folder; a `policy` already read (by `load_policy`) saves reading it again."""
    project, why = find_project(event, env, task)
    if project is None:
        return why
    state = kind_of(os.path.join(project, ".skillforge", "tasks", task))
    if state is None:
        return "it cannot tell whether the task " + task + " is active here (its folder could not be examined). It blocked this to be safe."
    if state != "dir":
        return ""  # no task is active in this project: nothing to guard
    if policy is None:
        policy, why = load_policy(root, task)
        if policy is None:
            return "the policy of the task " + task + " in the plugin cannot be used (" + why + "). It blocked this to be safe."
    paths, why = paths_of(event)
    if paths is None:
        name = event.get("tool_name") if isinstance(event, dict) else None
        return "the input of " + (name if isinstance(name, str) and TOOL_NAME.fullmatch(name) else "this tool") + " " + why + " It blocked this to be safe."
    cwd = event.get("cwd")
    base = cwd if isinstance(cwd, str) and cwd and os.path.isabs(cwd) else project
    for path in paths:
        reason = judge_one(path, base, project, task, policy)
        if reason:
            return reason
    return ""


def main(argv):
    if sys.version_info < (3, 8):
        return fail("it needs Python 3.8 or newer (before that, realpath does not follow links and junctions on Windows).")
    if len(argv) != 2 or argv[0] != "--task" or TASK.fullmatch(argv[1]) is None:
        return fail("it was started without a task it knows (--task task-xxxxxxxx).")
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        event = None
    root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    try:
        reason = judge(event, os.environ, root, argv[1])
    except Exception:  # whatever went wrong, a guard that cannot judge does not wave the call through
        return fail("something went wrong while it was judging this call.")
    return say(reason) if reason else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
