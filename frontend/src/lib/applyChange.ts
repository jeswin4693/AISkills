import { formatWhen, plural } from "./format";
import { OUTCOME_LABEL } from "./taskCheck";
import type { TaskApply, TaskApplyAck, TaskApplyBody, TaskApplyCheck, TaskApplyPreview, TaskRun } from "./types";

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

/** The first tick: the person says they read the change and want it written. Cleared by default; nothing a client sends as a word or a number counts. */
export const CONFIRM_LABEL = "I have read this change and I want it written into my folder.";
export const UNDO_CONFIRM = "I want my folder put back as it was before this apply.";
export const KEEP_CONFIRM = "I want to keep this change and give up the way back.";

/** The run's own verdict says "Nothing was applied to your folder". That is true only until something is written: it is shown while no apply holds the folder (none, undone, or one that never wrote). */
export function verdictShown(p: Pick<TaskApplyPreview, "apply">): boolean {
  return p.apply === null || p.apply.status === "undone" || p.apply.status === "failed";
}

/**
 * Whether the Apply form is drawn (slice BB task 3, from slice AX's review). Not while a change can still be taken back. After a Keep it is hidden too, unless the server says another apply is
 * possible: an interrupted apply that had written nothing can be kept, and then nothing stops the change being applied, so hiding the form for good would hide a way the server allows.
 */
export function applyFormShown(p: Pick<TaskApplyPreview, "apply" | "allowed">): boolean {
  const a = p.apply;
  if (a === null) return true;
  if (a.live) return false;
  return a.status !== "kept" || p.allowed;
}

/** A title for what the last check of THIS change found: the check page's own words for a code it knows, a plain sentence for a check the model asked for that could not be made, else the code as it came. */
export function checkTitle(c: TaskApplyCheck): string {
  if (c.outcome === "not_made") return "The model's check could not be made";
  return (OUTCOME_LABEL as Record<string, string>)[c.outcome] ?? c.outcome;
}

/** A model can make a failing test pass by weakening it, and code cannot tell which edit is fair: so the test files a change edits are named before it is written. "" when it edits none. */
export function changedTestsSentence(names: string[]): string {
  if (names.length === 0) return "";
  return `This change also edits ${plural(names.length, "test file")}: ${names.join(", ")}. A test can be made to pass by weakening it, so read those edits first.`;
}

/** Undo and Keep each need their own tick, and the apply must still offer them (the server decides that, and checks it again). */
export function canUndoNow(a: TaskApply, confirm: boolean): { ok: boolean; why: string } {
  if (!a.can_undo) return { ok: false, why: "This apply can no longer be undone." };
  return confirm ? { ok: true, why: "" } : { ok: false, why: "Tick the box to confirm that your folder is put back as it was." };
}

export function canKeepNow(a: TaskApply, confirm: boolean): { ok: boolean; why: string } {
  if (!a.can_keep) return { ok: false, why: "This apply can no longer be kept." };
  return confirm ? { ok: true, why: "" } : { ok: false, why: "Tick the box to confirm that you give up the way back." };
}

/** An apply that stopped half way is put back with "Restore the originals"; one that finished is undone. The same request either way. */
export const undoButton = (status: string): string => (status === "interrupted" || status === "restore_failed" ? "Restore the originals" : "Undo this change");

/** What Keep does. It deletes the saved originals, so there is no Undo after it; for an apply that did not finish it also says to read the files first, because Keep makes whatever is there final. */
export function keepNote(status: string): string {
  const base = "After this there is no Undo: the saved originals are deleted.";
  return status === "interrupted" || status === "restore_failed" ? `Some files may not be as you expect. Read them with git diff first. ${base}` : base;
}

/** The section is for a run that has ended, proposed at least one edit and read a folder on this computer. A copy of a GitHub repository has no folder to write to. Nothing is drawn until the preview has arrived. */
export function showApply(run: Pick<TaskRun, "proposed"> & { status: string }, p: TaskApplyPreview | null): boolean {
  return p !== null && p.local === true && run.proposed > 0 && (run.status === "done" || run.status === "stopped");
}
