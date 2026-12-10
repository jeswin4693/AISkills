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

APPROVALS (revision 2, slice BN): a policy of FORMAT 2 lists the task's phases in order (`phases`: id, file, whether a person must approve it, whether its result is code) instead of
`phase_files`; format 1 is read exactly as before and has no approvals. A person's approval of a phase is a MARKER, `.skillforge/tasks/<task>/approvals/<phase id>.json`, written by the
hook `record-approval` when the person types the phrase `approve <task> <phase id>`. This guard then refuses (1) a phase's file until every EARLIER phase that needs approval has a valid
marker, and (2) a change to an allowed (code) file until every approval before the FIRST code phase has one. A marker is valid only for the content of the file it was given for: it holds
the file's SHA-256, so a file changed afterwards needs a new approval. A marker is read strictly (a regular file of at most 4096 bytes, exactly six keys, every type and shape checked, not
reached through a link); anything else counts for nothing. The refusal says the exact phrase to type. A shell command can still write a marker: this is not a security boundary.

HOW IT JUDGES: the file's real path is worked out (`..`, links and junctions followed) and made relative to the project folder; that is compared with the list EXACTLY, with no
folding of case at all. For a file that exists, the real path already carries the name the system holds it under, so `SRC\\UTIL.PY` is the listed `src/util.py` on Windows; for a
file that does not exist yet the case must match the list (a folder can be case-sensitive even on Windows, and then another spelling is another file). An allow-list needs no
knowledge of aliases: a spelling that is not on the list does not match and is blocked.

WHAT IT DOES NOT SEE: Bash and PowerShell commands (`sed -i`, `echo > file`, `rm`, `git checkout`), any other tool, and a program that Claude starts. It is a policy aid, not a
security boundary.

WHAT IT SAYS: one line of plain ASCII, whatever a file is called. A name is echoed only if it is made of plain characters (a name is text somebody chose, and the message is read
by a model); a path outside the project is not echoed at all.
"""

import hashlib
import json
import os
import re
import stat
import sys

NAME = "enforce-task-files"
SETUP_FILES = ("00-plan.md", "rules.md", "token-plan.json")  # the files the entry skill copies into the task folder
PATH_KEYS = ("file_path", "notebook_path", "path")
POLICY_KEYS = {"format", "task", "allowed", "phase_files"}  # format 1: no approvals
POLICY2_KEYS = {"format", "task", "allowed", "phases"}  # format 2: the phases in order, with what a person must approve
PHASE_KEYS = {"id", "file", "approval", "code"}
MARKER_KEYS = {"format", "task", "phase", "file", "sha256", "approved_at"}
MAX_MARKER_BYTES = 4096
MAX_HASHED_BYTES = 1000000  # the biggest phase file a marker can be for (the recorder refuses a bigger one)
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
PHASE_ID = re.compile(r"[a-z]{1,20}")
SHA256 = re.compile(r"[0-9a-f]{64}")
APPROVED_AT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")  # always matched with fullmatch: `$` would also match before a trailing line break
TOOL_NAME = re.compile(r"[A-Za-z]{1,40}")
NOT_PLAIN = "(a name that is not plain text)"
NO_PROJECT = "it cannot tell which project folder this is (CLAUDE_PROJECT_DIR is missing or not a full path, and the event has no working folder)."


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
    if not isinstance(policy, dict) or set(policy) not in (POLICY_KEYS, POLICY2_KEYS):
        return None, "it does not have the keys it should"
    version = policy["format"]
    if type(version) is not int or version != (2 if set(policy) == POLICY2_KEYS else 1):
        return None, "it is not a format this guard reads"
    if policy["task"] != task:
        return None, "it is for another task"
    allowed = policy["allowed"]
    if not isinstance(allowed, list) or len(allowed) > MAX_ALLOWED:
        return None, "its list of files is not a list, or is too long"
    for name in allowed:
        if not isinstance(name, str) or len(name) > MAX_PATH or PLAIN_PATH.fullmatch(name) is None:
            return None, "a file name in its list is not a plain relative name"
    if version == 1:
        phases = policy["phase_files"]
        if not isinstance(phases, list) or len(phases) > MAX_PHASES:
            return None, "its list of phase files is not a list, or is too long"
        seen = set(SETUP_FILES)
        for name in phases:
            if not isinstance(name, str) or len(name) > MAX_PATH or PLAIN_MD.fullmatch(name) is None or name in seen:
                return None, "a phase file in its list is not a plain, new .md name"
            seen.add(name)
        policy["phases"] = []  # format 1 has no approvals
    else:
        listed, why = read_phases(policy["phases"])
        if listed is None:
            return None, why
        policy["phases"] = listed
        policy["phase_files"] = [entry["file"] for entry in listed if entry["file"]]
    policy["allowed_set"] = frozenset(allowed)
    return policy, ""


def read_phases(phases):
    """(the phases of a format 2 policy, "") or (None, why not): each one exactly {id, file, approval, code}, the id plain and used once, the file empty or a plain new .md name,
    approval and code true or false (a number or a word is not)."""
    if not isinstance(phases, list) or len(phases) > MAX_PHASES:
        return None, "its list of phases is not a list, or is too long"
    ids, files = set(), set()
    files.update(SETUP_FILES)
    for entry in phases:
        if not isinstance(entry, dict) or set(entry) != PHASE_KEYS:
            return None, "a phase in its list does not have the keys it should"
        ident, name = entry["id"], entry["file"]
        if not isinstance(ident, str) or PHASE_ID.fullmatch(ident) is None or ident in ids:
            return None, "a phase in its list has an id that is not plain, or is used twice"
        if not isinstance(name, str) or (name and (len(name) > MAX_PATH or PLAIN_MD.fullmatch(name) is None or name in files)):
            return None, "a phase in its list has a file that is not a plain, new .md name"
        if type(entry["approval"]) is not bool or type(entry["code"]) is not bool:
            return None, "a phase in its list has an approval or code flag that is not true or false"
        ids.add(ident)
        if name:
            files.add(name)
    return phases, ""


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
            return None, "it cannot tell whether the task " + task + " is active here (a folder above the working folder could not be examined)."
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


def sha256_of(path):
    """The SHA-256 of a regular file of at most MAX_HASHED_BYTES, or None (missing, not a regular file, too big, unreadable)."""
    if kind_of(path) != "file":
        return None
    try:
        with open(extended(path), "rb") as handle:
            data = handle.read(MAX_HASHED_BYTES + 1)
    except OSError:
        return None
    return hashlib.sha256(data).hexdigest() if len(data) <= MAX_HASHED_BYTES else None


def marker_state(task_dir, task, entry):
    """What the person's approval of this phase is worth: "ok", "missing" (no record), "changed" (a record for another content of the file) or "damaged" (anything else that is not a
    valid record). A record counts only if it is a regular file reached without a link, at most MAX_MARKER_BYTES, exactly the six keys with the right types and shapes, and for this
    task, this phase and this file."""
    path = os.path.join(task_dir, "approvals", entry["id"] + ".json")
    state = kind_of(path)
    if state == "missing":
        return "missing"
    if state != "file":
        return "damaged"
    if os.path.normcase(os.path.realpath(path)) != os.path.normcase(os.path.join(os.path.realpath(task_dir), "approvals", entry["id"] + ".json")):
        return "damaged"  # a link somewhere on the way: the record is not where the recorder puts it
    try:
        with open(extended(path), "rb") as handle:
            raw = handle.read(MAX_MARKER_BYTES + 1)
        if len(raw) > MAX_MARKER_BYTES:
            return "damaged"
        body = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        return "damaged"
    if not isinstance(body, dict) or set(body) != MARKER_KEYS:
        return "damaged"
    if type(body["format"]) is not int or body["format"] != 1 or body["task"] != task or body["phase"] != entry["id"] or body["file"] != entry["file"]:
        return "damaged"
    stamp = body["approved_at"]
    if not isinstance(stamp, str) or APPROVED_AT.fullmatch(stamp) is None:
        return "damaged"
    given = body["sha256"]
    if not entry["file"]:
        return "ok" if given is None else "damaged"
    if not isinstance(given, str) or SHA256.fullmatch(given) is None:
        return "damaged"
    return "ok" if sha256_of(os.path.join(task_dir, entry["file"])) == given else "changed"


def approval_reason(project, task, entry):
    """"" when the person's approval of this phase is on record and still holds, otherwise what to do, ending with the exact words to type."""
    state = marker_state(os.path.join(project, ".skillforge", "tasks", task), task, entry)
    if state == "ok":
        return ""
    phrase = "approve " + task + " " + entry["id"]
    if state == "changed":
        return entry["file"] + " changed after the person approved it, so the approval no longer counts. Ask them to read it again and type exactly: " + phrase
    if state == "damaged":
        return "the approval record of the " + entry["id"] + " phase cannot be used. Ask the person to type exactly: " + phrase
    if entry["file"] and kind_of(os.path.join(project, ".skillforge", "tasks", task, entry["file"])) != "file":
        return ("the " + entry["id"] + " phase is not done yet: " + entry["file"] + " does not exist. Write it first, then ask the person to read it and type exactly: " + phrase)
    return ("the person has not approved the " + entry["id"] + " phase of " + task + " yet. Stop and ask them "
            + ("to read " + entry["file"] + " and " if entry["file"] else "to ") + "type exactly: " + phrase)


def approvals_before(project, task, entries):
    """"" when every phase in `entries` that needs a person's approval has it, otherwise the reason for the first that does not."""
    for entry in entries:
        if entry["approval"]:
            reason = approval_reason(project, task, entry)
            if reason:
                return reason
    return ""


def touches_approvals(paths, base, project, task):
    """Whether any of the paths is, however it is spelled, inside this task's approvals folder. Case is folded HERE and nowhere else: a Windows folder does not care about it, and refusing a path
    that only looks like the folder costs nothing. A path that cannot be examined is not a path a tool can write, so it is not refused (the guard is not active here, and must not start blocking)."""
    wanted = [".skillforge", "tasks", task, "approvals"]
    for path in paths:
        try:
            target = os.path.realpath(path if os.path.isabs(path) else os.path.join(base, path))
            rel = os.path.relpath(target, project)
        except (ValueError, OSError):
            continue
        if [part.lower() for part in rel.replace(os.sep, "/").split("/")[:4]] == wanted:
            return True
    return False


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
                    entries = policy["phases"]  # format 2: the person must have approved every earlier phase that asks for it (format 1: none do)
                    position = next((n for n, entry in enumerate(entries) if entry["file"] == phase), 0)
                    return approvals_before(project, task, entries[:position])
        return shown(rel) + " is not a file the task folder of " + task + " may hold: only " + ", ".join(SETUP_FILES) + " and the phase files."
    if rel != "." and rel in policy.get("allowed_set", policy["allowed"]):
        entries = policy["phases"]  # a change to an allowed file waits for the approvals that come before the first code phase (format 1 has no approvals; a policy with approvals and NO code phase waits for all of them)
        first_code = next((n for n, entry in enumerate(entries) if entry["code"]), len(entries))
        return approvals_before(project, task, entries[:first_code])
    return shown(rel) + " is not one of the files the approved plan " + task + " lets you change. Do not look for another way to change it. Ask the person, who can make the plan again with this file named."


def judge(event, env, root, task, policy=None):
    """"" to let the tool call through, otherwise the reason to block it. `root` is the plugin's folder; a `policy` already read (by `load_policy`) saves reading it again."""
    project, why = find_project(event, env, task)
    if project is None:
        return why + " It blocked this to be safe."
    state = kind_of(os.path.join(project, ".skillforge", "tasks", task))
    if state is None:
        return "it cannot tell whether the task " + task + " is active here (its folder could not be examined). It blocked this to be safe."
    if state != "dir":
        # No task is active in this project: nothing to guard, with ONE exception. A marker written now would create the task folder and the approval together, and the guard would then find
        # an approval nobody typed (found by an independent review): the file tools never write in the approvals folder, whether the task is active or not.
        paths, _ = paths_of(event)
        cwd = event.get("cwd") if isinstance(event, dict) else None
        if paths and touches_approvals(paths, cwd if isinstance(cwd, str) and cwd and os.path.isabs(cwd) else project, project, task):
            return "the approvals folder of the task " + task + " is written only by the approval recorder, when the person types their approval; the file tools may not write there. Do not look for another way. Ask the person."
        return ""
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
