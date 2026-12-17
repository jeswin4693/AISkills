import { plural } from "./format";
import type { RiskInfo, SuiteCheck, SuiteFile, SuiteSaveResult, SuiteView } from "./types";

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
  "It does not see shell commands or any other tool, so it is not a security boundary. This page installs nothing and changes none of your settings: the hook runs only if you load the suite. " +
  "If the plan has phases you approve (a feature or a complex task), the suite also carries a second hook that records your approval of a phase when you type exactly approve <task> <phase>. " +
  "The first hook then also holds back the later phase files and the plan's allowed files until you have typed that approval. " +
  "The second hook reads every prompt you send while the suite is loaded, acts only on those exact words (a block an editor puts in front of your message, such as the open file, is ignored; any block with an <ide_...> tag at the very start is treated that way), and keeps nothing but the marker file it writes. That marker is a record, not a signature.";

/** Said under the second hook of a built suite (slice BN): what it does with a prompt, what it writes, and what it is not. The server's own summary is shown above it. */
export const RECORDER_NOTE =
  "It runs on the computer where you load the suite, with your permissions, on every prompt you send: it does nothing unless what you type is exactly the words in the table below for a phase you approve (a block an editor puts in front of your message, such as the open file, is ignored; any block with an <ide_...> tag at the very start is treated that way). " +
  "Then it writes one small file in the task folder (the phase, the fingerprint of the file you approved, the time). A command Claude runs in the shell can write the same file, so it is a record, not a signature. " +
  "It never blocks what you type.";

/** Said under a built suite that carries the hook: the list is longer than the approved plan's own text, and the task folder keeps the hook on until it is deleted. */
export const GUARD_READ_FIRST =
  "The allowed list (rules.md, below) holds the files the plan reaches by a proven link and the tests tied to them, not only the files it names, so it is longer than the approved plan's text shows: read it before you load the suite. " +
  "When the task is finished, delete its task folder: until then the hook keeps guarding that project.";

/** The one line under a built suite that says which choice it was made with, and what changing the box now does. */
export function hookState(view: SuiteView, boxChecked: boolean): string {
  if (view.hooks === boxChecked) {
    return view.hooks ? `This suite carries the enforcement ${view.recorder ? "hooks" : "hook"}.` : "This suite has no hook: it is guidance only.";
  }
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
  if (!view.hooks) return skills;
  return view.recorder
    ? `${skills} It also carries two hooks: one guards file changes and one records your approval of a phase.`
    : `${skills} It also carries one hook that guards file changes.`;
}

/** The words that approve one phase, as the server wrote them (it is the one place that makes them), or null for a phase nobody approves or a suite with no recorder. */
export function approvalWords(view: SuiteView, phaseId: string): string | null {
  const words = view.approval_words;
  return words && Object.prototype.hasOwnProperty.call(words, phaseId) ? words[phaseId] : null;
}

/** Whether the table of phases gets its "Words to type" column. */
export function hasApprovalWords(view: SuiteView): boolean {
  return Boolean(view.recorder) && Object.keys(view.approval_words ?? {}).length > 0;
}

export function leftOutText(count: number): string {
  if (count <= 0) return "";
  return count === 1
    ? "1 file was left out of the allowed list because its name is not plain text."
    : `${count} files were left out of the allowed list because their names are not plain text.`;
}

// ---- saving a suite to the plugin library (slice BH) ----
// The SERVER makes the suite again and imports it through the library's own checked import, so what is kept is what the zip holds. This only says what happened. Nothing here says a
// suite is safe: a saved suite has passed the library's checks, and a risk comparison between two versions is a comparison, not a verdict.

export const SAVE_BUTTON = "Save to the plugin library";

/** Said beside the button, before anybody presses it: what the suite holds, where the copy goes and who it can reach. */
export const SAVE_TEXT =
  "Keeps a copy of this suite in this app's plugin library, on this computer, so you can open it there, export it or install it from a folder later. The suite holds the text of your approved plan " +
  "(your request, your answers, the rules and the allowed files), and a library export hands that text on. No model is asked and nothing is sent anywhere; the files kept are the files the zip holds.";

/** Why a save is not offered, or null. The server refuses it too: this says why before anyone clicks. */
export function saveBlocked(view: SuiteView): string | null {
  return view.checks.some((c) => c.status === "failed") ? "A check failed, so the suite is not saved: see the checks above." : null;
}

export interface SavedMessage {
  tone: "ok" | "bad";
  title: string;
  notes: string[];
}

/** What the risk comparison with the earlier version found, in words that count changes and never call a suite safe. Null when nothing was compared. */
function riskNote(risk: RiskInfo | null, previous: string | null): string | null {
  if (!risk || !previous) return null;
  const riskier = risk.counts.riskier;
  const look = risk.counts.look;
  if (riskier > 0) {
    return riskier === 1
      ? `Compared with ${previous}, 1 change makes it riskier. Read it in the library before you load it.`
      : `Compared with ${previous}, ${riskier} changes make it riskier. Read them in the library before you load it.`;
  }
  if (look > 0) return `Compared with ${previous}, ${look === 1 ? "1 change needs" : `${look} changes need`} a look. Read ${look === 1 ? "it" : "them"} in the library.`;
  return `Compared with ${previous}, no change makes it riskier. This compares the two versions: it is not a check that the suite is harmless.`;
}

/** The sentence a save ends in. A refusal is bad and says nothing was saved; a repeat says nothing new was saved; a first version has nothing to compare with. */
export function savedMessage(r: SuiteSaveResult): SavedMessage {
  const name = r.name ?? r.suite;
  const tag = r.version?.tag ?? null;
  if (r.refused) return { tone: "bad", title: "Refused: nothing was saved.", notes: ["The library's own checks failed. They are listed below."] };
  if (!r.created) {
    return { tone: "ok", title: `Already in the library: '${name}' has these same files${tag ? ` as ${tag}` : ""}, so nothing new was saved.`, notes: [] };
  }
  const as = tag ? ` as ${tag}${r.previous ? `, the next version after ${r.previous},` : ""}` : "";
  const notes: string[] = [];
  if (r.previous && r.changes.length > 0) notes.push(`${plural(r.changes.length, "file")} changed since ${r.previous}.`);
  const risk = riskNote(r.risk, r.previous);
  if (risk) notes.push(risk);
  if (r.hooks) {
    notes.push(
      r.approvals
        ? "This version carries the enforcement hook and the approval recorder, which run on the computer where the suite is loaded."
        : "This version carries the enforcement hook, which runs on the computer where the suite is loaded.",
    );
  }
  return { tone: "ok", title: `Saved '${name}'${as} in the plugin library.`, notes };
}
