import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import type { TaskCheckItem } from "@/lib/types";
import { sampleCheck, sampleCheckPreview, sampleRun } from "@/test/fixtures";
import { PlanCheck } from "./PlanCheck";

// Slice BB task 5 (smaller issue "AU": the box of what a tool printed gave no clear sign that the start of it was cut off). `outputCutNote` is tested as a function; this tests that the PAGE shows it,
// from the limit the server's own preview states. Only the server's three answers are replaced.

afterEach(() => {
  vi.restoreAllMocks();
});

const CUT_WORDS = "Only the last 4,000 characters are shown: whatever the tool printed before that was cut off.";

const SANDBOX_WORDS = "The sandbox keeps only the first part of what a tool prints, and this tool printed more, so the last part of its output is missing here.";

/** Draw the section for a finished run with edits, and a check that ended with `output` as what its one check printed (`item` changes fields of that check, such as `output_cut`). */
async function openWith(output: string, item: Partial<TaskCheckItem> = {}) {
  const check = sampleCheck(output, {}, item);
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

// Slice BD: the sandbox itself keeps only the start of a long output. The server says so on the item (`output_cut`), and the page must say it next to the box: a person reading "the last 4,000
// characters" would otherwise take the end of the kept part for the end of what the tool printed.
describe("what a check's tool printed when the sandbox cut the run", () => {
  it("says the end of the output is missing, for an item the server marked as cut", async () => {
    await openWith("src/util.py:3: SyntaxError: invalid syntax", { output_cut: true });
    expect(screen.getByText(SANDBOX_WORDS)).toBeTruthy();
    expect(screen.getByText("src/util.py:3: SyntaxError: invalid syntax")).toBeTruthy(); // the output itself is still shown, as plain text
  });

  it("says both things when the part that was kept was also clipped for the page, and not the earlier sentence", async () => {
    await openWith("..." + "x".repeat(4000), { output_cut: true });
    expect(screen.getByText(`${SANDBOX_WORDS} Of the part that was kept, only the last 4,000 characters are shown.`)).toBeTruthy();
    expect(screen.queryByText(CUT_WORDS)).toBeNull();
  });

  it("says nothing of the sandbox for an item the server did not mark", async () => {
    await openWith("src/util.py:3: SyntaxError: invalid syntax", { output_cut: false });
    expect(screen.queryByText(SANDBOX_WORDS)).toBeNull();
  });

  it("says nothing new for a report saved before the flag existed, and keeps the earlier sentence for a clipped output", async () => {
    await openWith("..." + "x".repeat(4000)); // no `output_cut` key at all
    expect(screen.queryByText(SANDBOX_WORDS)).toBeNull();
    expect(screen.getByText(CUT_WORDS)).toBeTruthy();
  });
});
