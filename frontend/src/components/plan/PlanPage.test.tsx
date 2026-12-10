import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { NOTHING_TO_TRACE } from "@/lib/taskTrace";
import type { PlanPhase, PlanSummary, ProviderStatus } from "@/lib/types";
import { samplePlan, sampleSession } from "@/test/fixtures";
import { PlanPage } from "./PlanPage";

// Slice BB task 5. The whole Task Plan page is drawn, with the server's answers replaced by spies. This one checks that the page tells the Plan again button whether a model is set up.

beforeAll(() => {
  // jsdom has no layout, so it has no scrollIntoView; the page calls it when a plan opens.
  Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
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

// ---- slice BL: section 12 follows the plan's own phases ------------------------------------------------------------------------------------

const phase = (id: string): PlanPhase => ({ id, title: id, reads: "", writes: "", gate: "", approval: false });
const TIERS: Record<string, string[]> = {
  "0": ["intake", "change", "verify", "report"],
  "1": ["intake", "reproduce", "fix", "test", "review", "report"],
  "2": ["intake", "requirements", "design", "tasks", "implement", "test", "review", "report"],
};

/** An approved plan whose tier has these phases, opened on the page. The other sections of an approved plan ask the server for their own things: every request is refused, so they show their own errors and the test looks only at section 12. */
async function openedApproved(ids: string[]) {
  vi.stubGlobal("fetch", () => Promise.reject(new Error("offline")));
  vi.spyOn(api, "provider").mockResolvedValue(READY);
  vi.spyOn(api, "keptPlans").mockResolvedValue([{ ...SUMMARY, status: "approved", approved_at: "2026-12-10T10:00:00+00:00" }]);
  vi.spyOn(api, "keptPlan").mockResolvedValue(
    sampleSession({
      status: "approved",
      approval: { approved_at: "2026-12-10T10:00:00+00:00", fingerprint: "0123456789abcdef".repeat(4), tier: 1, intact: true },
      plan: samplePlan({ repo: "", phases: ids.map(phase) }),
    }),
  );
  render(<PlanPage />);
  fireEvent.click(await screen.findByRole("button", { name: "Open" }));
}

describe("section 12 of an approved plan on the Task Plan page", () => {
  it("is the results check for a plan whose phases have a test phase and no requirements phase: a small fix", async () => {
    await openedApproved(TIERS["1"]);
    expect(await screen.findByRole("heading", { name: "12. Do the test results line up?" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Check the test results" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Check the task files" })).toBeNull();
  });

  it("is the chain for a plan with a requirements phase: a feature", async () => {
    await openedApproved(TIERS["2"]);
    expect(await screen.findByRole("heading", { name: "12. Do the task files line up?" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Check the task files" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Check the test results" })).toBeNull();
  });

  it("says there is nothing to trace, and offers no check, for a plan with neither: a trivial change", async () => {
    await openedApproved(TIERS["0"]);
    expect(await screen.findByText(NOTHING_TO_TRACE)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Check the task files" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Check the test results" })).toBeNull();
  });
});

