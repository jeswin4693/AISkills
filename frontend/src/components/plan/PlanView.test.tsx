import { render, screen, within } from "@testing-library/react";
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

// Slice BZ: the plan says what CODE does about each of its stop triggers, and that the in-app run does not walk the phases. Both come from the server (process.COVER), never from this file.

const COVER = [
  { text: "A question marked blocking is still unanswered.", run: "stops", run_how: "The plan cannot be approved while one has no answer.", suite: "stops", suite_how: "The same: a suite is made only from an approved plan." },
  { text: "A rule from the plan would be broken.", run: "not checked", run_how: "No rule is checked by code.", suite: "not checked", suite_how: "A person reviews each one." },
];

describe("what code does about each stop trigger", () => {
  it("shows a table with one row for each trigger: its words, then what the in-app run does and what a Claude Code suite does", () => {
    render(<PlanView plan={samplePlan({ stop_triggers: COVER.map((c) => c.text), stop_cover: COVER })} />);
    const table = screen.getByRole("table", { name: "Stop triggers" });
    const heads = within(table).getAllByRole("columnheader").map((h) => h.textContent);
    expect(heads).toEqual(["It stops and asks when", "In the in-app run", "In a Claude Code suite"]);
    expect(within(table).getAllByRole("row")).toHaveLength(1 + COVER.length);
    expect(within(table).getByText("A question marked blocking is still unanswered.")).toBeTruthy();
    expect(within(table).getByText("The plan cannot be approved while one has no answer.")).toBeTruthy();
    expect(within(table).getByText("The same: a suite is made only from an approved plan.")).toBeTruthy();
    expect(within(table).getAllByText("not checked")).toHaveLength(2); // a word, not a colour: the status is readable without any style
    expect(within(table).getAllByText("stops")).toHaveLength(2);
  });

  it("falls back to the plain list when the server sent no table (an older server)", () => {
    render(<PlanView plan={samplePlan({ stop_triggers: ["A question marked blocking is still unanswered."] })} />);
    expect(screen.queryByRole("table", { name: "Stop triggers" })).toBeNull();
    expect(screen.getByText("A question marked blocking is still unanswered.")).toBeTruthy();
  });

  it("says under the phases that the in-app run does not walk them, in the server's words", () => {
    render(<PlanView plan={samplePlan({ phases_note: "These phases are walked by the suite only." })} />);
    expect(screen.getByText("These phases are walked by the suite only.")).toBeTruthy();
  });

  it("says no rule is checked by code, not that none is enforced yet", () => {
    render(<PlanView plan={samplePlan()} />);
    expect(screen.getByText("No rule is checked by code")).toBeTruthy();
    expect(screen.queryByText(/None is enforced yet/)).toBeNull();
  });
});
