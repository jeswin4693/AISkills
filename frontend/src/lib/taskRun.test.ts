import { describe, expect, it } from "vitest";
import { ApiError } from "./api";
import {
  CONSENT_LABEL, canRetry, canStart, capProblem, capValue, downloadName, headline, isFinal, meterLabel, meterTone, needsReload, pauseActions, pollAfterRun, proposalLine, runLine, startBody,
  statusLabel, stepLine, stopState,
} from "./taskRun";
import type { TaskRun, TaskRunStatus, TaskRunStep } from "./types";

function run(over: Partial<TaskRun> = {}): TaskRun {
  return {
    id: "ab12cd34ab12cd34ab12cd34ab12cd34", plan_id: "p", status: "done", outcome: "finished", verdict: "The model said it was finished, with no proposed edit.", rev: 1, repo: "demo",
    task: "t", tier: 2, created_at: "2026-12-01T10:00:00.000+00:00", updated_at: "2026-12-01T10:00:00.000+00:00",
    meters: { reading: { used: 10, budget: 100, percent: 10 }, model: { used: 500, cap: 1000, percent: 50, basis: "reported" }, change: { used: 12, cap: 150, percent: 8 } },
    pause: null, error: "", retryable: false, summary: "", proposed: 0, step_count: 0, stopping: false, steps: [], proposals: [], answers: [], refusals: 0, not_run: [],
    limits: { max_steps: 30, max_refusals: 3, max_proposals: 20, warn_percent: 80 }, check_plan: null, checks: { made: 0, used: 0, max: 3, items: [] }, ...over,
  };
}

const step = (over: Partial<TaskRunStep> = {}): TaskRunStep => ({ n: 1, action: "read_file", path: "src/a.py", first_line: 0, last_line: 0, result: "", refused: false, tokens: 0, shown_tokens: 0, ...over });

describe("the budget marks", () => {
  it("is ok below 80, a warning from 80, and over from 100", () => {
    expect([0, 79, 80, 99, 100, 140].map(meterTone)).toEqual(["ok", "ok", "warn", "warn", "over", "over"]);
  });

  it("says what each meter counts, and whether the model's number was reported or estimated", () => {
    expect(meterLabel("reading", run().meters)).toBe("10 of 100 estimated tokens read (10%)");
    expect(meterLabel("model", run().meters)).toBe("500 of 1,000 tokens, as reported by the model's provider (50%)");
    const m = (basis: "" | "estimated" | "mixed") => meterLabel("model", run({ meters: { ...run().meters, model: { ...run().meters.model, basis } } }).meters);
    expect(m("estimated")).toContain("estimated: the provider reported none");
    expect(m("mixed")).toContain("partly estimated");
    expect(m("")).toContain("none yet");
  });
});

describe("starting", () => {
  const ok = { approved: true, repo: "C:\\code\\demo", consent: true, going: false, busy: false };

  it("can start when the plan is approved, a folder is given and the consent is ticked", () => {
    expect(canStart(ok)).toBeNull();
  });

  it("says why it cannot, first reason first", () => {
    expect(canStart({ ...ok, approved: false })).toMatch(/approve/i);
    expect(canStart({ ...ok, repo: "   " })).toMatch(/folder/i);
    expect(canStart({ ...ok, consent: false })).toMatch(/nothing is sent/i);
    expect(canStart({ ...ok, going: true })).toMatch(/already/i);
    expect(canStart({ ...ok, busy: true })).toMatch(/starting/i);
  });

  it("the consent says that file contents are sent to the model, and that a secret in an ordinary name would be", () => {
    expect(CONSENT_LABEL).toMatch(/contents of the files/);
    expect(CONSENT_LABEL).toMatch(/secret/);
  });

  it("reads the limit: empty means the default, a whole number in range is kept, anything else is explained", () => {
    expect(capProblem("", 10_000, 2_000_000)).toBeNull();
    expect(capProblem("  ", 10_000, 2_000_000)).toBeNull();
    expect(capProblem("120,000", 10_000, 2_000_000)).toBeNull();
    expect(capProblem("abc", 10_000, 2_000_000)).toMatch(/whole number/);
    expect(capProblem("1.5", 10_000, 2_000_000)).toMatch(/whole number/);
    expect(capProblem("5", 10_000, 2_000_000)).toMatch(/between 10,000 and 2,000,000/);
    expect(capProblem("9999999", 10_000, 2_000_000)).toMatch(/between/);
    expect([capValue(""), capValue(" 120,000 "), capValue("40000")]).toEqual([null, 120_000, 40_000]);
  });

  it("builds the request with the consent as the person ticked it", () => {
    expect(startBody("p1", "  C:\\code\\demo ", "50,000", true)).toEqual({ plan_id: "p1", repo: "C:\\code\\demo", max_model_tokens: 50_000, confirm_contents_sent: true });
    expect(startBody("p1", "x", "", false)).toEqual({ plan_id: "p1", repo: "x", max_model_tokens: null, confirm_contents_sent: false });
  });
});

describe("a run that waits", () => {
  it("offers an answer and stop for a question, continue and stop for a budget, and nothing when it is not paused", () => {
    expect(pauseActions(run({ status: "paused", pause: { kind: "question", meter: "", text: "Which?" } }))).toEqual(["answer", "stop"]);
    expect(pauseActions(run({ status: "paused", pause: { kind: "budget", meter: "model", text: "80%" } }))).toEqual(["continue", "stop"]);
    for (const status of ["working", "done", "stopped", "failed"] as TaskRunStatus[]) expect(pauseActions(run({ status, pause: null }))).toEqual([]);
    expect(pauseActions(run({ status: "paused", pause: null }))).toEqual([]);
  });

  it("polls only while the model is being asked: a pause waits for a person", () => {
    expect([pollAfterRun("working"), pollAfterRun("paused"), pollAfterRun("done"), pollAfterRun("stopped"), pollAfterRun("failed")]).toEqual([1500, null, null, null, null]);
  });

  it("is final when done or stopped, and can be tried again only when it failed in a way trying again can fix", () => {
    expect([isFinal(run({ status: "done" })), isFinal(run({ status: "stopped" })), isFinal(run({ status: "paused" })), isFinal(run({ status: "failed" }))]).toEqual([true, true, false, false]);
    expect([canRetry(run({ status: "failed", retryable: true })), canRetry(run({ status: "failed", retryable: false })), canRetry(run({ status: "done", retryable: true }))]).toEqual([true, false, false]);
  });
});

describe("a click that met a run that had moved", () => {
  it("offers a reload for a 409 and for nothing else (found by the independent review: the page said to reload and gave no way to)", () => {
    expect(needsReload(new ApiError(409, "This run was changed in another window. Reload it to see where it stands."))).toBe(true);
    for (const other of [new ApiError(400, "x"), new ApiError(404, "x"), new ApiError(0, "x"), new Error("x"), "x", undefined]) expect(needsReload(other)).toBe(false);
  });
});

describe("what the page says", () => {
  it("shows the server's verdict, says working while it works, and adds the error to a failure", () => {
    expect(headline(run())).toBe("The model said it was finished, with no proposed edit.");
    expect(headline(run({ status: "working", verdict: "The run has not ended." }))).toMatch(/^Working/);
    expect(headline(run({ status: "failed", outcome: "failed", verdict: "The run could not go on.", error: "The key was refused." }))).toBe("The run could not go on. The key was refused.");
  });

  it("never calls a run safe or right in any state it makes up itself", () => {
    const words = /\b(safe|correct|right|success|verified)\b/i;
    for (const status of ["working", "paused", "done", "stopped", "failed"] as TaskRunStatus[]) {
      expect(statusLabel(status)).not.toMatch(words);
      expect(headline(run({ status, verdict: "Stopped at a budget limit.", error: "" }))).not.toMatch(words);
    }
    expect(headline(run({ status: "working", stopping: true }))).not.toMatch(words);
  });

  it("says a stop was asked and the run is ending, and offers Stop only while the model is being asked", () => {
    expect(headline(run({ status: "working", stopping: true }))).toMatch(/^Stopping after this step/);
    expect(headline(run({ status: "working", stopping: false }))).toMatch(/^Working/);
    expect([stopState(run({ status: "working" })), stopState(run({ status: "working", stopping: true }))]).toEqual(["can", "stopping"]);
    for (const status of ["paused", "done", "stopped", "failed"] as TaskRunStatus[]) expect(stopState(run({ status }))).toBeNull(); // a pause has its own Stop here button
  });

  it("describes the size of the change in lines", () => {
    expect(meterLabel("change", run().meters)).toBe("12 of 150 lines changed (8%)");
  });

  it("describes a step and a proposal in a line", () => {
    expect(stepLine(step({ n: 1, first_line: 1, last_line: 40 }))).toBe("1. Read src/a.py lines 1-40");
    expect(stepLine(step({ n: 2, first_line: 5, last_line: 0 }))).toBe("2. Read src/a.py lines 5-end");
    expect(stepLine(step({ n: 3, action: "propose_edit", path: "src/a.py" }))).toBe("3. Propose an edit to src/a.py");
    expect(stepLine(step({ n: 3, action: "replace_text", path: "src/a.py" }))).toBe("3. Change part of src/a.py");
    expect(stepLine(step({ n: 4, action: "ask", path: "" }))).toBe("4. Ask you a question");
    expect(stepLine(step({ n: 5, action: "list_folder", path: "" }))).toBe("5. List the project folder");
    expect(stepLine(step({ n: 6, refused: true, path: ".env" }))).toBe("6. Read .env (refused)");
    expect(proposalLine({ path: "a.py", added: 3, removed: 1, new: false })).toBe("a.py: 3 lines added, 1 removed");
    expect(proposalLine({ path: "b.py", added: 2, removed: 0, new: true })).toBe("b.py: a new file, 2 lines added");
  });

  it("names the patch file and the run in the list of earlier runs", () => {
    expect(downloadName(run())).toBe("task-run-ab12cd34.patch");
    expect(runLine(run({ status: "paused", step_count: 4, proposed: 1 }))).toMatch(/Waiting for you · 4 steps · 1 file with a proposed edit$/);
    expect(runLine(run({ status: "done", step_count: 1, proposed: 0 }))).toMatch(/Finished · 1 step · no proposed edit$/);
  });
});
