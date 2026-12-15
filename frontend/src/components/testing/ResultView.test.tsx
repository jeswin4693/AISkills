import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { EvalAttempt, EvalCase, EvalResult, EvalRun } from "@/lib/types";
import { ResultView } from "./ResultView";

// Slice BY. A case that only says what the reply must NOT do passes when the model says nothing, so the server marks it weak and leaves it out of the count a verdict needs.
// The page must say so, and must never contradict itself ("Only 3 test cases could be run. At least 3 are needed"). Nothing is sent: no request is made in these tests.

const attempt: EvalAttempt = { passed: 1, runs: 1, tries: [{ reply: "r", cut: false, passed: true, checks: [] }] };
const kase = (name: string, weak?: boolean): EvalCase => ({
  name, kind: "edge", message: "m", message_cut: false, with_skill: attempt, baseline: attempt, ...(weak === undefined ? {} : { weak }),
});
// a case the server marked weak, one it marked not weak, and one from a result saved before slice BY (no flag at all)
const cases = (n: number, weakNames: string[] = []) =>
  Array.from({ length: n }, (_, i) => {
    const name = `case ${i + 1}`;
    return kase(name, weakNames.includes(name) ? true : i % 2 === 1 ? false : undefined);
  });

function show(outcome: EvalResult["outcome"], n: number, weakCases?: number, weakNames: string[] = []) {
  const result: EvalResult = {
    outcome, verdict: "v", limits: "The limits.", runnable: true, reason: "", runs: 3, calls: 6, skill_tokens: 100, min_cases: 3,
    with_skill: { passed: n, total: n }, baseline: { passed: 1, total: n }, skipped: [], cases: cases(n, weakNames), ...(weakCases === undefined ? {} : { weak_cases: weakCases }),
  };
  const run: EvalRun = {
    id: "r1", status: "done", kind: "skill", name: "s", version: 1, tag: "v1", content_hash: "h", runs: 3, baseline: true,
    progress: { done: n, total: n }, result, error: "", retryable: false, created_at: "t", updated_at: "t",
  };
  render(<ResultView run={run} latestVersion={1} onRetry={vi.fn()} retrying={false} />);
}

const NOTE = /only say what the reply must not do/;

describe("a result with weak cases", () => {
  it("says in the headline how many cases count when weak ones are why there were too few, and does not say it twice", () => {
    show("too_few", 3, 1);
    expect(screen.getByText("Too few test cases to say")).toBeTruthy();
    expect(screen.getByText(/Only 2 of the 3 test cases ask for anything the reply must contain/)).toBeTruthy();
    expect(screen.queryByText(NOTE)).toBeNull();
    expect(screen.queryByText(/Only 3 test cases could be run/)).toBeNull(); // the contradiction this slice removes
  });

  it("adds a note under a verdict that was reached with enough strong cases", () => {
    show("helped", 4, 1);
    expect(screen.getByText("The skill helped")).toBeTruthy();
    expect(screen.getByText(/1 of the 4 test cases only say what the reply must not do, so a reply that says nothing useful passes it/)).toBeTruthy();
  });

  it("says nothing extra when no case is weak, or when the result was saved before the server counted them", () => {
    show("helped", 3, 0);
    expect(screen.queryByText(NOTE)).toBeNull();
  });

  it("says nothing extra for a result saved before slice BY, which has no count at all", () => {
    show("helped", 3);
    expect(screen.queryByText(NOTE)).toBeNull();
  });

  it("adds no note when nothing was run", () => {
    show("not_run", 3, 3);
    expect(screen.queryByText(NOTE)).toBeNull();
  });
});

describe("the case rows of a result", () => {
  const BADGE = "asks for nothing the reply must contain";

  it("name the weak case itself, so a person need not work out which one the note means", () => {
    show("too_few", 3, 1, ["case 1"]);
    expect(screen.getAllByText(BADGE)).toHaveLength(1);
    const row = screen.getByText("case 1").closest("li") as HTMLElement;
    expect(within(row).getByText(BADGE)).toBeTruthy();
    expect(within(screen.getByText("case 2").closest("li") as HTMLElement).queryByText(BADGE)).toBeNull(); // the server said weak: false
    expect(within(screen.getByText("case 3").closest("li") as HTMLElement).queryByText(BADGE)).toBeNull(); // an older result: no flag, no claim
  });

  it("show no badge on any case of a result that has no weak case", () => {
    show("helped", 3, 0);
    expect(screen.queryByText(BADGE)).toBeNull();
  });
});
