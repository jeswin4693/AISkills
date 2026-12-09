import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { CONSENT_LABEL } from "@/lib/taskRun";
import { sampleRunPreview } from "@/test/fixtures";
import { PlanRun } from "./PlanRun";

// Slice BB task 5 (smaller issue "AW Minor": a screen reader was never told why Start is off). Only the server's two answers are replaced; the component and every rule are the real ones.

afterEach(() => {
  vi.restoreAllMocks();
});

async function open(repoHint = "") {
  vi.spyOn(api, "taskRunPreview").mockResolvedValue(sampleRunPreview());
  vi.spyOn(api, "taskRuns").mockResolvedValue([]);
  render(<PlanRun planId="p" repoHint={repoHint} />);
  await screen.findByRole("button", { name: "Start the run" });
}

/** The live regions (`role="status"`) on the page that say anything. */
const spoken = (): string[] => screen.queryAllByRole("status").map((el) => el.textContent ?? "").filter((t) => t !== "");

describe("why Start is off", () => {
  it("is said in a live region, so a screen reader announces it", async () => {
    await open();
    expect(spoken()).toContain("Give the folder the plan was made for.");
  });

  it("is said in the SAME region when it changes, and the region stays (empty) when nothing is missing, so the next reason is announced too", async () => {
    await open();
    const region = screen.getAllByRole("status").find((el) => el.textContent === "Give the folder the plan was made for.");
    expect(region).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Folder or GitHub link the plan was made for"), { target: { value: "C:/proj" } });
    expect(region!.textContent).toBe("Tick the box above: nothing is sent until you do.");

    fireEvent.click(screen.getByLabelText(CONSENT_LABEL));
    expect(region!.textContent).toBe("");
    expect(region!.isConnected).toBe(true);
    expect((screen.getByRole("button", { name: "Start the run" }) as HTMLButtonElement).disabled).toBe(false);
  });
});
