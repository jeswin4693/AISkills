import { formatWhen, plural } from "./format";
import type { TaskApply, TaskApplyAck, TaskApplyBody, TaskApplyPreview, TaskRun } from "./types";

// The page's own rules for writing a run's change into the person's folder (slice AX, docs/apply-change.md). The SERVER decides what is allowed, writes the files all or none, keeps the originals and
// undoes exactly; this only says what is about to happen, which boxes make sense and what is sent. Nothing here says a change works, is safe, is correct or was tested: an apply writes the files
// the person read, and that is all it claims. The component only draws; every rule it follows is a function here.

/** Said before the button, every time. It is plain on purpose: this is the one step of a run that writes into the person's own folder. */
export const APPLY_WARNING =
  "Apply writes the proposed files into your folder, and only those files. The changes are not committed and nothing is run: no test, no command, no code from your project. " +
  "To see exactly what changed, use git diff or your editor. Undo is offered while the files are still as Apply left them; it never overwrites an edit you made after.";

/** The three problems a check can find that need a second tick. Everything else (nothing found, nothing could run) does not. */
const ACK_CODES: readonly TaskApplyAck[] = ["patch_fails", "syntax_errors", "tests_regressed"];

const ACK_SENTENCES: Record<TaskApplyAck, string> = {
  patch_fails: "The last check found that the patch does not apply cleanly. I still want this change written to my folder.",
  syntax_errors: "The last check found a changed file that does not compile. I still want this change written to my folder.",
  tests_regressed: "The last check found tests that fail with this change and did not fail without it. I still want this change written to my folder.",
};

/** The second tick's sentence, naming the problem. A code this page has not heard of is shown as it came: never hidden, never blank. */
export function ACK_LABEL(code: string): string {
  return (ACK_SENTENCES as Record<string, string>)[code] ?? `The last check found a problem (${code}). I still want this change written to my folder.`;
}

const isAck = (code: string): code is TaskApplyAck => (ACK_CODES as readonly string[]).includes(code);

/** Whether Apply may be pressed, and if not, why in words. Every reason the server gave comes first (all of them, as it wrote them); then the two ticks. The server checks all of it again. */
export function canApplyNow(p: TaskApplyPreview, confirm: boolean, ack: boolean): { ok: boolean; why: string } {
  if (p.reasons.length > 0) return { ok: false, why: p.reasons.join(" ") };
  if (!p.allowed) return { ok: false, why: "This change cannot be applied right now. Reload the page and read it again." };
  if (!confirm) return { ok: false, why: "Tick the box to confirm that this change is written to your folder." };
  if (p.check?.needs_acknowledge && !ack) return { ok: false, why: "Tick the second box: the last check found a problem, and it must be named before the change is written." };
  return { ok: true, why: "" };
}

/** What Apply sends: the fingerprint of the change that was shown, exactly what was ticked, and the check's code only when the second box was ticked AND a code was needed. */
export function applyBody(p: TaskApplyPreview, confirm: boolean, ack: boolean): TaskApplyBody {
  const code = p.check?.needs_acknowledge && ack ? p.check.outcome : "";
  return { digest: p.digest, confirm_apply: confirm === true, acknowledge: isAck(code) ? code : "" };
}

const STATUS_LABELS: Record<string, string> = {
  applying: "Writing",
  applied: "Applied",
  interrupted: "Interrupted",
  restore_failed: "Some files could not be put back",
  undone: "Undone",
  failed: "Not applied",
  kept: "Kept",
};

/** An apply's state in a few words. A state this page has not heard of is shown as it came. */
export const statusLabel = (status: string): string => STATUS_LABELS[status] ?? status;

const LEADS: Record<string, string> = {
  applying: "Writing since",
  applied: "Applied at",
  interrupted: "Interrupted while writing at",
  restore_failed: "Applied at the time shown, but some files could not be put back, at",
  undone: "Applied, then undone at",
  failed: "Not applied: stopped at",
  kept: "Applied and kept at",
};

/** One line for an apply: what became of it, when, and how many files. "Applied" is said only of a change that was written. */
export function appliedLine(a: TaskApply): string {
  return `${LEADS[a.status] ?? statusLabel(a.status)} ${formatWhen(a.updated_at)}, ${plural(a.files.length, "file")}`;
}

/** The section is for a run that has ended, proposed at least one edit and read a folder on this computer. A copy of a GitHub repository has no folder to write to. Nothing is drawn until the preview has arrived. */
export function showApply(run: Pick<TaskRun, "proposed"> & { status: string }, p: TaskApplyPreview | null): boolean {
  return p !== null && p.local === true && run.proposed > 0 && (run.status === "done" || run.status === "stopped");
}
