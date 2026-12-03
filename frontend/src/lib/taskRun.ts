import { ApiError } from "./api";
import { formatWhen, plural } from "./format";
import type { TaskRun, TaskRunMeters, TaskRunProposal, TaskRunStart, TaskRunStartChecks, TaskRunStatus, TaskRunStep, TaskRunSummary } from "./types";

// The page's own rules for a run of an approved plan (slice AS, docs/runner.md). The SERVER runs the loop, judges every action and writes the verdict from a code; this only says what it found
// and which buttons make sense. Nothing here says a run was right or safe: a finished run means the model said it was finished, and nothing was applied and no test was run.

export const CONSENT_LABEL =
  "I understand that the contents of the files the model reads will be sent to my model provider, and that a secret inside a file with an ordinary name would be sent too.";

export type MeterTone = "ok" | "warn" | "over";

/** The marks of a budget: a warning from 80% (the run pauses and asks), over at 100% (the run stops). */
export const meterTone = (percent: number): MeterTone => (percent >= 100 ? "over" : percent >= 80 ? "warn" : "ok");

const BASIS: Record<string, string> = {
  reported: "as reported by the model's provider",
  estimated: "estimated: the provider reported none",
  mixed: "partly estimated: the provider did not always report",
  "": "none yet",
};

const n = (value: number): string => value.toLocaleString("en-US");

/** What a meter counts, in words. The reading meter is always an estimate (about 4 characters a token); the model meter says whether the provider reported its number. */
export function meterLabel(which: "reading" | "model" | "change", meters: TaskRunMeters): string {
  if (which === "reading") {
    const m = meters.reading;
    return `${n(m.used)} of ${n(m.budget)} estimated tokens read (${m.percent}%)`;
  }
  if (which === "change") {
    const m = meters.change;
    return `${n(m.used)} of ${n(m.cap)} lines changed (${m.percent}%)`;
  }
  const m = meters.model;
  return `${n(m.used)} of ${n(m.cap)} tokens, ${BASIS[m.basis] ?? BASIS.estimated} (${m.percent}%)`;
}

export const STATUS_LABEL: Record<TaskRunStatus, string> = { working: "Working", paused: "Waiting for you", done: "Finished", stopped: "Stopped", failed: "Failed" };

export const statusLabel = (status: TaskRunStatus): string => STATUS_LABEL[status] ?? status;

/** Why a run cannot be started yet, or null. The server checks all of this again: this says why before anyone clicks. */
export function canStart(a: { approved: boolean; repo: string; consent: boolean; going: boolean; busy: boolean }): string | null {
  if (!a.approved) return "Approve the plan first.";
  if (!a.repo.trim()) return "Give the folder the plan was made for.";
  if (!a.consent) return "Tick the box above: nothing is sent until you do.";
  if (a.going) return "A run of this plan is already going or waiting for you.";
  if (a.busy) return "Starting…";
  return null;
}

const cleanNumber = (text: string): string => text.trim().replace(/,/g, "");

/** What is wrong with the model-token limit box, or null. Empty means the default the preview shows. */
export function capProblem(text: string, min: number, max: number): string | null {
  const t = cleanNumber(text);
  if (t === "") return null;
  if (!/^\d+$/.test(t)) return "Write the limit as a whole number of tokens, or leave it empty for the default.";
  const value = Number(t);
  return value < min || value > max ? `The limit must be between ${n(min)} and ${n(max)} tokens.` : null;
}

export const capValue = (text: string): number | null => (cleanNumber(text) === "" ? null : Number(cleanNumber(text)));

/** What starting a run sends. `checks` (slice AW) is added only when the person turned checks on: without it the body is exactly what it was before. */
export function startBody(planId: string, repo: string, capText: string, consent: boolean, checks?: TaskRunStartChecks): TaskRunStart {
  const body: TaskRunStart = { plan_id: planId, repo: repo.trim(), max_model_tokens: capValue(capText), confirm_contents_sent: consent };
  return checks ? { ...body, checks } : body;
}

export type PauseAction = "answer" | "continue" | "stop";

/** What the person may do to a run that waits: answer a question, or go on past a budget that is 80% used; either way, stop here. */
export function pauseActions(run: Pick<TaskRun, "status" | "pause">): PauseAction[] {
  if (run.status !== "paused" || !run.pause) return [];
  return run.pause.kind === "question" ? ["answer", "stop"] : ["continue", "stop"];
}

/** Polling while the model is being asked. A pause waits for a person, so it stops polling (the person's action starts it again). */
export const pollAfterRun = (status: TaskRunStatus): number | null => (status === "working" ? 1500 : null);

export const isFinal = (run: Pick<TaskRun, "status">): boolean => run.status === "done" || run.status === "stopped";

/** A 409 means the run moved under the person (another window answered, the plan was reopened, the folder moved): the page then offers to reload it. Polling is off for a run that waits, so without
 * this the person's only way to see the run as it stands was a full page reload. */
export const needsReload = (err: unknown): boolean => err instanceof ApiError && err.status === 409;

/** The Stop button of a run that is WORKING (a run that waits has its own "Stop here"): "can" while it may be pressed, "stopping" once a stop was asked, and null for any other state. */
export const stopState = (run: Pick<TaskRun, "status" | "stopping">): "can" | "stopping" | null => (run.status !== "working" ? null : run.stopping ? "stopping" : "can");

export const canRetry =(run: Pick<TaskRun, "status" | "retryable">): boolean => run.status === "failed" && run.retryable;

/** The sentence above a run. The server writes the verdict from a code; a run that is working has none yet, so the page says so. */
export function headline(run: Pick<TaskRun, "status" | "verdict" | "error" | "stopping">): string {
  if (run.status === "working" && run.stopping) return "Stopping after this step. What was proposed so far is kept. This page updates by itself.";
  if (run.status === "working") return "Working: the model is asked one action at a time. This page updates by itself.";
  if (run.status === "failed") return [run.verdict, run.error].filter(Boolean).join(" ");
  return run.verdict;
}

/** One step in a line, for the list of steps. The path is written by the model, so it is only ever shown as text. */
export function stepLine(s: Pick<TaskRunStep, "n" | "action" | "path" | "first_line" | "last_line" | "refused">): string {
  let what: string;
  switch (s.action) {
    case "read_file":
      what = `Read ${s.path}${s.first_line || s.last_line ? ` lines ${s.first_line || 1}-${s.last_line || "end"}` : ""}`;
      break;
    case "list_folder":
      what = s.path ? `List ${s.path}` : "List the project folder";
      break;
    case "propose_edit":
      what = `Propose an edit to ${s.path}`;
      break;
    case "replace_text":
      what = `Change part of ${s.path}`;
      break;
    case "check_change":
      what = "Ask for a check of the change";
      break;
    case "ask":
      what = "Ask you a question";
      break;
    case "finish":
      what = "Finish with a summary";
      break;
    default:
      what = s.action;
  }
  return `${s.n}. ${what}${s.refused ? " (refused)" : ""}`;
}

export function proposalLine(p: Pick<TaskRunProposal, "path" | "added" | "removed" | "new">): string {
  return `${p.path}: ${p.new ? "a new file, " : ""}${plural(p.added, "line")} added${p.removed ? `, ${p.removed} removed` : ""}`;
}

export const downloadName = (run: Pick<TaskRun, "id">): string => `task-run-${run.id.slice(0, 8)}.patch`;

/** An earlier run in the list: when, how it stands, how far it got and whether it proposed anything. */
export function runLine(r: Pick<TaskRunSummary, "created_at" | "status" | "step_count" | "proposed">): string {
  const edits = r.proposed ? `${plural(r.proposed, "file")} with a proposed edit` : "no proposed edit";
  return `${formatWhen(r.created_at)} · ${statusLabel(r.status)} · ${plural(r.step_count, "step")} · ${edits}`;
}
