import { describe, expect, it } from "vitest";
import { attentionItems, buildLabel, conductorOverview, libraryOverview, lookedAt, MAX_ATTENTION, moreItemsText, readConductor, taskLabel } from "./dashboard";
import type { BuildSummary, PlanSummary, RescanResult, ScanFinding, ScanStatus, SkillSummary, TaskRunStatus, TaskRunSummary, VersionInfo, VersionScan } from "./types";

const finding = (name: string, status: ScanFinding["status"] = "failed"): ScanFinding => ({ status, name, detail: `${name} detail`, was: "passed" });
const scan = (name: string, status: ScanStatus, over: Partial<VersionScan> = {}): VersionScan => ({ name, tag: "v2", status, findings: [], message: "", ...over });
const rescan = (...versions: VersionScan[]): RescanResult => ({ ok: versions.every((v) => v.status === "same"), counts: { same: 0, worse: 0, failing: 0, damaged: 0 }, versions });
const scans = (kind: string, ...versions: VersionScan[]) => ({ kind, label: `${kind}s`, result: rescan(...versions) });

const build = (id: string, status: BuildSummary["status"], over: Partial<BuildSummary> = {}): BuildSummary => ({
  id, kind: "skill", status, description: "Count TODO comments in a folder", created_at: "2026-11-25T10:00:00Z", updated_at: "2026-11-25T10:00:00Z",
  skill: "", draft: false, saved: null, ...over,
});

const READY = { provider: { configured: true, detail: "" }, sandbox: { available: true, reason: "" } };
const quiet = { scans: [scans("skill", scan("a", "same"))], builds: [build("1", "done", { saved: { name: "a", version: "v1" } })], ...READY };

describe("attentionItems", () => {
  it("lists nothing when nothing needs the person", () => {
    expect(attentionItems(quiet)).toEqual({ items: [], more: 0 });
  });

  it("says a version whose files are damaged is bad, with the reason, and links to it", () => {
    const { items } = attentionItems({ ...quiet, scans: [scans("skill", scan("a b", "damaged", { tag: "", message: "SKILL.md is missing" }))] });
    expect(items).toHaveLength(1);
    expect(items[0]).toMatchObject({ tone: "bad", title: "a b cannot be read", detail: "SKILL.md is missing", href: "/library/a%20b" });
  });

  it("gives a damaged version without a reason a plain one", () => {
    const { items } = attentionItems({ ...quiet, scans: [scans("skill", scan("a", "damaged", { tag: "" }))] });
    expect(items[0].detail).toBe("Its files are damaged or missing.");
  });

  it("says a version that fails checks today is bad, and names the first two checks and how many more", () => {
    const failing = scan("a", "failing", { findings: [finding("x"), finding("y"), finding("z"), finding("w", "warning")] });
    const { items } = attentionItems({ ...quiet, scans: [scans("skill", failing)] });
    expect(items[0]).toMatchObject({ tone: "bad", title: "a v2 fails 3 checks today", href: "/library/a" });
    expect(items[0].detail).toBe("x, y and 1 more");
  });

  it("uses the singular for one failing check and names it alone", () => {
    const { items } = attentionItems({ ...quiet, scans: [scans("skill", scan("a", "failing", { findings: [finding("only")] }))] });
    expect(items[0].title).toBe("a v2 fails 1 check today");
    expect(items[0].detail).toBe("only");
  });

  it("says a version whose checks got worse is a warning", () => {
    const worse = scan("a", "worse", { findings: [finding("x", "warning"), finding("y", "warning")] });
    const { items } = attentionItems({ ...quiet, scans: [scans("skill", worse)] });
    expect(items[0]).toMatchObject({ tone: "warn", title: "a v2: 2 checks got worse since it was imported", detail: "x, y" });
  });

  it("puts a kind other than skill in the link, and keeps two kinds with the same name apart", () => {
    const { items } = attentionItems({ ...quiet, scans: [scans("skill", scan("a", "damaged", { tag: "" })), scans("agent", scan("a", "damaged", { tag: "" }))] });
    expect(items.map((i) => i.href)).toEqual(["/library/a", "/library/a?kind=agent"]);
    expect(new Set(items.map((i) => i.key)).size).toBe(2);
  });

  it("turns each unfinished build into what the person should do about it", () => {
    const builds = [
      build("q", "awaiting_answers", { skill: "todo-counter" }),
      build("p", "awaiting_approval"),
      build("f", "failed", { skill: "broken" }),
      build("d", "done", { skill: "half", draft: true }),
      build("n", "done", { skill: "plain" }),
      build("w", "working"),
      build("s", "done", { skill: "kept", saved: { name: "kept", version: "v1" } }),
    ];
    const { items } = attentionItems({ ...quiet, builds });
    const by = Object.fromEntries(items.map((i) => [i.key, i]));
    expect(by["build:q"]).toMatchObject({ tone: "info", title: "Waiting for your answers: todo-counter", href: "/builder/q" });
    expect(by["build:p"]).toMatchObject({ tone: "info", title: "Waiting for your approval: Count TODO comments in a folder", href: "/builder/p" });
    expect(by["build:f"]).toMatchObject({ tone: "bad", title: "A build failed: broken", href: "/builder/f" });
    expect(by["build:d"]).toMatchObject({ tone: "warn", title: "A draft was not saved: half" });
    expect(by["build:n"]).toMatchObject({ tone: "info", title: "Finished, not saved to the library: plain" });
    expect(Object.keys(by).sort()).toEqual(["build:d", "build:f", "build:n", "build:p", "build:q"]); // working and saved ones are not asks
  });

  it("treats a build the person stopped as their own act: it asks for nothing, and Recent builds is where it is named", () => {
    const { items } = attentionItems({ ...quiet, builds: [build("s", "stopped", { skill: "half-way" })] });
    expect(items).toEqual([]);
  });

  it("says when no model is set up, and when there is no sandbox, and says nothing while those are still unknown", () => {
    const { items } = attentionItems({ ...quiet, provider: { configured: false, detail: "LLM_PROVIDER is ''." }, sandbox: { available: false, reason: "No Linux container engine." } });
    expect(items.find((i) => i.key === "provider")).toMatchObject({ tone: "warn", title: "No AI model is set up", detail: "LLM_PROVIDER is ''.", href: "/settings" });
    expect(items.find((i) => i.key === "sandbox")).toMatchObject({ tone: "info", title: "The sandbox is not available", detail: "No Linux container engine.", href: null });
    expect(attentionItems({ scans: [], builds: [] })).toEqual({ items: [], more: 0 });
  });

  it("cuts a very long reason from the model or the sandbox to two hundred characters", () => {
    const long = "x".repeat(500);
    const { items } = attentionItems({ ...quiet, provider: { configured: false, detail: long }, sandbox: { available: false, reason: long } });
    for (const key of ["provider", "sandbox"]) {
      const detail = items.find((i) => i.key === key)!.detail;
      expect(detail).toHaveLength(200);
      expect(detail.endsWith("…")).toBe(true);
    }
  });

  it("lists the worst first and keeps the order the data came in within one tone", () => {
    const { items } = attentionItems({
      scans: [scans("skill", scan("w1", "worse", { findings: [finding("x", "warning")] }), scan("d1", "damaged", { tag: "" }), scan("w2", "worse", { findings: [finding("y", "warning")] }))],
      builds: [build("i1", "awaiting_answers"), build("b1", "failed"), build("i2", "awaiting_approval")],
      provider: { configured: false, detail: "" }, sandbox: { available: true, reason: "" },
    });
    expect(items.map((i) => i.key)).toEqual(["scan:skill:d1:", "build:b1", "scan:skill:w1:v2", "scan:skill:w2:v2", "provider", "build:i1", "build:i2"]);
  });

  it("shows at most ten and counts the rest", () => {
    expect(MAX_ATTENTION).toBe(10);
    const many = Array.from({ length: 13 }, (_, i) => scan(`s${i}`, "damaged", { tag: "" }));
    const { items, more } = attentionItems({ ...quiet, scans: [scans("skill", ...many)] });
    expect(items).toHaveLength(10);
    expect(more).toBe(3);
    expect(items[0].key).toBe("scan:skill:s0:"); // the first ten, in order
  });

  it("takes a smaller limit when asked", () => {
    const many = Array.from({ length: 5 }, (_, i) => scan(`s${i}`, "damaged", { tag: "" }));
    expect(attentionItems({ ...quiet, scans: [scans("skill", ...many)] }, 2)).toMatchObject({ more: 3 });
  });
});

describe("buildLabel", () => {
  it("prefers the skill's name", () => {
    expect(buildLabel({ skill: "todo-counter", description: "anything" })).toBe("todo-counter");
  });

  it("falls back to the person's words, on one line and cut at sixty characters", () => {
    expect(buildLabel({ skill: "", description: "Count  TODO\ncomments in a folder" })).toBe("Count TODO comments in a folder");
    const long = buildLabel({ skill: "", description: "word ".repeat(30) });
    expect(long.length).toBe(60);
    expect(long.endsWith("…")).toBe(true);
  });

  it("has a name for a build with neither", () => {
    expect(buildLabel({ skill: "", description: "   " })).toBe("(untitled)");
  });
});

const version = (name: string, created: string, tag = "v1"): VersionInfo => ({
  name, version: 1, tag, created_at: created, content_hash: "h", files: {}, source_kind: "folder", source_label: "", note: "", skill_version: "", checks: [],
});
const skill = (name: string, versions: number, created: string | null): SkillSummary => ({ name, versions, latest: created ? version(name, created) : null });

describe("libraryOverview", () => {
  it("counts the skills and versions of each kind, and in all", () => {
    const got = libraryOverview([
      { kind: "skill", label: "Skills", skills: [skill("a", 3, "2026-11-20T00:00:00Z"), skill("b", 1, "2026-11-21T00:00:00Z")] },
      { kind: "agent", label: "Agents", skills: [skill("c", 2, "2026-11-22T00:00:00Z")] },
    ]);
    expect(got.rows).toEqual([{ kind: "skill", label: "Skills", skills: 2, versions: 4 }, { kind: "agent", label: "Agents", skills: 1, versions: 2 }]);
    expect(got.total).toEqual({ skills: 3, versions: 6 });
  });

  it("lists the most recently saved versions first, across kinds, at most five, with a link that carries the kind", () => {
    const skills = ["2026-11-01", "2026-11-05", "2026-11-03", "2026-11-04", "2026-11-02", "2026-11-06"].map((d, i) => skill(`s${i}`, 1, `${d}T00:00:00Z`));
    const got = libraryOverview([{ kind: "skill", label: "Skills", skills }, { kind: "agent", label: "Agents", skills: [skill("ag", 1, "2026-11-07T00:00:00Z")] }]);
    expect(got.recent.map((r) => r.name)).toEqual(["ag", "s5", "s1", "s3", "s2"]);
    expect(got.recent[0]).toEqual({ kind: "agent", name: "ag", tag: "v1", created_at: "2026-11-07T00:00:00Z", href: "/library/ag?kind=agent" });
    expect(got.recent[1].href).toBe("/library/s5");
  });

  it("breaks a tie by name, and leaves out a skill with no readable latest version", () => {
    const got = libraryOverview([{ kind: "skill", label: "Skills", skills: [skill("b", 1, "2026-11-01T00:00:00Z"), skill("a", 1, "2026-11-01T00:00:00Z"), skill("broken", 1, null)] }]);
    expect(got.recent.map((r) => r.name)).toEqual(["a", "b"]);
    expect(got.rows[0].skills).toBe(3); // it is still one of the skills
  });

  it("says that a kind could not be read, and does not count it as empty", () => {
    const got = libraryOverview([{ kind: "skill", label: "Skills", skills: [skill("a", 1, "2026-11-01T00:00:00Z")] }, { kind: "agent", label: "Agents", error: "The API answered 500." }]);
    expect(got.rows[1]).toEqual({ kind: "agent", label: "Agents", skills: 0, versions: 0, error: "The API answered 500." });
    expect(got.total).toEqual({ skills: 1, versions: 1 });
  });

  it("is empty and zero for an empty library", () => {
    expect(libraryOverview([{ kind: "skill", label: "Skills", skills: [] }])).toEqual({ rows: [{ kind: "skill", label: "Skills", skills: 0, versions: 0 }], recent: [], total: { skills: 0, versions: 0 } });
    expect(libraryOverview([])).toEqual({ rows: [], recent: [], total: { skills: 0, versions: 0 } });
  });
});

// ---- the Task Conductor (slice CI): plans and runs ----------------------------------------------------------------------------------

const REQUEST = "Keep remove_stock from going below zero"; // shorter than the 60 characters of a label
const plan = (id: string, over: Partial<PlanSummary> = {}): PlanSummary => ({
  id, status: "open", created_at: "2026-12-17T10:00:00Z", updated_at: "2026-12-17T10:00:00Z", approved_at: null, task: REQUEST, repo: "sample", mode: "model",
  readable: true, tier: 1, tier_name: "small fix", questions: { total: 1, blocking: 1, answered: 0, blocking_answered: 0 }, assumptions: { total: 1, decided: 0 }, origin: null, ...over,
});
const ready = (id: string, over: Partial<PlanSummary> = {}): PlanSummary =>
  plan(id, { questions: { total: 1, blocking: 1, answered: 1, blocking_answered: 1 }, assumptions: { total: 1, decided: 1 }, ...over });
const meters = { reading: { used: 0, budget: 30000, percent: 0 }, model: { used: 0, cap: 120000, percent: 0, basis: "" as const }, change: { used: 0, cap: 150, percent: 0 } };
const run = (id: string, status: TaskRunStatus, over: Partial<TaskRunSummary> = {}): TaskRunSummary => ({
  id, plan_id: "p1", status, outcome: "", verdict: "", rev: 0, repo: "sample", task: REQUEST, tier: 1, created_at: "2026-12-17T10:00:00Z", updated_at: "2026-12-17T10:00:00Z",
  meters, pause: null, error: "", retryable: false, summary: "", proposed: 0, step_count: 0, stopping: false, ...over,
});

describe("attentionItems: kept plans", () => {
  it("lists a plan that waits for answers as a to-do, with how many blocking questions and assumptions are still open", () => {
    const { items } = attentionItems({ ...quiet, plans: [plan("p1", { questions: { total: 2, blocking: 2, answered: 1, blocking_answered: 1 } })] });
    expect(items).toHaveLength(1);
    expect(items[0]).toMatchObject({ key: "plan:p1", tone: "info", title: `Waiting for your answers: ${REQUEST}`, href: "/plan" });
    expect(items[0].detail).toContain("1 blocking question");
    expect(items[0].detail).toContain("1 assumption");
  });

  it("says a plan with every blocking question answered and every assumption decided is ready for approval", () => {
    const { items } = attentionItems({ ...quiet, plans: [ready("p1")] });
    expect(items[0]).toMatchObject({ key: "plan:p1", tone: "info", title: `Ready for your approval: ${REQUEST}`, href: "/plan" });
  });

  it("still waits when the blocking questions are answered but an assumption has no decision (approving needs both)", () => {
    const { items } = attentionItems({ ...quiet, plans: [ready("p1", { assumptions: { total: 2, decided: 1 } })] });
    expect(items[0].title).toBe(`Waiting for your answers: ${REQUEST}`);
    expect(items[0].detail).toContain("1 assumption");
    expect(items[0].detail).not.toContain("blocking");
  });

  it("does not count a question that does not block", () => {
    const { items } = attentionItems({ ...quiet, plans: [ready("p1", { questions: { total: 3, blocking: 1, answered: 1, blocking_answered: 1 } })] });
    expect(items[0].title).toMatch(/^Ready for your approval/);
  });

  it("makes no item, and does not fail, for a plan that carries no question or assumption counts", () => {
    expect(attentionItems({ ...quiet, plans: [plan("p1", { questions: undefined, assumptions: undefined })] })).toEqual({ items: [], more: 0 });
  });

  it("makes no item for a plan that is approved", () => {
    expect(attentionItems({ ...quiet, plans: [ready("p1", { status: "approved", approved_at: "2026-12-17T10:05:00Z" })] })).toEqual({ items: [], more: 0 });
  });

  it("warns about a plan that cannot be read, named by its request", () => {
    const { items } = attentionItems({ ...quiet, plans: [plan("p1", { readable: false, questions: undefined, assumptions: undefined, tier: undefined })] });
    expect(items[0]).toMatchObject({ key: "plan:p1", tone: "warn", title: `A kept plan cannot be read: ${REQUEST}`, href: "/plan" });
  });
});

describe("attentionItems: task runs", () => {
  it("names the question a paused run asks", () => {
    const { items } = attentionItems({ ...quiet, runs: [run("r1", "paused", { pause: { kind: "question", meter: "", text: "Which file holds remove_stock?" } })] });
    expect(items[0]).toMatchObject({ key: "run:r1", tone: "info", title: `A run is waiting for your answer: ${REQUEST}`, detail: "Which file holds remove_stock?", href: "/plan" });
  });

  it("asks for a decision when a run is paused at a budget, not for an answer", () => {
    const { items } = attentionItems({ ...quiet, runs: [run("r1", "paused", { pause: { kind: "budget", meter: "model", text: "The model meter is at 80% of its limit." } })] });
    expect(items[0].title).toBe(`A run is waiting for your decision: ${REQUEST}`);
    expect(items[0].detail).toBe("The model meter is at 80% of its limit.");
  });

  it("still says a run is paused when it carries no pause record", () => {
    const { items } = attentionItems({ ...quiet, runs: [run("r1", "paused")] });
    expect(items[0]).toMatchObject({ tone: "info", title: `A run is paused: ${REQUEST}` });
  });

  it("calls a failed run a problem, with its error, and says it can be tried again only when it can", () => {
    const { items } = attentionItems({ ...quiet, runs: [run("r1", "failed", { error: "The model could not be reached.", retryable: true }), run("r2", "failed", { error: "The plan changed.", retryable: false })] });
    expect(items[0]).toMatchObject({ tone: "bad", title: `A run failed: ${REQUEST}`, detail: "The model could not be reached. You can try again." });
    expect(items[1].detail).toBe("The plan changed.");
  });

  it("gives a failed run with no error a plain pointer", () => {
    const { items } = attentionItems({ ...quiet, runs: [run("r1", "failed")] });
    expect(items[0].detail).toBe("Open Task Plan to see why.");
  });

  it.each<[TaskRunStatus, Partial<TaskRunSummary>]>([
    ["working", {}],
    ["stopped", { outcome: "stopped_by_person" }],
    ["done", { outcome: "finished", proposed: 2 }],
  ])("makes no item for a run that is %s (progress, the person's own act, or not knowable as read)", (status, over) => {
    expect(attentionItems({ ...quiet, runs: [run("r1", status, over)] })).toEqual({ items: [], more: 0 });
  });
});

describe("attentionItems: plans and runs among the rest", () => {
  it("puts plans and runs after the builds inside one tone, and before the model and the sandbox", () => {
    const builds = [build("b1", "awaiting_answers")];
    const { items } = attentionItems({
      scans: [], builds, plans: [plan("p1")], runs: [run("r1", "paused", { pause: { kind: "question", meter: "", text: "?" } })],
      provider: { configured: false, detail: "No key." }, sandbox: { available: false, reason: "No Docker." },
    });
    // the model warning is a warning, so it ranks first; the rest are to-dos, in the order the data came in: builds, plans, runs, then the sandbox note
    expect(items.map((i) => i.key)).toEqual(["provider", "build:b1", "plan:p1", "run:r1", "sandbox"]);
  });

  it("says nothing about plans and runs that were not read", () => {
    expect(attentionItems({ ...quiet, plans: undefined, runs: undefined })).toEqual({ items: [], more: 0 });
  });

  it("counts plan items toward the limit of ten and says how many more there are", () => {
    const many = Array.from({ length: 12 }, (_, i) => plan(`p${i}`));
    const got = attentionItems({ ...quiet, plans: many });
    expect(got.items).toHaveLength(MAX_ATTENTION);
    expect(got.more).toBe(2);
  });
});

describe("taskLabel", () => {
  it("keeps a short request, cuts a long one with an ellipsis, and calls a blank one untitled", () => {
    expect(taskLabel("Add a --json option")).toBe("Add a --json option");
    expect(taskLabel("word ".repeat(40))).toHaveLength(60);
    expect(taskLabel("word ".repeat(40)).endsWith("…")).toBe(true);
    expect(taskLabel("   \n ")).toBe("(untitled)");
    expect(taskLabel("a   b\n c")).toBe("a b c");
  });

  it("is what a build without a skill name is called by", () => {
    expect(buildLabel({ skill: "", description: "Count TODO   comments" })).toBe("Count TODO comments");
  });
});

describe("conductorOverview", () => {
  it("counts plans and runs by state in one sentence", () => {
    const got = conductorOverview(
      [plan("p1"), ready("p2", { status: "approved" }), ready("p3", { status: "approved" })],
      [run("r1", "paused"), run("r2", "done"), run("r3", "done"), run("r4", "failed")],
    );
    expect(got.counts).toBe("3 plans (1 open, 2 approved) · 4 runs (1 paused, 2 finished, 1 failed)");
  });

  it("uses the singular, leaves out a state with none, and names a plan that cannot be read", () => {
    const got = conductorOverview([plan("p1", { readable: false })], [run("r1", "working")]);
    expect(got.counts).toBe("1 plan (1 cannot be read) · 1 run (1 working)");
  });

  it("leaves out a group that is empty, and is empty when both are", () => {
    expect(conductorOverview([], [run("r1", "stopped")]).counts).toBe("1 run (1 stopped)");
    expect(conductorOverview([plan("p1")], []).counts).toBe("1 plan (1 open)");
    expect(conductorOverview([], []).counts).toBe("");
  });

  it("lists the newest five of plans and runs together by their last change, with a word for each state", () => {
    const at = (n: number) => `2026-12-17T10:0${n}:00Z`;
    const got = conductorOverview(
      [plan("p1", { updated_at: at(1) }), ready("p2", { updated_at: at(5), status: "approved" })],
      [run("r1", "failed", { updated_at: at(4) }), run("r2", "working", { updated_at: at(3) }), run("r3", "paused", { updated_at: at(2) }), run("r4", "done", { updated_at: at(0) })],
    );
    expect(got.recent.map((r) => r.key)).toEqual(["plan:p2", "run:r1", "run:r2", "run:r3", "plan:p1"]);
    expect(got.recent.map((r) => r.state)).toEqual(["approved", "failed", "working", "paused", "waiting for you"]);
    expect(got.recent.map((r) => r.kind)).toEqual(["plan", "run", "run", "run", "plan"]);
    expect(got.recent[1].tone).toBe("bad");
  });

  it("says how many files a finished run proposed, and gives it no tone of its own", () => {
    const got = conductorOverview([], [run("r1", "done", { proposed: 2, outcome: "finished" }), run("r2", "done", { proposed: 1 }), run("r3", "done", { proposed: 0 })]);
    expect(got.recent.map((r) => [r.state, r.detail, r.tone])).toEqual([
      ["finished", "2 files with a proposed change", "neutral"],
      ["finished", "1 file with a proposed change", "neutral"],
      ["finished", "no change proposed", "neutral"],
    ]);
  });

  it("tells a plan that is ready for approval from one that waits, and shows a label made from the request", () => {
    const got = conductorOverview([ready("p1", { updated_at: "2026-12-17T11:00:00Z" }), plan("p2")], []);
    expect(got.recent.map((r) => r.state)).toEqual(["ready to approve", "waiting for you"]);
    expect(got.recent[0].label).toBe(REQUEST);
  });
});

describe("readConductor", () => {
  const apiError = (status: number, message: string) => Object.assign(new Error(message), { status });

  it("passes what was read through, with no problem", () => {
    expect(readConductor({ data: [plan("p1")] }, { data: [] })).toEqual({ off: false, plans: [plan("p1")], runs: [], problems: [] });
  });

  it("is off, and says nothing at all, when the server answers 403 for either list (the Task Conductor is turned off there)", () => {
    const off = apiError(403, "Task runs are turned off in the hosted version.");
    expect(readConductor({ error: off }, { error: off })).toEqual({ off: true, problems: [] });
    expect(readConductor({ data: [plan("p1")] }, { error: off })).toEqual({ off: true, problems: [] });
    expect(readConductor({ error: off }, { data: [] })).toEqual({ off: true, problems: [] });
  });

  it("says a failure in words, and keeps the other list", () => {
    const got = readConductor({ data: [plan("p1")] }, { error: apiError(500, "The runs are on fire.") });
    expect(got.off).toBe(false);
    expect(got.plans).toEqual([plan("p1")]);
    expect(got.runs).toBeUndefined();
    expect(got.problems).toEqual(["The task runs could not be read: The runs are on fire."]);
    const other = readConductor({ error: apiError(0, "The API could not be reached.") }, { data: [run("r1", "working")] });
    expect(other.plans).toBeUndefined();
    expect(other.runs).toHaveLength(1);
    expect(other.problems).toEqual(["The kept plans could not be read: The API could not be reached."]);
  });

  it("says nothing yet while neither list has answered", () => {
    expect(readConductor({}, {})).toEqual({ off: false, problems: [] });
  });
});

describe("moreItemsText", () => {
  it("says how many items the list left out and names every place they can be: the plans and runs are cut first, so Task Plan is one of them", () => {
    expect(moreItemsText(1)).toBe("…and 1 more item. Open the Library, the builds and Task Plan to see them.");
    expect(moreItemsText(3)).toBe("…and 3 more items. Open the Library, the builds and Task Plan to see them.");
  });
});

// ---- slice CJ: the small clean-up after slice CI ------------------------------------------------------------------------------------

const lonePair = /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/; // half of an emoji, on its own
const failedDetail = (over: Partial<TaskRunSummary>) => attentionItems({ ...quiet, runs: [run("r1", "failed", over)] }).items[0].detail;

describe("lookedAt", () => {
  it("says what 'nothing needs you' was worked out from, in a fixed order, and names only the lists that were read", () => {
    expect(lookedAt({ checkedVersions: 22, builds: 3, plans: 2, runs: 4 }).join(", ")).toBe("today's checks on 22 stored versions, 3 builds, 2 kept plans, 4 task runs, the model and the sandbox");
    expect(lookedAt({ checkedVersions: 1, builds: 1, runs: 1 }).join(", ")).toBe("today's checks on 1 stored version, 1 build, 1 task run, the model and the sandbox");
    expect(lookedAt({ checkedVersions: 1, builds: 1, plans: 1 }).join(", ")).toBe("today's checks on 1 stored version, 1 build, 1 kept plan, the model and the sandbox");
    expect(lookedAt({ checkedVersions: 0, builds: 0 }).join(", ")).not.toMatch(/kept plan|task run/);
    expect(lookedAt({ checkedVersions: 0, builds: 0, plans: 0, runs: 0 })).toContain("0 kept plans"); // read and empty is not the same as not read
  });
});

describe("conductorOverview: rows the server should never send", () => {
  it("orders by the real time, not by the text of it, and puts a row with no usable time last without disturbing the others", () => {
    const got = conductorOverview(
      [plan("p-late", { updated_at: "2026-12-17T10:00:00.500+00:00" }), plan("p-blank", { updated_at: "" })],
      [run("r-early", "working", { updated_at: "2026-12-17T11:00:00.000000+01:00" }), run("r-junk", "working", { updated_at: "not a date" })],
    );
    // the plan is half a second after the run (the same clock), though its text sorts before the run's
    expect(got.recent.map((r) => r.key)).toEqual(["plan:p-late", "run:r-early", "plan:p-blank", "run:r-junk"]);
    const same = "2026-12-17T10:00:00Z";
    const ties = conductorOverview([plan("a", { updated_at: same }), plan("b", { updated_at: same }), plan("x", { updated_at: "" }), plan("y", { updated_at: "" })], [run("c", "working", { updated_at: same })]);
    expect(ties.recent.map((r) => r.key)).toEqual(["plan:a", "plan:b", "run:c", "plan:x", "plan:y"]);
  });

  it("shows a run whose status it does not know by that word, neutral, with no attention item and no empty brackets in the counts", () => {
    const odd = run("r1", "exploded" as unknown as TaskRunStatus);
    const got = conductorOverview([], [odd]);
    expect(got.recent[0]).toMatchObject({ key: "run:r1", state: "exploded", tone: "neutral", detail: "" });
    expect(got.counts).toBe("1 run");
    expect(attentionItems({ ...quiet, runs: [odd] })).toEqual({ items: [], more: 0 });
  });

  it("gives a paused run with no text, a failed run with no error and a request with no words a plain sentence instead of failing", () => {
    const noQuestion = run("r1", "paused", { pause: { kind: "question", meter: "" } as unknown as TaskRunSummary["pause"] });
    const noBudget = run("r2", "paused", { pause: { kind: "budget", meter: "model" } as unknown as TaskRunSummary["pause"] });
    const details = attentionItems({ ...quiet, runs: [noQuestion, noBudget] }).items.map((i) => i.detail);
    expect(details).toEqual(["Open Task Plan to answer it.", "It has used most of a limit. Open Task Plan to go on or to stop it."]);
    for (const error of [undefined, "", "   \n "]) expect(failedDetail({ error: error as unknown as string })).toBe("Open Task Plan to see why.");
    const untitled = attentionItems({ ...quiet, plans: [ready("p1", { task: undefined as unknown as string })], runs: [run("r3", "failed", { task: null as unknown as string })] });
    expect(untitled.items.map((i) => i.title)).toEqual(["A run failed: (untitled)", "Ready for your approval: (untitled)"]);
    expect(conductorOverview([plan("p1", { task: undefined as unknown as string })], []).recent[0].label).toBe("(untitled)");
  });
});

describe("attentionItems: sentences", () => {
  it("says a plan that is ready has every blocking question answered AND every assumption decided", () => {
    const { items } = attentionItems({ ...quiet, plans: [ready("p1")] });
    expect(items[0].detail).toBe("Every blocking question is answered and every assumption decided. Open Task Plan to read the plan and approve it.");
  });

  it("puts exactly one full stop before 'You can try again.', and none where the error already ends a sentence", () => {
    expect(failedDetail({ error: "Timeout", retryable: true })).toBe("Timeout. You can try again.");
    expect(failedDetail({ error: "Failed (code 2)", retryable: true })).toBe("Failed (code 2). You can try again.");
    expect(failedDetail({ error: "Stopped at step 3  ", retryable: true })).toBe("Stopped at step 3. You can try again.");
    expect(failedDetail({ error: "Timed out.", retryable: true })).toBe("Timed out. You can try again.");
    expect(failedDetail({ error: "Could it be the key?", retryable: true })).toBe("Could it be the key? You can try again.");
    expect(failedDetail({ error: "x".repeat(300), retryable: true })).toBe(`${"x".repeat(199)}… You can try again.`);
    expect(failedDetail({ error: "Open the log", retryable: false })).toBe("Open the log"); // nothing follows it, so nothing is added
  });
});

describe("cuts that count what a person sees", () => {
  it("cuts a request of emoji at 60 characters, never between the two halves of one, and calls a blank or missing one untitled", () => {
    const label = taskLabel("😀".repeat(70));
    expect(Array.from(label)).toHaveLength(60);
    expect(label.endsWith("😀…")).toBe(true);
    expect(label).not.toMatch(lonePair);
    expect(taskLabel("   ")).toBe("(untitled)");
    expect(taskLabel(null)).toBe("(untitled)");
    expect(taskLabel(undefined)).toBe("(untitled)");
  });

  it("cuts a long detail of emoji at 200 characters the same way", () => {
    const detail = failedDetail({ error: "😀".repeat(250) });
    expect(Array.from(detail)).toHaveLength(200);
    expect(detail.endsWith("😀…")).toBe(true);
    expect(detail).not.toMatch(lonePair);
  });
});
