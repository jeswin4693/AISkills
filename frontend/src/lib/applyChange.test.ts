import { describe, expect, it } from "vitest";
import {
  ACK_LABEL, APPLY_WARNING, CONFIRM_LABEL, KEEP_CONFIRM, UNDO_CONFIRM, appliedLine, applyBody, applyFormShown, canApplyNow, canKeepNow, canUndoNow, changedTestsSentence, checkTitle, keepNote, showApply,
  statusLabel, undoButton, verdictShown,
} from "./applyChange";
import type { TaskApply, TaskApplyCheck, TaskApplyPreview, TaskApplyStatus } from "./types";

const STATUSES: TaskApplyStatus[] = ["applying", "applied", "interrupted", "restore_failed", "undone", "failed", "kept"];
const ACK_CODES = ["patch_fails", "syntax_errors", "tests_regressed"] as const;
// Nothing the page says about a change may claim more than code knows: not that it works, is safe, is correct or was tested.
const OVERCLAIM = /\b(works?|working|worked|safe|safely|correct|correctly|tested|verified|proven|proved|fine|passes|passed|good|ready)\b/i;

function check(over: Partial<TaskApplyCheck> = {}): TaskApplyCheck {
  return { outcome: "nothing_found", words: "No problem found by the checks that ran. That is evidence, not proof.", needs_acknowledge: false, ...over };
}

function preview(over: Partial<TaskApplyPreview> = {}): TaskApplyPreview {
  return {
    run_id: "r", allowed: true, reasons: [], files: [{ path: "src/util.py", new: false, added: 2, removed: 1 }], run_status: "done", verdict: "The model said it was finished.",
    digest: "0123456789abcdef", check: null, changed_tests: [], apply: null, local: true, ...over,
  };
}

function applied(over: Partial<TaskApply> = {}): TaskApply {
  return {
    id: "a", status: "applied", live: true, created_at: "2026-12-03T10:00:00", updated_at: "2026-12-03T10:00:05", files: [{ path: "src/util.py", new: false, added: 2, removed: 1 }],
    error: "", can_undo: true, can_keep: true, commit: null, ...over,
  };
}

describe("the warning before a change is written", () => {
  it("says what happens to the folder, what does not happen, how to see it and when Undo is offered", () => {
    expect(APPLY_WARNING).toMatch(/your folder/i);
    expect(APPLY_WARNING).toMatch(/not committed/i);
    expect(APPLY_WARNING).toMatch(/nothing is run/i);
    expect(APPLY_WARNING).toMatch(/git diff/);
    expect(APPLY_WARNING).toMatch(/editor/i);
    expect(APPLY_WARNING).toMatch(/Undo/);
    expect(APPLY_WARNING).toMatch(/still as Apply left them/i);
  });
});

describe("the second tick", () => {
  it("names each of the three problems in its own words and the sentences differ", () => {
    const words = ACK_CODES.map((c) => ACK_LABEL(c));
    expect(words[0]).toMatch(/patch/i);
    expect(words[1]).toMatch(/compile/i);
    expect(words[2]).toMatch(/tests/i);
    expect(new Set(words).size).toBe(3);
    for (const w of words) expect(w).toMatch(/still want/i); // the person says it, the page does not decide it
  });

  it("shows a code it does not know as it came, and never an empty sentence", () => {
    expect(ACK_LABEL("something_new")).toContain("something_new");
  });
});

describe("when Apply may be pressed", () => {
  it("is allowed with the box ticked on a preview with no reason and no problem", () => {
    expect(canApplyNow(preview(), true, false)).toEqual({ ok: true, why: "" });
  });

  it("is blocked, in words, while the confirmation box is cleared", () => {
    const r = canApplyNow(preview(), false, false);
    expect(r.ok).toBe(false);
    expect(r.why).toMatch(/tick/i);
  });

  it("shows EVERY reason of the preview, in the server's words, before it asks for any tick", () => {
    const reasons = ["This run proposed no edit, so there is nothing to apply.", "A check of this change is still going. Wait for it to finish.", "src/util.py changed since the run read it."];
    const r = canApplyNow(preview({ allowed: false, reasons }), true, true);
    expect(r.ok).toBe(false);
    for (const reason of reasons) expect(r.why).toContain(reason);
  });

  it("is blocked when the preview says not allowed even if it lists no reason, and says so", () => {
    const r = canApplyNow(preview({ allowed: false, reasons: [] }), true, true);
    expect(r.ok).toBe(false);
    expect(r.why).not.toBe("");
  });

  it("asks for the second tick only when the check found a problem that needs it", () => {
    const needs = preview({ check: check({ outcome: "tests_regressed", needs_acknowledge: true, words: "Tests that passed now fail." }) });
    const blocked = canApplyNow(needs, true, false);
    expect(blocked.ok).toBe(false);
    expect(blocked.why).toMatch(/second/i);
    expect(canApplyNow(needs, true, true)).toEqual({ ok: true, why: "" });
    expect(canApplyNow(needs, false, true).ok).toBe(false); // the first box is still needed
    expect(canApplyNow(preview({ check: check() }), true, false).ok).toBe(true); // a check that found nothing needs no second tick
    expect(canApplyNow(preview({ check: check({ outcome: "not_run" }) }), true, false).ok).toBe(true);
  });
});

describe("what Apply sends", () => {
  it("sends the fingerprint it was shown and exactly what was ticked", () => {
    expect(applyBody(preview(), true, false)).toEqual({ digest: "0123456789abcdef", confirm_apply: true, acknowledge: "" });
    expect(applyBody(preview(), false, false).confirm_apply).toBe(false); // never true unless it was ticked
  });

  it("sends the check's code only when the second box was ticked AND it was needed", () => {
    const needs = preview({ check: check({ outcome: "syntax_errors", needs_acknowledge: true }) });
    expect(applyBody(needs, true, true).acknowledge).toBe("syntax_errors");
    expect(applyBody(needs, true, false).acknowledge).toBe("");
    const none = preview({ check: check() });
    expect(applyBody(none, true, true).acknowledge).toBe(""); // ticked but not needed: nothing is sent that nobody asked for
    expect(applyBody(preview({ check: null }), true, true).acknowledge).toBe("");
    const calm = preview({ check: check({ outcome: "syntax_errors", needs_acknowledge: false }) }); // the server says no second tick is needed: a leftover tick must not name a problem anyway
    expect(applyBody(calm, true, true).acknowledge).toBe("");
  });

  it("never sends a code the server does not accept", () => {
    const odd = preview({ check: check({ outcome: "stale", needs_acknowledge: true }) });
    expect(applyBody(odd, true, true).acknowledge).toBe(""); // the server then says in words what it needs
  });
});

describe("how an apply reads", () => {
  it("gives every status its own plain label, and an unknown one as it came", () => {
    const labels = STATUSES.map(statusLabel);
    expect(new Set(labels).size).toBe(STATUSES.length);
    for (const l of labels) expect(l.trim()).not.toBe("");
    expect(statusLabel("surprise")).toBe("surprise");
  });

  it("says when and how many files, for one and for three", () => {
    const one = appliedLine(applied());
    expect(one).toMatch(/^Applied at 2026-12-03 10:00, /); // the time the apply ended (updated_at), in the viewer's own zone, to the minute
    expect(one).toContain("1 file");
    expect(one).not.toContain("1 files");
    const three = appliedLine(applied({ files: [1, 2, 3].map((n) => ({ path: `f${n}.py`, new: n === 3, added: 1, removed: 0 })) }));
    expect(three).toContain("3 files");
  });

  it("does not call a change that was not written 'applied'", () => {
    expect(appliedLine(applied({ status: "failed", live: false }))).toMatch(/^Not applied/);
    expect(appliedLine(applied({ status: "undone", live: false }))).toMatch(/undone/i);
    expect(appliedLine(applied({ status: "kept", live: false }))).toMatch(/kept/i);
    expect(appliedLine(applied({ status: "interrupted" }))).toMatch(/interrupted/i);
    expect(appliedLine(applied({ status: "restore_failed" }))).toMatch(/could not/i);
  });

  it("never says the change works, is safe, is correct or was tested, in any label or line", () => {
    const lines: string[] = [APPLY_WARNING];
    for (const s of STATUSES) {
      lines.push(statusLabel(s), appliedLine(applied({ status: s })), appliedLine(applied({ status: s, files: [] })));
    }
    for (const c of ACK_CODES) lines.push(ACK_LABEL(c));
    lines.push(ACK_LABEL("something_new"), canApplyNow(preview(), false, false).why, canApplyNow(preview({ check: check({ needs_acknowledge: true }) }), true, false).why);
    lines.push(CONFIRM_LABEL, UNDO_CONFIRM, KEEP_CONFIRM, changedTestsSentence(["tests/test_util.py"]), canUndoNow(applied(), false).why, canKeepNow(applied(), false).why);
    for (const s of STATUSES) lines.push(undoButton(s), keepNote(s));
    for (const o of ["stale", "patch_fails", "syntax_errors", "tests_regressed", "nothing_found", "not_run", "not_made"] as const) lines.push(checkTitle(check({ outcome: o })));
    // The check page's own title for a regression, "Tests that passed now fail", REPORTS a failure (it names the old state); it is the one phrase allowed to hold the word. Any other "passed" is a claim.
    for (const line of lines) expect(line.replace("Tests that passed now fail", ""), line).not.toMatch(OVERCLAIM);
  });
});

describe("when the section is shown at all", () => {
  it("is shown for an ended run that proposed edits and read a local folder", () => {
    expect(showApply({ status: "done", proposed: 1 }, preview())).toBe(true);
    expect(showApply({ status: "stopped", proposed: 2 }, preview())).toBe(true);
  });

  it("is hidden while the run works, waits, failed, proposed nothing, or read a copy of a GitHub repository", () => {
    for (const status of ["working", "paused", "failed"]) expect(showApply({ status, proposed: 1 }, preview()), status).toBe(false);
    expect(showApply({ status: "done", proposed: 0 }, preview())).toBe(false);
    expect(showApply({ status: "done", proposed: 1 }, preview({ local: false }))).toBe(false);
    expect(showApply({ status: "done", proposed: 1 }, null)).toBe(false); // nothing is drawn from a preview that has not arrived
  });
});

describe("what is said about the run's own verdict", () => {
  it("is shown only while it is still true: nothing was applied, or what was applied is undone or never happened", () => {
    expect(verdictShown(preview())).toBe(true);
    expect(verdictShown(preview({ apply: applied({ status: "undone", live: false }) }))).toBe(true);
    expect(verdictShown(preview({ apply: applied({ status: "failed", live: false }) }))).toBe(true);
    for (const status of ["applying", "applied", "interrupted", "restore_failed", "kept"] as const) expect(verdictShown(preview({ apply: applied({ status }) })), status).toBe(false);
  });
});

describe("when the Apply form is drawn (slice BB task 3)", () => {
  it("is drawn when nothing holds the folder, and not while a change can still be taken back", () => {
    expect(applyFormShown(preview())).toBe(true);
    expect(applyFormShown(preview({ apply: applied({ status: "undone", live: false }) }))).toBe(true);
    expect(applyFormShown(preview({ apply: applied({ status: "failed", live: false }) }))).toBe(true);
    for (const status of ["applying", "applied", "interrupted", "restore_failed"] as const) expect(applyFormShown(preview({ apply: applied({ status }) })), status).toBe(false);
  });

  it("is drawn with nothing held even when the server says no: the form is where its reasons are listed", () => {
    expect(applyFormShown(preview({ allowed: false }))).toBe(true);
    expect(applyFormShown(preview({ apply: applied({ status: "undone", live: false }), allowed: false }))).toBe(true);
    expect(applyFormShown(preview({ apply: applied({ status: "failed", live: false }), allowed: false }))).toBe(true);
  });

  it("is hidden after a Keep, unless the server says another apply is possible (an interrupted apply that wrote nothing can be kept)", () => {
    const kept = applied({ status: "kept", live: false });
    expect(applyFormShown(preview({ apply: kept, allowed: false }))).toBe(false); // the usual case: the files are the applied ones, so the server lists reasons and refuses
    expect(applyFormShown(preview({ apply: kept, allowed: true }))).toBe(true); // the edge: nothing was written, nothing stops a new apply, so the form must not be hidden for good
  });
});

describe("the title of what the last check found", () => {
  it("is the check page's own title for a code it knows, and says plainly when the model's check could not be made", () => {
    expect(checkTitle(check({ outcome: "nothing_found" }))).toBe("No problem found");
    expect(checkTitle(check({ outcome: "tests_regressed" }))).toBe("Tests that passed now fail");
    expect(checkTitle(check({ outcome: "not_made" }))).toMatch(/could not be made/i);
    expect(checkTitle({ outcome: "something_new" as never, words: "", needs_acknowledge: false })).toBe("something_new"); // shown as it came
  });
});

describe("the test files a change edits", () => {
  it("names them and says why they matter, and says nothing when there are none", () => {
    const s = changedTestsSentence(["tests/test_a.py", "tests/test_b.py"]);
    expect(s).toContain("tests/test_a.py");
    expect(s).toContain("tests/test_b.py");
    expect(s).toMatch(/weaken/i);
    expect(changedTestsSentence([])).toBe("");
  });
});

describe("Undo and Keep", () => {
  it("each need their own tick, and the apply must still offer them", () => {
    expect(canUndoNow(applied(), true)).toEqual({ ok: true, why: "" });
    expect(canUndoNow(applied(), false).ok).toBe(false);
    expect(canUndoNow(applied({ can_undo: false }), true).ok).toBe(false);
    expect(canKeepNow(applied(), true)).toEqual({ ok: true, why: "" });
    expect(canKeepNow(applied(), false).ok).toBe(false);
    expect(canKeepNow(applied({ can_keep: false }), true).ok).toBe(false);
    expect(canUndoNow(applied({ can_undo: false }), true).why).not.toBe("");
  });

  it("says Restore the originals for an apply that stopped half way, and Undo for one that finished", () => {
    expect(undoButton("applied")).toMatch(/^Undo/);
    expect(undoButton("interrupted")).toBe("Restore the originals");
    expect(undoButton("restore_failed")).toBe("Restore the originals");
  });

  it("says that Keep takes the way back away, and warns more when the apply did not finish", () => {
    expect(keepNote("applied")).toMatch(/no Undo/);
    expect(keepNote("applied")).toMatch(/saved originals are deleted/i);
    for (const s of ["interrupted", "restore_failed"] as const) {
      expect(keepNote(s)).toMatch(/no Undo/);
      expect(keepNote(s)).toMatch(/git diff/);
      expect(keepNote(s)).not.toBe(keepNote("applied"));
    }
  });
});
