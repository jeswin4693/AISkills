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
  { role: "manifest", label: "Plugin files" },
];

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
  return `${plural(view.phases.length, "phase skill")} and an entry skill, ${tokensText(view.skills_tokens)} in all. Each is read only when its phase runs. Token numbers are estimates.`;
}

export function leftOutText(count: number): string {
  if (count <= 0) return "";
  return count === 1
    ? "1 file was left out of the allowed list because its name is not plain text."
    : `${count} files were left out of the allowed list because their names are not plain text.`;
}
