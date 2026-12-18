import { plural } from "./format";
import { withKindParam } from "./kind";
import type { BuildSummary, PlanSummary, ProviderStatus, RescanResult, SandboxStatus, ScanFinding, SkillSummary, TaskRunSummary, VersionScan } from "./types";

/**
 * What the Dashboard says, worked out by code from answers the API already gives (docs/dashboard.md). Nothing here asks a model or runs anything, and every
 * function is pure, so it is tested without a browser.
 */

export type AttentionTone = "bad" | "warn" | "info";

export interface AttentionItem {
  /** Unique across kinds, so two skills with the same name in different kinds stay apart. */
  key: string;
  tone: AttentionTone;
  title: string;
  detail: string;
  /** Where to go about it, or null when there is nowhere (the sandbox cannot be fixed from a page). */
  href: string | null;
}

export interface DashboardInput {
  /** Today's checks on every stored version, one answer per kind of thing. */
  scans: { kind: string; label: string; result: RescanResult }[];
  /** The builds, newest first as the API gives them. */
  builds: BuildSummary[];
  /** The kept Task Conductor plans and runs (slice CI). Absent while still being asked, or when they could not be read or are turned off here: nothing is said about what is not known. */
  plans?: PlanSummary[];
  runs?: TaskRunSummary[];
  /** Absent while it is still being asked (or could not be): nothing is said about what is not known. */
  provider?: Pick<ProviderStatus, "configured" | "detail">;
  sandbox?: SandboxStatus;
}

export const MAX_ATTENTION = 10;
const LABEL_LENGTH = 60;
const DETAIL_LENGTH = 200;
const RANK: Record<AttentionTone, number> = { bad: 0, warn: 1, info: 2 };

/** The first `n` code points of `text` (a single emoji is one, never two halves; a combined one such as a flag or a family is several and can still be cut between them), with "…" as the last of the `n` when it was cut. */
function clip(text: string, n: number): string {
  const chars = Array.from(text);
  return chars.length <= n ? text : `${chars.slice(0, n - 1).join("")}…`;
}

/** One line to call a request by: its first words (one space between them), cut with an ellipsis, or "(untitled)" when there are none (or no text at all). */
export function taskLabel(text: string | null | undefined): string {
  const words = (text ?? "").split(/\s+/).filter(Boolean).join(" ");
  return words ? clip(words, LABEL_LENGTH) : "(untitled)";
}

/** One line to call a build by: the skill's name, or the first words of what the person asked for. */
export function buildLabel(b: Pick<BuildSummary, "skill" | "description">): string {
  return b.skill ? b.skill : taskLabel(b.description);
}

/** "x", "x, y", or "x, y and 1 more": the checks by name, without a wall of text. */
function names(findings: ScanFinding[]): string {
  const all = findings.map((f) => f.name);
  return all.length <= 2 ? all.join(", ") : `${all.slice(0, 2).join(", ")} and ${all.length - 2} more`;
}

const cut = (text: string | null | undefined): string => clip((text ?? "").trim(), DETAIL_LENGTH);

function fromScan(kind: string, v: VersionScan): AttentionItem | null {
  const href = withKindParam(`/library/${encodeURIComponent(v.name)}`, kind);
  const key = `scan:${kind}:${v.name}:${v.tag}`;
  if (v.status === "damaged") return { key, tone: "bad", title: `${v.name} cannot be read`, detail: v.message || "Its files are damaged or missing.", href };
  if (v.status === "failing") {
    const failed = v.findings.filter((f) => f.status === "failed");
    const shown = failed.length > 0 ? failed : v.findings;
    return { key, tone: "bad", title: `${v.name} ${v.tag} fails ${plural(shown.length, "check")} today`, detail: names(shown), href };
  }
  if (v.status === "worse") {
    return { key, tone: "warn", title: `${v.name} ${v.tag}: ${plural(v.findings.length, "check")} got worse since it was imported`, detail: names(v.findings), href };
  }
  return null;
}

function fromBuild(b: BuildSummary): AttentionItem | null {
  const href = `/builder/${b.id}`;
  const key = `build:${b.id}`;
  const label = buildLabel(b);
  switch (b.status) {
    case "awaiting_answers":
      return { key, tone: "info", title: `Waiting for your answers: ${label}`, detail: "Open it to answer, and it carries on.", href };
    case "awaiting_approval":
      return { key, tone: "info", title: `Waiting for your approval: ${label}`, detail: "Open it to read the requirement and approve it.", href };
    case "failed":
      return { key, tone: "bad", title: `A build failed: ${label}`, detail: "Open it to see why, and to try again.", href };
    case "done":
      if (b.saved) return null;
      return b.draft
        ? { key, tone: "warn", title: `A draft was not saved: ${label}`, detail: "It did not pass every check. Open it to read why, or to discard it.", href }
        : { key, tone: "info", title: `Finished, not saved to the library: ${label}`, detail: "Open it to save it, or to discard it.", href };
    default:
      return null; // still working: that is progress, not something to do
  }
}

const PLAN_PAGE = "/plan"; // the Task Plan page opens a plan from its own list: it has no address for one plan

/** What a kept plan still needs before it can be approved (the server's own rule: every blocking question answered and every assumption decided), or null when the plan carries no counts (an older plan): then nothing is said. */
function stillOpen(p: PlanSummary): { blocking: number; assumptions: number } | null {
  if (!p.questions || !p.assumptions) return null;
  return {
    blocking: Math.max(0, p.questions.blocking - p.questions.blocking_answered),
    assumptions: Math.max(0, p.assumptions.total - p.assumptions.decided),
  };
}

function fromPlan(p: PlanSummary): AttentionItem | null {
  const key = `plan:${p.id}`;
  const label = taskLabel(p.task);
  if (!p.readable) {
    return { key, tone: "warn", title: `A kept plan cannot be read: ${label}`, detail: "Its record is damaged. Open Task Plan to delete it or to plan again.", href: PLAN_PAGE };
  }
  if (p.status !== "open") return null; // an approved plan is not waiting for anything
  const open = stillOpen(p);
  if (!open) return null;
  const parts = [...(open.blocking > 0 ? [plural(open.blocking, "blocking question")] : []), ...(open.assumptions > 0 ? [plural(open.assumptions, "assumption")] : [])];
  if (parts.length > 0) {
    return { key, tone: "info", title: `Waiting for your answers: ${label}`, detail: `${parts.join(" and ")} still to settle before it can be approved.`, href: PLAN_PAGE };
  }
  return { key, tone: "info", title: `Ready for your approval: ${label}`, detail: "Every blocking question is answered and every assumption decided. Open Task Plan to read the plan and approve it.", href: PLAN_PAGE };
}

/** Why a run failed, in a sentence. "You can try again." follows after exactly one full stop (an error is cut, and may end in a digit, a bracket or "…"). */
function failedDetail(r: TaskRunSummary): string {
  const why = cut(r.error) || "Open Task Plan to see why.";
  if (!r.retryable) return why;
  return `${/[.!?…]$/.test(why) ? why : `${why}.`} You can try again.`;
}

/** Only what is waiting for the person or went wrong. A run that is working is progress, one the person stopped is their own act, and a finished one is not here at all: the list cannot say whether its change was read, so the item could never go away. */
function fromRun(r: TaskRunSummary): AttentionItem | null {
  const key = `run:${r.id}`;
  const label = taskLabel(r.task);
  if (r.status === "paused") {
    if (r.pause?.kind === "question") {
      return { key, tone: "info", title: `A run is waiting for your answer: ${label}`, detail: cut(r.pause.text) || "Open Task Plan to answer it.", href: PLAN_PAGE };
    }
    if (r.pause?.kind === "budget") {
      return { key, tone: "info", title: `A run is waiting for your decision: ${label}`, detail: cut(r.pause.text) || "It has used most of a limit. Open Task Plan to go on or to stop it.", href: PLAN_PAGE };
    }
    return { key, tone: "info", title: `A run is paused: ${label}`, detail: "Open Task Plan to go on or to stop it.", href: PLAN_PAGE };
  }
  if (r.status === "failed") {
    return { key, tone: "bad", title: `A run failed: ${label}`, detail: failedDetail(r), href: PLAN_PAGE };
  }
  return null;
}

/** What needs the person, worst first (bad, then warning, then info; inside one tone, the order the data came in), at most `limit` of it and a count of the rest. */
export function attentionItems(input: DashboardInput, limit: number = MAX_ATTENTION): { items: AttentionItem[]; more: number } {
  const found: AttentionItem[] = [];
  for (const { kind, result } of input.scans) {
    for (const v of result.versions) {
      const item = fromScan(kind, v);
      if (item) found.push(item);
    }
  }
  for (const b of input.builds) {
    const item = fromBuild(b);
    if (item) found.push(item);
  }
  for (const p of input.plans ?? []) {
    const item = fromPlan(p);
    if (item) found.push(item);
  }
  for (const r of input.runs ?? []) {
    const item = fromRun(r);
    if (item) found.push(item);
  }
  if (input.provider && !input.provider.configured) {
    found.push({ key: "provider", tone: "warn", title: "No AI model is set up", detail: cut(input.provider.detail), href: "/settings" });
  }
  if (input.sandbox && !input.sandbox.available) {
    found.push({ key: "sandbox", tone: "info", title: "The sandbox is not available", detail: cut(input.sandbox.reason), href: null });
  }
  const sorted = found.map((item, order) => ({ item, order })).sort((a, b) => RANK[a.item.tone] - RANK[b.item.tone] || a.order - b.order).map((x) => x.item);
  return { items: sorted.slice(0, limit), more: Math.max(0, sorted.length - limit) };
}

export interface LibraryRow {
  kind: string;
  label: string;
  skills: number;
  versions: number;
  /** Set when this kind's library could not be read: the page says so, and the counts above are not "zero", they are unknown. */
  error?: string;
}

export interface RecentVersion {
  kind: string;
  name: string;
  tag: string;
  created_at: string;
  href: string;
}

/** How much the library holds, per kind and in all, and the versions saved most recently (across kinds, newest first). */
export function libraryOverview(
  lists: { kind: string; label: string; skills?: SkillSummary[]; error?: string }[],
  recentLimit = 5,
): { rows: LibraryRow[]; recent: RecentVersion[]; total: { skills: number; versions: number } } {
  const rows: LibraryRow[] = lists.map((l) =>
    l.error !== undefined
      ? { kind: l.kind, label: l.label, skills: 0, versions: 0, error: l.error }
      : { kind: l.kind, label: l.label, skills: (l.skills ?? []).length, versions: (l.skills ?? []).reduce((sum, s) => sum + s.versions, 0) },
  );
  const recent: RecentVersion[] = lists
    .flatMap((l) =>
      (l.skills ?? []).flatMap((s) =>
        s.latest ? [{ kind: l.kind, name: s.name, tag: s.latest.tag, created_at: s.latest.created_at, href: withKindParam(`/library/${encodeURIComponent(s.name)}`, l.kind) }] : [],
      ),
    )
    .sort((a, b) => (a.created_at < b.created_at ? 1 : a.created_at > b.created_at ? -1 : a.name.localeCompare(b.name)))
    .slice(0, recentLimit);
  return { rows, recent, total: { skills: rows.reduce((s, r) => s + r.skills, 0), versions: rows.reduce((s, r) => s + r.versions, 0) } };
}

export type RowTone = AttentionTone | "ok" | "neutral";

export interface ConductorRow {
  key: string;
  kind: "plan" | "run";
  label: string;
  /** A short word for where it stands: "waiting for you", "ready to approve", "approved", "working", "paused", "finished", "stopped", "failed". */
  state: string;
  tone: RowTone;
  updated_at: string;
  /** Said under the label: for a finished run, how many files it proposed a change to. Empty when there is nothing to add. */
  detail: string;
}

function planRow(p: PlanSummary): ConductorRow {
  const base = { key: `plan:${p.id}`, kind: "plan" as const, label: taskLabel(p.task), updated_at: p.updated_at, detail: "" };
  if (!p.readable) return { ...base, state: "cannot be read", tone: "warn" };
  if (p.status === "approved") return { ...base, state: "approved", tone: "ok" };
  const open = stillOpen(p);
  if (!open) return { ...base, state: "open", tone: "info" };
  return { ...base, state: open.blocking + open.assumptions > 0 ? "waiting for you" : "ready to approve", tone: "info" };
}

const RUN_STATE: Record<TaskRunSummary["status"], { state: string; tone: RowTone }> = {
  working: { state: "working", tone: "info" },
  paused: { state: "paused", tone: "info" },
  done: { state: "finished", tone: "neutral" },
  stopped: { state: "stopped", tone: "neutral" },
  failed: { state: "failed", tone: "bad" },
};

function runRow(r: TaskRunSummary): ConductorRow {
  const { state, tone } = RUN_STATE[r.status] ?? { state: String(r.status), tone: "neutral" as const }; // a status from a newer server is shown as it is
  const detail = r.status === "done" ? (r.proposed > 0 ? `${plural(r.proposed, "file")} with a proposed change` : "no change proposed") : "";
  return { key: `run:${r.id}`, kind: "run", label: taskLabel(r.task), state, tone, updated_at: r.updated_at, detail };
}

/** "3 plans (1 open, 2 approved)": the groups that are not empty, in a fixed order. */
function group(total: number, one: string, parts: [number, string][]): string {
  const named = parts.filter(([n]) => n > 0).map(([n, word]) => `${n} ${word}`);
  return named.length > 0 ? `${plural(total, one)} (${named.join(", ")})` : plural(total, one);
}

/** A time as a number to compare, or -Infinity when it is missing or not a date (such a row goes last). Plan and run times are spelled differently (milliseconds and microseconds, +00:00 or another offset), so only the clock can order them, never the text. */
const whenOf = (text: string | null | undefined): number => {
  const ms = Date.parse(text ?? "");
  return Number.isNaN(ms) ? -Infinity : ms;
};

/** Newest first. Equal times return 0, so the sort (which is stable) keeps the order the rows came in. */
function newestFirst(a: ConductorRow, b: ConductorRow): number {
  const x = whenOf(a.updated_at);
  const y = whenOf(b.updated_at);
  return x === y ? 0 : x < y ? 1 : -1;
}

/** The Task Conductor card: one sentence of counts, and the newest plans and runs together by their last change. Counts and rows are of what was read: nothing here is a guess about the rest. */
export function conductorOverview(plans: PlanSummary[], runs: TaskRunSummary[], limit = 5): { counts: string; recent: ConductorRow[] } {
  const planCount = (pick: (p: PlanSummary) => boolean) => plans.filter(pick).length;
  const runCount = (status: TaskRunSummary["status"]) => runs.filter((r) => r.status === status).length;
  const sentences = [
    ...(plans.length > 0
      ? [group(plans.length, "plan", [[planCount((p) => p.readable && p.status === "open"), "open"], [planCount((p) => p.readable && p.status === "approved"), "approved"], [planCount((p) => !p.readable), "cannot be read"]])]
      : []),
    ...(runs.length > 0
      ? [group(runs.length, "run", [[runCount("working"), "working"], [runCount("paused"), "paused"], [runCount("done"), "finished"], [runCount("stopped"), "stopped"], [runCount("failed"), "failed"]])]
      : []),
  ];
  const rows = [...plans.map(planRow), ...runs.map(runRow)].sort(newestFirst);
  return { counts: sentences.join(" · "), recent: rows.slice(0, limit) };
}

/**
 * What the Dashboard knows of the Task Conductor, from the two lists it asked for. `off` is a 403 from either list: the server has turned the Task Conductor off (the hosted version), which is
 * "not here", not "broken", so nothing is said about plans and runs anywhere. Any other failure is said in words, and the list that did answer is kept.
 */
export function readConductor(
  plans: { data?: PlanSummary[]; error?: Error },
  runs: { data?: TaskRunSummary[]; error?: Error },
): { off: boolean; plans?: PlanSummary[]; runs?: TaskRunSummary[]; problems: string[] } {
  const statusOf = (e?: Error): number | undefined => (e as { status?: number } | undefined)?.status;
  if (statusOf(plans.error) === 403 || statusOf(runs.error) === 403) return { off: true, problems: [] };
  const problems = [
    ...(plans.error ? [`The kept plans could not be read: ${plans.error.message}`] : []),
    ...(runs.error ? [`The task runs could not be read: ${runs.error.message}`] : []),
  ];
  return { off: false, ...(plans.error || !plans.data ? {} : { plans: plans.data }), ...(runs.error || !runs.data ? {} : { runs: runs.data }), problems };
}

/** What the list says under the items when it had to leave some out. Plans and runs come last in the order, so they are the first to be cut: Task Plan is named with the Library and the builds. */
export function moreItemsText(more: number): string {
  return `…and ${plural(more, "more item")}. Open the Library, the builds and Task Plan to see them.`;
}

/** What "nothing needs you" is about, in words: only what was really read (a list that could not be read, or is turned off here, is not named). */
export function lookedAt(read: { checkedVersions: number; builds: number; plans?: number; runs?: number }): string[] {
  return [
    `today's checks on ${plural(read.checkedVersions, "stored version")}`,
    plural(read.builds, "build"),
    ...(read.plans !== undefined ? [plural(read.plans, "kept plan")] : []),
    ...(read.runs !== undefined ? [plural(read.runs, "task run")] : []),
    "the model and the sandbox",
  ];
}
