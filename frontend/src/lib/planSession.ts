import { formatWhen, plural, shortHash } from "./format";
import { buildPlanRequest, formProblem, sentSummary, type PlanForm } from "./plan";
import type { PlanAnswersRequest, PlanApproval, PlanDecision, PlanEvent, PlanOrigin, PlanSessionView, PlanSummary, ReplanRequest } from "./types";

// The page's own logic for answering and approving a kept plan (slice AN). The SERVER decides: what counts as an answer, what stops an approval, the fingerprint.
// This only mirrors those rules to spare a round trip and to say what is missing as the person types; the server checks everything again and its word is final.

export const MAX_ANSWER = 2000;
export const ANSWER = "Answer: ";
export const DECIDE = "Decide: ";

const n = (x: number): string => x.toLocaleString("en-US");

/** What is in the boxes now, by the position of the question or assumption in the plan's own lists. "" is "nothing yet". */
export interface Drafts {
  questions: Record<number, string>;
  assumptions: Record<number, PlanDecision | "">;
}

/** The boxes as the server holds them. */
export function draftsOf(view: PlanSessionView): Drafts {
  return {
    questions: Object.fromEntries(view.questions.map((q) => [q.index, q.answer ?? ""])),
    assumptions: Object.fromEntries(view.assumptions.map((a) => [a.index, a.decision ?? ""])),
  };
}

// What the server drops from an answer (`conductor/approval.py`, `_UNSAFE`), as code-point ranges so no invisible character is ever typed into this file: the controls other than the tab and the
// line feed (a NUL, a terminal escape, DEL), and the bidirectional overrides, embeddings and isolates. The marks the server keeps (left-to-right, right-to-left, the byte order mark, the C1 controls) stay.
const UNSAFE: ReadonlyArray<readonly [number, number]> = [[0x00, 0x08], [0x0b, 0x0c], [0x0e, 0x1f], [0x7f, 0x7f], [0x202a, 0x202e], [0x2066, 0x2069]];
const isUnsafe = (ch: string): boolean => UNSAFE.some(([low, high]) => (ch.codePointAt(0) ?? 0) >= low && (ch.codePointAt(0) ?? 0) <= high);

/** An answer as the server keeps it: line breaks plain, the unsafe characters gone, trimmed (the server's own order). */
const kept = (text: string): string => [...text.replace(/\r\n?/g, "\n")].filter((ch) => !isUnsafe(ch)).join("").trim();

/** What is wrong with one answer, or null. A blank box is fine: it removes the answer. The server counts characters, not UTF-16 units, and so does this. */
export function answerProblem(text: string): string | null {
  const t = kept(text);
  if (!t) return null;
  const length = [...t].length;
  if (length > MAX_ANSWER) return `The answer is too long: ${n(MAX_ANSWER)} characters at most (it is ${n(length)}).`;
  if (!/[\p{L}\p{N}]/u.test(t)) return "Write the answer in words.";
  return null;
}

/** The first answer that cannot be kept, with its number, or null. */
export function draftProblem(view: PlanSessionView, drafts: Drafts): string | null {
  for (const q of view.questions) {
    const problem = answerProblem(drafts.questions[q.index] ?? "");
    if (problem) return `Question ${q.index + 1}: ${problem.charAt(0).toLowerCase()}${problem.slice(1)}`;
  }
  return null;
}

/** What would stop an approval with the boxes as they are, in the plan's order: a blocking question with nothing written, an assumption with no decision. */
export function stopsOf(view: PlanSessionView, drafts: Drafts): string[] {
  const questions = view.questions.filter((q) => q.blocking && !kept(drafts.questions[q.index] ?? "")).map((q) => `${ANSWER}${q.question}`);
  const assumptions = view.assumptions.filter((a) => !drafts.assumptions[a.index]).map((a) => `${DECIDE}${a.text}`);
  return [...questions, ...assumptions];
}

/** Why an approval is not ready, in the words the server uses when it refuses. */
export function blockedSentence(stops: string[]): string {
  const questions = stops.filter((s) => s.startsWith(ANSWER)).length;
  const assumptions = stops.filter((s) => s.startsWith(DECIDE)).length;
  const parts: string[] = [];
  if (questions) parts.push(`${questions} blocking ${questions === 1 ? "question has" : "questions have"} no answer`);
  if (assumptions) parts.push(`${assumptions} ${assumptions === 1 ? "assumption has" : "assumptions have"} no decision`);
  return `Not ready to approve: ${parts.join(", and ")}.`;
}

/** Whether the boxes differ from what the server holds (spaces around an answer and a Windows line break are not differences: the server does not keep them). */
export function isDirty(view: PlanSessionView, drafts: Drafts): boolean {
  const held = draftsOf(view);
  const same = <T extends string>(a: Record<number, T>, b: Record<number, T>, norm: (x: T) => string): boolean => {
    const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
    return [...keys].every((k) => norm(a[Number(k)] ?? ("" as T)) === norm(b[Number(k)] ?? ("" as T)));
  };
  return !same(held.questions, drafts.questions, kept) || !same(held.assumptions, drafts.assumptions, (x) => x);
}

/** What is sent to save: every answer and decision with its position, the state the person saw, and nothing for what is blank. */
export function answersRequest(view: PlanSessionView, drafts: Drafts): PlanAnswersRequest {
  const questions: Record<string, string> = {};
  for (const [k, v] of Object.entries(drafts.questions)) if (kept(v)) questions[k] = kept(v);
  const assumptions: Record<string, PlanDecision | null> = {};
  for (const [k, v] of Object.entries(drafts.assumptions)) if (v) assumptions[k] = v;
  return { rev: view.rev, questions, assumptions };
}

/**
 * Whether a refusal means the plan has moved on without this window (it was saved, approved or reopened in another one): the server's 409 "changed in another window",
 * with nothing listed as missing. A refusal to approve for what is missing is also a 409, but then the window is up to date and reloading would only throw typing away.
 */
export function movedOn(status: number | undefined, missing: string[]): boolean {
  return status === 409 && missing.length === 0;
}

export function approvalSentence(a: PlanApproval): string {
  const base = `Approved on ${formatWhen(a.approved_at)}. Tier ${a.tier}. Fingerprint ${shortHash(a.fingerprint)}… (it names this record in this app: it is not a signature).`;
  return a.intact ? base : `${base} Warning: the kept record does not match this fingerprint, so the plan or its answers were changed after the approval.`;
}

/** Where the plan stands, from the boxes as they are now. */
export function statusSentence(view: PlanSessionView, drafts: Drafts): string {
  if (view.status === "approved" && view.approval) return approvalSentence(view.approval);
  const stops = stopsOf(view, drafts);
  if (stops.length) return blockedSentence(stops);
  const open = view.questions.filter((q) => !q.blocking && !kept(drafts.questions[q.index] ?? "")).length;
  const base = "Ready to approve. Nothing blocking is missing.";
  return open ? `${base} ${open} ${open === 1 ? "question that does not block is" : "questions that do not block are"} left unanswered.` : base;
}

/** Planning again, as the page decides it (slice AO). The SERVER checks everything again; this spares a round trip and says why the button is off. */

/** Why "Plan again with my answers" cannot be pressed with the boxes and the form as they are, or null. What is typed counts (the page saves it first). */
export function replanBlocked(view: PlanSessionView, drafts: Drafts, form: PlanForm, modelMissing = false): string | null {
  if (!Object.values(drafts.questions).some((text) => kept(text))) return "Answer at least one question first: there is nothing to plan again from.";
  if (draftProblem(view, drafts)) return "Fix the answer that has no words first."; // the answer's own warning is shown with it: this only says why the button is off
  const repo = view.plan.repo;
  if (repo && !form.repo.trim()) return `This plan was measured against "${repo}". Enter its folder or link in the form above (the folder is not kept).`;
  const other = formProblem({ ...form, task: "" });
  if (other) return other;
  // `modelMissing` is true only when the page READ the model's status and it said none is set up; a status that could not be read leaves the server to decide.
  if (modelMissing && !form.noAi) return NO_MODEL_REPLAN;
  return null;
}

/** Why the button is off when planning again would ask a model and none is set up (the Task Plan page says the same about making a plan). */
export const NO_MODEL_REPLAN = "No AI model is set up, and planning again asks one. Set one up in Settings, or tick “Don't use a model” in the form above.";

/** What is sent: the form's repository and options, and never a task. The request is the earlier plan's own, word for word. */
export function replanRequest(form: PlanForm): ReplanRequest {
  const { task, ...options } = buildPlanRequest(form);
  void task;
  return options;
}

/** What would leave this computer if the person pressed the button, said before anything is sent. It is what making a plan sends, and ALSO the answers and the earlier questions they answer. */
export function replanSent(form: PlanForm): string {
  const sent = sentSummary(form);
  return form.noAi ? sent : sent.replace("your task text", "your request, your answers and the earlier questions they answer");
}

/**
 * Whether a box (an answer, or the decision on an assumption) should still carry the mark "carried over from the earlier plan". The server says what was carried and still is as it
 * was carried once it is SAVED; this also takes the box as it is NOW, so the mark goes the moment the person types something else, not only after they save: the words are theirs.
 */
export function carriedMark(carried: boolean, draft: string, held: string | null): boolean {
  return carried && held !== null && kept(draft) === kept(held);
}

/** What a plan made again says about where it came from, and what was carried over from the earlier plan. */
export function originSentence(o: PlanOrigin): string {
  const used = `${plural(o.answers_used, "answer")} ${o.answers_used === 1 ? "was" : "were"} used.`;
  const carried = [o.carried_questions ? plural(o.carried_questions, "answer") : "", o.carried_assumptions ? plural(o.carried_assumptions, "decision") : ""].filter(Boolean);
  const total = o.carried_questions + o.carried_assumptions;
  const rest = carried.length
    ? `${carried.join(" and ")} ${total === 1 ? "was" : "were"} carried over where this plan asked or assumed the same thing word for word.`
    : "Nothing was carried over: this plan asks and assumes different things, so each is answered or decided again.";
  return `Made again from the answers to an earlier plan: ${used} ${rest}`;
}

/** The tag on a plan in the list that was made again. */
export function originTag(o: { from: string; from_kept: boolean } | null): string | null {
  if (!o) return null;
  return o.from_kept ? "Made again from an earlier plan" : "Made again from an earlier plan (no longer kept)";
}

export function eventLine(e: PlanEvent): string {
  const label =
    {
      made: "Plan made", "made again": "Plan made again from the answers to an earlier plan", "answers saved": "Answers saved", approved: "Approved",
      reopened: "Approval withdrawn (reopened)",
    }[e.what] ?? e.what;
  return `${formatWhen(e.at)} · ${label}${e.note ? `: ${e.note}` : ""}`;
}

/** One line for the list of kept plans: the tier and how far the answers have got. */
export function summaryLine(s: PlanSummary): string {
  if (!s.readable || !s.questions || !s.assumptions || s.tier === undefined) return "Made by an older version: it cannot be shown. Delete it.";
  const q = s.questions;
  const a = s.assumptions;
  const questions = q.total
    ? `${q.answered} of ${plural(q.total, "question")} answered${q.blocking ? ` (${q.blocking_answered} of ${q.blocking} blocking)` : ""}`
    : "no questions";
  const assumptions = a.total ? `${a.decided} of ${plural(a.total, "assumption")} decided` : "no assumptions";
  return `Tier ${s.tier} · ${questions} · ${assumptions}`;
}
