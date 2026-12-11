import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import type { TaskCheck } from "@/lib/types";
import { sampleCheck, sampleCheckPreview, sampleRun } from "@/test/fixtures";
import { PlanCheck } from "./PlanCheck";

// Slice BT (docs/stop-a-check.md): a working check can be stopped from the page. What is pinned here is what a person sees and what the page asks of the server: the button exists only while the
// check works, a press asks the server once and says "Stopping…", a stopped check says in words that nothing it found is shown, and a refusal is shown, not hidden.

afterEach(() => {
  vi.restoreAllMocks();
});

const STOPPED_WORDS = "You stopped this check before it finished. Nothing it found is shown, because part of a check is not a check.";

const working = (): TaskCheck => sampleCheck("", { status: "working", outcome: "", headline: "", result: null });
const stopped = (): TaskCheck => sampleCheck("", { status: "stopped", outcome: "", headline: "", result: null, error: STOPPED_WORDS });

/** Draw the section for a finished run, with this check as the one shown (the list holds just it). */
async function openWith(check: TaskCheck) {
  vi.spyOn(api, "taskCheckPreview").mockResolvedValue(sampleCheckPreview());
  vi.spyOn(api, "taskChecks").mockResolvedValue([check]);
  const read = vi.spyOn(api, "taskCheck").mockResolvedValue(check);
  render(<PlanCheck run={sampleRun({ proposed: 2, status: "done" })} />);
  await screen.findByLabelText("The check");
  return read;
}

describe("stopping a check that works", () => {
  it("offers Stop only while the check works", async () => {
    await openWith(working());
    expect(screen.getByRole("button", { name: "Stop this check" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Delete this check" })).toBeNull(); // a working check is not deleted: it is stopped
  });

  it("offers no Stop for a check that has ended, whichever way", async () => {
    await openWith(sampleCheck("x"));
    expect(screen.queryByRole("button", { name: "Stop this check" })).toBeNull();
  });

  it("asks the server once, then says Stopping… and cannot be pressed again", async () => {
    await openWith(working());
    const stop = vi.spyOn(api, "stopTaskCheck").mockResolvedValue(working()); // the server answers with the check as it is now: still working
    fireEvent.click(screen.getByRole("button", { name: "Stop this check" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Stopping…" })).toBeTruthy());
    expect(stop).toHaveBeenCalledTimes(1);
    expect(stop).toHaveBeenCalledWith(sampleRun().id, working().id);
    expect((screen.getByRole("button", { name: "Stopping…" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("says in words when the server refuses, and lets the person press again", async () => {
    await openWith(working());
    vi.spyOn(api, "stopTaskCheck").mockRejectedValue(new Error("This check is not going, so there is nothing to stop."));
    fireEvent.click(screen.getByRole("button", { name: "Stop this check" }));
    await screen.findByText("This check is not going, so there is nothing to stop.");
    expect(screen.getByText("The check could not be stopped")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Stop this check" })).toBeTruthy(); // not stuck on "Stopping…"
  });
});

describe("a check that was stopped", () => {
  it("says it was stopped, shows no verdict and no report, and offers to delete it", async () => {
    await openWith(stopped());
    expect(screen.getByText("Stopped")).toBeTruthy(); // the badge
    expect(screen.getByText(STOPPED_WORDS)).toBeTruthy();
    expect(screen.queryByText("What the tool printed")).toBeNull();
    expect(screen.queryByRole("button", { name: "Stop this check" })).toBeNull();
    expect(screen.getByRole("button", { name: "Delete this check" })).toBeTruthy();
  });

  it("is not called a failure", async () => {
    await openWith(stopped());
    expect(screen.queryByText("Did not finish")).toBeNull();
    expect(screen.queryByText("The check did not finish")).toBeNull();
  });
});
