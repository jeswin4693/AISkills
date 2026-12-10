"""Checks that the files an agent wrote for an approved task plan form a CHAIN of references, and says where they do not.

A fixed script: it is copied into every suite that has a requirements phase as it is (never filled in from a plan), and the backend runs the same file for `skillforge trace`.
It reads the task folder (`.skillforge/tasks/<task>/`), the allowed files in the suite's `rules.md` and, to look a named test up, the repository. It writes nothing, starts nothing
and uses no network. Standard library only.

  python <skill folder>/scripts/trace_chain.py        from the project folder (or a folder below it): the task folder and the repository are found from there
  python .../trace_chain.py --folder DIR --rules FILE --repo DIR --json
  python .../trace_chain.py --results                 the small check for a task with no requirements phase (a small fix): see "THE RESULTS CHECK" below

THE RESULTS CHECK (`--results`, slice BK): a small fix writes no requirements, design or task list, only `test-results.md`, so there is no chain to line up. This mode reads that one file and
asks only: is at least one test listed, does each listed test EXIST (its file is inside the repository and its name is in it) and does it have ONE result. A failed, not-run or skipped test is
named and counted, never a gap. It is never chosen by a guess: a folder that holds only its results is "nothing to trace" without the option, so a feature task that skipped its requirements
cannot pass on its results alone. It does not read `rules.md` (what the fix may change is not judged here) and says so in its last line.

THE CHAIN, written in the strict format the phase guides teach:
  01-requirements.md   `## R1: title`, and its criteria as lines that START with `R1.1:` and then say something
  02-design.md         under a heading that starts "Changes per requirement": `### R1`, and the files that change, in backticks
  03-tasks.md          `## T1: title` with the lines `Requirement: R1`, `File: path`, `Test: path::name` (several items separated by commas)
  test-results.md      one line per test, the status right after it: `path::name: passed` (or `failed`, `not run`)
For each requirement it looks for: a criterion; a design section that names files (each allowed); a task that serves it; a test on every such task; every named test FOUND (the file
exists inside the repository and the name appears in it); every test REPORTED, with one result. Code fences and HTML comments in the first three files are not read (a requirement quoted
as an example is not a requirement); in the results a fence IS read, because that is where real test output is pasted.

WHAT IT DOES NOT SAY: that a design meets a requirement, that a test tests its criterion (a found test is only a name that appears in its file), that the code does what the design says,
or that a "passed" was really run. "Chain complete" means the references line up and every check ran, nothing more; with no list of allowed files or no repository the most it says is
"partial". A failed or not-run test is NAMED in the answer and counted, but it is not a gap of the chain.

THE FILES WERE WRITTEN BY THE AGENT, so they are untrusted: each is read up to 1 MB as UTF-8 and only if it is a regular file, a line is cut at 2,000 characters before anything looks at
it, headings are found with plain string operations (no regular expression can run away on them), ids are ASCII only, a test is looked up only inside the repository (a link out of it is
not followed), and what is PRINTED is only a strict token (an id, a plain file name, a plain test name, a count) or a fixed sentence: never a title, a criterion or any other text of the
files. Everything printed is plain ASCII, so a console that cannot encode a name cannot stop it.

THE WORK AND THE ANSWER ARE BOUNDED TOO, because a hostile file is small and a list scanned once per item grows with the square of its size: a name is remembered in a set, never searched for
in a list; at most 1,000 distinct tests are looked up in one task folder and at most 200 files are read from one design section or one task (what is over a limit is COUNTED and said, never
looked up and never called found); a requirement lists at most 50 of its tests in the JSON; a list of problems that is cut says how many it left out.

Exit code: 0 the chain is complete, 2 it has gaps, 3 no gap in the checks that ran but some checks did not run, 1 nothing to trace or a file cannot be read.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
from dataclasses import dataclass, field

MAX_BYTES = 1_000_000
MAX_LINE = 2000
MAX_PROBLEMS = 200
MAX_ROW_PROBLEMS = 20
MAX_PATH = 200
MAX_REQUIREMENTS = 500
MAX_ROWS_SHOWN = 200
MAX_ATTENTION = 30
MAX_LEVELS_UP = 8
MAX_TESTS = 1000  # distinct tests looked up in one task folder
MAX_FILES = 200  # files read from one design section, and from one task
MAX_ROW_TESTS_SHOWN = 50  # tests a requirement lists in the JSON (all of them are still checked and counted)
REQUIREMENTS, DESIGN, TASKS, RESULTS = "01-requirements.md", "02-design.md", "03-tasks.md", "test-results.md"
NOT_CHECKED = (
    "Not checked: that a design meets its requirement, that a test tests its criterion (a found test is only a name that appears in its file), "
    "that the code does what the design says, that a reported 'passed' was really run."
)
NOT_CHECKED_RESULTS = (
    "Not checked: that the listed tests are the right ones for the problem, that they failed before the fix, that the fix changes only the allowed files, "
    "that the code does what the plan says, that a reported 'passed' was really run."
)
# One part of a path: plain characters, never "." or ".." as a whole part, never ending in a dot (the same rule as the scripts that print file names and the enforcement guard).
_SEGMENT = r"(?!\.\.?(?:/|\Z))[A-Za-z0-9_.@+-]*[A-Za-z0-9_@+-]"
_PLAIN_PATH = re.compile(_SEGMENT + "(?:/" + _SEGMENT + ")*")
_TEST_SEGMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_.\[\]-]{0,99}")  # a test name starts like an identifier: `[x]`, `-`, `.` and `1abc` are not names (and `::[x]` once matched every file)
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_LEAD = re.compile(r"[ \t>*+_`-]*(?:[0-9]{1,3}[.)][ \t]+[*_`]*)?")  # list marks, quotes, bold, a list number: what may stand before a criterion
_CRITERION_LINE = re.compile(r"R([0-9]{1,3})\.([0-9]{1,3})(?![0-9])[*_`]*[ \t]*[:.)-][ \t*_`]*\S")  # `R1.1:` and then SOME text: a mention of the id is not a criterion
_REQ_TOKEN = re.compile(r"(?<![A-Za-z0-9])R([0-9]{1,3})(?:\.[0-9]{1,3})?(?![0-9])")
_BACKTICKED = re.compile(r"`([^`\n]{1,300})`")
_KEY_VALUE = re.compile(r"(requirements?|files?|tests?)[ \t]*(?:\*\*)?:(?:\*\*)?[ \t]*(.*)", re.IGNORECASE)
# (no left boundary is needed: the match starts at the leftmost position and is greedy, so the WHOLE path is taken and `other/tests/x.py::t` is another test than `tests/x.py::t`)
_RESULT_REF = re.compile(r"([A-Za-z0-9_@+./\\-]{1,200}(?:::[A-Za-z_][A-Za-z0-9_.\[\]-]{0,99}){1,4})")
_AFTER = re.compile(r"[`*_ \t:|=(-]*(passed|failed|not run|skipped)(?![A-Za-z])", re.IGNORECASE)  # the status must come RIGHT after the test: `was not passed` is not a result
_LINE_NUMBER = re.compile(r":[0-9]{1,6}(?:-[0-9]{1,6})?\Z")
DIGITS = "0123456789"
FILE_EXTENSIONS = frozenset(
    "py pyi js jsx ts tsx mjs cjs json md mdx txt yml yaml toml cfg ini sql sh bat ps1 html css scss java kt cs go rs rb php c h cpp hpp swift vue svelte xml csv tf al xlf".split()
)


@dataclass
class TestRef:
    ref: str  # "path::name": plain by construction (a name that is not plain is never kept)
    found: bool | None  # True: the file is inside the repository and the name is in it; False: not found; None: not looked up
    status: str = ""  # passed | failed | not run | skipped | conflicting, or "" when no result line was found
    why: str = ""  # "file", "name" or "unreadable" when found is False


@dataclass
class Row:
    id: str
    criteria: int = 0
    design_files: list[str] = field(default_factory=list)
    tasks: list[str] = field(default_factory=list)
    tests: list[TestRef] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def traced(self) -> bool:
        return not self.problems


@dataclass
class Report:
    task: str
    outcome: str  # complete | partial | gaps | not_started | unreadable
    rows: list[Row] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=lambda: {"passed": 0, "failed": 0, "not run": 0, "unreported": 0})
    notes: list[str] = field(default_factory=list)
    attention: list[tuple[str, str]] = field(default_factory=list)  # (test, status) of every test reported failed, not run or skipped
    mode: str = "chain"  # "chain" (requirements to results) or "results" (the results check of a small fix, slice BK)
    tests: list[TestRef] = field(default_factory=list)  # the results check's tests, in the order the file lists them (a chain keeps its tests in its rows)


# ---- reading --------------------------------------------------------------------------------------------------------------------------------


def plain_path(text: str) -> bool:
    return 0 < len(text) <= MAX_PATH and _PLAIN_PATH.fullmatch(text) is not None


def long_path(path: str) -> str:
    """The form Windows accepts for a path of 260 characters or more (the extended-length form: two backslashes, a question mark, a backslash, then the path): without it the system answers "no such file" for a file that is there, and a checker that believes that says
    "nothing to trace" about a chain it never read. Other systems need nothing. Every place that asks the system about a path goes through this."""
    if os.name != "nt" or not path:
        return path
    path = os.path.abspath(path)
    if path.startswith("\\\\?\\"):
        return path
    if path.startswith("\\\\"):
        return "\\\\?\\UNC\\" + path[2:]
    return "\\\\?\\" + path


def read_lines(path: str, strict: bool = True) -> tuple[list[str] | None, str]:
    """(the lines, "") or (None, "missing" | "unreadable"). Only a regular file (a folder, a pipe or a device is never opened), up to 1 MB of UTF-8 (a leading byte order mark is dropped; with
    `strict` False a byte that is not UTF-8 is replaced, for the test files, where only names are looked for); every line is cut at 2,000 characters before anything else looks at it."""
    try:
        mode = os.stat(long_path(path)).st_mode
    except (FileNotFoundError, NotADirectoryError):
        return None, "missing"
    except (OSError, ValueError):
        return None, "unreadable"
    if not stat.S_ISREG(mode):
        return None, "unreadable"
    try:
        with open(long_path(path), "rb") as handle:
            data = handle.read(MAX_BYTES + 1)
    except (OSError, ValueError):
        return None, "unreadable"
    if len(data) > MAX_BYTES:
        return None, "unreadable"
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        if strict:
            return None, "unreadable"
        text = data.decode("utf-8-sig", errors="replace")
    return [line[:MAX_LINE] for line in text.splitlines()], ""


def clean(lines: list[str], fences: bool = True) -> list[str]:
    """The lines with what is not the document blanked out (so line numbers stay): HTML comments, and with `fences` the inside of code fences. A requirement quoted as an example, or hidden
    in a comment, is not a requirement. A fence that is never closed hides the rest of the file."""
    out: list[str] = []
    fence = ""
    in_comment = False
    for line in lines:
        stripped = line.lstrip(" ")
        if fences:
            if fence:
                out.append("")
                if stripped.startswith(fence) and stripped.rstrip().strip(fence[0]) == "":
                    fence = ""
                continue
            if stripped.startswith("```") or stripped.startswith("~~~"):
                fence = stripped[0] * 3
                out.append("")
                continue
        if in_comment:
            end = line.find("-->")
            if end < 0:
                out.append("")
                continue
            line = line[end + 3:]
            in_comment = False
        while True:
            start = line.find("<!--")
            if start < 0:
                break
            end = line.find("-->", start + 4)
            if end < 0:
                line = line[:start]
                in_comment = True
                break
            line = line[:start] + line[end + 3:]
        out.append(line)
    return out


def headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """(line index, level, title) of every Markdown heading: a line of 1 to 6 `#` and then a space. Plain string operations only."""
    found = []
    for index, line in enumerate(lines):
        if not line.startswith("#"):
            continue
        level = len(line) - len(line.lstrip("#"))
        if level <= 6 and (len(line) == level or line[level] in " \t"):
            found.append((index, level, line[level:].strip()))
    return found


def item_id(title: str, letter: str) -> str | None:
    """`R1` from a title that starts with an id (R1, R1:, R1., R1 -, R1)), and not from `R1.1` (a criterion), `R12x`, a bidi mark glued to it, or a non-ASCII digit."""
    if not title.startswith(letter):
        return None
    end = 1
    while end < len(title) and title[end] in DIGITS:
        end += 1
    if not 2 <= end <= 4:
        return None
    rest = title[end:]
    if rest and rest[0] not in " \t:.-)":
        return None
    if rest[:1] == "." and rest[1:2] in tuple(DIGITS):
        return None
    return title[:end]


def section_end(marks: list[tuple[int, int, str]], position: int, total: int) -> int:
    """The line where the section of heading number `position` ends: the next heading of the same or a higher level (no copying of the rest of the list: linear on a long file)."""
    level = marks[position][1]
    for later in range(position + 1, len(marks)):
        if marks[later][1] <= level:
            return marks[later][0]
    return total


def sections(lines: list[str], wanted: str) -> list[tuple[str, list[str]]]:
    """(id, body lines) for every heading whose title starts with an id of this kind (`R` or `T`); the body runs to the next heading of the same or a higher level."""
    marks = headings(lines)
    out = []
    for position, (index, _level, title) in enumerate(marks):
        found = item_id(title, wanted)
        if found is not None:
            out.append((found, lines[index + 1:section_end(marks, position, len(lines))]))
    return out


def normal_file(token: str) -> str:
    """The file a word names: the other slash is `/`, a leading `./` is dropped, and a line (`:12`, `:12-20`) or a function (`::name`) after it is not part of the name."""
    text = token.strip().replace("\\", "/").split("::", 1)[0]
    text = _LINE_NUMBER.sub("", text)
    while text.startswith("./"):
        text = text[2:]
    return text


def looks_like_file(name: str) -> bool:
    """A backticked word is a file when it holds a `/` or ends in an extension of a kind of file (so `json.dumps`, `os.path`, `3.8` and `R1.1` are not)."""
    return "/" in name or ("." in name and name.rsplit(".", 1)[-1].lower() in FILE_EXTENSIONS)


def file_tokens(line: str) -> tuple[list[str], int]:
    """(plain file names, how many names were not plain) among the backticked words of a line that look like a file."""
    names: list[str] = []
    odd = 0
    for token in _BACKTICKED.findall(line):
        name = normal_file(token)
        if not looks_like_file(name):
            continue
        if plain_path(name):
            names.append(name)
        else:
            odd += 1
    return names, odd


def read_allowed(text: str) -> list[str]:
    """The files `rules.md` lists under "## Allowed files" (a bullet of one backticked plain name each), and nothing from any other section."""
    found: list[str] = []
    inside = False
    for line in text.splitlines():
        line = line[:MAX_LINE]
        if line.startswith("## "):
            inside = line.strip() == "## Allowed files"
        elif inside and line.startswith("- `") and line.endswith("`"):
            name = line[3:-1]
            if plain_path(name) and name not in found:
                found.append(name)
    return found


# ---- the four files -------------------------------------------------------------------------------------------------------------------------


def count_criteria(body: list[str], number: str) -> int:
    """How many distinct criteria `R<number>.<m>` the lines of a requirement start with."""
    found = set()
    for line in body:
        rest = line[_LEAD.match(line).end():]  # type: ignore[union-attr]
        match = _CRITERION_LINE.match(rest)
        if match and match.group(1) == number:
            found.add(match.group(2))
    return len(found)


def parse_requirements(lines: list[str], report: Report) -> dict[str, int]:
    """{id: number of criteria} in file order; a requirement defined twice is a problem of the chain."""
    found: dict[str, int] = {}
    for rid, body in sections(lines, "R"):
        if rid in found:
            report.problems.append(f"{rid} is defined more than once in {REQUIREMENTS}")
            continue
        if len(found) >= MAX_REQUIREMENTS:
            report.problems.append(f"{REQUIREMENTS} defines more than {MAX_REQUIREMENTS} requirements: the rest were not read")
            break
        found[rid] = count_criteria(body, rid[1:])
    return found


def parse_design(lines: list[str] | None) -> dict[str, tuple[list[str], int, bool]]:
    """{requirement id: (plain files, names that were not plain, whether more than MAX_FILES files were named)} from the sections under a heading that STARTS with "Changes per requirement" (a number
    before it is fine). A name is remembered in a set (a list searched once per name made 40,000 names take 10 seconds); the files over the limit are not kept, and the last item says so."""
    out: dict[str, tuple[list[str], int, bool]] = {}
    if lines is None:
        return out
    marks = headings(lines)
    for position, (index, _level, title) in enumerate(marks):
        if not title.lower().lstrip("0123456789.) \t").startswith("changes per requirement"):
            continue
        for rid, body in sections(lines[index + 1:section_end(marks, position, len(lines))], "R"):
            names, odd, over = out.get(rid, ([], 0, False))
            known = set(names)
            for line in body:
                more, more_odd = file_tokens(line)
                odd += more_odd
                for name in more:
                    if name in known:
                        continue
                    if len(names) >= MAX_FILES:
                        over = True
                        continue
                    known.add(name)
                    names.append(name)
            out[rid] = (names, odd, over)
        break
    return out


def split_values(value: str) -> list[str]:
    """The items of a `File:` or `Test:` line: separated by commas or semicolons ONLY, never by spaces. A sentence written there is then ONE item that is not plain, and is counted and
    never printed; split on spaces it would turn into several plain-looking words that are printed one by one."""
    items = (item.strip().strip("`'\"") for item in re.split(r"[,;]", value))
    return [item for item in items if item]


@dataclass
class Task:
    id: str
    requirements: list[str] = field(default_factory=list)
    odd_requirement: bool = False  # the Requirement line holds more than ids
    files: list[str] = field(default_factory=list)
    odd_files: int = 0
    over_files: bool = False  # more than MAX_FILES files were named: the rest were not read
    tests: list[str] = field(default_factory=list)  # plain refs `path::name`
    odd_tests: int = 0


def parse_test(item: str) -> str | None:
    """`path::name` (a class-qualified `path::Class::name` too) made plain, or None when it is not that: a name is needed, and it starts like an identifier."""
    path, sep, name = item.replace("\\", "/").partition("::")
    path = normal_file(path)
    segments = name.split("::")
    if not sep or not plain_path(path) or not 1 <= len(segments) <= 4 or not all(_TEST_SEGMENT.fullmatch(s) for s in segments):
        return None
    return path + "::" + name


def parse_tasks(lines: list[str] | None, report: Report) -> list[Task]:
    tasks: list[Task] = []
    if lines is None:
        return tasks
    seen: set[str] = set()
    for tid, body in sections(lines, "T"):
        if tid in seen:
            report.problems.append(f"{tid} is defined more than once in {TASKS}")
            continue
        seen.add(tid)  # (an id has at most three digits and a repeat is refused above, so there are at most 999 tasks: no other cap is needed)
        task = Task(tid)
        wanted, named_files, named_tests = set(), set(), set()  # what the task already holds: a name is looked up in a set, never searched for in a list
        for line in body:
            match = _KEY_VALUE.match(line.lstrip(" \t>*_-"))
            if not match:
                continue
            key, value = match.group(1).lower(), match.group(2)
            if key.startswith("requirement"):
                for number in (m.group(1) for m in _REQ_TOKEN.finditer(value)):
                    if f"R{number}" not in wanted:
                        wanted.add(f"R{number}")
                        task.requirements.append(f"R{number}")
                leftover = re.sub(r"\band\b|[,;&/\s*_`]", "", _REQ_TOKEN.sub("", value), flags=re.IGNORECASE)
                task.odd_requirement = task.odd_requirement or bool(leftover)
            elif key.startswith("file"):
                for word in split_values(value):
                    name = normal_file(word)
                    if not plain_path(name):
                        task.odd_files += 1
                    elif name in named_files:
                        continue
                    elif len(task.files) >= MAX_FILES:
                        task.over_files = True
                    else:
                        named_files.add(name)
                        task.files.append(name)
            else:
                for word in split_values(value):
                    ref = parse_test(word)
                    if ref is None:
                        task.odd_tests += 1
                    elif ref not in named_tests:
                        named_tests.add(ref)
                        task.tests.append(ref)
        tasks.append(task)
    return tasks


def result_matches(lines: list[str] | None):
    """(the test as written with `/` for `\\` and no leading `./`, the status right after it, whether a character that is not ASCII stands right before it) for every result line, in the order
    the file has them, in ONE pass. A test is `path::name` with nothing plain-looking before it (`other/tests/x.py::t` is another test). The last item is for the results check, which PRINTS every
    test it finds: a name cut out of the middle of a longer word (`caf<e acute>/x.py::t`) is a piece of something else and is not the test it looks like."""
    for line in lines or []:
        for found in _RESULT_REF.finditer(line):
            status = _AFTER.match(line, found.end())
            if status:
                ref = found.group(1).replace("\\", "/")
                while ref.startswith("./"):
                    ref = ref[2:]
                yield ref, status.group(1).lower(), found.start() > 0 and ord(line[found.start() - 1]) > 127


def index_results(lines: list[str] | None) -> dict[str, list[str]]:
    """{test: the statuses written right after it} in ONE pass over the results (the chain asks only about the tests its tasks name, so a piece cut out of a longer word cannot be one of them)."""
    out: dict[str, list[str]] = {}
    for ref, status, _glued in result_matches(lines):
        out.setdefault(ref, []).append(status)
    return out


def leads_out(path: str, root: str) -> bool:
    """Whether the real place of `path` (every link followed) is NOT inside `root`, a real folder. A file that is not there has the place it would have, so it is inside. A system that cannot say
    where a path really is gives the answer that reads nothing."""
    try:
        real = os.path.realpath(path)
        return os.path.commonpath([os.path.normcase(real), os.path.normcase(root)]) != os.path.normcase(root)
    except (OSError, ValueError):  # an unusual error, or another drive
        return True


class Problems:
    """The problems of one requirement: at most `limit` sentences are kept and the rest are COUNTED, so the work and the memory stay bounded whatever a hostile file asks for and a cut list can say how
    many it left out. The last place then holds the note, which counts the sentence it replaced."""

    def __init__(self, limit: int) -> None:
        self.items: list[str] = []
        self.limit = limit
        self.dropped = 0

    def add(self, text: str) -> None:
        if len(self.items) < self.limit:
            self.items.append(text)
        else:
            self.dropped += 1

    def finish(self) -> list[str]:
        if self.dropped:
            self.items[-1] = f"{self.dropped + 1} more problems are not listed"
        return self.items


def cut_problems(problems: list[str], limit: int) -> None:
    """Keep `limit` places: the first ones, and a last one that says how many problems are not listed."""
    if len(problems) > limit:
        left = len(problems) - (limit - 1)
        del problems[limit - 1:]
        problems.append(f"{left} more problems are not listed")


def look_up(ref: str, repo: str | None, root: str, cache: dict[str, set[str] | None]) -> tuple[bool | None, str]:
    """(found, why not): the test's file exists INSIDE the repository (a link out of it is not followed) and its name appears in it. Each file is read once."""
    if repo is None:
        return None, ""
    path, _, name = ref.partition("::")
    real = os.path.realpath(os.path.join(repo, *path.split("/")))
    try:
        inside = os.path.commonpath([real, root]) == root
    except ValueError:  # another drive
        inside = False
    if not inside or not os.path.isfile(long_path(real)):
        return False, "file"
    if real not in cache:
        lines, _why = read_lines(real, strict=False)
        cache[real] = None if lines is None else set(_IDENTIFIER.findall("\n".join(lines)))
    names = cache[real]
    if names is None:
        return False, "unreadable"
    wanted = _IDENTIFIER.findall(name.split("::")[-1].split("[")[0])
    if not wanted or not all(word in names for word in wanted):
        return False, "name"
    return True, ""


# ---- the chain ------------------------------------------------------------------------------------------------------------------------------


def check(folder: str | os.PathLike, allowed: list[str] | None = None, repo: str | os.PathLike | None = None) -> Report:
    """Trace the chain in `folder`. `allowed`: the files the plan allows (None: not checked). `repo`: where the named tests are looked up (None: not checked)."""
    folder = os.fspath(folder)
    base = os.path.basename(os.path.normpath(folder))
    report = Report(task=base if re.fullmatch(r"task-[0-9a-f]{8}", base) else "(task folder)", outcome="complete")
    repo_text = None if repo is None else os.fspath(repo)
    if allowed is None:
        report.notes.append("files the plan allows: not checked (no list of them was found)")
    if repo_text is None:
        report.notes.append("whether the named tests exist: not checked (no repository was given)")

    texts: dict[str, list[str] | None] = {}
    folder_real = os.path.realpath(folder)
    for name in (REQUIREMENTS, DESIGN, TASKS, RESULTS):
        path = os.path.join(folder, name)
        lines, why = (None, "unreadable") if leads_out(path, folder_real) else read_lines(path)  # a file that is a link to a place outside the task folder is not read
        texts[name] = lines
        if why == "unreadable":
            report.problems.append(f"{name} cannot be read (it is a folder, is too big, is not UTF-8 text, or is a link that leads out of the task folder)")
    if any("cannot be read" in p for p in report.problems):
        report.outcome = "unreadable"
        return report
    if texts[REQUIREMENTS] is None:
        report.outcome = "not_started"
        report.problems.append(f"{REQUIREMENTS} does not exist yet, so there is nothing to trace")
        return report
    for name in (DESIGN, TASKS, RESULTS):
        if texts[name] is None:
            report.problems.append(f"{name} does not exist yet")

    requirement_lines, design_lines, task_lines, result_lines = texts[REQUIREMENTS], texts[DESIGN], texts[TASKS], texts[RESULTS]
    requirements = parse_requirements(clean(requirement_lines or []), report)
    if not requirements:
        report.problems.append(f"no requirement is defined in {REQUIREMENTS} (a heading such as '## R1: title')")
    design = parse_design(None if design_lines is None else clean(design_lines))
    tasks = parse_tasks(None if task_lines is None else clean(task_lines), report)
    statuses = index_results(None if result_lines is None else clean(result_lines, fences=False))  # real test output is pasted in a fence: read it
    allowed_set = None if allowed is None else set(allowed)
    root = os.path.realpath(repo_text) if repo_text is not None else ""
    cache: dict[str, set[str] | None] = {}

    for task in tasks:
        if not task.requirements:
            report.problems.append(f"{task.id} names no requirement")
        if task.odd_requirement:
            report.problems.append(f"{task.id}'s Requirement line holds more than requirement ids (write 'Requirement: R1' or 'Requirement: R1, R2')")
        for rid in task.requirements:
            if rid not in requirements:
                report.problems.append(f"{task.id} names {rid}, which {REQUIREMENTS} does not define")
        if not task.tests and not task.odd_tests:
            report.problems.append(f"{task.id} has no test")
        if task.odd_tests:
            report.problems.append(f"{task.id} names a test that is not plain text or has no name (write `path/to/test_file.py::test_name`, several separated by commas)")
        if task.odd_files:
            report.problems.append(f"{task.id} names a file that is not plain text")
        if task.over_files:
            report.problems.append(f"{task.id} names more than {MAX_FILES} files (the rest were not read)")
        for name in task.files:
            if allowed_set is not None and name not in allowed_set:
                report.problems.append(f"{task.id} names a file the plan does not allow: {name}")

    seen: dict[str, TestRef] = {}
    left_out: set[str] = set()  # distinct tests over MAX_TESTS: counted and said, never looked up
    for rid, criteria in requirements.items():
        row = Row(rid, criteria)
        report.rows.append(row)
        problems = Problems(MAX_ROW_PROBLEMS)
        if criteria == 0:
            problems.add(f"has no criterion (a line such as '{rid}.1: what must be true' under its heading)")
        if rid not in design:
            problems.add(f"has no design section (a heading '### {rid}' under 'Changes per requirement')")
        else:
            row.design_files, odd, over = design[rid]
            if not row.design_files and not odd:
                problems.add("design section names no file (write each file in backticks, such as `src/util.py`)")
            if odd:
                problems.add("design names a file that is not plain text (write each file in backticks, such as `src/util.py`)")
            if over:
                problems.add(f"design names more than {MAX_FILES} files (the rest were not read)")
            for name in row.design_files:
                if allowed_set is not None and name not in allowed_set:
                    problems.add(f"design names a file the plan does not allow: {name}")
        serving = [t for t in tasks if rid in t.requirements]
        row.tasks = [t.id for t in serving]
        if not serving:
            problems.add("has no task (a heading '## T1: title' with 'Requirement: R1', 'File: path' and 'Test: path::name')")
        listed: set[str] = set()  # the tests this requirement already lists (a set: a list searched once per test made 10,000 tests take seconds)
        skipped = False
        for task in serving:
            if not task.tests and not task.odd_tests:
                problems.add(f"task {task.id} has no test")
            if task.odd_tests:
                problems.add(f"task {task.id} names a test that is not plain text or has no name (write `path/to/test_file.py::test_name`)")
            for ref in task.tests:
                if ref not in seen:
                    if len(seen) >= MAX_TESTS:
                        left_out.add(ref)
                        skipped = True
                        continue
                    found, why = look_up(ref, repo_text, root, cache)
                    written = set(statuses.get(ref, []))
                    seen[ref] = TestRef(ref, found, "" if not written else next(iter(written)) if len(written) == 1 else "conflicting", why)
                if ref not in listed:
                    listed.add(ref)
                    row.tests.append(seen[ref])
        if skipped:
            problems.add(f"some of its tests were not looked up (the limit is {MAX_TESTS:,} for one task folder)")
        for test in row.tests:
            path = test.ref.partition("::")[0]
            if test.found is False:
                problems.add(
                    f"test {test.ref} not found in the repository" if test.why == "file"
                    else f"test {test.ref} cannot be read ({path} is too big)" if test.why == "unreadable"
                    else f"test {test.ref} name not found in {path}"
                )
            if test.status == "conflicting":
                problems.add(f"test {test.ref} has conflicting results reported in {RESULTS}")
            elif not test.status:
                problems.add(f"test {test.ref} has no result reported in {RESULTS} (write `path::name: passed`, `failed` or `not run`)")
        row.problems = problems.finish()

    if left_out:
        n = len(left_out)
        report.problems.append(f"{n} named {'test is' if n == 1 else 'tests are'} over the limit of {MAX_TESTS:,} for one task folder and {'was' if n == 1 else 'were'} not looked up")
    for test in seen.values():
        key = "unreported" if test.status in ("", "conflicting") else "not run" if test.status in ("not run", "skipped") else test.status
        report.counts[key] += 1
        if test.status in ("failed", "not run", "skipped"):
            report.attention.append((test.ref, test.status))
    cut_problems(report.problems, MAX_PROBLEMS)
    if report.problems or any(row.problems for row in report.rows) or not report.rows:
        report.outcome = "gaps"
    elif allowed is None or repo_text is None:
        report.outcome = "partial"  # nothing wrong in what could be checked, but "complete" needs every check to have run
    return report


def check_results(folder: str | os.PathLike, repo: str | os.PathLike | None = None) -> Report:
    """The results check of a task with no requirements phase (slice BK): read `test-results.md` in `folder` and ask whether at least one test is listed, whether each listed test EXISTS in `repo`
    (None: not checked, and the most it can say is "partial") and whether each has ONE result. A failed, not-run or skipped test is named and counted, never a gap. The same reading rules as the
    chain: a file is read only if it is a regular file inside the task folder, up to 1 MB of UTF-8, and only strict tokens are ever kept."""
    folder = os.fspath(folder)
    base = os.path.basename(os.path.normpath(folder))
    report = Report(task=base if re.fullmatch(r"task-[0-9a-f]{8}", base) else "(task folder)", outcome="complete", mode="results")
    repo_text = None if repo is None else os.fspath(repo)
    if repo_text is None:
        report.notes.append("whether the named tests exist: not checked (no repository was given)")
    path = os.path.join(folder, RESULTS)
    lines, why = (None, "unreadable") if leads_out(path, os.path.realpath(folder)) else read_lines(path)  # a link that leads out of the task folder is not read
    if why == "unreadable":
        report.outcome = "unreadable"
        report.problems.append(f"{RESULTS} cannot be read (it is a folder, is too big, is not UTF-8 text, or is a link that leads out of the task folder)")
        return report
    if lines is None:
        report.outcome = "not_started"
        report.problems.append(f"{RESULTS} does not exist yet, so there is nothing to check")
        return report

    written: dict[str, set[str]] = {}  # {test: the statuses written right after it}, in the order the tests first appear: a name is remembered in a dict, never searched for in a list
    odd = 0
    for ref, status, glued in result_matches(clean(lines, fences=False)):  # real test output is pasted in a fence: read it
        plain = None if glued else parse_test(ref)
        if plain is None:
            odd += 1
        else:
            written.setdefault(plain, set()).add(status)
    root = os.path.realpath(repo_text) if repo_text is not None else ""
    cache: dict[str, set[str] | None] = {}
    left_out = 0  # distinct tests over MAX_TESTS: counted and said, never looked up
    for ref, statuses in written.items():
        if len(report.tests) >= MAX_TESTS:
            left_out += 1
            continue
        found, reason = look_up(ref, repo_text, root, cache)
        report.tests.append(TestRef(ref, found, next(iter(statuses)) if len(statuses) == 1 else "conflicting", reason))

    if left_out:  # first, so that a long list of problems that is cut still shows it
        report.problems.append(f"{left_out} named {'test is' if left_out == 1 else 'tests are'} over the limit of {MAX_TESTS:,} for one task folder and {'was' if left_out == 1 else 'were'} not looked up")
    if odd:
        report.problems.append(
            f"{odd} test {'name is' if odd == 1 else 'names are'} not plain text and {'was' if odd == 1 else 'were'} not looked up (write each as `path/to/test_file.py::test_name: passed`)"
        )
    if not report.tests and not odd:
        report.problems.append(f"no test is listed in {RESULTS} (one line for each, such as `tests/test_util.py::test_name: passed`, `failed` or `not run`)")
    for test in report.tests:
        test_file = test.ref.partition("::")[0]
        if test.found is False:
            report.problems.append(
                f"test {test.ref} not found in the repository" if test.why == "file"
                else f"test {test.ref} cannot be read ({test_file} is too big)" if test.why == "unreadable"
                else f"test {test.ref} name not found in {test_file}"
            )
        if test.status == "conflicting":
            report.problems.append(f"test {test.ref} has conflicting results reported in {RESULTS}")
        key = "unreported" if test.status == "conflicting" else "not run" if test.status in ("not run", "skipped") else test.status
        report.counts[key] += 1
        if test.status in ("failed", "not run", "skipped"):
            report.attention.append((test.ref, test.status))
    cut_problems(report.problems, MAX_PROBLEMS)
    if report.problems:
        report.outcome = "gaps"
    elif repo_text is None:
        report.outcome = "partial"  # nothing wrong in what could be checked, but "complete" needs every check to have run
    return report


def results_only(folder: str | os.PathLike) -> bool:
    """Whether `folder` holds `test-results.md` and none of the chain's other three files: what a small fix's task folder looks like. Only a hint for a person who forgot `--results`; it never
    changes what a check says."""
    folder = os.fspath(folder)
    return os.path.lexists(long_path(os.path.join(folder, RESULTS))) and not any(os.path.lexists(long_path(os.path.join(folder, name))) for name in (REQUIREMENTS, DESIGN, TASKS))


RESULTS_HINT = "(this folder holds only test-results.md, as a small fix's task folder does: to check that file, run this again with --results)"


# ---- what it says ---------------------------------------------------------------------------------------------------------------------------


def render(report: Report) -> str:
    results = report.mode == "results"
    lines = [f"trace (results): {report.task}" if results else f"trace: {report.task}"]
    if results:
        for test in report.tests[:MAX_ROWS_SHOWN]:
            found = "found not checked" if test.found is None else "found" if test.found else "not found"
            lines.append(f"{test.ref}: {found}, {'conflicting results' if test.status == 'conflicting' else test.status}")
        if len(report.tests) > MAX_ROWS_SHOWN:
            lines.append(f"({len(report.tests) - MAX_ROWS_SHOWN} more tests are not shown)")
    for row in report.rows[:MAX_ROWS_SHOWN]:
        tests = row.tests
        found = "found not checked" if tests and all(t.found is None for t in tests) else f"found {sum(1 for t in tests if t.found)}"
        tasks = ",".join(row.tasks) or "none"
        lines.append(
            f"{row.id}: criteria {row.criteria}, design files {len(row.design_files)}, tasks {tasks}, tests {len(tests)} ({found}, reported {sum(1 for t in tests if t.status)}): "
            + ("traced" if row.traced else "gap")
        )
        lines += [f"  - {row.id} {problem}" for problem in row.problems]
    if len(report.rows) > MAX_ROWS_SHOWN:
        lines.append(f"({len(report.rows) - MAX_ROWS_SHOWN} more requirements are not shown)")
    if report.problems:
        lines.append("Problems of the results:" if results else "Problems of the chain:")
        lines += [f"  - {problem}" for problem in report.problems]
    lines += [f"Reported failed or not run: {ref} ({status})" for ref, status in report.attention[:MAX_ATTENTION]]
    if len(report.attention) > MAX_ATTENTION:
        lines.append(f"({len(report.attention) - MAX_ATTENTION} more tests reported failed or not run are not shown)")
    lines += [f"Note: {note}" for note in report.notes]
    c = report.counts
    did_not_run = len(report.notes)
    result = {
        "complete": "results check complete" if results else "chain complete",
        "partial": f"no gap in the checks that ran ({did_not_run} {'check' if did_not_run == 1 else 'checks'} did not run: see the notes)",
        "gaps": "the results have gaps" if results else "the chain has gaps",
        "not_started": "nothing to check" if results else "nothing to trace",
        "unreadable": "a file cannot be read",
    }[report.outcome]
    if results:  # every test here has a result line, so "not reported" has no meaning: a test with two different results is the one thing left over
        conflicting = f", conflicting {c['unreported']}" if c["unreported"] else ""
        lines.append(f"Result: {result} (references only; tests reported: passed {c['passed']}, failed {c['failed']}, not run {c['not run']}{conflicting})")
    else:
        lines.append(f"Result: {result} (references only; tests reported: passed {c['passed']}, failed {c['failed']}, not run {c['not run']}, not reported {c['unreported']})")
    lines.append(NOT_CHECKED_RESULTS if results else NOT_CHECKED)
    return "\n".join(_ascii(line) for line in lines) + "\n"


def _ascii(text: str) -> str:
    return "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in text)


def as_json(report: Report) -> dict:
    if report.mode == "results":
        return {
            "task": report.task, "mode": "results", "outcome": report.outcome, "rows": [],
            "tests": [{"ref": t.ref, "found": t.found, "status": t.status} for t in report.tests[:MAX_ROWS_SHOWN]],
            "tests_left_out": max(0, len(report.tests) - MAX_ROWS_SHOWN),  # every test is checked and counted; only the list written out is cut
            "problems": report.problems, "counts": report.counts, "notes": report.notes, "not_checked": NOT_CHECKED_RESULTS,
            "attention": [{"ref": ref, "status": status} for ref, status in report.attention],
        }
    return {
        "task": report.task,
        "mode": "chain",
        "outcome": report.outcome,
        "rows": [
            {
                "id": r.id, "criteria": r.criteria, "design_files": r.design_files, "tasks": r.tasks, "traced": r.traced, "problems": r.problems,
                "tests": [{"ref": t.ref, "found": t.found, "status": t.status} for t in r.tests[:MAX_ROW_TESTS_SHOWN]],
                "tests_left_out": max(0, len(r.tests) - MAX_ROW_TESTS_SHOWN),  # every test is checked and counted; only the list written out is cut
            }
            for r in report.rows
        ],
        "problems": report.problems, "counts": report.counts, "notes": report.notes, "not_checked": NOT_CHECKED,
        "attention": [{"ref": ref, "status": status} for ref, status in report.attention],
    }


EXIT = {"complete": 0, "partial": 3, "gaps": 2, "not_started": 1, "unreadable": 1}


def find_project(name: str) -> str | None:
    """The folder, from the working folder up, that holds `.skillforge/tasks/<name>`: the model can `cd` into a subfolder."""
    here = os.getcwd()
    for _ in range(MAX_LEVELS_UP + 1):
        if os.path.isdir(os.path.join(here, ".skillforge", "tasks", name)):
            return here
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    return None


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    skill = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    name = os.path.basename(skill)
    options: dict[str, str | None] = {"--folder": None, "--rules": os.path.join(skill, "files", "rules.md"), "--repo": None}
    as_text = True
    only_results = False
    rules_given = False
    index = 0
    while index < len(args):
        flag = args[index]
        if flag == "--json":
            as_text = False
            index += 1
        elif flag == "--results":
            only_results = True
            index += 1
        elif flag in options and index + 1 < len(args):
            options[flag] = args[index + 1]
            rules_given = rules_given or flag == "--rules"
            index += 2
        else:
            print("usage: trace_chain.py [--results] [--folder DIR] [--rules FILE] [--repo DIR] [--json]")
            return 1
    if only_results and rules_given:  # the results check judges no file against the allowed list, so a list given to it would be silently ignored: say so instead
        print("--rules is not used with --results: the results check does not compare files with the allowed list.")
        return 1
    project = find_project(name)
    folder = options["--folder"] or os.path.join(project or os.getcwd(), ".skillforge", "tasks", name)
    repo = options["--repo"] or project or os.getcwd()
    if only_results:
        report = check_results(folder, repo)
    else:
        rules, _why = read_lines(options["--rules"] or "")
        allowed = None if rules is None else read_allowed("\n".join(rules))
        report = check(folder, allowed, repo)
    print(render(report) if as_text else json.dumps(as_json(report), indent=2), end="" if as_text else "\n")
    if as_text and report.outcome == "not_started":  # hints only the command line can use: the page has no working folder
        print("(run this from the project folder, or give --folder)")
        if results_only(folder):  # (never true in results mode: there, "not started" means the results file is missing)
            print(RESULTS_HINT)
    return EXIT[report.outcome]


if __name__ == "__main__":
    sys.exit(main())
