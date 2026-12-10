import { describe, expect, it } from "vitest";
import type { TraceMode, TraceOutcome, TraceRow, TraceTest } from "./types";
import {
  MAX_ATTENTION_SHOWN,
  MAX_ROWS_SHOWN,
  READS_ONLY,
  SCOPE,
  attentionLine,
  countsLine,
  moreAttentionNote,
  moreRowsNote,
  moreTestsNote,
  folderIssue,
  traceMode,
  headline,
  NOTHING_TO_TRACE,
  SCOPE_RESULTS,
  modeText,
  moreListedTestsNote,
  orderTests,
  scopeText,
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

  it("says so, in the same line, when the chain is complete but tests were reported failed or not run", () => {
    const attention = [{ ref: "tests/t.py::a", status: "failed" }];
    const one = headline({ outcome: "complete", rows: [row("R1")], notes: [], attention });
    expect(one).toMatch(/^The chain is complete/);
    expect(one).toContain("1 test was reported failed or not run: see below.");
    const two = headline({ outcome: "complete", rows: [row("R1")], notes: [], attention: [...attention, { ref: "tests/t.py::b", status: "not run" }] });
    expect(two).toContain("2 tests were reported failed or not run: see below.");
    // Nothing is added when there is nothing to add, and the words still claim nothing about the work.
    expect(headline({ outcome: "complete", rows: [row("R1")], notes: [], attention: [] })).not.toMatch(/reported failed/);
    expect(one).not.toMatch(CLAIMS);
  });

  it("does not add the failed-tests sentence to an outcome that is not complete (they have their own words)", () => {
    const attention = [{ ref: "tests/t.py::a", status: "failed" }];
    for (const outcome of OUTCOMES.filter((o) => o !== "complete")) expect(headline({ outcome, rows: [row("R1")], notes: [], attention }), outcome).not.toMatch(/reported failed/);
  });

  it("says a folder with no task files may be the wrong folder, and does not say the files have not been written", () => {
    const text = headline({ outcome: "not_started", rows: [], notes: [] });
    expect(text).toMatch(/no task files were found/i);
    expect(text).toMatch(/not the folder/i);
    expect(text).not.toMatch(/have not been written/);
    expect(text).not.toMatch(CLAIMS);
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

describe("headline of the results check", () => {
  const results = (outcome: TraceOutcome, over: Partial<{ notes: string[]; attention: unknown[] }> = {}) => headline({ mode: "results", outcome, rows: [], notes: [], ...over });

  it("is chosen by the outcome code, never claims the fix is right, safe, tested or done, and says complete only for `complete`", () => {
    for (const outcome of OUTCOMES) {
      const text = results(outcome, { notes: ["one check did not run"] });
      expect(text, `${outcome}: ${text}`).not.toMatch(CLAIMS);
      expect(text.length).toBeGreaterThan(10);
      expect(/complete/i.test(text), `${outcome}: ${text}`).toBe(outcome === "complete");
    }
  });

  it("is about the results, not about a chain or a requirement", () => {
    for (const outcome of OUTCOMES) expect(results(outcome, { notes: ["n"] }), outcome).not.toMatch(/chain|requirement/i);
    expect(results("complete")).toBe("The results check is complete: at least one test is listed, each listed test is found in the project and has one reported result.");
    expect(results("gaps")).toBe("The results have gaps: see the problems below.");
    expect(results("unreadable")).toBe("The file of test results could not be read, so nothing could be checked.");
  });

  it("says a folder with no results file may be the wrong folder", () => {
    const text = results("not_started");
    expect(text).toMatch(/^There is nothing to check: no test-results\.md was found in that folder/);
    expect(text).toMatch(/not the folder/);
    expect(text).not.toMatch(/have not been written/);
  });

  it("says so, in the same line, when the results are complete but tests were reported failed or not run", () => {
    const one = results("complete", { attention: [{ ref: "t.py::a", status: "failed" }] });
    expect(one).toContain("1 test was reported failed or not run: see below.");
    expect(results("complete", { attention: [{}, {}] })).toContain("2 tests were reported failed or not run: see below.");
    expect(results("complete", { attention: [] })).not.toMatch(/reported failed/);
    expect(one).not.toMatch(CLAIMS);
  });

  it("counts the checks that did not run when partial, and never calls it complete", () => {
    expect(results("partial", { notes: ["a"] })).toBe("No gap in the checks that ran, but 1 check did not run: see below.");
    expect(results("partial", { notes: ["a", "b"] })).toContain("2 checks did not run");
    expect(results("partial")).not.toMatch(/complete|\b0 checks\b/);
  });

  it("does not echo an outcome it does not know, and does not call it complete", () => {
    const text = results("<b>complete</b>" as TraceOutcome);
    expect(text).not.toContain("<b>");
    expect(text).not.toMatch(/complete/i);
    expect(text).toMatch(/does not know/);
    expect(text).not.toMatch(/chain/i);
  });

  it("treats an answer with no mode, or a mode it does not know, as a chain: only the word `results` makes it the results check", () => {
    for (const mode of [undefined, "chain", "RESULTS", "results ", "<b>results</b>"]) {
      expect(headline({ mode: mode as TraceMode, outcome: "gaps", rows: [], notes: [] }), String(mode)).toMatch(/^The chain has gaps/);
    }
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

describe("outcomeTone and tests reported failed or not run", () => {
  it("is amber, not green, for a complete chain in which a test was reported failed or not run", () => {
    expect(outcomeTone("complete", 1)).toBe("warn");
    expect(outcomeTone("complete", 40)).toBe("warn");
    expect(outcomeTone("complete", 0)).toBe("ok");
    expect(outcomeTone("complete")).toBe("ok");
  });

  it("leaves every other outcome as it was, whatever the tests said", () => {
    for (const outcome of OUTCOMES.filter((o) => o !== "complete")) expect(outcomeTone(outcome, 3), outcome).toBe(outcomeTone(outcome));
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

describe("traceMode", () => {
  it("is the chain when the plan's phases include the requirements phase, by its exact id", () => {
    expect(traceMode([{ id: "discovery" }, { id: "requirements" }, { id: "design" }])).toBe("chain");
    expect(traceMode([{ id: "Requirements" }, { id: "requirements-review" }])).toBeNull();
  });

  it("is the results check when there is a test phase and no requirements phase: a small fix", () => {
    expect(traceMode([{ id: "intake" }, { id: "reproduce" }, { id: "fix" }, { id: "test" }, { id: "review" }, { id: "report" }])).toBe("results");
    expect(traceMode([{ id: "Test" }, { id: "testing" }, { id: "tests" }])).toBeNull();
  });

  it("prefers the chain when both phases are there (a feature has a test phase too)", () => {
    expect(traceMode([{ id: "requirements" }, { id: "design" }, { id: "tasks" }, { id: "implement" }, { id: "test" }])).toBe("chain");
  });

  it("is nothing for a plan with neither: a trivial change, and an empty list", () => {
    expect(traceMode([{ id: "intake" }, { id: "change" }, { id: "verify" }, { id: "report" }])).toBeNull();
    expect(traceMode([])).toBeNull();
  });

  it("has words for a plan with nothing to trace: true for it, and claiming nothing else", () => {
    expect(NOTHING_TO_TRACE).toBe("This plan's tier has no requirements phase and no test phase, so its suite has nothing to trace.");
    expect(NOTHING_TO_TRACE).not.toMatch(CLAIMS);
    expect(NOTHING_TO_TRACE).not.toMatch(/task files/); // a small fix has one, so the old sentence ("no task files to trace") was not exact for it
  });
});

describe("what each mode says about itself", () => {
  const modes: TraceMode[] = ["chain", "results"];

  it("keeps the chain's own words and gives the results check its own, both numbered 12", () => {
    expect(modeText("chain")).toMatchObject({ heading: "12. Do the task files line up?", button: "Check the task files", label: "Project folder that holds the task files", command: "skillforge trace" });
    expect(modeText("results")).toMatchObject({
      heading: "12. Do the test results line up?",
      button: "Check the test results",
      label: "Project folder that holds the test results",
      command: "skillforge trace --results",
    });
  });

  it("claims nothing about the work in any sentence, and names the file or files read", () => {
    for (const mode of modes) {
      const t = modeText(mode);
      for (const sentence of [t.heading, t.button, t.label, t.intro, t.region]) expect(sentence, `${mode}: ${sentence}`).not.toMatch(CLAIMS);
    }
    expect(modeText("results").intro).toContain("test-results.md");
    expect(modeText("results").intro).not.toMatch(/requirement|design/i);
    expect(modeText("chain").intro).toMatch(/requirements/);
  });

  it("says in the results check's scope that the tests may be the wrong ones, that a fix is not judged and that a result is the agent's word", () => {
    expect(scopeText("chain")).toBe(SCOPE);
    expect(scopeText("results")).toBe(SCOPE_RESULTS);
    expect(SCOPE_RESULTS).toMatch(/not that the fix is right/);
    expect(SCOPE_RESULTS).toMatch(/right tests/);
    expect(SCOPE_RESULTS).toMatch(/failed before the fix/);
    expect(SCOPE_RESULTS).toMatch(/really run/);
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

  it("counts the tests the checker left out of the list, so 50 listed of 60 is never called 50 tests", () => {
    const listed = Array.from({ length: 50 }, () => test());
    const line = rowLine(row("R7", { tests: listed, tests_left_out: 10 }));
    expect(line).toContain("60 tests");
    expect(line).toContain("(found 50, reported 50 among the 50 listed)");
    // A requirement that left nothing out reads as before, and so does one from a server that sends no count.
    expect(rowLine(row("R8", { tests: listed, tests_left_out: 0 }))).toContain("50 tests (found 50, reported 50)");
    expect(rowLine(row("R9", { tests: listed }))).toContain("50 tests (found 50, reported 50)");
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
    expect(testLine(test({ status: "conflicting" }))).toBe("tests/test_a.py::test_one: found in the project, reported conflicting results");
  });
});

describe("the tests of the results check", () => {
  it("puts the tests with a problem first (not found, or two different results) and keeps the original order inside each group", () => {
    const tests = [test({ ref: "a" }), test({ ref: "b", found: false }), test({ ref: "c" }), test({ ref: "d", status: "conflicting" }), test({ ref: "e", found: null })];
    expect(orderTests(tests).map((t) => t.ref)).toEqual(["b", "d", "a", "c", "e"]); // a test that was not looked up is not a gap here: the notes say the check did not run
  });

  it("does not change the list it is given", () => {
    const tests = [test({ ref: "a" }), test({ ref: "b", found: false })];
    orderTests(tests);
    expect(tests.map((t) => t.ref)).toEqual(["a", "b"]);
  });

  it("says how many tests the list leaves out, and nothing when none is", () => {
    expect(moreListedTestsNote(0)).toBeNull();
    expect(moreListedTestsNote(undefined)).toBeNull();
    expect(moreListedTestsNote(1)).toBe("1 more test is not listed.");
    expect(moreListedTestsNote(7)).toBe("7 more tests are not listed.");
  });

  it("counts what the results reported, with no bucket for a missing result, and a conflicting count only when there is one", () => {
    expect(countsLine({ passed: 4, failed: 1, "not run": 2, unreported: 0 }, "results")).toBe("Tests reported: passed 4, failed 1, not run 2.");
    expect(countsLine({ passed: 4, failed: 1, "not run": 2, unreported: 3 }, "results")).toBe("Tests reported: passed 4, failed 1, not run 2, conflicting 3.");
    expect(countsLine({ passed: 4, failed: 1, "not run": 2, unreported: 3 })).toBe("Tests reported: passed 4, failed 1, not run 2, no result 3."); // the chain's line is as it was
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

describe("moreTestsNote", () => {
  it("says how many tests of one requirement are not listed, and nothing when none is", () => {
    expect(moreTestsNote(10)).toBe("10 more tests of this requirement are not listed.");
    expect(moreTestsNote(1)).toBe("1 more test of this requirement is not listed.");
    expect(moreTestsNote(0)).toBeNull();
    expect(moreTestsNote(undefined)).toBeNull();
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

  it("does not list the allowed files for the results check: it never compares files with them, and says so in its own last line", () => {
    expect(notRunLines({ mode: "results", notes: [], checked: { repository: true } })).toEqual([]);
    expect(notRunLines({ mode: "results", notes: ["n"], checked: { repository: true } })).toEqual(["n"]);
  });

  it("still says the project was not given to the results check as the repository", () => {
    const lines = notRunLines({ mode: "results", notes: [], checked: { repository: false } });
    expect(lines).toHaveLength(1);
    expect(lines[0]).toMatch(/project was not given as the repository/);
    expect(notRunLines({ mode: "results", notes: [], checked: {} })).toHaveLength(1); // a missing flag is a check that did not run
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

  it("names only test-results.md for the results check, and not the chain's other three files", () => {
    const text = whereItReads("task-0123abcd", "results");
    expect(text).toBe("It reads .skillforge/tasks/task-0123abcd/test-results.md in your project.");
    for (const name of ["01-requirements.md", "02-design.md", "03-tasks.md"]) expect(text).not.toContain(name);
    expect(whereItReads("<img src=x>", "results")).toContain("(task folder)");
  });

  it("does not put an odd folder name in a sentence", () => {
    expect(whereItReads("<img src=x>")).not.toContain("<img");
    expect(whereItReads("<img src=x>")).toContain("(task folder)");
  });
});
