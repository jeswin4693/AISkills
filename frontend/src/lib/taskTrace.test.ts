import { describe, expect, it } from "vitest";
import type { TraceOutcome, TraceRow, TraceTest } from "./types";
import {
  MAX_ATTENTION_SHOWN,
  MAX_ROWS_SHOWN,
  READS_ONLY,
  SCOPE,
  attentionLine,
  countsLine,
  moreAttentionNote,
  moreRowsNote,
  folderIssue,
  hasChain,
  headline,
  NO_CHAIN,
  notRunLines,
  orderRows,
  outcomeLabel,
  outcomeTone,
  rowLine,
  shown,
  staleNote,
  taskFolder,
  testLine,
  whereItReads,
} from "./taskTrace";

// Slice BF: the page that shows the requirement-to-test chain check. Every sentence is chosen by CODE from the checker's outcome code; nothing an agent wrote is ever a sentence of ours.

const OUTCOMES: TraceOutcome[] = ["complete", "partial", "gaps", "not_started", "unreadable"];
const row = (id: string, over: Partial<TraceRow> = {}): TraceRow => ({ id, criteria: 1, design_files: ["a.py"], tasks: ["T1"], traced: true, problems: [], tests: [], ...over });
const test = (over: Partial<TraceTest> = {}): TraceTest => ({ ref: "tests/test_a.py::test_one", found: true, status: "passed", ...over });
// The words a headline must never use: the check is of references, not of the work.
const CLAIMS = /\b(safe|safely|correct|correctly|right|works|working|tested|verified|proven|proved|done|finished|good)\b/i;

describe("headline", () => {
  it("is chosen by the outcome code and never claims the work is right, safe, tested or done", () => {
    for (const outcome of OUTCOMES) {
      for (const rows of [[], [row("R1")], [row("R1", { traced: false, problems: ["x"] }), row("R2")]]) {
        const text = headline({ outcome, rows, notes: ["one check did not run"] });
        expect(text, `${outcome}: ${text}`).not.toMatch(CLAIMS);
        expect(text.length).toBeGreaterThan(10);
      }
    }
  });

  it("says complete only for the outcome `complete`", () => {
    for (const outcome of OUTCOMES) {
      const text = headline({ outcome, rows: [row("R1")], notes: ["n"] });
      expect(/complete/i.test(text), `${outcome}: ${text}`).toBe(outcome === "complete");
    }
  });

  it("does not echo an outcome it does not know, and does not call it complete", () => {
    const text = headline({ outcome: "<b>complete</b>" as TraceOutcome, rows: [row("R1")], notes: [] });
    expect(text).not.toContain("<b>");
    expect(text).not.toMatch(/complete/i);
    expect(text).toMatch(/does not know/);
  });

  it("counts the checks that did not run when the outcome is partial, with the right noun", () => {
    expect(headline({ outcome: "partial", rows: [], notes: ["a"] })).toContain("1 check did not run");
    expect(headline({ outcome: "partial", rows: [], notes: ["a", "b", "c"] })).toContain("3 checks did not run");
    // Never "complete", and never a count that is not there.
    expect(headline({ outcome: "partial", rows: [], notes: [] })).not.toMatch(/\b0 checks\b/);
  });

  it("counts the requirements with a gap, and says so when the problem is not tied to one", () => {
    const rows = [row("R1", { traced: false, problems: ["x"] }), row("R2"), row("R3", { traced: false, problems: ["y"] })];
    expect(headline({ outcome: "gaps", rows, notes: [] })).toContain("2 of 3 requirements have a gap");
    expect(headline({ outcome: "gaps", rows: [row("R1", { traced: false, problems: ["x"] })], notes: [] })).toContain("1 of 1 requirement has a gap");
    expect(headline({ outcome: "gaps", rows: [row("R1")], notes: [] })).toMatch(/not tied to one requirement/);
  });
});

describe("outcomeTone", () => {
  it("is green only for complete, amber for partial, red for gaps and an unreadable file, and quiet for not started", () => {
    expect(outcomeTone("complete")).toBe("ok");
    expect(outcomeTone("partial")).toBe("warn");
    expect(outcomeTone("gaps")).toBe("bad");
    expect(outcomeTone("unreadable")).toBe("bad");
    expect(outcomeTone("not_started")).toBe("neutral");
    expect(outcomeTone("surprise" as TraceOutcome)).toBe("warn"); // an answer this page does not know is never green
  });
});

describe("outcomeLabel", () => {
  it("names each outcome, says Complete only for `complete`, and says Unknown for an answer it does not know (never echoing it)", () => {
    expect(OUTCOMES.map(outcomeLabel)).toEqual(["Complete", "Partial", "Gaps", "Not started", "Unreadable"]);
    for (const outcome of OUTCOMES.filter((o) => o !== "complete")) expect(outcomeLabel(outcome)).not.toMatch(/complete/i);
    expect(outcomeLabel("<b>complete</b>" as TraceOutcome)).toBe("Unknown");
    // A name every JavaScript object has is not an outcome either (a plain lookup would answer with the object's own function).
    for (const inherited of ["constructor", "toString", "__proto__", "hasOwnProperty"]) expect(outcomeLabel(inherited as TraceOutcome), inherited).toBe("Unknown");
  });
});

describe("hasChain", () => {
  it("is true only when the plan's phases include the requirements phase, by its exact id", () => {
    expect(hasChain([{ id: "discovery" }, { id: "requirements" }, { id: "design" }])).toBe(true);
    expect(hasChain([{ id: "discovery" }, { id: "build" }])).toBe(false);
    expect(hasChain([])).toBe(false);
    expect(hasChain([{ id: "Requirements" }, { id: "requirements-review" }])).toBe(false);
  });

  it("has words for a plan without one: the tier makes no task files, and the sentence claims nothing else", () => {
    expect(NO_CHAIN).toMatch(/no requirements phase/);
    expect(NO_CHAIN).toMatch(/no task files to trace/);
    expect(NO_CHAIN).not.toMatch(CLAIMS);
  });
});

describe("the fixed sentences", () => {
  it("say what the check reads and that it asks no model and writes nothing", () => {
    expect(READS_ONLY).toMatch(/no model/i);
    expect(READS_ONLY).toMatch(/nothing is sent/i);
    expect(READS_ONLY).toMatch(/nothing is written/i);
  });

  it("say that only references are checked", () => {
    expect(SCOPE).toMatch(/point at each other/);
    expect(SCOPE).toMatch(/not that the work is right/i);
  });
});

describe("folderIssue", () => {
  it("asks for a folder when there is none", () => {
    expect(folderIssue("")).toMatch(/Give the project folder/);
    expect(folderIssue("   \t")).toMatch(/Give the project folder/);
  });

  it("refuses a link: there is no folder of task files in it", () => {
    for (const text of ["https://github.com/a/b", "http://x/y", "HTTPS://github.com/a/b", "github.com/a/b", "git@github.com:a/b.git"]) {
      expect(folderIssue(text), text).toMatch(/link/);
    }
  });

  it("leaves everything else to the server, which judges the folder", () => {
    for (const text of ["C:\\proj", "/home/a/proj", "relative", "C:/proj with spaces"]) expect(folderIssue(text), text).toBeNull();
  });
});

describe("orderRows and shown", () => {
  it("puts the gaps first and keeps the original order inside each group", () => {
    const rows = [row("R1"), row("R2", { traced: false }), row("R3"), row("R4", { traced: false })];
    expect(orderRows(rows).map((r) => r.id)).toEqual(["R2", "R4", "R1", "R3"]);
  });

  it("does not change the list it is given", () => {
    const rows = [row("R1"), row("R2", { traced: false })];
    orderRows(rows);
    expect(rows.map((r) => r.id)).toEqual(["R1", "R2"]);
  });

  it("shows the first MAX_ROWS_SHOWN rows, gaps first, and counts the rest", () => {
    const many = Array.from({ length: MAX_ROWS_SHOWN + 7 }, (_, i) => row(`R${i + 1}`, { traced: i < MAX_ROWS_SHOWN + 5 ? true : false }));
    const { rows, hidden } = shown(many);
    expect(rows).toHaveLength(MAX_ROWS_SHOWN);
    expect(hidden).toBe(7);
    // The two gaps are at the end of the list but come first on the page, so a long list never hides one.
    expect(rows.slice(0, 2).every((r) => !r.traced)).toBe(true);
  });

  it("hides nothing in a short list", () => {
    expect(shown([row("R1")])).toEqual({ rows: [row("R1")], hidden: 0 });
    expect(shown([])).toEqual({ rows: [], hidden: 0 });
  });
});

describe("rowLine", () => {
  it("counts criteria, design files, tasks and tests with the right nouns", () => {
    expect(rowLine(row("R1", { criteria: 1, design_files: ["a.py"], tasks: ["T1"], tests: [test()] }))).toBe("1 criterion, 1 design file, tasks T1, 1 test (found 1, reported 1)");
    expect(rowLine(row("R2", { criteria: 3, design_files: ["a.py", "b.py"], tasks: ["T1", "T2"], tests: [test(), test({ found: false, status: "" })] }))).toBe(
      "3 criteria, 2 design files, tasks T1, T2, 2 tests (found 1, reported 1)",
    );
  });

  it("says none where there is none", () => {
    expect(rowLine(row("R3", { criteria: 1, design_files: [], tasks: [], tests: [] }))).toBe("1 criterion, 0 design files, tasks none, 0 tests (found 0, reported 0)");
  });

  it("counts only the tests that were found: one not looked up is not found, whatever the others are", () => {
    expect(rowLine(row("R5", { tests: [test(), test({ found: null, status: "" })] }))).toContain("(found 1, reported 1)");
    expect(rowLine(row("R6", { tests: [test({ found: false, status: "" }), test({ found: null, status: "" })] }))).toContain("(found 0, reported 0)");
  });

  it("says a test was not looked up, never that it was found", () => {
    expect(rowLine(row("R4", { tests: [test({ found: null, status: "" })] }))).toContain("found not checked");
  });
});

describe("testLine", () => {
  it("says whether the test was found and what a result line reported, in words", () => {
    expect(testLine(test())).toBe("tests/test_a.py::test_one: found in the project, reported passed");
    expect(testLine(test({ found: false, status: "" }))).toBe("tests/test_a.py::test_one: not found in the project, no result reported");
    expect(testLine(test({ found: null, status: "failed" }))).toBe("tests/test_a.py::test_one: not looked up, reported failed");
    expect(testLine(test({ status: "conflicting" }))).toContain("reported conflicting");
  });
});

describe("countsLine and attentionLine", () => {
  it("says what the result lines reported, and that it is what was reported", () => {
    expect(countsLine({ passed: 4, failed: 1, "not run": 2, unreported: 3 })).toBe("Tests reported: passed 4, failed 1, not run 2, no result 3.");
  });

  it("names a test and its status", () => {
    expect(attentionLine({ ref: "t.py::a", status: "failed" })).toBe("t.py::a (failed)");
  });

  it("limits how many tests are listed, like the command does", () => {
    expect(MAX_ATTENTION_SHOWN).toBe(30);
  });
});

describe("what a cut list says", () => {
  it("says how many requirements are left out, and nothing when none is", () => {
    expect(moreRowsNote(0)).toBeNull();
    expect(moreRowsNote(1)).toBe("1 more requirement is not shown.");
    expect(moreRowsNote(7)).toBe("7 more requirements are not shown.");
  });

  it("says how many tests reported failed or not run are left out, and nothing when none is", () => {
    expect(moreAttentionNote(0)).toBeNull();
    expect(moreAttentionNote(1)).toBe("1 more test reported failed or not run is not shown.");
    expect(moreAttentionNote(5)).toBe("5 more tests reported failed or not run are not shown.");
  });
});

describe("notRunLines", () => {
  const checked = { allowed_files: true, repository: true };

  it("lists the checker's own notes", () => {
    expect(notRunLines({ notes: ["a note", "another"], checked })).toEqual(["a note", "another"]);
  });

  it("adds a line for a part that was not given to the checker, so a check that did not run is never silent", () => {
    const lines = notRunLines({ notes: [], checked: { allowed_files: false, repository: true } });
    expect(lines).toHaveLength(1);
    expect(lines[0]).toMatch(/allowed files/i);
    const both = notRunLines({ notes: ["n"], checked: { allowed_files: false, repository: false } });
    expect(both).toHaveLength(3);
    expect(both.join(" ")).toMatch(/project/i);
  });

  it("only a real true counts as given: a missing flag is a check that did not run", () => {
    expect(notRunLines({ notes: [], checked: {} as { allowed_files: boolean; repository: boolean } })).toHaveLength(2);
  });
});

describe("staleNote", () => {
  it("says nothing before a check, and when the folder is the one checked (spaces around it do not count)", () => {
    expect(staleNote(null, "C:/proj")).toBeNull();
    expect(staleNote("C:/proj", "  C:/proj ")).toBeNull();
  });

  it("says the result is for the folder checked before when the box now holds another", () => {
    expect(staleNote("C:/proj", "C:/other")).toMatch(/for the folder you checked before/);
  });
});

describe("taskFolder and whereItReads", () => {
  it("names the task folder only when it has the shape the plan makes", () => {
    expect(taskFolder("task-0123abcd")).toBe("task-0123abcd");
    for (const bad of ["task-0123ABCD", "task-0123abc", "task-0123abcde", "../x", "C:/Users/a", "", "task-0123abcd/..", "task-0123abcd\n"]) expect(taskFolder(bad), JSON.stringify(bad)).toBe("(task folder)");
  });

  it("says where it reads and which four files", () => {
    const text = whereItReads("task-0123abcd");
    expect(text).toContain(".skillforge/tasks/task-0123abcd/");
    for (const name of ["01-requirements.md", "02-design.md", "03-tasks.md", "test-results.md"]) expect(text).toContain(name);
  });

  it("does not put an odd folder name in a sentence", () => {
    expect(whereItReads("<img src=x>")).not.toContain("<img");
    expect(whereItReads("<img src=x>")).toContain("(task folder)");
  });
});
