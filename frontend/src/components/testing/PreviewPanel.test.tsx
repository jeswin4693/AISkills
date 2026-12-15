import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { EvalPreview, EvalPreviewCase } from "@/lib/types";
import { PreviewPanel } from "./PreviewPanel";

// Slice BY. Before a model is asked anything, the page lists the cases that would run. A case that only says what the reply must NOT do is marked there, so a person
// learns it will not count toward a verdict before spending the model calls, not after.

const BADGE = "asks for nothing the reply must contain";
const kase = (name: string, weak?: boolean): EvalPreviewCase => ({
  name, kind: "positive", message: "fixed the login button", message_cut: false,
  checks: [{ kind: "first_line_max_chars", value: "50", why: "" }], ...(weak === undefined ? {} : { weak }),
});

function show(cases: EvalPreviewCase[]) {
  const preview: EvalPreview = {
    name: "s", kind: "skill", version: 1, tag: "v1", content_hash: "h", skill_tokens: 100, runnable: true, blocker: "", reason: "", cases, skipped: [],
    calls: { per_run: 3, per_run_with_baseline: 6 }, limits: { max_cases: 12, min_cases: 3, max_runs: 5 },
  };
  render(<PreviewPanel preview={preview} canEdit={false} />);
}

describe("the preview of what would run", () => {
  it("marks the weak case and no other", () => {
    show([kase("case 1", true), kase("case 2", false), kase("case 3")]); // weak, not weak, and an answer from before slice BY (no flag)
    expect(screen.getAllByText(BADGE)).toHaveLength(1);
    expect(within(screen.getByText("case 1").closest("li") as HTMLElement).getByText(BADGE)).toBeTruthy();
    expect(within(screen.getByText("case 2").closest("li") as HTMLElement).queryByText(BADGE)).toBeNull();
    expect(within(screen.getByText("case 3").closest("li") as HTMLElement).queryByText(BADGE)).toBeNull();
  });

  it("shows no badge when no case is weak", () => {
    show([kase("case 1", false), kase("case 2", false)]);
    expect(screen.queryByText(BADGE)).toBeNull();
  });
});
