import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { samplePlan } from "@/test/fixtures";
import { PlanView } from "./PlanView";

// Slice BB task 5. `namedHeading` (lib/plan.ts) is tested as a function; what was never tested is that the PAGE prints what it returns.

describe("the plan's list of named code", () => {
  it("says the names were looked up in the request AND the answers when the plan was made again", () => {
    render(<PlanView plan={samplePlan({ earlier: [{ question: "Which file?", answer: "the ledger" }] })} />);
    expect(screen.getByRole("heading", { name: "Code your request and answers name (matched in the repository)" })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: /^Code your request names/ })).toBeNull();
  });

  it("says only the request for a plan made from the request alone", () => {
    render(<PlanView plan={samplePlan()} />);
    expect(screen.getByRole("heading", { name: "Code your request names (matched in the repository)" })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: /request and answers name/ })).toBeNull();
  });
});
