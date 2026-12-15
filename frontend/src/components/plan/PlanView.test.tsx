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
  { text: "A question marked blocking is still unanswered.", run: "stops", run_how: "The plan cannot be approved while one has no answer.", suite: "partly", suite_how: "Only with the hook." },
  { text: "A rule from the plan would be broken.", run: "not checked", run_how: "No rule is checked by code.", suite: "cannot happen", suite_how: "A person reviews each one." },
];

describe("what code does about each stop trigger", () => {
  it("shows a table with one row for each trigger: its words, then what the in-app run does and what a Claude Code suite does", () => {
    render(<PlanView plan={samplePlan({ stop_triggers: COVER.map((c) => c.text), stop_cover: COVER })} />);
    const table = screen.getByRole("table", { name: "Stop triggers" });
    const heads = within(table).getAllByRole("columnheader").map((h) => h.textContent);
    expect(heads).toEqual(["It stops and asks when", "In the in-app run", "In a Claude Code suite"]);
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(1 + COVER.length);
    COVER.forEach((c, i) => {
      const cells = within(rows[i + 1]).getAllByRole("cell").map((td) => td.textContent); // the in-app run's column first, then the suite's: a status is a word, readable without any style
      expect(cells).toEqual([c.text, `${c.run}: ${c.run_how}`, `${c.suite}: ${c.suite_how}`]);
    });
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

  it("says no rule is checked by code, not that none is enforced yet, and points to the table instead of claiming one list", () => {
    render(<PlanView plan={samplePlan()} />);
    expect(screen.getByText("No rule is checked by code")).toBeTruthy();
    expect(screen.queryByText(/None is enforced yet/)).toBeNull();
    expect(screen.queryByText(/one list only/)).toBeNull();
    expect(screen.getByText(/What code does hold to is in the table of stop triggers in section 3\./)).toBeTruthy();
  });
});
