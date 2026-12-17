"""SkillForge hook: record-approval.

Runs when the person sends a prompt (the event `UserPromptSubmit`) while an approved task plan is being carried out. If the prompt is EXACTLY `approve <task> <phase id>` (the whole text typed,
spaces and line breaks at its two ends aside; the blocks `<ide_...>` that the editor extension puts in front of what the person types, such as the open file or a selection, are taken off first,
slice CH) and that phase needs a person's approval, it writes a MARKER: `.skillforge/tasks/<task>/approvals/<phase id>.json`, which holds the task, the
phase, the file approved and that file's SHA-256 at this moment. The guard `enforce-task-files` (revision 2) refuses the next phase's file, and a change to a code file, until the marker is
there, and treats a marker as void when the file changes. It prints ONE line of plain ASCII (Claude Code gives it to the model as context): what was recorded, or why not. A prompt that does not
hold this task's approval words (once those blocks are off) is none of its business: it says and writes nothing; one that holds them but is not exactly the phrase gets one fixed line.

WHAT IT DOES NOT DO: it never blocks a prompt (it always exits 0), it starts no program, uses no network and writes nothing but the marker (through a temporary file in the same folder,
then a rename). It reads the plugin's policy, `skills/<task>/files/task-policy.json` (parsed strictly and never evaluated: a policy it cannot use records nothing and says so), the markers of the earlier phases
that need approval, and the file being approved (to fingerprint it).
If it cannot run at all there is no marker, and the guard, which fails closed, is what stops the work: the hooks file gives it no `onFailure`, so a missing Python never blocks a prompt.

WHAT IT IS NOT: a signature, or proof that the person read the file. It records that text matching the phrase reached it while the plan was active. The event does not say where a prompt
came from; a system-injected prompt (a `<task-notification>`) is wrapped in tags and never equals the phrase, but a prompt Claude gets sent to itself with the exact words, or a marker written
by a shell command, can still forge it. It is not a security boundary (docs/approval-marker.md).

The helpers below the constants are the guard's own, copied byte for byte: a test fails if the two scripts' copies differ. It needs Python 3.8 or newer.
"""

import hashlib
import json
import os
import re
import stat
import sys
import time

NAME = "record-approval"
EVENT = "UserPromptSubmit"
PHRASE = re.compile(r"approve (task-[0-9a-f]{8}) ([a-z]{1,20})")
MAX_PROMPT = 400  # the longest text it looks at (what is left once the editor's blocks are off): the phrase is under 45 characters, so a longer one only carries spaces around it or is not the phrase
EDITOR_TAG = re.compile(r"ide_[a-z_]{1,30}")  # the name of a block the editor extension puts in front of the typed words (`ide_opened_file`, `ide_selection`); matched with fullmatch
MAX_EDITOR_BLOCKS = 8  # how many such blocks are taken off the start of a prompt
MAX_EVENT_BYTES = 1000000  # the most it reads from Claude Code: a bigger event is a pasted document, never the phrase

SETUP_FILES = ("00-plan.md", "rules.md", "token-plan.json")  # the files the entry skill copies into the task folder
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
MAX_LEVELS_UP = 64
TASK = re.compile(r"task-[0-9a-f]{8}")
# One part of a path: plain characters, never "." or ".." as a whole part, and never ending in a dot (Windows drops a trailing dot, so such a name would be another file).
_SEGMENT = r"(?!\.\.?(?:/|\Z))[A-Za-z0-9_.@+-]*[A-Za-z0-9_@+-]"
PLAIN_PATH = re.compile(_SEGMENT + "(?:/" + _SEGMENT + ")*")
PLAIN_MD = re.compile(r"[A-Za-z0-9_.@+-]+\.md")
PHASE_ID = re.compile(r"[a-z]{1,20}")
SHA256 = re.compile(r"[0-9a-f]{64}")
APPROVED_AT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")  # always matched with fullmatch: `$` would also match before a trailing line break
NO_PROJECT = "it cannot tell which project folder this is (CLAUDE_PROJECT_DIR is missing or not a full path, and the event has no working folder)."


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


def say(text):
    sys.stdout.write(NAME + ": " + text + "\n")
    return 0


def typed_text(prompt):
    """What is left of `prompt` once the blocks the editor extension puts in front of what the person types are taken off (the open file, a selection): `<ide_NAME>...</ide_NAME>`, from the very first
    character, at most MAX_EDITOR_BLOCKS of them, each with the spaces and line breaks right after it (slice CH). Anything that is not such a block at the start is left as it is, so a space before the
    block, a block in the middle or at the end, another tag, a block never closed, and a closing tag inside a selection (the first closing tag ends the block, and what follows it is then text that is not the
    phrase) all leave text behind and the phrase no longer matches: it fails closed. The two ends are not stripped here, and the length limit is applied by the caller to what is left."""
    text = prompt
    for _ in range(MAX_EDITOR_BLOCKS):
        if not text.startswith("<"):
            break
        close = text.find(">", 1)  # the end of the opening tag; EDITOR_TAG alone decides what its name may be (it must start with ide_)
        if close == -1 or EDITOR_TAG.fullmatch(text[1:close]) is None:
            break
        closing = "</" + text[1:close] + ">"
        end = text.find(closing, close + 1)
        if end == -1:
            break
        text = text[end + len(closing):].lstrip(" \t\r\n")
    return text


def phase_of(event, task):
    """The phase id the person asked to approve, or None when what the person typed is not exactly `approve <this task> <phase id>`. No file is looked at."""
    if not isinstance(event, dict) or event.get("hook_event_name") != EVENT:
        return None
    prompt = event.get("prompt")
    if not isinstance(prompt, str):
        return None
    text = typed_text(prompt)
    if len(text) > MAX_PROMPT:
        return None
    found = PHRASE.fullmatch(text.strip(" \t\r\n"))
    if found is None or found.group(1) != task:
        return None
    return found.group(2)


def near_miss(event, task):
    """Whether this prompt holds THIS task's approval words without being exactly the phrase (a full stop, quotes or backticks round it, a capital letter: slips that are easy to make when a model
    relays the words). Such a prompt is not recorded, but the person gets one fixed line instead of silence. A pasted document (over MAX_PROMPT characters) never does, and words that sit only
    inside an editor block (a selection that happens to hold them) do not either: it looks at what `typed_text` leaves."""
    try:
        prompt = event.get("prompt") if isinstance(event, dict) and event.get("hook_event_name") == EVENT else None
        if not isinstance(prompt, str):
            return False
        text = typed_text(prompt)
        return len(text) <= MAX_PROMPT and ("approve " + task) in text.lower()
    except Exception:
        return False


def save_marker(task_dir, task, entry, digest):
    """"" when the marker was written, otherwise why not. The marker goes into a temporary file of the same folder and is then renamed over the old one."""
    folder = os.path.join(task_dir, "approvals")
    try:
        os.makedirs(extended(folder), exist_ok=True)
    except OSError:
        return "the approvals folder could not be made."
    if kind_of(folder) != "dir" or os.path.normcase(os.path.realpath(folder)) != os.path.normcase(os.path.join(os.path.realpath(task_dir), "approvals")):
        return "the approvals folder is not an ordinary folder inside the task folder."
    body = {
        "format": 1, "task": task, "phase": entry["id"], "file": entry["file"], "sha256": digest,
        "approved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    final = os.path.join(folder, entry["id"] + ".json")
    temp = os.path.join(folder, "." + entry["id"] + ".tmp")
    try:
        with open(extended(temp), "wb") as handle:
            handle.write((json.dumps(body, indent=2) + "\n").encode("ascii"))
        os.replace(extended(temp), extended(final))
    except OSError:
        try:
            os.remove(extended(temp))
        except OSError:
            pass
        return "the marker could not be written."
    return ""


def record(event, env, root, task, phase_id):
    """The one line to say about this phrase."""
    project, why = find_project(event, env, task)
    if project is None:
        return "not recorded: " + why
    task_dir = os.path.join(project, ".skillforge", "tasks", task)
    state = kind_of(task_dir)
    if state is None:
        return "not recorded: it cannot tell whether the task folder of " + task + " is here."
    if state != "dir":
        return "not recorded: the task folder of " + task + " is not in this project folder."
    policy, why = load_policy(root, task)
    if policy is None:
        return "not recorded: the policy of " + task + " cannot be used (" + why + ")."
    entries = policy["phases"]
    position = next((n for n, entry in enumerate(entries) if entry["id"] == phase_id), None)
    if position is None or not entries[position]["approval"]:
        return "not recorded: the phase " + phase_id + " of " + task + " does not need a person's approval."
    entry = entries[position]
    reason = approvals_before(project, task, entries[:position])
    if reason:
        return "not recorded: an earlier approval is missing: " + reason
    digest = None
    if entry["file"]:
        digest = sha256_of(os.path.join(task_dir, entry["file"]))
        if digest is None:
            return "not recorded: " + entry["file"] + " does not exist yet, or is not an ordinary file of at most " + str(MAX_HASHED_BYTES) + " bytes, so there is nothing to approve."
    why = save_marker(task_dir, task, entry, digest)
    if why:
        return "not recorded: " + why
    return ("the person's approval of the " + entry["id"] + " phase of " + task + " was recorded"
            + (" for " + entry["file"] + " (sha256 " + digest[:12] + ")" if digest else "")
            + (". The next phase may start." if position + 1 < len(entries) else ". That was the last phase."))


def main(argv):
    if sys.version_info < (3, 8) or len(argv) != 2 or argv[0] != "--task" or TASK.fullmatch(argv[1]) is None:
        return 0  # it never blocks a prompt, and without a task it knows there is nothing it could record
    try:
        data = sys.stdin.buffer.read(MAX_EVENT_BYTES + 1)
        event = json.loads(data.decode("utf-8")) if len(data) <= MAX_EVENT_BYTES else None
    except (ValueError, UnicodeDecodeError, RecursionError, OSError):
        event = None
    task = argv[1]
    try:
        phase_id = phase_of(event, task)
    except Exception:
        phase_id = None
    if phase_id is None:
        if near_miss(event, task):  # not the phrase, but it holds this task's words: one fixed line that repeats nothing that was typed
            return say("not recorded: that is not exactly the approval words. The person must type exactly: approve " + task + " <phase>, and nothing else in the message.")
        return 0  # any other prompt is none of its business
    root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    try:
        line = record(event, os.environ, root, task, phase_id)
    except Exception:  # whatever went wrong, the person is told that nothing was recorded, and the prompt goes through
        line = "not recorded: something went wrong."
    return say(line)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
