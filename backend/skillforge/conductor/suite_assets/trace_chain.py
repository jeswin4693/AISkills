"""Checks that the files an agent wrote for an approved task plan form a CHAIN of references, and says where they do not.

A fixed script: it is copied into every suite that has a requirements phase as it is (never filled in from a plan), and the backend runs the same file for `skillforge trace`.
It reads the task folder (`.skillforge/tasks/<task>/`), the allowed files in the suite's `rules.md` and, to look a named test up, the repository. It writes nothing, starts nothing
and uses no network. Standard library only.

  python <skill folder>/scripts/trace_chain.py        from the project folder (or a folder below it): the task folder and the repository are found from there
  python .../trace_chain.py --folder DIR --rules FILE --repo DIR --json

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
REQUIREMENTS, DESIGN, TASKS, RESULTS = "01-requirements.md", "02-design.md", "03-tasks.md", "test-results.md"
NOT_CHECKED = (
    "Not checked: that a design meets its requirement, that a test tests its criterion (a found test is only a name that appears in its file), "
    "that the code does what the design says, that a reported 'passed' was really run."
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


# ---- reading --------------------------------------------------------------------------------------------------------------------------------


def plain_path(text: str) -> bool:
    return 0 < len(text) <= MAX_PATH and _PLAIN_PATH.fullmatch(text) is not None


def read_lines(path: str, strict: bool = True) -> tuple[list[str] | None, str]:
    """(the lines, "") or (None, "missing" | "unreadable"). Only a regular file (a folder, a pipe or a device is never opened), up to 1 MB of UTF-8 (a leading byte order mark is dropped; with
    `strict` False a byte that is not UTF-8 is replaced, for the test files, where only names are looked for); every line is cut at 2,000 characters before anything else looks at it."""
    try:
        mode = os.stat(path).st_mode
    except (FileNotFoundError, NotADirectoryError):
        return None, "missing"
    except (OSError, ValueError):
        return None, "unreadable"
    if not stat.S_ISREG(mode):
        return None, "unreadable"
    try:
        with open(path, "rb") as handle:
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


def parse_design(lines: list[str] | None) -> dict[str, tuple[list[str], int]]:
    """{requirement id: (plain files, names that were not plain)} from the sections under a heading that STARTS with "Changes per requirement" (a number before it is fine)."""
    out: dict[str, tuple[list[str], int]] = {}
    if lines is None:
        return out
    marks = headings(lines)
    for position, (index, _level, title) in enumerate(marks):
        if not title.lower().lstrip("0123456789.) \t").startswith("changes per requirement"):
            continue
        for rid, body in sections(lines[index + 1:section_end(marks, position, len(lines))], "R"):
            names, odd = out.get(rid, ([], 0))
            for line in body:
                more, more_odd = file_tokens(line)
                names = names + [n for n in more if n not in names]
                odd += more_odd
            out[rid] = (names, odd)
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
        for line in body:
            match = _KEY_VALUE.match(line.lstrip(" \t>*_-"))
            if not match:
                continue
            key, value = match.group(1).lower(), match.group(2)
            if key.startswith("requirement"):
                task.requirements += [f"R{n}" for n in (m.group(1) for m in _REQ_TOKEN.finditer(value)) if f"R{n}" not in task.requirements]
                leftover = re.sub(r"\band\b|[,;&/\s*_`]", "", _REQ_TOKEN.sub("", value), flags=re.IGNORECASE)
                task.odd_requirement = task.odd_requirement or bool(leftover)
            elif key.startswith("file"):
                for word in split_values(value):
                    name = normal_file(word)
                    if plain_path(name):
                        task.files.append(name)
                    else:
                        task.odd_files += 1
            else:
                for word in split_values(value):
                    ref = parse_test(word)
                    if ref is None:
                        task.odd_tests += 1
                    elif ref not in task.tests:
                        task.tests.append(ref)
        tasks.append(task)
    return tasks


def index_results(lines: list[str] | None) -> dict[str, list[str]]:
    """{test: the statuses written right after it} in ONE pass over the results. A test is `path::name` with nothing plain-looking before it (`other/tests/x.py::t` is another test)."""
    out: dict[str, list[str]] = {}
    for line in lines or []:
        for found in _RESULT_REF.finditer(line):
            status = _AFTER.match(line, found.end())
            if status:
                ref = found.group(1).replace("\\", "/")
                while ref.startswith("./"):
                    ref = ref[2:]
                out.setdefault(ref, []).append(status.group(1).lower())
    return out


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
    if not inside or not os.path.isfile(real):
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
    for name in (REQUIREMENTS, DESIGN, TASKS, RESULTS):
        lines, why = read_lines(os.path.join(folder, name))
        texts[name] = lines
        if why == "unreadable":
            report.problems.append(f"{name} cannot be read (it is a folder, is too big, or is not UTF-8 text)")
    if any("cannot be read" in p for p in report.problems):
        report.outcome = "unreadable"
        return report
    if texts[REQUIREMENTS] is None:
        report.outcome = "not_started"
        report.problems.append(f"{REQUIREMENTS} does not exist yet, so there is nothing to trace (run this from the project folder, or give --folder)")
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
        for name in task.files:
            if allowed_set is not None and name not in allowed_set:
                report.problems.append(f"{task.id} names a file the plan does not allow: {name}")

    seen: dict[str, TestRef] = {}
    for rid, criteria in requirements.items():
        row = Row(rid, criteria)
        report.rows.append(row)
        problems = row.problems
        if criteria == 0:
            problems.append(f"has no criterion (a line such as '{rid}.1: what must be true' under its heading)")
        if rid not in design:
            problems.append(f"has no design section (a heading '### {rid}' under 'Changes per requirement')")
        else:
            row.design_files, odd = design[rid]
            if not row.design_files and not odd:
                problems.append("design section names no file (write each file in backticks, such as `src/util.py`)")
            if odd:
                problems.append("design names a file that is not plain text (write each file in backticks, such as `src/util.py`)")
            for name in row.design_files:
                if allowed_set is not None and name not in allowed_set:
                    problems.append(f"design names a file the plan does not allow: {name}")
        serving = [t for t in tasks if rid in t.requirements]
        row.tasks = [t.id for t in serving]
        if not serving:
            problems.append("has no task (a heading '## T1: title' with 'Requirement: R1', 'File: path' and 'Test: path::name')")
        for task in serving:
            if not task.tests and not task.odd_tests:
                problems.append(f"task {task.id} has no test")
            if task.odd_tests:
                problems.append(f"task {task.id} names a test that is not plain text or has no name (write `path/to/test_file.py::test_name`)")
            for ref in task.tests:
                if ref not in seen:
                    found, why = look_up(ref, repo_text, root, cache)
                    written = set(statuses.get(ref, []))
                    seen[ref] = TestRef(ref, found, "" if not written else next(iter(written)) if len(written) == 1 else "conflicting", why)
                if seen[ref] not in row.tests:
                    row.tests.append(seen[ref])
        for test in row.tests:
            path = test.ref.partition("::")[0]
            if test.found is False:
                problems.append(
                    f"test {test.ref} not found in the repository" if test.why == "file"
                    else f"test {test.ref} cannot be read ({path} is too big)" if test.why == "unreadable"
                    else f"test {test.ref} name not found in {path}"
                )
            if test.status == "conflicting":
                problems.append(f"test {test.ref} has conflicting results reported in {RESULTS}")
            elif not test.status:
                problems.append(f"test {test.ref} has no result reported in {RESULTS} (write `path::name: passed`, `failed` or `not run`)")
        del problems[MAX_ROW_PROBLEMS:]

    for test in seen.values():
        key = "unreported" if test.status in ("", "conflicting") else "not run" if test.status in ("not run", "skipped") else test.status
        report.counts[key] += 1
        if test.status in ("failed", "not run", "skipped"):
            report.attention.append((test.ref, test.status))
    del report.problems[MAX_PROBLEMS:]
    if report.problems or any(row.problems for row in report.rows) or not report.rows:
        report.outcome = "gaps"
    elif allowed is None or repo_text is None:
        report.outcome = "partial"  # nothing wrong in what could be checked, but "complete" needs every check to have run
    return report


# ---- what it says ---------------------------------------------------------------------------------------------------------------------------


def render(report: Report) -> str:
    lines = [f"trace: {report.task}"]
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
        lines.append("Problems of the chain:")
        lines += [f"  - {problem}" for problem in report.problems]
    lines += [f"Reported failed or not run: {ref} ({status})" for ref, status in report.attention[:MAX_ATTENTION]]
    if len(report.attention) > MAX_ATTENTION:
        lines.append(f"({len(report.attention) - MAX_ATTENTION} more tests reported failed or not run are not shown)")
    lines += [f"Note: {note}" for note in report.notes]
    c = report.counts
    did_not_run = len(report.notes)
    result = {
        "complete": "chain complete",
        "partial": f"no gap in the checks that ran ({did_not_run} {'check' if did_not_run == 1 else 'checks'} did not run: see the notes)",
        "gaps": "the chain has gaps",
        "not_started": "nothing to trace",
        "unreadable": "a file cannot be read",
    }[report.outcome]
    lines.append(f"Result: {result} (references only; tests reported: passed {c['passed']}, failed {c['failed']}, not run {c['not run']}, not reported {c['unreported']})")
    lines.append(NOT_CHECKED)
    return "\n".join(_ascii(line) for line in lines) + "\n"


def _ascii(text: str) -> str:
    return "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in text)


def as_json(report: Report) -> dict:
    return {
        "task": report.task,
        "outcome": report.outcome,
        "rows": [
            {
                "id": r.id, "criteria": r.criteria, "design_files": r.design_files, "tasks": r.tasks, "traced": r.traced, "problems": r.problems,
                "tests": [{"ref": t.ref, "found": t.found, "status": t.status} for t in r.tests],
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
    index = 0
    while index < len(args):
        flag = args[index]
        if flag == "--json":
            as_text = False
            index += 1
        elif flag in options and index + 1 < len(args):
            options[flag] = args[index + 1]
            index += 2
        else:
            print("usage: trace_chain.py [--folder DIR] [--rules FILE] [--repo DIR] [--json]")
            return 1
    project = find_project(name)
    folder = options["--folder"] or os.path.join(project or os.getcwd(), ".skillforge", "tasks", name)
    repo = options["--repo"] or project or os.getcwd()
    rules, _why = read_lines(options["--rules"] or "")
    allowed = None if rules is None else read_allowed("\n".join(rules))
    report = check(folder, allowed, repo)
    print(render(report) if as_text else json.dumps(as_json(report), indent=2), end="" if as_text else "\n")
    return EXIT[report.outcome]


if __name__ == "__main__":
    sys.exit(main())
