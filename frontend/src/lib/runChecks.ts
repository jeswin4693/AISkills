import { plural } from "./format";
import { NONE, canStart, requestLine, startBody as checkChoiceBody } from "./taskCheck";
import type { TaskRunCheckOptions, TaskRunCheckPlan, TaskRunCheckRecord, TaskRunStartChecks } from "./types";

// The page's own rules for a run whose model may ask for a check of its own change (slice AW, docs/check-loop.md). The SERVER decides everything that matters (it re-checks every rule below
// before a run is made, keeps the person's choice in the run's row, and gates every check the model asks for); this says why a button is off before anyone clicks, and what starting sends.
// The model never chooses a test command, a folder or an install: the person does, here. Nothing in this file says a change works, is safe, is right or was tested.

/** The one sentence the person ticks. It says both things the tick means: what leaves the computer, and that the model's own code runs before the person has read it. */
export const CHECKS_CONFIRM_LABEL =
  "I confirm that the end of my project's test output and the names of failing tests are sent to my model provider, and that the model's own code runs in the sandbox before I have read it.";

/**
 * Whether the run may be started with these choices, and if not, why in words (every reason is different, so a person can tell what to do). The consent rules for the tests and the install are
 * the manual check's own (`canStart` in taskCheck.ts: one set of rules, not two); this adds the two that belong to a model's checks: the sandbox must be ready, and the person must have ticked
 * that the output goes to the model and that its code runs unread. "Do not run tests" is allowed: the model's checks then only try the patch and compile the changed files.
 */
export function canStartChecks(options: TaskRunCheckOptions, choice: string, install: boolean, confirmPackages: boolean, confirmOutput: boolean): { ok: boolean; why: string } {
  if (!options.sandbox.available) return { ok: false, why: `Checks need the sandbox, and it is not ready: ${options.sandbox.reason}` };
  if (!confirmOutput) return { ok: false, why: "Tick the box that confirms what is sent to your model provider and that the model's code runs in the sandbox before you have read it." };
  // The manual check's rules, on the same offers. `copy` belongs to a made copy of the project, which does not exist yet: nothing is refused for it here.
  return canStart({ tests: options.tests, copy: { files: 0, bytes: 0, skipped: {}, refused: "" } }, choice, install, confirmPackages);
}

/**
 * Exactly what starting sends for checks. Every tick is a real boolean. The package tick travels only with an install that would use the network (the manual check's rule), and "Do not run
 * tests" sends no folder and no install. The output tick is what the person ticked, nothing more: the server refuses a start without it.
 */
export function startChecksBody(options: TaskRunCheckOptions, choice: string, install: boolean, confirmPackages: boolean, confirmOutput: boolean): TaskRunStartChecks {
  const picked = checkChoiceBody(options, choice, install, confirmPackages);
  return { ...picked, confirm_test_output_sent: confirmOutput === true };
}

/**
 * How many checks a run has made, against the most it may. `used` is what the server counts toward the limit: an ask that could not be made (no sandbox, no image) counts there and not in `made`,
 * so 2 made and 3 used leaves nothing to ask for. This only words the numbers it is given; it left out, `used` is `made`.
 */
export function checksCountLine(made: number, max: number, used: number = made): string {
  const spent = Math.max(used, made) >= max ? " No more can be asked for." : "";
  if (made <= 0) return `No check made yet (up to ${max}).${spent}`;
  return `${plural(made, "check")} made of up to ${max}.${spent}`;
}

/** What the model's checks run, in words: the command, where the tests start, and whether the project's packages are installed first. */
export function checkPlanLine(plan: TaskRunCheckPlan): string {
  if (plan.tests === NONE) return "No tests are run. The model's checks only try the patch and compile the changed files.";
  return requestLine(plan.tests, plan);
}

const NAME_MAX = 120; // as on the server: one test name is never shown longer than this

/**
 * A failing test's name as ONE quoted, escaped token of at most `NAME_MAX` characters. A name is the project's text: a unittest name is a dotted path, but a Node test may be titled with any
 * sentence, and bare inside a sentence the page wrote it would read as the page's own words. Inside quotes, with its own quotes and line breaks escaped, it cannot end the token.
 */
export function quotedName(name: string): string {
  return JSON.stringify(name.length > NAME_MAX ? `${name.slice(0, NAME_MAX).trimEnd()}…` : name);
}

/**
 * One check in words: the server's own verdict sentence, then the tests that newly fail by name, or, when only exit codes could be compared, that the names could not be compared (so the
 * stop rule "the same test failed twice" could not be decided for this check). Every string is the server's, or a test's name from the project: shown as plain text only.
 */
export function recordLine(r: TaskRunCheckRecord): string {
  const parts = [r.headline];
  if (r.newly_failing.length > 0) parts.push(`(newly failing: ${r.newly_failing.map(quotedName).join(", ")})`);
  if (r.compared_by === "exit_code") parts.push("Compared by exit code only, so the names could not be compared and the same test could not be decided.");
  return parts.join(" ");
}

/** The proposed files that look like tests, or null for none. A model can make a failing test pass by weakening it, and code cannot tell which edit is fair, so the page lists them. */
export function testFilesLine(r: Pick<TaskRunCheckRecord, "changed_tests">): string | null {
  return r.changed_tests.length > 0 ? `Changed files that look like tests: ${r.changed_tests.join(", ")}` : null;
}

/**
 * What the Start button sends for checks, and why it is off. Off: nothing is sent and nothing is asked, whatever else is ticked (a tick left behind is never consent). On: the project's offers
 * must have been READ for the folder now in the box (the page asks the server only when the person clicks, never per keystroke), then every rule of `canStartChecks` applies. The one place that
 * decides, so the component only draws.
 */
export function checksPick(p: { on: boolean; options: TaskRunCheckOptions | null; choice: string; install: boolean; confirmPackages: boolean; confirmOutput: boolean }): {
  why: string | null;
  body: TaskRunStartChecks | undefined;
} {
  if (!p.on) return { why: null, body: undefined };
  if (!p.options) return { why: "Read what this project offers before you start a run with checks, or clear the box that turns them on.", body: undefined };
  const gate = canStartChecks(p.options, p.choice, p.install, p.confirmPackages, p.confirmOutput);
  if (!gate.ok) return { why: gate.why, body: undefined };
  return { why: null, body: startChecksBody(p.options, p.choice, p.install, p.confirmPackages, p.confirmOutput) };
}

/**
 * The sentence at the top of the run section that says what a run does to your computer. It is TRUE either way: without checks no test or command is run; with them the model may ask for a
 * few checks, each on a throwaway copy in the sandbox, and your folder is still never changed. Two sentences, one chosen by the tick, never one that is wrong for the other case.
 */
export function runIntroSentence(checksOn: boolean, maxChecks: number): string {
  if (!checksOn) return "Nothing is changed: an edit is only kept as text you can read and download as a patch, and no test or command is run.";
  return (
    "Nothing in your folder is changed: an edit is only kept as text you can read and download as a patch. Because you turned checks on, the model may ask for up to " +
    `${plural(maxChecks, "check")} of its own proposed change. Each one runs on a throwaway copy of your project in the sandbox, and the project's tests run only if you chose a test command.`
  );
}
