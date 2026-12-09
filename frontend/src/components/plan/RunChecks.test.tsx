import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import type { TaskRunCheckOptions, TaskRunCheckPlan } from "@/lib/types";
import { useRunChecks } from "@/lib/useRunChecks";
import { sampleRun } from "@/test/fixtures";
import { RunChecksChoice, RunChecksList } from "./RunChecks";

afterEach(() => {
  vi.restoreAllMocks();
});

// Slice BB task 5. `made` (checks really made) and `used` (checks that count toward the limit) are DIFFERENT numbers on purpose: a request that could not be made still uses one of the three.
// `checksCountLine` is tested as a function; what was never tested is that the PAGE passes `used` to it and prints `used` in the heading.

const PLAN: TaskRunCheckPlan = { tests: "none", label: "No tests", folder: "", install: false };

describe("the checks the model asked for", () => {
  it("prints how many the model has USED of its limit, and says so when none are left even though fewer were made", () => {
    render(<RunChecksList run={sampleRun({ check_plan: PLAN, checks: { made: 2, used: 3, max: 3, items: [] } })} />);
    expect(screen.getByRole("heading", { name: "Checks the model asked for (3 of 3)" })).toBeTruthy();
    expect(screen.getByText(/2 checks made of up to 3\. No more can be asked for\./)).toBeTruthy();
  });

  it("does not say the limit is used up while the model still has checks left", () => {
    render(<RunChecksList run={sampleRun({ check_plan: PLAN, checks: { made: 1, used: 1, max: 3, items: [] } })} />);
    expect(screen.getByRole("heading", { name: "Checks the model asked for (1 of 3)" })).toBeTruthy();
    expect(screen.queryByText(/No more can be asked for/)).toBeNull();
  });

  it("draws nothing for a run that was started without checks", () => {
    const { container } = render(<RunChecksList run={sampleRun()} />);
    expect(container.innerHTML).toBe("");
  });
});

// The choice before a run starts, drawn with the real hook (the same pairing PlanRun makes). Only the server's answer is replaced.
const OFFER: TaskRunCheckOptions = {
  sandbox: { available: true, reason: "" },
  tests: [],
  not_offered: [],
  sends_output: "The end of the test output goes to the model provider.",
  sends_packages: "Package names go to the public registry.",
  limits: { max_checks: 3, output_chars: 4000, answer_chars: 2000 },
};

function Choice({ repo }: { repo: string }) {
  const checks = useRunChecks("plan1", repo);
  return <RunChecksChoice checks={checks} repoGiven={repo.trim() !== ""} />;
}

describe("the note that the folder changed after it was read", () => {
  it("is said in a live region, so a screen reader announces it when it appears", async () => {
    vi.spyOn(api, "taskRunCheckOptions").mockResolvedValue(OFFER);
    const { rerender } = render(<Choice repo="C:/proj" />);
    fireEvent.click(screen.getByLabelText("Let the model check its own change", { selector: "input" }));
    fireEvent.click(screen.getByRole("button", { name: "Read what this project offers" }));
    await screen.findByText(OFFER.sends_output); // the offer has been read

    rerender(<Choice repo="C:/other" />);

    const words = screen.getAllByRole("status").map((el) => el.textContent);
    expect(words).toContain("The folder in the box has changed since this was read. Read it again before starting.");
  });
});
