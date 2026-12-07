import { formatWhen } from "./format";
import type { TaskApplyAck, TaskApplyCommit, TaskCommitBody, TaskCommitPreview, TaskRun } from "./types";

// The page's own rules for putting an applied change on a new git branch (slice AZ, docs/branch-commit.md). The SERVER decides what is allowed, looks at the repository, makes one commit of exactly the
// applied files and records how it ended; this only says what is about to happen, which boxes make sense and what is sent. Nothing here says a change works, is safe, is correct, was verified,
// approved or reviewed: a commit holds the files the person read, and that is all it claims. The component only draws; every rule it follows is a function here.

/** The first tick: the person says they read the change and want a new branch. Cleared by default; nothing a client sends as a word or a number counts. */
export const COMMIT_CONFIRM = "I have read this change and I want it put on a new branch.";

/** Said before the button, every time: what this step does NOT do. */
export const COMMIT_WILL_NOT: readonly string[] = [
  "Nothing is pushed.",
  "Your current branch, your staging area and your files are not changed.",
  "Your project's hooks are not run and the commit is not signed.",
  "Nothing is run or tested.",
];

/** The three problems a check can find that need a second tick. Everything else (nothing found, nothing could run) does not. */
const ACK_CODES: readonly TaskApplyAck[] = ["patch_fails", "syntax_errors", "tests_regressed"];

const ACK_SENTENCES: Record<TaskApplyAck, string> = {
  patch_fails: "The last check found that the patch does not apply cleanly. I still want this change put on a new branch.",
  syntax_errors: "The last check found a changed file that does not compile. I still want this change put on a new branch.",
  tests_regressed: "The last check found tests that fail with this change and did not fail without it. I still want this change put on a new branch.",
};

/** The second tick's sentence, naming the problem. A code this page has not heard of is shown as it came: never hidden, never blank. */
export function COMMIT_ACK_LABEL(code: string): string {
  return (ACK_SENTENCES as Record<string, string>)[code] ?? `The last check found a problem (${code}). I still want this change put on a new branch.`;
}

const isAck = (code: string): code is TaskApplyAck => (ACK_CODES as readonly string[]).includes(code);

export const SUBJECT_MAX = 100;
// Category C is control, format (bidi marks, zero-width), surrogate, private-use and unassigned; Zl and Zp are the two Unicode line separators. The server refuses the same set.
const FORBIDDEN_IN_SUBJECT = /[\p{C}\p{Zl}\p{Zp}]/u;

/** What is wrong with a subject line, in the server's words, or "" when it is fine. The server checks it again. The page sends the trimmed text, so spaces at the ends are not a problem. */
export function subjectProblem(subject: string): string {
  const text = subject.trim();
  if (text === "") return "Write a subject for the commit.";
  const length = [...text].length; // characters, not UTF-16 units: an emoji is one
  if (length > SUBJECT_MAX) return `The subject may be at most ${SUBJECT_MAX} characters (this one has ${length}).`;
  if (FORBIDDEN_IN_SUBJECT.test(text)) return "The subject may not hold a line break or a control or invisible character.";
  return "";
}

/** Whether the commit may be made, and if not, why in words. Every reason the server gave comes first (all of them, as it wrote them); then the tick, then the second tick, then the subject. */
export function canCommitNow(p: TaskCommitPreview, confirm: boolean, ack: boolean, subject: string): { ok: boolean; why: string } {
  if (p.reasons.length > 0) return { ok: false, why: p.reasons.join(" ") };
  if (!p.allowed) return { ok: false, why: "A branch cannot be made from this change right now. Reload the page and read it again." };
  if (!confirm) return { ok: false, why: "Tick the box to confirm that this change is put on a new branch." };
  if (p.check?.needs_acknowledge && !ack) return { ok: false, why: "Tick the second box: the last check found a problem, and it must be named before the branch is made." };
  const problem = subjectProblem(subject);
  return problem === "" ? { ok: true, why: "" } : { ok: false, why: problem };
}

/** What the commit sends: the fingerprint and branch that were shown, the trimmed subject, exactly what was ticked, and the check's code only when the second box was ticked AND a code was needed. */
export function commitBody(p: TaskCommitPreview, subject: string, confirm: boolean, ack: boolean): TaskCommitBody {
  const code = p.check?.needs_acknowledge && ack ? p.check.outcome : "";
  return { digest: p.digest, confirm_commit: confirm === true, branch: p.branch, subject: subject.trim(), acknowledge: isAck(code) ? code : "" };
}

// A command a person copies must never hold text a shell would read as code, an option or a hidden path. A project's own file names are the project's text, so they are shown as commands only when
// they are made of plain characters; the branch is named by code, and is held to the same rule as a second line of defence.
const PLAIN = /^[A-Za-z0-9_][A-Za-z0-9_./-]*$/;
const isPlain = (name: string): boolean => PLAIN.test(name) && !name.split("/").includes("..");

/**
 * How to get onto the new branch. `git switch --merge` carries the person's own changes along and is offered only when no file is new (git refuses it then); the other way is to undo the change
 * in section 10 first, which leaves the folder as it was, and then switch. A branch name that is not plain gives no command at all.
 */
export function switchHelp(p: Pick<TaskCommitPreview, "files" | "branch">): { label: string; command: string }[] {
  if (!isPlain(p.branch)) return [];
  const out: { label: string; command: string }[] = [];
  if (!p.files.some((f) => f.new)) out.push({ label: "Move to the new branch and keep this change in your files:", command: `git switch --merge ${p.branch}` });
  out.push({ label: "Undo this change in section 10, then", command: `git switch ${p.branch}` });
  return out;
}

/** One line for a commit: what became of it. "Committed" is said only of a branch that was made. "" when nothing was tried. */
export function commitLine(c: TaskApplyCommit): string {
  switch (c.state) {
    case "committed":
      return `Committed on the branch ${c.branch} (${c.commit_id}) at ${formatWhen(c.committed_at)}`;
    case "committing":
      return "A commit is being made right now.";
    case "interrupted":
      return `Interrupted: the branch ${c.branch} may exist. Look at it with git branch.`;
    case "":
      return c.error !== "" ? "No branch was made." : "";
    default:
      return `The commit is ${String(c.state)}.`; // a state this page has not heard of is shown as it came
  }
}

/**
 * The same thing by hand: for a commit the server refused, or after Keep. `[]` when any file name is not plain (letters, digits, `_`, `.`, `-` and `/`, not starting with `-` or `.`) or the branch
 * is not, because a copied command must never hold a project's text that a shell would read as code.
 */
export function byHandCommands(p: Pick<TaskCommitPreview, "files" | "branch">): string[] {
  const paths = p.files.map((f) => f.path);
  if (paths.length === 0 || !isPlain(p.branch) || !paths.every(isPlain)) return [];
  return [`git switch -c ${p.branch}`, `git add -- ${paths.join(" ")}`, "git commit"];
}

/** How to look at what the new branch holds. "" for a branch name that is not plain: a copied command must never hold text a shell would read as code. */
export function logCommand(branch: string): string {
  return isPlain(branch) ? `git log ${branch}` : "";
}

/**
 * What the section offers. `form`: a commit can be asked for (nothing was tried, a try failed cleanly, or one was interrupted: the server's own words say to delete the branch and try again).
 * `made`: a branch was made or is being made, so only what became of it is shown. `hint`: the change was kept, Keep removed the saved originals and the server refuses a new try, so only the by-hand
 * way is left. The server judges every try again; this only decides what is drawn.
 */
export function offered(p: Pick<TaskCommitPreview, "apply_status" | "commit">): "form" | "made" | "hint" {
  const state = p.commit?.state ?? "";
  if (state === "committed" || state === "committing") return "made";
  return p.apply_status === "kept" ? "hint" : "form";
}

/** Shown in the Undo box when a commit exists: Undo puts the files back and leaves the branch, so it says how to remove the branch if it is not wanted. */
export function undoBranchNote(c: TaskApplyCommit): string {
  if (!isPlain(c.branch)) return "The branch made from this change stays after an undo. Remove it yourself with git branch -D if you do not want it.";
  return `The branch ${c.branch} stays after an undo. If you do not want it, remove it with git branch -D ${c.branch}.`;
}

/**
 * The section is for a run that has ended with proposals, read a folder on this computer, and whose change is applied, was kept (the saved originals are gone, so the page says to commit by hand), or
 * already holds a commit record. Nothing is drawn until the preview arrived.
 */
export function showCommit(run: Pick<TaskRun, "proposed"> & { status: string }, p: TaskCommitPreview | null): boolean {
  return p !== null && p.local === true && run.proposed > 0 && (run.status === "done" || run.status === "stopped") && (p.apply_status === "applied" || p.apply_status === "kept" || p.commit !== null);
}
