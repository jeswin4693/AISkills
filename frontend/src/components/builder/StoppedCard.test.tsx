import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { STOPPED_BUILD_SENTENCE } from "@/lib/stopJob";
import type { BuildSession } from "@/lib/types";
import { StoppedCard } from "./StoppedCard";
import { WorkingCard } from "./WorkingCard";

// Slice CK (docs/stop-a-job.md), the Builder: a working build offers "Stop this build", and a build the person stopped is told in words that nothing it made is kept, is never red and never says it
// failed, and offers Try again and Start over.

afterEach(() => {
  vi.restoreAllMocks();
});

const session = (over: Partial<BuildSession> = {}): BuildSession => ({
  id: "s1", kind: "skill", status: "working", description: "Summarise a purchase order", round: 1, max_rounds: 3, with_scripts: false, questions: [], spec: null, result: null,
  error: "", retryable: false, model_calls: 1, notes: [], saved: null, created_at: "2026-12-18T10:00:00+00:00", updated_at: "2026-12-18T10:00:05+00:00", job: null, ...over,
});

describe("WorkingCard", () => {
  it("offers Stop this build and asks the server to stop it, then hands the session back to the page", async () => {
    const working = session();
    const stop = vi.spyOn(api, "stopBuild").mockResolvedValue(working); // the answer is the session as it is now: still working
    const onSession = vi.fn();
    render(<WorkingCard session={working} onSession={onSession} />);
    fireEvent.click(screen.getByRole("button", { name: "Stop this build" }));
    await waitFor(() => expect(onSession).toHaveBeenCalledWith(working));
    expect(stop).toHaveBeenCalledWith("s1");
    expect(screen.getByRole("button", { name: "Stopping…" })).toBeTruthy();
  });
});

describe("StoppedCard", () => {
  const stopped = (over: Partial<BuildSession> = {}) => session({ status: "stopped", error: STOPPED_BUILD_SENTENCE, retryable: true, ...over });

  it("says what the server wrote, is not red and does not say it failed", () => {
    render(<StoppedCard session={stopped()} onSession={vi.fn()} />);
    expect(screen.getByText("Stopped")).toBeTruthy();
    expect(screen.getByText(STOPPED_BUILD_SENTENCE)).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull(); // the bad tone is the red alert
    expect(document.body.textContent ?? "").not.toMatch(/fail|did not finish/i);
  });

  it("falls back to the same words when the server sent none", () => {
    render(<StoppedCard session={stopped({ error: "" })} onSession={vi.fn()} />);
    expect(screen.getByText(STOPPED_BUILD_SENTENCE)).toBeTruthy();
  });

  it("offers Try again, which retries the build, and Start over", async () => {
    const again = stopped({ status: "working", error: "" });
    const retry = vi.spyOn(api, "retry").mockResolvedValue(again);
    const onSession = vi.fn();
    render(<StoppedCard session={stopped()} onSession={onSession} />);
    expect(screen.getByRole("link", { name: "Start over" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(onSession).toHaveBeenCalledWith(again));
    expect(retry).toHaveBeenCalledWith("s1");
  });

  it("shows the words when the retry is refused", async () => {
    vi.spyOn(api, "retry").mockRejectedValue(new Error("Only a build that failed or was stopped can be run again."));
    render(<StoppedCard session={stopped()} onSession={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByText("Only a build that failed or was stopped can be run again.");
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy(); // not stuck busy
  });
});
