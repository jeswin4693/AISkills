import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { EMPTY_FORM } from "@/lib/plan";
import { sampleSession } from "@/test/fixtures";
import { PlanAnswers } from "./PlanAnswers";

// Slice BB task 5 (smaller issue "AO": the Plan again button did not know whether a model was set up). `replanBlocked` is tested as a function; this tests that the PAGE passes it the model's state
// and shows the reason. Nothing is sent: no request is made in these tests.

const BUTTON = { name: "Plan again with my answers" };
const REASON = /No AI model is set up, and planning again asks one/;

function open(props: { modelMissing?: boolean; noAi?: boolean } = {}) {
  render(
    <PlanAnswers view={sampleSession()} onView={vi.fn()} onDirty={vi.fn()} form={{ ...EMPTY_FORM, noAi: props.noAi ?? false }} onReplan={vi.fn()} modelMissing={props.modelMissing} />,
  );
  return screen.getByRole("button", BUTTON) as HTMLButtonElement;
}

describe("the Plan again button and the model", () => {
  it("is off, with the reason beside it, when no model is set up and the form would ask one", () => {
    const button = open({ modelMissing: true });
    expect(button.disabled).toBe(true);
    expect(screen.getByText(REASON)).toBeTruthy();
  });

  it("is on when the form says no model is used, even though none is set up", () => {
    const button = open({ modelMissing: true, noAi: true });
    expect(button.disabled).toBe(false);
    expect(screen.queryByText(REASON)).toBeNull();
  });

  it("is on when a model is set up, or when that is not known", () => {
    expect(open().disabled).toBe(false);
  });
});
