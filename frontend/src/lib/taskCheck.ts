import { formatWhen, plural } from "./format";
import type { TaskCheck, TaskCheckItemStatus, TaskCheckOutcome, TaskCheckPreview, TaskCheckStatus, TaskCheckSuiteRun, TaskCheckTests, TaskRun } from "./types";

// The page's own rules for a check of a run's proposed change (slice AU, docs/check-the-change.md). The SERVER makes the copy, runs the four checks in the sandbox and writes the headline from a
// code; this only says what it found and which buttons make sense. Nothing here says a change works, is safe or is right: a check finds the problems it can see.

export const LIMITS_SENTENCE =
  "A check finds the problems it can see. That none was found is evidence, not proof: a change can pass every check and still be wrong.";

/** One short title for each outcome. None of them says the change is fine: the best one says that no problem was found. */
export const OUTCOME_LABEL: Record<TaskCheckOutcome, string> = {
  stale: "Not checked: the files changed",
  patch_fails: "The patch does not apply",
  syntax_errors: "A changed file does not compile",
  tests_regressed: "Tests that passed now fail",
  nothing_found: "No problem found",
  not_run: "Nothing could run",
};

export type Tone = "ok" | "warn" | "bad" | "muted";

/** The colour of an outcome. `nothing_found` is green but its words never say "safe"; `not_run` is grey because nothing is known. */
export function outcomeTone(outcome: TaskCheckOutcome): Tone {
  switch (outcome) {
    case "nothing_found":
      return "ok";
    case "not_run":
      return "muted";
    case "stale":
      return "warn";
    default:
      return "bad";
  }
}

export const checkStatusLabel = (status: TaskCheckItemStatus): string => (status === "passed" ? "Passed" : status === "failed" ? "Failed" : "Could not run");

/** "Could not run" is neither a pass nor a failure: it is grey, so a check that never ran is never mistaken for one that passed. */
export const statusTone = (status: TaskCheckItemStatus): "ok" | "bad" | "muted" => (status === "passed" ? "ok" : status === "failed" ? "bad" : "muted");

/** Why a check cannot be made yet, or null. The server checks all of this again: this says why before anyone clicks. */
export function canCheck(run: Pick<TaskRun, "status" | "proposed">): string | null {
  if (run.status === "working") return "This run is still going. Wait for it to pause or end, then check its change.";
  if (run.proposed === 0) return "This run proposed no edit, so there is nothing to check.";
  return null;
}

/** Polling while the check works (a copy is being made, or the sandbox is running tests). A finished or failed check is final. */
export const pollAfterCheck = (status: TaskCheckStatus): number | null => (status === "working" ? 1500 : null);

const TEST_LABELS: Record<string, string> = {
  none: "Do not run tests",
  "python-unittest": "Python unittest (python -m unittest discover)",
  "node-test": "Node's test runner (node --test)",
};

/** A test command in words. One this page has not heard of is shown as it came: never hidden. */
export const testsLabel = (id: string): string => TEST_LABELS[id] ?? id;

/** What is chosen when the page opens: the first command the project has tests for, else no tests. */
export const defaultTests = (preview: Pick<TaskCheckPreview, "tests">): TaskCheckTests => preview.tests[0]?.id ?? "none";

export const startBody = (tests: TaskCheckTests): { tests: TaskCheckTests } => ({ tests });

const n = (value: number): string => value.toLocaleString("en-US");

function size(bytes: number): string {
  if (bytes < 1024) return `${bytes} bytes`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${Number((bytes / (1024 * 1024)).toFixed(1))} MB`;
}

const LEFT_OUT: [string, (count: number) => string][] = [
  ["secret_name", (c) => `${plural(c, "file")} with a name that looks like a key or a secret`],
  ["dependency_folder", (c) => `${plural(c, "folder")} of the tool or of installed packages`],
  ["link", (c) => `${plural(c, "link or junction", "links or junctions")} (never followed)`],
  ["hard_link", (c) => `${plural(c, "file")} with a second name on disk`],
  ["too_large", (c) => `${plural(c, "file")} over the size limit`],
  ["unreadable", (c) => `${plural(c, "entry", "entries")} that could not be read`],
];

/** What the copy holds, and what was left out and why (a count of zero is not mentioned). */
export function copySentence(copy: { files: number; bytes: number; skipped: Record<string, number> }): string {
  const left = LEFT_OUT.filter(([key]) => (copy.skipped[key] ?? 0) > 0).map(([key, words]) => words(copy.skipped[key]));
  return `The copy holds ${plural(copy.files, "file")} (${size(copy.bytes)}).${left.length ? ` Left out: ${left.join("; ")}.` : " Nothing was left out."}`;
}

/** The bounds of a check, in one sentence: how long and how much memory the tests get, how much of a tool's text is kept, how large a project may be. */
export function limitsSentence(preview: Pick<TaskCheckPreview, "limits">): string {
  const l = preview.limits;
  return (
    `Tests stop after ${n(l.tests_timeout_s)} seconds and may use ${l.tests_memory} of memory. At most ${n(l.output_chars)} characters of what a tool printed are kept. ` +
    `A project may hold at most ${n(l.copy_max_files)} files and ${size(l.copy_max_bytes)} in the copy.`
  );
}

/** One run of the project's tests in words. A run whose output was not the test runner's own is never turned into a count it did not give. */
export function suiteLine(run: TaskCheckSuiteRun | null): string {
  if (!run) return "did not run";
  if (run.timed_out) return "ran out of time";
  if (!run.parsed) return `exit code ${run.exit_code ?? "unknown"} (the output could not be read as test results)`;
  return `${plural(run.ran, "test")} ran, ${run.failed.length} failed`;
}

/** An earlier check in the list: when, how it ended, and which tests were chosen. */
export function checkLine(c: Pick<TaskCheck, "created_at" | "status" | "outcome" | "tests_choice">): string {
  const when = formatWhen(c.created_at);
  if (c.status === "working") return `${when} · Checking…`;
  if (c.status === "failed" || c.outcome === "") return `${when} · The check did not finish`;
  return `${when} · ${OUTCOME_LABEL[c.outcome]} · ${testsLabel(c.tests_choice)}`;
}
