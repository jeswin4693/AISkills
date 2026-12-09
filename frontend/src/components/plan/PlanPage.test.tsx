import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import type { PlanSummary, ProviderStatus } from "@/lib/types";
import { sampleSession } from "@/test/fixtures";
import { PlanPage } from "./PlanPage";

// Slice BB task 5. The whole Task Plan page is drawn, with the server's answers replaced by spies. This one checks that the page tells the Plan again button whether a model is set up.

beforeAll(() => {
  // jsdom has no layout, so it has no scrollIntoView; the page calls it when a plan opens.
  Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
  vi.restoreAllMocks();
});

const SUMMARY: PlanSummary = {
  id: "a".repeat(32), status: "open", created_at: "2026-11-27T10:00:00+00:00", updated_at: "2026-11-27T10:00:00+00:00", approved_at: null, task: "Add a JSON export", repo: "", mode: "model",
  readable: true, origin: null,
};
const READY: ProviderStatus = { configured: true, provider: "gemini", model: "some-model", detail: "" };
const NONE: ProviderStatus = { configured: false, provider: "", model: "", detail: "No key was found." };

/** Draw the page with one kept plan, open it, and give back the Plan again button. */
async function openedPlan(provider: Promise<ProviderStatus>) {
  vi.spyOn(api, "provider").mockReturnValue(provider);
  vi.spyOn(api, "keptPlans").mockResolvedValue([SUMMARY]);
  vi.spyOn(api, "keptPlan").mockResolvedValue(sampleSession());
  render(<PlanPage />);
  fireEvent.click(await screen.findByRole("button", { name: "Open" }));
  return (await screen.findByRole("button", { name: "Plan again with my answers" })) as HTMLButtonElement;
}

const REASON = /No AI model is set up, and planning again asks one/;

describe("the Plan again button on the Task Plan page", () => {
  it("is off, and says why, when the page read the model's status and none is set up", async () => {
    const button = await openedPlan(Promise.resolve(NONE));
    await vi.waitFor(() => expect(button.disabled).toBe(true));
    expect(screen.getByText(REASON)).toBeTruthy();
  });

  it("is on when a model is set up", async () => {
    const button = await openedPlan(Promise.resolve(READY));
    await vi.waitFor(() => expect(screen.queryByText(/Makes a new plan from the request and your answers/)).toBeTruthy());
    expect(button.disabled).toBe(false);
    expect(screen.queryByText(REASON)).toBeNull();
  });

  it("is on when the status could not be read: the server decides, with its own words", async () => {
    const button = await openedPlan(Promise.reject(new Error("The server did not answer.")));
    await vi.waitFor(() => expect(screen.queryByText(/Makes a new plan from the request and your answers/)).toBeTruthy());
    expect(button.disabled).toBe(false);
    expect(screen.queryByText(REASON)).toBeNull();
  });
});
