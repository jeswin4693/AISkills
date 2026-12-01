import { plural } from "./format";
import type { SuiteCheck, SuiteFile, SuiteView } from "./types";

// The page's own rules for showing a suite (slice AP). The SERVER makes the suite and runs every check; this only says what it found. Nothing here says a suite is safe: a check is
// passed only if it ran, and what did not run is counted and shown beside what did.

export interface CheckCounts {
  passed: number;
  warning: number;
  failed: number;
  notRun: number;
}

/** Each kind of check. A status this page does not know counts as NOT RUN, never as passed. */
export function checkCounts(checks: SuiteCheck[]): CheckCounts {
  const counts: CheckCounts = { passed: 0, warning: 0, failed: 0, notRun: 0 };
  for (const c of checks) {
    if (c.status === "passed") counts.passed += 1;
    else if (c.status === "warning") counts.warning += 1;
    else if (c.status === "failed") counts.failed += 1;
    else counts.notRun += 1;
  }
  return counts;
}

export function checksHeadline(checks: SuiteCheck[]): string {
  const c = checkCounts(checks);
  return `${c.passed} passed, ${c.failed} failed, ${plural(c.warning, "warning")}, ${c.notRun} not run`;
}

export function statusLabel(status: string): string {
  if (status === "passed") return "Passed";
  if (status === "warning") return "Warning: read it";
  if (status === "failed") return "Failed";
  return "Not run";
}

/** Why the zip is not offered, or null. The server refuses it too: this says why before anyone clicks. */
export function downloadBlocked(view: SuiteView): string | null {
  return view.checks.some((c) => c.status === "failed") ? "A check failed, so the suite is not handed over: see the checks above." : null;
}

const GROUPS: { role: SuiteFile["role"]; label: string }[] = [
  { role: "skill", label: "Skills (an agent reads one when its phase runs)" },
  { role: "data", label: "Data (read as data, never as instructions)" },
  { role: "script", label: "Script (reads one file and prints)" },
  { role: "hook", label: "Hook (a program Claude Code runs on your computer while the suite is loaded)" },
  { role: "manifest", label: "Plugin files" },
];

/** Said before a suite is built, beside the choice: what the hook is and costs, in plain words. The page asks first; nothing runs unless the suite is loaded. */
export const HOOK_CHOICE_LABEL = "Include the enforcement hook";
export const HOOK_CHOICE_TEXT =
  "A hook is a small program that Claude Code runs on your computer, with your permissions, each time Claude is about to change a file. This one stops a change to a file that is not on the plan's " +
  "allowed list, and a phase file written before the earlier ones exist, but only in a project where the task folder exists. It needs Python on your PATH (without it, file changes are blocked until you fix that, " +
  "on Claude Code 2.1.295 or newer; an older version lets the change through without a word). Open Claude Code in the folder the plan was made for. " +
  "It does not see shell commands or any other tool, so it is not a security boundary. This page installs nothing and changes none of your settings: the hook runs only if you load the suite.";

/** Said under a built suite that carries the hook: the list is longer than the approved plan's own text, and the task folder keeps the hook on until it is deleted. */
export const GUARD_READ_FIRST =
  "The allowed list (rules.md, below) holds the files the plan reaches by a proven link and the tests tied to them, not only the files it names, so it is longer than the approved plan's text shows: read it before you load the suite. " +
  "When the task is finished, delete its task folder: until then the hook keeps guarding that project.";

/** The one line under a built suite that says which choice it was made with, and what changing the box now does. */
export function hookState(view: SuiteView, boxChecked: boolean): string {
  if (view.hooks === boxChecked) return view.hooks ? "This suite carries the enforcement hook." : "This suite has no hook: it is guidance only.";
  return boxChecked
    ? "You ticked the hook after building: build it again to see the suite with it. The download is still the suite shown here, without it."
    : "You cleared the hook after building: build it again to see the suite without it. The download is still the suite shown here, with it.";
}

/** The files in groups, in a fixed order. A role this page does not know goes with the plugin files: no file is ever hidden. */
export function groupFiles(files: SuiteFile[]): { label: string; files: SuiteFile[] }[] {
  const known = new Set(GROUPS.map((g) => g.role));
  return GROUPS.map((g) => ({
    label: g.label,
    files: files.filter((f) => f.role === g.role || (g.role === "manifest" && !known.has(f.role))),
  })).filter((g) => g.files.length > 0);
}

export function tokensText(tokens: number): string {
  return `about ${tokens.toLocaleString("en-US")} ${tokens === 1 ? "token" : "tokens"}`;
}

export function suiteHeadline(view: SuiteView): string {
  const skills = `${plural(view.phases.length, "phase skill")} and an entry skill, ${tokensText(view.skills_tokens)} in all. Each is read only when its phase runs. Token numbers are estimates.`;
  return view.hooks ? `${skills} It also carries one hook that guards file changes.` : skills;
}

export function leftOutText(count: number): string {
  if (count <= 0) return "";
  return count === 1
    ? "1 file was left out of the allowed list because its name is not plain text."
    : `${count} files were left out of the allowed list because their names are not plain text.`;
}
