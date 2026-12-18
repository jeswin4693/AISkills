import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { STOPPED_SCAN_SENTENCE } from "@/lib/stopJob";
import type { ScanRun } from "@/lib/types";
import { ScanResultView } from "./ScanResult";

// Slice CK (docs/stop-a-job.md), the Behaviour Scan: a working scan offers "Stop this scan", and a scan the person stopped shows no result and no red alert, says in words that nothing it found is
// shown, and offers "Run it again".

afterEach(() => {
  vi.restoreAllMocks();
});

const scan = (over: Partial<ScanRun> = {}): ScanRun => ({
  id: "r1", status: "working", kind: "skill", name: "po-summary", version: 1, tag: "v1", content_hash: "abc", runs: 1, scenarios: 5, control: true, draft: true,
  progress: { done: 2, total: 5 }, result: null, error: "", retryable: false, created_at: "2026-12-18T10:00:00+00:00", updated_at: "2026-12-18T10:00:05+00:00", ...over,
});

const view = (run: ScanRun, extra: { onStop?: () => Promise<unknown>; onRetry?: () => void } = {}) =>
  render(<ScanResultView run={run} latestVersion={1} onRetry={extra.onRetry ?? vi.fn()} retrying={false} onStop={extra.onStop ?? vi.fn().mockResolvedValue(undefined)} />);

describe("a scan that works", () => {
  it("offers Stop this scan and asks the page to stop it", async () => {
    const onStop = vi.fn().mockResolvedValue(undefined);
    view(scan(), { onStop });
    fireEvent.click(screen.getByRole("button", { name: "Stop this scan" }));
    await waitFor(() => expect(onStop).toHaveBeenCalledTimes(1));
    expect(screen.getByRole("button", { name: "Stopping…" })).toBeTruthy();
  });
});

describe("a scan that was stopped", () => {
  const stopped = (over: Partial<ScanRun> = {}) => scan({ status: "stopped", error: STOPPED_SCAN_SENTENCE, retryable: true, ...over });

  it("says it was stopped, shows no result, is not red and does not say it did not finish", () => {
    view(stopped());
    expect(screen.getByText("Stopped")).toBeTruthy();
    expect(screen.getByText(STOPPED_SCAN_SENTENCE)).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText("The scan did not finish")).toBeNull();
    expect(screen.queryByRole("button", { name: "Stop this scan" })).toBeNull();
    expect(screen.queryByText("Findings")).toBeNull();
  });

  it("falls back to the same words when the server sent none", () => {
    view(stopped({ error: "" }));
    expect(screen.getByText(STOPPED_SCAN_SENTENCE)).toBeTruthy();
  });

  it("offers Run it again", () => {
    const onRetry = vi.fn();
    view(stopped(), { onRetry });
    fireEvent.click(screen.getByRole("button", { name: "Run it again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("a scan that failed on its own is still the red alert (the stop did not take its place)", () => {
    view(scan({ status: "failed", error: "The model could not be reached.", retryable: true }));
    expect(screen.getByRole("alert").textContent).toContain("The scan did not finish");
  });
});
