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

/** How many checks a run has made, against the most it may. A check that could not be made is counted by the server against the limit, not here: this only words the number it is given. */
export function checksCountLine(made: number, max: number): string {
  if (made <= 0) return `No check made yet (up to ${max}).`;
  const line = `${plural(made, "check")} made of up to ${max}.`;
  return made >= max ? `${line} No more can be asked for.` : line;
}

/** What the model's checks run, in words: the command, where the tests start, and whether the project's packages are installed first. */
export function checkPlanLine(plan: TaskRunCheckPlan): string {
  if (plan.tests === NONE) return "No tests are run. The model's checks only try the patch and compile the changed files.";
  return requestLine(plan.tests, plan);
}

/**
 * One check in words: the server's own verdict sentence, then the tests that newly fail by name, or, when only exit codes could be compared, that the names could not be compared (so the
 * stop rule "the same test failed twice" could not be decided for this check). Every string is the server's, or a test's name from the project: shown as plain text only.
 */
export function recordLine(r: TaskRunCheckRecord): string {
  const parts = [r.headline];
  if (r.newly_failing.length > 0) parts.push(`(newly failing: ${r.newly_failing.join(", ")})`);
  if (r.compared_by === "exit_code") parts.push("Compared by exit code only, so the names could not be compared and the same test could not be decided.");
  return parts.join(" ");
}

/** The proposed files that look like tests, or null for none. A model can make a failing test pass by weakening it, and code cannot tell which edit is fair, so the page lists them. */
export function testFilesLine(r: Pick<TaskRunCheckRecord, "changed_tests">): string | null {
  return r.changed_tests.length > 0 ? `Changed files that look like tests: ${r.changed_tests.join(", ")}` : null;
}
