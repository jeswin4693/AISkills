import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import type { TaskApplyPreview } from "@/lib/types";
import { sampleApplied, samplePreview, sampleRun } from "@/test/fixtures";
import { PlanApply } from "./PlanApply";

// Slice BB task 5. `applyFormShown` (lib/applyChange.ts) is tested as a function; what was never tested is that the PAGE draws the Apply form exactly when it says so. The server's answer is
// the only thing replaced: `api.taskApplyPreview` is a spy, and the component, its hook and every rule are the real ones.

afterEach(() => {
  vi.restoreAllMocks();
});

const FORM = { name: "Apply the change" };
const KEPT = { status: "kept" as const, live: false, can_undo: false, can_keep: false };

/** Draw the section for a finished run that proposed edits, with the server answering `preview`. */
function open(preview: TaskApplyPreview) {
  vi.spyOn(api, "taskApplyPreview").mockResolvedValue(preview);
  render(<PlanApply run={sampleRun({ proposed: 2, status: "done" })} />);
}

describe("the Apply form", () => {
  it("is drawn for a change that was never applied", async () => {
    open(samplePreview({ apply: null }));
    expect(await screen.findByRole("button", FORM)).toBeTruthy();
  });

  it("is not drawn while the folder holds a change that can still be taken back", async () => {
    open(samplePreview({ apply: sampleApplied({ status: "applied", live: true }) }));
    await screen.findByText(/Applied at/); // the section has been drawn from the answer
    expect(screen.queryByRole("button", FORM)).toBeNull();
  });

  it("is drawn again after Keep when the server says another apply is possible (an interrupted apply that had written nothing)", async () => {
    open(samplePreview({ allowed: true, apply: sampleApplied(KEPT) }));
    await screen.findByText(/This change was kept/);
    expect(screen.getByRole("button", FORM)).toBeTruthy();
  });

  it("stays hidden after Keep when the server says nothing more can be applied", async () => {
    open(samplePreview({ allowed: false, reasons: ["This change was kept."], apply: sampleApplied(KEPT) }));
    await screen.findByText(/The saved originals are gone/);
    expect(screen.queryByRole("button", FORM)).toBeNull();
  });
});

// Slice BB task 5 (smaller issue "AX": a read that failed after the section was already showing a change said nothing, so the old reading looked current).
describe("reading the change again", () => {
  const AGAIN = { name: "Read the change again" };
  const run = () => sampleRun({ proposed: 2, status: "done" });

  it("says so when it fails, with the server's words, and keeps showing the last reading", async () => {
    vi.spyOn(api, "taskApplyPreview").mockResolvedValueOnce(samplePreview()).mockRejectedValueOnce(new Error("The server did not answer."));
    render(<PlanApply run={run()} />);
    await screen.findByRole("button", FORM);

    fireEvent.click(screen.getByRole("button", AGAIN));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("The change could not be read again");
    expect(alert.textContent).toContain("The server did not answer.");
    expect(alert.textContent).toContain("may be out of date");
    expect(screen.getByRole("button", FORM)).toBeTruthy(); // what was shown stays: the server judges every action again
  });

  it("takes the warning away when a later reading works", async () => {
    vi.spyOn(api, "taskApplyPreview")
      .mockResolvedValueOnce(samplePreview())
      .mockRejectedValueOnce(new Error("The server did not answer."))
      .mockResolvedValueOnce(samplePreview());
    render(<PlanApply run={run()} />);
    await screen.findByRole("button", FORM);
    fireEvent.click(screen.getByRole("button", AGAIN));
    await screen.findByRole("alert");

    fireEvent.click(screen.getByRole("button", AGAIN));

    await vi.waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  });
});
