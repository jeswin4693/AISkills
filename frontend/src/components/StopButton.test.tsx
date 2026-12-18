import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { StopButton } from "./StopButton";

// Slice CK (docs/stop-a-job.md): the one Stop button of the Builder, the Repository page and the Behaviour Scan page. What is pinned here is what a person sees and what it asks of the page:
// it exists only while the job works, a press asks once and says "Stopping…" until the job has really ended, and a refusal is shown in words, not hidden.

afterEach(() => {
  vi.restoreAllMocks();
});

describe("StopButton", () => {
  it("shows its label and calls onStop once", async () => {
    const onStop = vi.fn().mockResolvedValue(undefined);
    render(<StopButton label="Stop this build" working onStop={onStop} />);
    fireEvent.click(screen.getByRole("button", { name: "Stop this build" }));
    await waitFor(() => expect(onStop).toHaveBeenCalledTimes(1));
  });

  it("offers nothing when the job is not working", () => {
    render(<StopButton label="Stop" working={false} onStop={vi.fn()} />);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("after the press it is disabled and says Stopping… until working turns false", async () => {
    const onStop = vi.fn().mockResolvedValue(undefined); // the server answers at once with the job as it is now: still working
    const { rerender } = render(<StopButton label="Stop" working onStop={onStop} />);
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    const stopping = (await screen.findByRole("button", { name: "Stopping…" })) as HTMLButtonElement;
    expect(stopping.disabled).toBe(true);
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();

    rerender(<StopButton label="Stop" working={false} onStop={onStop} />); // the job has ended
    expect(screen.queryByRole("button")).toBeNull();

    rerender(<StopButton label="Stop" working onStop={onStop} />); // a later job: the old press is forgotten
    expect(screen.getByRole("button", { name: "Stop" })).toBeTruthy();
    expect((screen.getByRole("button", { name: "Stop" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("a second click while stopping does nothing", async () => {
    let release: () => void = () => undefined;
    const onStop = vi.fn(() => new Promise<void>((resolve) => (release = resolve))); // the answer is slow
    render(<StopButton label="Stop" working onStop={onStop} />);
    const button = screen.getByRole("button", { name: "Stop" });
    fireEvent.click(button);
    fireEvent.click(button); // a double click, before the page has redrawn
    fireEvent.click(await screen.findByRole("button", { name: "Stopping…" }));
    release();
    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it("a rejected stop shows its words in an alert and the button works again", async () => {
    const onStop = vi.fn().mockRejectedValue(new Error("This build is not going, so there is nothing to stop."));
    render(<StopButton label="Stop this build" working onStop={onStop} />);
    fireEvent.click(screen.getByRole("button", { name: "Stop this build" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("This build is not going, so there is nothing to stop.");
    expect(alert.textContent).toContain("It could not be stopped");
    const again = screen.getByRole("button", { name: "Stop this build" }) as HTMLButtonElement; // not stuck on "Stopping…"
    expect(again.disabled).toBe(false);

    onStop.mockResolvedValueOnce(undefined);
    fireEvent.click(again);
    await waitFor(() => expect(onStop).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull()); // the old refusal is cleared by the new press
  });
});
