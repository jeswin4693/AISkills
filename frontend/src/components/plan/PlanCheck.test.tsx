import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { sampleCheck, sampleCheckPreview, sampleRun } from "@/test/fixtures";
import { PlanCheck } from "./PlanCheck";

// Slice BB task 5 (smaller issue "AU": the box of what a tool printed gave no clear sign that the start of it was cut off). `outputCutNote` is tested as a function; this tests that the PAGE shows it,
// from the limit the server's own preview states. Only the server's three answers are replaced.

afterEach(() => {
  vi.restoreAllMocks();
});

const CUT_WORDS = "Only the last 4,000 characters are shown: whatever the tool printed before that was cut off.";

/** Draw the section for a finished run with edits, and a check that ended with `output` as what its one check printed. */
async function openWith(output: string) {
  const check = sampleCheck(output);
  vi.spyOn(api, "taskCheckPreview").mockResolvedValue(sampleCheckPreview());
  vi.spyOn(api, "taskChecks").mockResolvedValue([check]);
  vi.spyOn(api, "taskCheck").mockResolvedValue(check);
  render(<PlanCheck run={sampleRun({ proposed: 2, status: "done" })} />);
  await screen.findByText("What the tool printed");
}

describe("what a check's tool printed", () => {
  it("says the start was cut off when the server kept only the end", async () => {
    await openWith("..." + "x".repeat(4000));
    expect(screen.getByText(CUT_WORDS)).toBeTruthy();
  });

  it("says nothing of the kind for output that is whole", async () => {
    await openWith("src/util.py:3: SyntaxError: invalid syntax");
    expect(screen.queryByText(CUT_WORDS)).toBeNull();
    expect(screen.getByText("src/util.py:3: SyntaxError: invalid syntax")).toBeTruthy(); // and shows the output itself, as plain text
  });
});
