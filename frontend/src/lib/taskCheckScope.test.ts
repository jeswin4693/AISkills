import { describe, expect, it } from "vitest";
import { SCOPE_LABEL, canStart, checkLine, offerKey, ranFilesLine, requestLine, selectionSentence, startBody } from "./taskCheck";
import type { TaskCheckInstall, TaskCheckOffer, TaskCheckSelection } from "./types";

// Slice CB (docs/check-this-repo.md): "Only the tests named for the changed files". The server decides which test files those are (by their NAMES); these functions only say it in words and send the
// choice. Every sentence here must stay a statement about names: nothing says the tests chosen cover the change.

function install(over: Partial<TaskCheckInstall> = {}): TaskCheckInstall {
  return {
    kind: "python", files: ["requirements.txt"], packages: 12, install_scripts: 0, floating: false, refused: [], not_read: [], cached: { installed_at: "2026-12-01T10:00:00+00:00", floating: false },
    needs_network: false, workspaces: 0, ...over,
  };
}

function selection(over: Partial<TaskCheckSelection> = {}): TaskCheckSelection {
  return { named: ["tests/test_util.py"], ran: 1, of: 3, new: 0, outside: 0, cut: 0, unplain: 0, unnamed: [], ...over };
}

function offer(over: Partial<TaskCheckOffer> = {}): TaskCheckOffer {
  return { id: "python-pytest", folder: "backend", label: "Python pytest (python -m pytest)", install: install(), selection: selection(), ...over };
}

const preview = (...tests: TaskCheckOffer[]) => ({ tests, copy: { files: 1, bytes: 1, skipped: {}, refused: "" } });
const KEY = offerKey(offer());

describe("what is sent when only the tests named for the changed files are chosen", () => {
  it("sends no scope at all for every test, so a request is exactly what it was before this slice", () => {
    expect(startBody(preview(offer()), KEY, true, false)).toEqual({ tests: "python-pytest", folder: "backend", install: true, confirm_packages_sent: false });
    expect(startBody(preview(offer()), KEY, true, false, "all")).toEqual({ tests: "python-pytest", folder: "backend", install: true, confirm_packages_sent: false });
  });

  it("sends scope 'changed' for an offer whose command takes file names", () => {
    expect(startBody(preview(offer()), KEY, true, false, "changed")).toEqual({ tests: "python-pytest", folder: "backend", install: true, confirm_packages_sent: false, scope: "changed" });
  });

  it("never sends it for an offer that takes no file names, whatever was left chosen", () => {
    const unittest = offer({ id: "python-unittest", selection: null });
    expect(startBody(preview(unittest), offerKey(unittest), false, false, "changed")).not.toHaveProperty("scope");
    const older = offer({ id: "python-unittest", selection: undefined }); // an offer the server made without the field
    expect(startBody(preview(older), offerKey(older), false, false, "changed")).not.toHaveProperty("scope");
  });

  it("never sends it with 'do not run tests'", () => {
    expect(startBody(preview(offer()), "none", true, true, "changed")).toEqual({ tests: "none", folder: "", install: false, confirm_packages_sent: false });
  });
});

describe("when only some of the tests may be asked for", () => {
  it("is allowed for an offer that has a selection, and changes none of the other rules", () => {
    expect(canStart(preview(offer()), KEY, true, false, "changed")).toEqual({ ok: true, why: "" });
    expect(canStart(preview(offer()), KEY, false, false, "changed").ok).toBe(false); // pytest still has to be among the packages, so Install must be ticked
  });

  it("is refused in words for an offer that takes no file names", () => {
    const unittest = offer({ id: "python-unittest", selection: null });
    const got = canStart(preview(unittest), offerKey(unittest), false, false, "changed");
    expect(got.ok).toBe(false);
    expect(got.why).toMatch(/is not given file names by this check/);
  });

  it("is not needed for every test: the default is the rule it always was", () => {
    const unittest = offer({ id: "python-unittest", selection: null });
    expect(canStart(preview(unittest), offerKey(unittest), false, false)).toEqual({ ok: true, why: "" });
  });
});

describe("what a check was asked for, in words", () => {
  const base = "Python pytest in backend, with the project's packages installed";

  it("says nothing extra for every test", () => {
    expect(requestLine("python-pytest", { folder: "backend", install: true })).toBe(base);
  });

  it("says that only the tests named for the changed files were asked for", () => {
    expect(requestLine("python-pytest", { folder: "backend", install: true, scope: "changed" })).toBe(`${base}, only the tests named for the changed files`);
  });

  it("says it in a check's line in the list too, and not for 'do not run tests'", () => {
    const line = checkLine({ created_at: "2026-12-02T10:00:00", status: "done", outcome: "nothing_found", tests_choice: "python-pytest", request: { folder: "backend", install: true, scope: "changed" } });
    expect(line).toMatch(/only the tests named for the changed files/);
    expect(requestLine("none", { folder: "", install: false, scope: "changed" })).toBe("Do not run tests");
  });
});

describe("the two choices, in words", () => {
  it("names them so a person can tell what each runs", () => {
    expect(SCOPE_LABEL.all).toBe("All the tests in this folder");
    expect(SCOPE_LABEL.changed).toBe("Only the tests named for the changed files");
  });
});

describe("which test files would run, in words", () => {
  it("counts them out of all the test files and names them", () => {
    const text = selectionSentence(selection());
    expect(text).toMatch(/^1 of the 3 test files is named for the changed files: tests\/test_util\.py\./);
    expect(selectionSentence(selection({ named: ["a.py", "b.py"], ran: 2, of: 2 }))).toMatch(/^2 of the 2 test files are named for the changed files: a\.py, b\.py\./);
  });

  it("says how many more there are when the names listed are only the first ones", () => {
    expect(selectionSentence(selection({ named: ["a.py", "b.py"], ran: 5, of: 9 }))).toMatch(/a\.py, b\.py and 3 more\./);
  });

  it("says plainly when no test file is named, and that no test would run", () => {
    const text = selectionSentence(selection({ named: [], ran: 0, unnamed: ["src/lonely.py"] }));
    expect(text).toMatch(/^No test file is named for the changed files, so no test would run\./);
    expect(text).toMatch(/No test is named for: src\/lonely\.py\./);
  });

  it("says when the only test files named are new ones the change makes: nothing to run before, nothing to compare", () => {
    const text = selectionSentence(selection({ named: [], ran: 0, new: 2 }));
    expect(text).toMatch(/only test files named for the changed files are new ones/);
    expect(text).toMatch(/nothing can be compared/);
  });

  it("says that new test files run after the change only, and what was left out and why", () => {
    const text = selectionSentence(selection({ new: 1, outside: 2, cut: 3, unplain: 1 }));
    expect(text).toMatch(/1 test file the change makes will run after it only\./);
    expect(text).toMatch(/2 changed files are outside this folder, so no test is chosen for them\./);
    expect(text).toMatch(/3 more test files named for the changed files are left out/);
    expect(text).toMatch(/1 test file named for the changed files has a name the check does not pass on/);
  });

  it("always says the match is by file name and never says the tests chosen cover the change", () => {
    for (const s of [selection(), selection({ named: [], ran: 0 }), selection({ named: [], ran: 0, new: 1 })]) {
      const text = selectionSentence(s);
      expect(text).toMatch(/by file name only/);
      expect(text).not.toMatch(/\bcovers?\b(?! the change)/i); // the one allowed use is "nothing here says the tests chosen cover the change"
      expect(text).toMatch(/nothing here says the tests chosen cover the change/);
    }
  });
});

const RAN = { exit_code: 0, timed_out: false, ran: 4, failed: [], parsed: true };

describe("which test files a finished check ran", () => {
  it("names the files and how many of how many, for a check that asked for a selection", () => {
    expect(ranFilesLine({ selection: selection(), before: RAN, after: RAN })).toBe("Test files run, the ones named for the changed files (1 of 3): tests/test_util.py");
  });

  it("says nothing for a check that ran every test, or for a report from before this slice", () => {
    expect(ranFilesLine({})).toBe("");
    expect(ranFilesLine({ selection: selection({ named: [], ran: 0 }), before: RAN, after: RAN })).toBe("");
  });

  // The independent review of slice CB: the server stores the selection before anything runs, so a check whose install failed (or whose box was missing) also has one.
  it.each([
    ["no run at all (the install failed, or there was no box)", { before: null, after: null }],
    ["only the run before the change (the run after it could not be made)", { before: RAN, after: null }],
    ["only the run after the change", { before: null, after: RAN }],
    ["a report with neither field", {}],
  ])("never says the test files ran when there was %s", (_name, runs) => {
    const line = ranFilesLine({ selection: selection(), ...runs });
    expect(line).toBe("Test files asked for, the ones named for the changed files (1 of 3), but the tests were not run both before and after the change: tests/test_util.py");
    expect(line).not.toMatch(/Test files run/);
  });

  it("says the files vitest ran as well because a name is part of a longer path, apart from the named ones", () => {
    const s = selection({ named: ["src/a.test.ts"], ran: 2, pulled: 1 });
    expect(ranFilesLine({ selection: s, before: RAN, after: RAN })).toBe(
      "Test files run, the ones named for the changed files (2 of 3): src/a.test.ts; 1 more test file ran too, because vitest reads a name as part of a longer path",
    );
    expect(ranFilesLine({ selection: s, before: null, after: null })).toMatch(/; 1 more test file would run too, because vitest reads a name as part of a longer path$/);
  });

  it("does not count the files that were only pulled in as named ones", () => {
    const s = selection({ named: ["a.test.ts"], ran: 3, pulled: 2, of: 9 }); // 1 named + 2 pulled in
    expect(ranFilesLine({ selection: s, before: RAN, after: RAN })).not.toMatch(/and \d+ more:/);
    expect(ranFilesLine({ selection: s, before: RAN, after: RAN })).toMatch(/: a\.test\.ts; 2 more test files ran too/);
  });
});

describe("the sentence about files a name filter also pulls in", () => {
  it("is said when it would happen and keeps the count of named files apart from it", () => {
    const text = selectionSentence(selection({ named: ["src/a.test.ts"], ran: 2, pulled: 1 }));
    expect(text).toMatch(/^1 of the 3 test files is named for the changed files: src\/a\.test\.ts\./);
    expect(text).toMatch(/1 more test file would run too, because vitest reads a name as part of a longer path\./);
    expect(text).toMatch(/by file name only/);
  });

  it("is not said when nothing is pulled in", () => {
    expect(selectionSentence(selection())).not.toMatch(/longer path/);
  });
});
