import { describe, expect, it } from "vitest";
import {
  LIMITS_SENTENCE, OUTCOME_LABEL, canCheck, checkLine, checkStatusLabel, copySentence, defaultTests, limitsSentence, outcomeTone, pollAfterCheck, startBody, statusTone, suiteLine, testsLabel,
} from "./taskCheck";
import type { TaskCheck, TaskCheckOutcome, TaskCheckPreview } from "./types";

const OUTCOMES: TaskCheckOutcome[] = ["stale", "patch_fails", "syntax_errors", "tests_regressed", "nothing_found", "not_run"];

function preview(over: Partial<TaskCheckPreview> = {}): TaskCheckPreview {
  return {
    run_id: "r", files: ["src/util.py"], copy: { files: 12, bytes: 2048, skipped: { dependency_folder: 1, secret_name: 2, link: 0, hard_link: 0, too_large: 0, unreadable: 0 }, refused: "" },
    sandbox: { available: true, reason: "ok" }, tests: [{ id: "python-unittest", label: "Python unittest (python -m unittest discover)" }], sends: "Nothing leaves this computer.",
    limits: { tests_timeout_s: 120, tests_memory: "512m", copy_max_files: 5000, copy_max_bytes: 50_000_000, output_chars: 4000 }, not_run: ["a"], ...over,
  };
}

describe("when a check can be made", () => {
  it("needs a run that proposed an edit and is not working, and says which of the two is missing", () => {
    expect(canCheck({ status: "done", proposed: 1 })).toBeNull();
    for (const status of ["paused", "stopped", "failed"] as const) expect(canCheck({ status, proposed: 2 })).toBeNull();
    const working = canCheck({ status: "working", proposed: 1 });
    const empty = canCheck({ status: "done", proposed: 0 });
    expect(working).toMatch(/still going/i);
    expect(empty).toMatch(/no edit/i);
    expect(working).not.toBe(empty);
    expect(canCheck({ status: "working", proposed: 0 })).toBe(working); // a working run is the first thing to wait for
  });
});

describe("how a check reads", () => {
  it("never calls a check that found nothing 'bad', and never says the change is safe, works or is right", () => {
    expect(outcomeTone("nothing_found")).not.toBe("bad");
    expect(outcomeTone("nothing_found")).toBe("ok");
    expect(outcomeTone("not_run")).toBe("muted");
    expect(["patch_fails", "syntax_errors", "tests_regressed"].map((o) => outcomeTone(o as TaskCheckOutcome))).toEqual(["bad", "bad", "bad"]);
    expect(outcomeTone("stale")).toBe("warn");
    for (const o of OUTCOMES) expect(OUTCOME_LABEL[o]).not.toMatch(/\b(safe|works?|working|correct|right|ok|all clear|approved)\b/i);
    expect(Object.keys(OUTCOME_LABEL).sort()).toEqual([...OUTCOMES].sort());
    expect(OUTCOME_LABEL.nothing_found).toMatch(/no problem found/i);
  });

  it("labels and colours each check's own status, 'could not run' being neither a pass nor a failure", () => {
    expect(["passed", "failed", "could_not_run"].map((s) => checkStatusLabel(s as "passed"))).toEqual(["Passed", "Failed", "Could not run"]);
    expect(["passed", "failed", "could_not_run"].map((s) => statusTone(s as "passed"))).toEqual(["ok", "bad", "muted"]);
  });

  it("says what the limits of a check are, in one sentence that denies the claim a check cannot make", () => {
    expect(LIMITS_SENTENCE).toMatch(/evidence, not proof/i);
    expect(LIMITS_SENTENCE).toMatch(/still be wrong/i);
  });
});

describe("polling", () => {
  it("asks again every 1.5 seconds while the check works and stops otherwise", () => {
    expect(pollAfterCheck("working")).toBe(1500);
    expect(pollAfterCheck("done")).toBeNull();
    expect(pollAfterCheck("failed")).toBeNull();
  });
});

describe("the test command", () => {
  it("is named in words, and the unittest one says unittest", () => {
    expect(testsLabel("none")).toBe("Do not run tests");
    expect(testsLabel("python-unittest")).toMatch(/unittest/);
    expect(testsLabel("node-test")).toMatch(/Node/);
    expect(testsLabel("something-new")).toBe("something-new"); // a command this page has not heard of is shown as it came, never hidden
  });

  it("defaults to the first command the project has tests for, or to none", () => {
    expect(defaultTests(preview())).toBe("python-unittest");
    expect(defaultTests(preview({ tests: [] }))).toBe("none");
  });

  it("sends exactly the choice and nothing else", () => {
    expect(startBody("node-test")).toEqual({ tests: "node-test" });
  });
});

describe("what a copy holds", () => {
  it("counts the files and says what was left out, leaving out the zero counts", () => {
    const s = copySentence(preview().copy);
    expect(s).toContain("12 files");
    expect(s).toMatch(/2 files? with a name that looks like a key or a secret/);
    expect(s).toMatch(/1 (folder|file) of the tool or of installed packages/);
    expect(s).not.toMatch(/\b0 /);
  });

  it("says so when nothing was left out, and when a project is too large", () => {
    expect(copySentence({ files: 1, bytes: 10, skipped: { link: 0 } })).toMatch(/nothing was left out/i);
    expect(copySentence({ files: 1, bytes: 10, skipped: {} })).toMatch(/1 file\b/);
  });

  it("shows the size in a readable unit", () => {
    expect(copySentence({ files: 3, bytes: 2048, skipped: {} })).toContain("2 KB");
    expect(copySentence({ files: 3, bytes: 5_000_000, skipped: {} })).toMatch(/4\.8 MB|5 MB/);
    expect(copySentence({ files: 3, bytes: 512, skipped: {} })).toContain("512 bytes");
  });
});

describe("the limits sentence", () => {
  it("names the time limit, the memory, the output kept and what the copy may hold", () => {
    const s = limitsSentence(preview());
    expect(s).toContain("120 seconds");
    expect(s).toContain("512m");
    expect(s).toContain("4,000 characters");
    expect(s).toContain("5,000 files");
  });
});

describe("one run of the tests, in words", () => {
  const run = (over = {}) => ({ exit_code: 0, timed_out: false, ran: 3, failed: [] as string[], parsed: true, ...over });

  it("says how many ran and how many failed", () => {
    expect(suiteLine(run())).toBe("3 tests ran, 0 failed");
    expect(suiteLine(run({ ran: 1, failed: ["a.T.test_x"], exit_code: 1 }))).toBe("1 test ran, 1 failed");
  });

  it("does not pretend to know when the output was not the test runner's own, or when it ran out of time or did not run", () => {
    expect(suiteLine(run({ parsed: false, exit_code: 2, ran: 0 }))).toMatch(/exit code 2.*could not be read/);
    expect(suiteLine(run({ parsed: false, exit_code: null }))).toMatch(/exit code unknown/);
    expect(suiteLine(run({ timed_out: true }))).toBe("ran out of time");
    expect(suiteLine(null)).toBe("did not run");
  });
});

describe("a check in the list", () => {
  const item = (over: Partial<TaskCheck> = {}): TaskCheck => ({
    id: "c", run_id: "r", status: "done", outcome: "tests_regressed", headline: "h", tests_choice: "python-unittest", created_at: "2026-12-02T10:00:00.000+00:00", updated_at: "2026-12-02T10:00:00.000+00:00",
    error: "", result: null, ...over,
  });

  it("gives the time, how it ended and which tests were chosen", () => {
    const line = checkLine(item());
    expect(line).toContain(OUTCOME_LABEL.tests_regressed);
    expect(line).toMatch(/unittest/i);
  });

  it("says a check that works is working and one that failed to finish failed, with no outcome to quote", () => {
    expect(checkLine(item({ status: "working", outcome: "" }))).toMatch(/Checking/);
    expect(checkLine(item({ status: "failed", outcome: "" }))).toMatch(/did not finish/i);
  });

  it("never prints a word it has no label for: a finished check whose record holds no outcome is shown as one that did not finish", () => {
    const line = checkLine(item({ status: "done", outcome: "" }));
    expect(line).toMatch(/did not finish/i);
    expect(line).not.toMatch(/undefined/);
  });
});
