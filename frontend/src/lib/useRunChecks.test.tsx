import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "./api";
import type { TaskRunCheckOptions } from "./types";
import { useRunChecks } from "./useRunChecks";

// Slice BB task 5: the first test of a React HOOK in this project. The hook's rules were written in its comment ("a new read voids the choices made on the old one") and never run.
// Only the server's answer is replaced (`api.taskRunCheckOptions` is a spy); the hook is the real one.

afterEach(() => {
  vi.restoreAllMocks();
});

const OFFER: TaskRunCheckOptions = {
  sandbox: { available: true, reason: "" },
  tests: [],
  not_offered: [],
  sends_output: "The end of the test output goes to the model provider.",
  sends_packages: "Package names go to the public registry.",
  limits: { max_checks: 3, output_chars: 4000, answer_chars: 2000 },
};

/** A hook whose folder box holds `repo`, after one read of what the project offers. */
async function readyHook(repo = "C:/proj") {
  vi.spyOn(api, "taskRunCheckOptions").mockResolvedValue(OFFER);
  const hook = renderHook(() => useRunChecks("plan1", repo));
  await act(async () => {
    await hook.result.current.read();
  });
  return hook;
}

describe("useRunChecks: a new read", () => {
  it("clears the ticked confirmation about the output, because it was given about the project that was read before", async () => {
    const { result } = await readyHook();
    act(() => result.current.setConfirmOutput(true));
    expect(result.current.confirmOutput).toBe(true);

    await act(async () => {
      await result.current.read();
    });

    expect(result.current.confirmOutput).toBe(false);
  });

  it("clears the package choices as well", async () => {
    const { result } = await readyHook();
    act(() => {
      result.current.setInstall(true);
      result.current.setConfirmPackages(true);
    });
    expect(result.current.install).toBe(true);
    expect(result.current.confirmPackages).toBe(true);

    await act(async () => {
      await result.current.read();
    });

    expect(result.current.install).toBe(false);
    expect(result.current.confirmPackages).toBe(false);
  });
});

describe("useRunChecks: what a read asks", () => {
  it("asks nothing while the folder box is empty", async () => {
    const spy = vi.spyOn(api, "taskRunCheckOptions").mockResolvedValue(OFFER);
    const { result } = renderHook(() => useRunChecks("plan1", "   "));
    await act(async () => {
      await result.current.read();
    });
    expect(spy).not.toHaveBeenCalled();
    expect(result.current.options).toBeNull();
  });

  it("says the server's words when the read fails, and keeps no offer", async () => {
    vi.spyOn(api, "taskRunCheckOptions").mockRejectedValue(new Error("The folder cannot be read."));
    const { result } = renderHook(() => useRunChecks("plan1", "C:/proj"));
    await act(async () => {
      await result.current.read();
    });
    expect(result.current.error).toBe("The folder cannot be read.");
    expect(result.current.options).toBeNull();
    expect(result.current.asking).toBe(false);
  });

  it("treats an offer as stale when the folder in the box is no longer the one that was read", async () => {
    vi.spyOn(api, "taskRunCheckOptions").mockResolvedValue(OFFER);
    const { result, rerender } = renderHook(({ repo }) => useRunChecks("plan1", repo), { initialProps: { repo: "C:/proj" } });
    await act(async () => {
      await result.current.read();
    });
    expect(result.current.options).toEqual(OFFER);

    rerender({ repo: "C:/other" });

    expect(result.current.options).toBeNull();
    expect(result.current.stale).toBe(true);
  });
});
