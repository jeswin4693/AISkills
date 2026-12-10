import type { PlanSessionView, PlanTokens, TaskApply, TaskApplyPreview, TaskCheck, TaskCheckItem, TaskCheckPreview, TaskPlan, TaskRun, TaskRunPreview, TaskTraceView, TraceRow, TraceTest } from "@/lib/types";

// Sample data for the component tests (slice BB task 5). The shapes are the ones the logic tests already build for themselves (`plan.test.ts`, `taskRun.test.ts`, `applyChange.test.ts`);
// they are copied here so a component test can ask for "a plan" and change only the one thing it is about. Each function takes the fields to change.

const tokens = (): PlanTokens => ({
  budget: 100000, reads: [], dropped: [], read_total: 30665, whole_files_total: 30665, create: [], create_total: 0, fits_budget: true, method: "graph slices",
});

export function samplePlan(over: Partial<TaskPlan> = {}): TaskPlan {
  return {
    created_at: "2026-11-27T10:00:00+00:00", prompt: "x", mode: "model", model: "gemini/some-model", repo: "shop", model_calls: 2, markdown: "# Task plan", source: { kind: "folder" },
    reading: { task_type: "feature", summary: "s", stated: [], constraints: [], out_of_scope: [], declared_risks: [], gaps: [], assumptions: [] },
    mentions: [], tier: { tier: 2, baseline: 2, signals: [], measured: true, note: "" }, tier_name: "Feature or refactor", phases: [], stop_triggers: [], rules: [], rules_found: 0,
    token_plan: tokens(), notes: [], not_checked: [], earlier: [], ...over,
  };
}

export function sampleRun(over: Partial<TaskRun> = {}): TaskRun {
  return {
    id: "ab12cd34ab12cd34ab12cd34ab12cd34", plan_id: "p", status: "done", outcome: "finished", verdict: "The model said it was finished, with no proposed edit.", rev: 1, repo: "demo",
    task: "t", tier: 2, created_at: "2026-12-01T10:00:00.000+00:00", updated_at: "2026-12-01T10:00:00.000+00:00",
    meters: { reading: { used: 10, budget: 100, percent: 10 }, model: { used: 500, cap: 1000, percent: 50, basis: "reported" }, change: { used: 12, cap: 150, percent: 8 } },
    pause: null, error: "", retryable: false, summary: "", proposed: 0, step_count: 0, stopping: false, steps: [], proposals: [], answers: [], refusals: 0, not_run: [],
    limits: { max_steps: 30, max_refusals: 3, max_proposals: 20, warn_percent: 80 }, check_plan: null, checks: { made: 0, used: 0, max: 3, items: [] }, ...over,
  };
}

/** One requirement of a chain check: traced, one design file, one task and one passing test, unless told otherwise. */
export function sampleTraceRow(id = "R1", over: Partial<TraceRow> = {}): TraceRow {
  return { id, criteria: 1, design_files: ["src/util.py"], tasks: ["T1"], traced: true, problems: [], tests: [{ ref: "tests/test_util.py::test_one", found: true, status: "passed" }], ...over };
}

/** A complete chain of two requirements, as the checker answers when every reference lines up. */
export function sampleTrace(over: Partial<TaskTraceView> = {}): TaskTraceView {
  return {
    task: "task-0123abcd", outcome: "complete", rows: [sampleTraceRow("R1"), sampleTraceRow("R2")], problems: [], counts: { passed: 2, failed: 0, "not run": 0, unreported: 0 }, notes: [],
    not_checked: "Not checked: that a design meets its requirement.", attention: [], suite: "task-0123abcd", project: "shop", checked: { allowed_files: true, repository: true }, ...over,
  };
}

/** What the checker answers for a small fix's `test-results.md` when every listed test exists and has one result (the results mode: no requirement rows, a list of tests). */
export function sampleResults(over: Partial<TaskTraceView> = {}): TaskTraceView {
  const tests: TraceTest[] = [
    { ref: "tests/test_util.py::test_one", found: true, status: "passed" },
    { ref: "tests/test_util.py::test_two", found: true, status: "passed" },
  ];
  return {
    task: "task-0123abcd", mode: "results", outcome: "complete", rows: [], tests, tests_left_out: 0, problems: [], counts: { passed: 2, failed: 0, "not run": 0, unreported: 0 }, notes: [],
    not_checked: "Not checked: that these are the right tests.", attention: [], suite: "task-0123abcd", project: "shop", checked: { repository: true }, ...over,
  };
}

export function sampleCheckPreview(over: Partial<TaskCheckPreview> = {}): TaskCheckPreview {
  return {
    run_id: "r", files: ["src/util.py"], copy: { files: 12, bytes: 2048, skipped: {}, refused: "" }, sandbox: { available: true, reason: "ok" }, tests: [], not_offered: [],
    sends: "Nothing leaves this computer.", sends_packages: "Installing sends the names and versions of the packages.",
    limits: { tests_timeout_s: 120, tests_memory: "512m", install_timeout_s: 300, copy_max_files: 5000, copy_max_bytes: 50_000_000, output_chars: 4000 }, not_run: [], ...over,
  };
}

/** A check that has ended, with one check in its list whose printed output is `output`. `item` changes fields of that one check (for example `output_cut`, which a report saved before slice BD lacks). */
export function sampleCheck(output = "", over: Partial<TaskCheck> = {}, item: Partial<TaskCheckItem> = {}): TaskCheck {
  return {
    id: "c".repeat(32), run_id: "r", status: "done", outcome: "syntax_errors", headline: "A file does not compile.", tests_choice: "none", request: { folder: "", install: false },
    created_at: "2026-12-02T10:00:00", updated_at: "2026-12-02T10:00:05", error: "",
    result: {
      outcome: "syntax_errors", checks: [{ id: "compile", title: "Each changed file compiles", status: "failed", detail: "src/util.py does not compile.", output, ...item }],
      tests: { command: null, before: null, after: null, newly_failing: [], compared_by: "" }, copy: { files: 12, bytes: 2048, skipped: {} }, did_not_run: [],
    },
    ...over,
  };
}

/** A plan that is being answered: one question, ALREADY answered (so "Plan again" is allowed unless something else says no), no repository (so no folder is needed). */
export function sampleSession(over: Partial<PlanSessionView> = {}): PlanSessionView {
  return {
    id: "a".repeat(32), status: "open", created_at: "2026-11-27T10:00:00+00:00", updated_at: "2026-11-27T10:00:00+00:00", rev: 3, plan: samplePlan({ repo: "" }),
    questions: [{ index: 0, question: "What should the JSON look like?", why: "w", blocking: true, source: "model", answer: "A list of names.", carried: false }],
    assumptions: [], missing: [], unanswered: [], can_approve: true, approval: null, events: [], origin: null, ...over,
  };
}

export function sampleRunPreview(over: Partial<TaskRunPreview> = {}): TaskRunPreview {
  return {
    plan_id: "p", repo: "demo", tier: 2, reading_budget: 100000, max_model_tokens: 120000, max_changed_lines: 150, allowed: ["src/util.py"], allowed_count: 1, left_out: 0,
    limits: { min_model_tokens: 10000, max_model_tokens: 1000000, max_steps: 30, max_refusals: 3, max_proposals: 20, warn_percent: 80 },
    sends: "File text goes to the model provider.", refuses: ["Secret-looking files."], not_run: [], ...over,
  };
}

export function samplePreview(over: Partial<TaskApplyPreview> = {}): TaskApplyPreview {
  return {
    run_id: "r", allowed: true, reasons: [], files: [{ path: "src/util.py", new: false, added: 2, removed: 1 }], run_status: "done", verdict: "The model said it was finished.",
    digest: "0123456789abcdef", check: null, changed_tests: [], apply: null, local: true, ...over,
  };
}

export function sampleApplied(over: Partial<TaskApply> = {}): TaskApply {
  return {
    id: "a", status: "applied", live: true, created_at: "2026-12-03T10:00:00", updated_at: "2026-12-03T10:00:05", files: [{ path: "src/util.py", new: false, added: 2, removed: 1 }],
    error: "", can_undo: true, can_keep: true, commit: null, ...over,
  };
}
