import { formatWhen, plural } from "./format";
import type {
  TaskCheck, TaskCheckInstall, TaskCheckItemStatus, TaskCheckNotOffered, TaskCheckOffer, TaskCheckOutcome, TaskCheckPreview, TaskCheckResult, TaskCheckSelection, TaskCheckStartBody, TaskCheckStatus,
  TaskCheckSuiteRun, TaskRun,
} from "./types";

// The page's own rules for a check of a run's proposed change (slice AU, docs/check-the-change.md) and for installing the project's packages first (slice AV, docs/install-packages.md). The SERVER
// makes the copy, runs the checks in the sandbox and writes the headline from a code; this only says what it found and which buttons make sense. Nothing here says a change works, is safe or is
// right, and nothing says an install is safe: a check finds the problems it can see. The component only draws; every rule it follows (what may be started, what is sent) is a function here.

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

const SANDBOX_CUT = "The sandbox keeps only the first part of what a tool prints, and this tool printed more, so the last part of its output is missing here.";

/**
 * Whether what a tool printed was cut, in words. There are two cuts, in this order (slice BB task 5 and slice BD):
 *
 * 1. **The sandbox's** keeps only the START of what a command printed. The server says so on the item (`sandboxCut`, from `output_cut`); the page believes only a real `true`, so a report saved before
 *    the flag existed (no key) and any value that merely looks true say nothing of it.
 * 2. **The page's** keeps only the END of what is left, with "..." in front (`check_parse.clean_output`: "..." and exactly `limit` characters, the limit the preview states). Only that exact shape is
 *    called cut: a project's own leading dots, or a length that is right without them, are not, and an unknown limit says nothing, so the page never claims a cut it cannot show.
 *
 * When both happened, "the last 4,000 characters" would pass the end of the KEPT part off as the end of the output, so the two are said together, in the order they happened.
 */
export function outputCutNote(output: string, limit: number | undefined, sandboxCut?: boolean): string | null {
  const shown = limit && output.startsWith("...") && output.length === limit + 3 ? limit.toLocaleString("en-US") : null;
  if (sandboxCut === true) return shown ? `${SANDBOX_CUT} Of the part that was kept, only the last ${shown} characters are shown.` : SANDBOX_CUT;
  return shown ? `Only the last ${shown} characters are shown: whatever the tool printed before that was cut off.` : null;
}

/** Why a check cannot be made yet, or null. The server checks all of this again: this says why before anyone clicks. */
export function canCheck(run: Pick<TaskRun, "status" | "proposed">): string | null {
  if (run.status === "working") return "This run is still going. Wait for it to pause or end, then check its change.";
  if (run.proposed === 0) return "This run proposed no edit, so there is nothing to check.";
  return null;
}

/** What the page says when the server's own words are missing from a stopped check (it always sends them): the same sentence the server writes. */
export const STOPPED_SENTENCE = "You stopped this check before it finished. Nothing it found is shown, because part of a check is not a check.";

/** Polling while the check works (a copy is being made, or the sandbox is running tests). A finished, failed or stopped check is final. */
export const pollAfterCheck = (status: TaskCheckStatus): number | null => (status === "working" ? 1500 : null);

const TEST_LABELS: Record<string, string> = {
  none: "Do not run tests",
  "python-unittest": "Python unittest (python -m unittest discover)",
  "python-pytest": "Python pytest (python -m pytest)",
  "node-test": "Node's test runner (node --test)",
  "node-jest": "jest (jest --ci --json)",
  "node-vitest": "vitest (vitest run --reporter=json)",
};

/** A test command in words. One this page has not heard of is shown as it came: never hidden. */
export const testsLabel = (id: string): string => TEST_LABELS[id] ?? id;

const SHORT_LABELS: Record<string, string> = { "python-unittest": "Python unittest", "python-pytest": "Python pytest", "node-test": "Node test", "node-jest": "jest", "node-vitest": "vitest" };

/** The commands that run a package the PROJECT must list itself, and the package: the install has to be ticked for each of them (the server checks the list and says if it is not there). */
const PACKAGE_NEEDED: Record<string, string> = { "python-pytest": "pytest", "node-jest": "jest", "node-vitest": "vitest" };
const shortName = (id: string): string => SHORT_LABELS[id] ?? id;

// ---- a choice is an offer: where the tests start and which command runs them -------------------------------------------------------------------

/** The choice that means "run no tests". Every other choice is an offer's key. */
export const NONE = "none";
const ROOT = "(project root)";

/** What tells two offers apart: the command and the folder, and nothing else (the label is words for people). A folder name never holds `|`. */
export const offerKey = (o: { id: string; folder: string }): string => `${o.id}|${o.folder}`;

/** An offer in words: "backend: Python pytest", "(project root): Python unittest". */
export const offerLabel = (o: { id: string; folder: string }): string => `${o.folder === "" ? ROOT : o.folder}: ${shortName(o.id)}`;

/** An offer the project does not get, with its reason, as one line of plain text. */
export const notOfferedLine = (o: TaskCheckNotOffered): string => `${offerLabel(o)}: ${o.reason}`;

/** What is chosen when the page opens: the first offer the project has, else no tests. */
export const defaultChoice = (preview: Pick<TaskCheckPreview, "tests">): string => (preview.tests[0] ? offerKey(preview.tests[0]) : NONE);

/** The offer a choice names, or null for "do not run tests" and for a choice the project did not offer. */
export const offerOf = (preview: Pick<TaskCheckPreview, "tests">, choice: string): TaskCheckOffer | null => preview.tests.find((o) => offerKey(o) === choice) ?? null;

/** What the check was asked for, in words: the command, where the tests start, whether the project's packages were installed first and, when chosen, that only some of the tests were asked for. */
export function requestLine(tests: string, request: { folder: string; install: boolean; scope?: "changed" }): string {
  if (tests === NONE) return testsLabel(NONE);
  const where = request.folder === "" ? "the project root" : request.folder;
  const only = request.scope === "changed" ? ", only the tests named for the changed files" : "";
  return `${shortName(tests)} in ${where}${request.install ? ", with the project's packages installed" : ""}${only}`;
}

// ---- which tests: all of them, or only the ones named for the changed files (slice CB, docs/check-this-repo.md) ---------------------------------------

export type TaskCheckScope = "all" | "changed";

/** The two choices in words. "Named for" is the honest part: the server picks test files by their NAMES, so these words never say the tests cover the change. */
export const SCOPE_LABEL: Record<TaskCheckScope, string> = {
  all: "All the tests in this folder",
  changed: "Only the tests named for the changed files",
};

const BY_NAME = "The match is by file name only, so nothing here says the tests chosen cover the change.";

/**
 * Which test files "only the tests named for the changed files" would run (or ran), in words. The sentences are about names and counts and nothing else: the page never says these tests cover the
 * change, and says so each time. A project the server could not name any test file for gets the plain statement that no test would run.
 */
export function selectionSentence(selection: TaskCheckSelection): string {
  const parts: string[] = [];
  const pulled = selection.pulled ?? 0; // `ran` counts them; the names do not
  const asked = selection.ran - pulled;
  if (asked > 0) {
    const more = asked > selection.named.length ? ` and ${asked - selection.named.length} more` : "";
    parts.push(`${asked} of the ${selection.of} test files ${asked === 1 ? "is" : "are"} named for the changed files: ${selection.named.join(", ")}${more}.`);
  } else if (selection.new > 0) {
    parts.push("The only test files named for the changed files are new ones the change makes, so no test would run before the change and nothing can be compared.");
  } else {
    parts.push("No test file is named for the changed files, so no test would run.");
  }
  if (pulled > 0) parts.push(`${plural(pulled, "more test file")} would run too, because vitest reads a name as part of a longer path.`);
  if (selection.new > 0 && asked > 0) parts.push(`${plural(selection.new, "test file")} the change makes will run after it only.`);
  if (selection.unnamed.length > 0) parts.push(`No test is named for: ${selection.unnamed.join(", ")}.`);
  if (selection.outside > 0) {
    const one = selection.outside === 1;
    parts.push(`${plural(selection.outside, "changed file")} ${one ? "is" : "are"} outside this folder, so no test is chosen for ${one ? "it" : "them"}.`);
  }
  if (selection.cut > 0) parts.push(`${plural(selection.cut, "more test file")} named for the changed files ${selection.cut === 1 ? "is" : "are"} left out because there are too many to run in one check.`);
  if (selection.unplain > 0) {
    const one = selection.unplain === 1;
    parts.push(`${plural(selection.unplain, "test file")} named for the changed files ${one ? "has a name" : "have names"} the check does not pass on to the test runner (an unusual character), so ${one ? "it is" : "they are"} not run.`);
  }
  parts.push(BY_NAME);
  return parts.join(" ");
}

/**
 * Which test files a finished check ran, as one line, or "" for a check that ran every test (or one saved before slice CB) and for a selection that named no test file. "Run" is said only when the
 * tests were run before AND after the change: the server stores which files were asked for before it installs anything, so a check that stopped at the install, or had no box, has a selection and
 * no run (the independent review of slice CB). Then the line says "asked for" and that the tests were not run both times.
 */
export function ranFilesLine(tests: Partial<Pick<TaskCheckResult["tests"], "selection" | "before" | "after">>): string {
  const s = tests.selection;
  if (!s || s.named.length === 0) return "";
  const done = Boolean(tests.before && tests.after);
  const pulled = s.pulled ?? 0;
  const asked = s.ran - pulled;
  const more = asked > s.named.length ? ` and ${asked - s.named.length} more` : "";
  const after = s.new > 0 ? `; ${plural(s.new, "test file")} the change makes ${done ? "ran" : "would run"} after it only` : "";
  const too = pulled > 0 ? `; ${plural(pulled, "more test file")} ${done ? "ran" : "would run"} too, because vitest reads a name as part of a longer path` : "";
  const head = done
    ? `Test files run, the ones named for the changed files (${s.ran} of ${s.of})`
    : `Test files asked for, the ones named for the changed files (${s.ran} of ${s.of}), but the tests were not run both before and after the change`;
  return `${head}: ${s.named.join(", ")}${more}${after}${too}`;
}

// ---- when a check may be started, and what it sends --------------------------------------------------------------------------------------------

const OK = { ok: true, why: "" } as const;
const no = (why: string) => ({ ok: false, why });

/**
 * Whether the chosen offer may be started with these two ticks, and if not, why in words (every reason is different, so a person can tell what to do). The server refuses all of this again; this says
 * so before anyone clicks. The consent rule: an install that would use the network (`needs_network`) waits for the tick that confirms the names and versions are sent; a saved copy sends nothing and
 * needs none; a list the readers refused is never installed; pytest, jest and vitest have to be among the project's packages, so each needs the install.
 */
export function canStart(preview: Pick<TaskCheckPreview, "tests" | "copy">, choice: string, install: boolean, confirmed: boolean, scope: TaskCheckScope = "all"): { ok: boolean; why: string } {
  if (preview.copy.refused) return no(preview.copy.refused);
  if (choice === NONE) return OK;
  const offer = offerOf(preview, choice);
  if (!offer) return no("That is not a test command this project offers. Choose one from the list.");
  if (scope === "changed" && !offer.selection) return no(`${shortName(offer.id)} is not given file names by this check, so the check cannot run only some of its tests. Choose "${SCOPE_LABEL.all}".`);
  const needed = PACKAGE_NEEDED[offer.id];
  if (!install) return needed ? no(`${needed} has to be one of the project's packages, so tick \"Install the project's packages first\" to run it.`) : OK;
  if (offer.install.refused.length > 0) return no("The project's packages cannot be installed (see why above). Clear \"Install the project's packages first\" to run the tests without them.");
  if (offer.install.needs_network && !confirmed) {
    return no("Installing would send the names and versions of the packages to the registry. Tick the box that confirms it, or clear \"Install the project's packages first\".");
  }
  return OK;
}

/**
 * Exactly what starting sends. The confirmation travels only with an install that would use the network, so a tick left behind (for another offer, or after the install was cleared) is never
 * consent, and a saved copy is run with the network off on the server. "Do not run tests" sends no folder and no install.
 */
export function startBody(preview: Pick<TaskCheckPreview, "tests">, choice: string, install: boolean, confirmed: boolean, scope: TaskCheckScope = "all"): TaskCheckStartBody {
  const offer = choice === NONE ? null : offerOf(preview, choice);
  if (!offer) return { tests: "none", folder: "", install: false, confirm_packages_sent: false };
  const body: TaskCheckStartBody = { tests: offer.id, folder: offer.folder, install, confirm_packages_sent: install && offer.install.needs_network && confirmed };
  // The scope is sent only when it is "changed" AND this offer can be given file names: a choice left behind for another offer is never sent, and "all" is what a request without it already means.
  if (scope === "changed" && offer.selection) body.scope = "changed";
  return body;
}

/** The day a saved copy was made, as the server wrote it (so it reads the same in every time zone). Anything that is not a date is shown as it came, as text. */
const savedDay = (iso: string): string => /^\d{4}-\d{2}-\d{2}/.exec(iso)?.[0] ?? iso;

/** The name of the Yarn or pnpm lockfile among the files read (by its file name, wherever the project keeps it), or undefined for an npm project. */
const convertedLock = (files: string[]): string | undefined => files.map((file) => file.split("/").pop()).find((name) => name === "yarn.lock" || name === "pnpm-lock.yaml");

/** The package manager the project uses, told by the lockfile among the files read (slice BR): "Yarn" or "pnpm" when their own lockfile is there, else "npm" (its own lockfile, or none was read). */
const managerName = (files: string[]): string => {
  const lock = convertedLock(files);
  return lock === "yarn.lock" ? "Yarn" : lock === "pnpm-lock.yaml" ? "pnpm" : "npm";
};

/**
 * A Yarn or pnpm lockfile is read by this program and written again as an npm one, so `npm ci --ignore-scripts` is the only thing that installs (slice BP, docs/yarn-pnpm.md). Said when one of the files
 * read is such a lockfile. Yarn's file cannot say which packages have an install script or which systems a package is for, so a Yarn project can get more packages than npm would install; pnpm's can.
 */
function convertedNote(files: string[]): string {
  const lock = convertedLock(files);
  if (lock === "yarn.lock") {
    return " The Yarn lockfile is turned into an npm one before installing. Yarn's file does not say which packages have an install script or which systems a package is for, so install scripts are not counted, and the packages for other systems are downloaded and then left out of the saved copy.";
  }
  return lock === "pnpm-lock.yaml" ? " The pnpm lockfile is turned into an npm one before installing." : "";
}

/** What an install of this list would do, in words. The reasons a list was refused are NOT in it: the page lists each one, as plain text. Nothing here calls an install safe. */
export function installSentence(install: TaskCheckInstall): string {
  if (install.refused.length > 0) return "The project's packages cannot be installed (the reasons are below), so tests that need them cannot run.";
  const listed = `${plural(install.packages, "package")} listed in ${install.files.join(", ")}`;
  const how =
    install.kind === "node"
      ? "installed with npm's install scripts switched off, so no package's script runs"
      : "installed as prebuilt wheels only, so no package's setup code runs";
  const scripts =
    install.install_scripts > 0
      ? ` ${install.install_scripts === 1 ? "1 package has" : `${install.install_scripts} packages have`} an install script that will not be run, so a package that needs one may not work.`
      : "";
  // Workspaces (npm: slice BQ, docs/npm-workspaces.md; Yarn and pnpm: slice BR, docs/yarn-pnpm-workspaces.md): one install for the project and every workspace package, and the box is given the workspace packages
  // themselves from the copy. Whose workspaces they are is told by the lockfile, because the three tools keep the list of folders in different files.
  const workspaces =
    install.workspaces > 0
      ? ` The project uses ${managerName(install.files)} workspaces (${plural(install.workspaces, "workspace package")}): the packages of the project and of every workspace package are installed together, and the tests are given the workspace packages themselves from the copy, so a proposed change to one is seen by the others.`
      : "";
  const where = install.cached
    ? ` A saved copy from ${savedDay(install.cached.installed_at)} is used, so nothing is sent.`
    : " Nothing is saved yet, so installing takes a few minutes and uses the network.";
  const floating = install.floating ? " The list does not fix every version, so a saved copy is replaced after 7 days." : "";
  // A pyproject.toml lists the project's packages, but the project itself (its own code, which a src/ layout needs on the path) is never installed: that would run its build code.
  const itself = install.files.some((file) => /(^|\/)pyproject\.toml$/.test(file)) ? " The project itself is not installed, only the packages it lists." : "";
  const leftOut = install.not_read.length > 0 ? ` Left out of the install: ${install.not_read.join(", ")}.` : "";
  return `${listed}, ${how}.${scripts}${workspaces}${where}${floating}${itself}${leftOut}${convertedNote(install.files)}`;
}

/** What the page says while a check works: an install comes first and can take minutes, which a plain check never does. */
export const workingSentence = (check: Pick<TaskCheck, "request">): string =>
  check.request.install
    ? "Installing packages first (this can take a few minutes), then the checks run in the sandbox. This page updates by itself."
    : "Checking: a copy is being made and the checks are running in the sandbox. This page updates by itself.";

const NUMBER_WORDS: Record<number, string> = { 4: "four", 5: "five" };
const countWord = (count: number): string => NUMBER_WORDS[count] ?? String(count);

/** The heading of the list of checks that ran: four, or five when the project's packages were installed first. */
export const checksLabel = (count: number): string => `The ${countWord(count)} checks`;

/** What is said when nothing was left unrun. */
export const allRanSentence = (count: number): string => `Each of the ${countWord(count)} checks ran.`;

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
    `Tests stop after ${n(l.tests_timeout_s)} seconds and may use ${l.tests_memory} of memory. Installing the project's packages stops after ${n(l.install_timeout_s)} seconds. ` +
    `At most ${n(l.output_chars)} characters of what a tool printed are kept. A project may hold at most ${n(l.copy_max_files)} files and ${size(l.copy_max_bytes)} in the copy.`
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
export function checkLine(c: Pick<TaskCheck, "created_at" | "status" | "outcome" | "tests_choice" | "request">): string {
  const when = formatWhen(c.created_at);
  if (c.status === "working") return `${when} · Checking…`;
  if (c.status === "stopped") return `${when} · You stopped this check`;
  if (c.status === "failed" || c.outcome === "") return `${when} · The check did not finish`;
  return `${when} · ${OUTCOME_LABEL[c.outcome]} · ${requestLine(c.tests_choice, c.request)}`;
}
