import type { TaskTraceView, TraceMode, TraceOutcome, TraceRow, TraceTest } from "./types";

// Slice BF: the page that shows whether the task files an agent wrote line up (the requirement-to-test chain, Task Conductor step C4). Slice BL: the same section checks a small fix's
// `test-results.md` (the results check of slice BK), chosen by the plan's tier and said by the answer's own `mode`.
// Every sentence here is chosen by CODE from the checker's outcome code. What an agent wrote reaches the page only as the strict tokens the checker kept (an id, a task number, a plain file name,
// a test name) and is drawn as plain text. None of these sentences says the work is right, correct, safe, tested or done: the check is of REFERENCES.

/** The same limits as the command prints, so a long list is cut in the same place and says so. */
export const MAX_ROWS_SHOWN = 200;
export const MAX_ATTENTION_SHOWN = 30;

export const READS_ONLY = "Reads only: no model is asked, nothing is sent anywhere, and nothing is written, run or changed.";

export const SCOPE =
  "This checks that the files point at each other, not that the work is right: it cannot tell whether a design meets its requirement, whether a test really tests it, or whether a reported result was really run.";

const plural = (n: number, one: string, many: string): string => `${n} ${n === 1 ? one : many}`;

export const NOTHING_TO_TRACE = "This plan's tier has no requirements phase and no test phase, so its suite has nothing to trace.";

/**
 * Which check this plan's suite has, from the phases the server sent: the chain for a tier with a requirements phase (a feature), the results check for one with only a test phase (a small fix),
 * nothing for the rest. The same rule as `process.trace_mode` on the server, which stays the gate and refuses in the same words.
 */
export function traceMode(phases: { id: string }[]): TraceMode | null {
  if (phases.some((p) => p.id === "requirements")) return "chain";
  return phases.some((p) => p.id === "test") ? "results" : null;
}

export const SCOPE_RESULTS =
  "This checks that the tests the file lists exist and have one result each, not that the fix is right: it cannot tell whether they are the right tests, whether they failed before the fix, or whether a reported result was really run.";

/** The scope sentence of a mode: always on the page, because a green word alone would say more than the check knows. */
export const scopeText = (mode: TraceMode): string => (mode === "results" ? SCOPE_RESULTS : SCOPE);

export interface ModeText {
  heading: string;
  /** The section's accessible name. */
  region: string;
  intro: string;
  /** The command that gives the same answer. */
  command: string;
  label: string;
  button: string;
}

const MODE_TEXT: Record<TraceMode, ModeText> = {
  chain: {
    heading: "12. Do the task files line up?",
    region: "The task files",
    intro:
      "An agent that follows the suite writes four files in your project, in a folder named after this approved plan: the requirements, the design, the tasks and the test results. This looks at them and says whether each requirement points at a design, a task, a test and a result.",
    command: "skillforge trace",
    label: "Project folder that holds the task files",
    button: "Check the task files",
  },
  results: {
    heading: "12. Do the test results line up?",
    region: "The test results",
    intro:
      "An agent that follows the suite of a small fix writes one file in your project, in a folder named after this approved plan: test-results.md. This looks at it and says whether at least one test is listed, whether each listed test exists in the project and whether each has one reported result.",
    command: "skillforge trace --results",
    label: "Project folder that holds the test results",
    button: "Check the test results",
  },
};

export const modeText = (mode: TraceMode): ModeText => MODE_TEXT[mode];

// A complete answer can stand beside a failed test (the checker counts it as reported, not as a gap), so the line says so: a green word alone would hide it.
const reportedFailed = (attention: unknown[] | undefined): string => {
  const reported = attention?.length ?? 0;
  return reported === 0 ? "" : ` But ${plural(reported, "test was", "tests were")} reported failed or not run: see below.`;
};

const partialLine = (notes: string[]): string =>
  notes.length === 0 ? "No gap in the checks that ran, but not every check ran: see below." : `No gap in the checks that ran, but ${plural(notes.length, "check", "checks")} did not run: see below.`;

function resultsHeadline(view: Pick<TaskTraceView, "outcome" | "notes"> & { attention?: unknown[] }): string {
  switch (view.outcome) {
    case "complete":
      return `The results check is complete: at least one test is listed, each listed test is found in the project and has one reported result.${reportedFailed(view.attention)}`;
    case "partial":
      return partialLine(view.notes);
    case "gaps":
      return "The results have gaps: see the problems below.";
    case "not_started":
      return "There is nothing to check: no test-results.md was found in that folder. Either the agent has not written it yet, or this is not the folder it worked in.";
    case "unreadable":
      return "The file of test results could not be read, so nothing could be checked.";
    default:
      return "The check gave an answer this page does not know, so it says nothing about the results.";
  }
}

/** The one line above the details. Only the outcome `complete` ever says complete; an answer this page does not know is never echoed and never called complete. Only the mode `results` is the results check: any other mode is a chain. */
export function headline(view: Pick<TaskTraceView, "outcome" | "rows" | "notes"> & { attention?: unknown[]; mode?: TraceMode }): string {
  if (view.mode === "results") return resultsHeadline(view);
  switch (view.outcome) {
    case "complete":
      return `The chain is complete: every requirement has a design, a task, a test found in the project and a reported result.${reportedFailed(view.attention)}`;
    case "partial":
      return partialLine(view.notes);
    case "gaps": {
      const gaps = view.rows.filter((r) => !r.traced).length;
      return gaps === 0
        ? "The chain has gaps that are not tied to one requirement: see the problems below."
        : `The chain has gaps: ${gaps} of ${plural(view.rows.length, "requirement", "requirements")} ${gaps === 1 ? "has" : "have"} a gap.`;
    }
    case "not_started":
      return "There is nothing to trace: no task files were found in that folder. Either the agent has not written them yet, or this is not the folder it worked in.";
    case "unreadable":
      return "A task file could not be read, so nothing could be traced.";
    default:
      return "The check gave an answer this page does not know, so it says nothing about the chain.";
  }
}

const OUTCOME_LABEL: Record<TraceOutcome, string> = { complete: "Complete", partial: "Partial", gaps: "Gaps", not_started: "Not started", unreadable: "Unreadable" };

/** The word on the badge. An answer this page does not know is "Unknown": it is never echoed. */
export const outcomeLabel = (outcome: TraceOutcome): string => (Object.hasOwn(OUTCOME_LABEL, outcome) ? OUTCOME_LABEL[outcome] : "Unknown");

/** Green only for a complete chain in which no test was reported failed or not run (`reported` is how many were). An answer this page does not know is amber, never green. */
export function outcomeTone(outcome: TraceOutcome, reported = 0): "ok" | "warn" | "bad" | "neutral" {
  switch (outcome) {
    case "complete":
      return reported > 0 ? "warn" : "ok";
    case "gaps":
    case "unreadable":
      return "bad";
    case "not_started":
      return "neutral";
    default:
      return "warn";
  }
}

/** Why the button is off, or null. The server judges everything else about the folder; a link is turned away here because it has no task files and nothing would be downloaded for it. */
export function folderIssue(folder: string): string | null {
  const text = folder.trim();
  if (text === "") return "Give the project folder the task files are in.";
  if (/^(https?:\/\/|git@|www\.github\.com\/|github\.com\/)/i.test(text)) return "This reads a folder on this computer: a link has no task files to read. Give the folder the project is in.";
  return null;
}

/** The requirements with a gap first, the others after them in their own order; the list given is not changed. */
export function orderRows(rows: TraceRow[]): TraceRow[] {
  return [...rows.filter((r) => !r.traced), ...rows.filter((r) => r.traced)];
}

/** What to draw: the gaps first, cut at the limit, and how many are left out, so a long list never hides a gap. */
export function shown(rows: TraceRow[]): { rows: TraceRow[]; hidden: number } {
  return { rows: orderRows(rows).slice(0, MAX_ROWS_SHOWN), hidden: Math.max(0, rows.length - MAX_ROWS_SHOWN) };
}

export function rowLine(row: TraceRow): string {
  const left = row.tests_left_out ?? 0;
  const found = row.tests.length > 0 && row.tests.every((t) => t.found === null) ? "found not checked" : `found ${row.tests.filter((t) => t.found === true).length}`;
  const reported = row.tests.filter((t) => t.status !== "").length;
  return `${plural(row.criteria, "criterion", "criteria")}, ${plural(row.design_files.length, "design file", "design files")}, tasks ${row.tasks.join(", ") || "none"}, ${plural(row.tests.length + left, "test", "tests")} (${found}, reported ${reported}${left > 0 ? ` among the ${row.tests.length} listed` : ""})`;
}

export function testLine(test: TraceTest): string {
  const found = test.found === true ? "found in the project" : test.found === false ? "not found in the project" : "not looked up";
  const said = test.status === "" ? "no result reported" : test.status === "conflicting" ? "reported conflicting results" : `reported ${test.status}`;
  return `${test.ref}: ${found}, ${said}`;
}

/** What the result lines reported. In the results check every listed test has a result line, so there is no "no result" bucket: what `unreported` holds there is a test with two different results, and it is said only when there is one. */
export function countsLine(c: TaskTraceView["counts"], mode: TraceMode = "chain"): string {
  const reported = `Tests reported: passed ${c.passed}, failed ${c.failed}, not run ${c["not run"]}`;
  if (mode === "results") return `${reported}${c.unreported > 0 ? `, conflicting ${c.unreported}` : ""}.`;
  return `${reported}, no result ${c.unreported}.`;
}

export const attentionLine = (a: { ref: string; status: string }): string => `${a.ref} (${a.status})`;

/** A list that is cut says how much was left out (the command does the same), so a short list is never taken for the whole. */
export const moreRowsNote = (hidden: number): string | null => (hidden > 0 ? `${hidden} more ${hidden === 1 ? "requirement is" : "requirements are"} not shown.` : null);

/** The checker lists at most 50 tests of one requirement (all are still checked and counted); this says how many the list leaves out. */
export const moreTestsNote = (left: number | undefined): string | null =>
  left !== undefined && left > 0 ? `${left} more ${left === 1 ? "test of this requirement is" : "tests of this requirement are"} not listed.` : null;

/** The tests of the results check with a problem (not found in the project, or two different results) first, the others after them in their own order; the list given is not changed. A test that was not looked up is not a problem here: the notes say that check did not run. */
export function orderTests(tests: TraceTest[]): TraceTest[] {
  const problem = (t: TraceTest): boolean => t.found === false || t.status === "conflicting";
  return [...tests.filter(problem), ...tests.filter((t) => !problem(t))];
}

/** The checker lists at most 200 tests of the results file (all are still checked and counted); this says how many the list leaves out. */
export const moreListedTestsNote = (left: number | undefined): string | null => (left !== undefined && left > 0 ? `${left} more ${left === 1 ? "test is" : "tests are"} not listed.` : null);

export const moreAttentionNote = (hidden: number): string | null =>
  hidden > 0 ? `${hidden} more ${hidden === 1 ? "test reported failed or not run is" : "tests reported failed or not run are"} not shown.` : null;

/** What did not run: the checker's own notes, and a line for each part that was not given to it. Only a real `true` counts as given, so a check that did not run is never silent. */
export function notRunLines(view: Pick<TaskTraceView, "notes"> & { mode?: TraceMode; checked?: Partial<TaskTraceView["checked"]> }): string[] {
  const lines = [...view.notes];
  // The results check compares no file with the allowed list (its own last line says so), so a missing flag for it is not a check that did not run.
  if (view.mode !== "results" && view.checked?.allowed_files !== true) lines.push("The plan's allowed files were not given to the check, so design files were not compared with them.");
  if (view.checked?.repository !== true) lines.push("The project was not given as the repository, so the named tests were not looked up in it.");
  return lines;
}

/** A result is for the folder that was checked; when the box holds another now, say so. */
export function staleNote(checkedFor: string | null, now: string): string | null {
  if (checkedFor === null || checkedFor === now.trim()) return null;
  return "The result below is for the folder you checked before. Check again to see this one.";
}

/** The task folder's name, only in the shape the plan makes (`task-` and eight lower-case hex digits), the same rule the checker uses; anything else is not put in a sentence. */
export const taskFolder = (name: string): string => (/^task-[0-9a-f]{8}$/.test(name) ? name : "(task folder)");

export const whereItReads = (suite: string, mode: TraceMode = "chain"): string =>
  mode === "results"
    ? `It reads .skillforge/tasks/${taskFolder(suite)}/test-results.md in your project.`
    : `It reads .skillforge/tasks/${taskFolder(suite)}/ in your project: 01-requirements.md, 02-design.md, 03-tasks.md and test-results.md.`;
