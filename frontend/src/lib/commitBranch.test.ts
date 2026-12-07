import { describe, expect, it } from "vitest";
import {
  COMMIT_ACK_LABEL, COMMIT_CONFIRM, COMMIT_WILL_NOT, byHandCommands, canCommitNow, commitBody, commitLine, logCommand, offered, showCommit, subjectProblem, switchHelp, undoBranchNote,
} from "./commitBranch";
import type { TaskApplyCheck, TaskApplyCommit, TaskCommitPreview } from "./types";

// What the page says about putting a change on a branch may not claim more than code knows: not that the change works, is safe, is correct, was verified, approved or reviewed.
const OVERCLAIM = /\b(works|safe|correct|verified|approved|reviewed)\b/i;
const BRANCH = "skillforge/0123abcd-4567ef01";
const ACK_CODES = ["patch_fails", "syntax_errors", "tests_regressed"] as const;

function check(over: Partial<TaskApplyCheck> = {}): TaskApplyCheck {
  return { outcome: "nothing_found", words: "No problem found by the checks that ran. That is evidence, not proof.", needs_acknowledge: false, ...over };
}

function preview(over: Partial<TaskCommitPreview> = {}): TaskCommitPreview {
  return {
    run_id: "r", allowed: true, reasons: [], branch: BRANCH, subject: "SkillForge: apply task run 0123abcd", author: { name: "Pat", email: "pat@example.com" },
    files: [{ path: "src/util.py", new: false, added: 2, removed: 1 }], digest: "0123456789abcdef", check: null, apply_status: "applied", commit: null, local: true, ...over,
  };
}

function made(over: Partial<TaskApplyCommit> = {}): TaskApplyCommit {
  return { state: "committed", branch: BRANCH, commit_id: "0123456789ab", committed_at: "2026-12-07T10:00:00", error: "", ...over };
}

describe("the words before the button", () => {
  it("the tick says the person read the change and wants a new branch", () => {
    expect(COMMIT_CONFIRM).toBe("I have read this change and I want it put on a new branch.");
  });

  it("lists what will NOT happen, exactly", () => {
    expect(COMMIT_WILL_NOT).toEqual([
      "Nothing is pushed.",
      "Your current branch, your staging area and your files are not changed.",
      "Your project's hooks are not run and the commit is not signed.",
      "Nothing is run or tested.",
    ]);
  });
});

describe("the second tick", () => {
  it("names each of the three problems in its own words, about a branch and not about writing files", () => {
    const words = ACK_CODES.map((c) => COMMIT_ACK_LABEL(c));
    expect(words[0]).toMatch(/patch/i);
    expect(words[1]).toMatch(/compile/i);
    expect(words[2]).toMatch(/tests/i);
    expect(new Set(words).size).toBe(3);
    for (const w of words) {
      expect(w).toMatch(/still want/i); // the person says it, the page does not decide it
      expect(w).toMatch(/new branch/i);
      expect(w).not.toMatch(/written to my folder/i); // that is Apply's sentence
    }
  });

  it("shows a code it does not know as it came, and never an empty sentence", () => {
    expect(COMMIT_ACK_LABEL("something_new")).toContain("something_new");
  });
});

describe("the subject line", () => {
  it("accepts an ordinary line, with spaces at the ends (they are trimmed)", () => {
    expect(subjectProblem("Rename the parser")).toBe("");
    expect(subjectProblem("  Rename the parser  ")).toBe("");
  });

  it("asks for a subject when there is none or only spaces", () => {
    expect(subjectProblem("")).toMatch(/subject/i);
    expect(subjectProblem("   \t ")).toBe("Write a subject for the commit."); // trimmed first: the tab is not "an invisible character" here, there is no subject at all
  });

  it("allows 100 characters and refuses 101, counting characters and not UTF-16 units", () => {
    expect(subjectProblem("x".repeat(100))).toBe("");
    expect(subjectProblem("x".repeat(101))).toMatch(/at most 100/);
    expect(subjectProblem(` ${"x".repeat(100)} `)).toBe(""); // the spaces at the ends are trimmed before they are counted (102 with them, 100 without)
    expect(subjectProblem("😀".repeat(100))).toBe(""); // 100 characters, 200 units
    expect(subjectProblem("😀".repeat(101))).toMatch(/at most 100/);
  });

  it("refuses a line break and any control or invisible character, as the server does", () => {
    for (const bad of ["two\nlines", "two\rlines", "tab\tinside", "a b", "a b", "bidi ‮ text", "zero​width", "nul\u0000char", "a\u0085b"]) {
      expect(subjectProblem(bad), JSON.stringify(bad)).toMatch(/line break|control|invisible/i);
    }
  });
});

describe("when the commit may be made", () => {
  it("is allowed with the box ticked, no reason, no problem and a good subject", () => {
    expect(canCommitNow(preview(), true, false, "Rename the parser")).toEqual({ ok: true, why: "" });
  });

  it("shows EVERY reason of the preview, in the server's words, before it asks for anything", () => {
    const reasons = ["This change was kept.", "A check of this change is still going. Wait for it to finish.", "'src/util.py' is not what Apply wrote any more."];
    const r = canCommitNow(preview({ allowed: false, reasons }), false, false, "");
    expect(r.ok).toBe(false);
    for (const reason of reasons) expect(r.why).toContain(reason);
  });

  it("says to reload when the server says no without giving a reason", () => {
    const r = canCommitNow(preview({ allowed: false }), true, true, "x");
    expect(r.ok).toBe(false);
    expect(r.why).toMatch(/reload/i);
  });

  it("is blocked, in words, while the confirmation box is cleared", () => {
    const r = canCommitNow(preview(), false, false, "Rename the parser");
    expect(r.ok).toBe(false);
    expect(r.why).toMatch(/tick/i);
  });

  it("asks for the second box when the last check found a problem, and only then", () => {
    const bad = preview({ check: check({ outcome: "tests_regressed", needs_acknowledge: true }) });
    const blocked = canCommitNow(bad, true, false, "Rename the parser");
    expect(blocked.ok).toBe(false);
    expect(blocked.why).toMatch(/second box/i);
    expect(canCommitNow(bad, true, true, "Rename the parser").ok).toBe(true);
    expect(canCommitNow(preview({ check: check() }), true, false, "Rename the parser").ok).toBe(true); // a check that found nothing needs no second tick
  });

  it("is blocked by a bad subject, with the subject's own words, only after the ticks", () => {
    const r = canCommitNow(preview(), true, false, "two\nlines");
    expect(r.ok).toBe(false);
    expect(r.why).toBe(subjectProblem("two\nlines"));
    expect(canCommitNow(preview(), false, false, "two\nlines").why).toMatch(/tick/i); // the tick comes first
  });
});

describe("what the commit sends", () => {
  it("is the fingerprint and branch that were shown, the trimmed subject, and exactly what was ticked", () => {
    expect(commitBody(preview(), "  Rename the parser ", true, false)).toEqual({
      digest: "0123456789abcdef", confirm_commit: true, branch: BRANCH, subject: "Rename the parser", acknowledge: "",
    });
    expect(commitBody(preview(), "x", false, false).confirm_commit).toBe(false); // a cleared box is sent as false, never as a default true
  });

  it("names the check's code only when the second box was ticked AND a code was needed", () => {
    const bad = preview({ check: check({ outcome: "syntax_errors", needs_acknowledge: true }) });
    expect(commitBody(bad, "x", true, true).acknowledge).toBe("syntax_errors");
    expect(commitBody(bad, "x", true, false).acknowledge).toBe("");
    expect(commitBody(preview({ check: check() }), "x", true, true).acknowledge).toBe(""); // ticked but not needed
    expect(commitBody(preview(), "x", true, true).acknowledge).toBe(""); // no check at all
  });

  it("sends each of the three problems' codes as itself when the second box was ticked", () => {
    for (const code of ACK_CODES) {
      const bad = preview({ check: check({ outcome: code, needs_acknowledge: true }) });
      expect(commitBody(bad, "x", true, true).acknowledge, code).toBe(code);
    }
  });

  it("never sends a code the server does not know", () => {
    const odd = preview({ check: check({ outcome: "something_new" as TaskApplyCheck["outcome"], needs_acknowledge: true }) });
    expect(commitBody(odd, "x", true, true).acknowledge).toBe("");
  });
});

describe("how to get onto the new branch", () => {
  it("offers git switch --merge first when no file is new, then the way through Undo", () => {
    const help = switchHelp(preview());
    expect(help.map((h) => h.command)).toEqual([`git switch --merge ${BRANCH}`, `git switch ${BRANCH}`]);
    expect(help[1].label).toMatch(/^Undo this change in section 10, then/);
  });

  it("hides --merge when the change makes a new file, because git refuses it then", () => {
    const help = switchHelp(preview({ files: [{ path: "src/util.py", new: false, added: 1, removed: 0 }, { path: "src/extra.py", new: true, added: 4, removed: 0 }] }));
    expect(help.map((h) => h.command)).toEqual([`git switch ${BRANCH}`]);
  });

  it("gives no command for a branch name that is not plain", () => {
    expect(switchHelp(preview({ branch: "skillforge/a b; rm -rf" }))).toEqual([]);
    expect(switchHelp(preview({ branch: "-c" }))).toEqual([]);
  });
});

describe("the same by hand, when the commit was refused or the change was kept", () => {
  it("gives the three commands for plain file names, in the order given", () => {
    const p = preview({ files: [{ path: "src/util.py", new: false, added: 1, removed: 0 }, { path: "docs/read-me_2.md", new: true, added: 3, removed: 0 }] });
    expect(byHandCommands(p)).toEqual([`git switch -c ${BRANCH}`, "git add -- src/util.py docs/read-me_2.md", "git commit"]);
  });

  it("gives NOTHING when any name could be read by a shell as code, an option or a hidden path", () => {
    const names = ["my file.py", "it's.py", 'say"hi".py', "cost$.py", "back`tick`.py", "a;b.py", "a&b.py", "a|b.py", "-rf.py", ".env", "a\nb.py", "f(1).py", "star*.py", "café.py", "~/x.py", "a>b.py", "a/../b.py", "/etc/x.py"];
    for (const name of names) {
      expect(byHandCommands(preview({ files: [{ path: "src/ok.py", new: false, added: 1, removed: 0 }, { path: name, new: false, added: 1, removed: 0 }] })), JSON.stringify(name)).toEqual([]);
    }
  });

  it("gives nothing for no files or a branch that is not plain", () => {
    expect(byHandCommands(preview({ files: [] }))).toEqual([]);
    expect(byHandCommands(preview({ branch: "x y" }))).toEqual([]);
  });
});

describe("looking at the new branch", () => {
  it("is git log of the branch, and nothing for a name that is not plain", () => {
    expect(logCommand(BRANCH)).toBe(`git log ${BRANCH}`);
    for (const bad of ["a b", "-p", "x;y", "", "../x"]) expect(logCommand(bad), bad).toBe("");
  });
});

describe("what is said about the branch after an Undo", () => {
  it("says the branch stays and how to remove it", () => {
    const note = undoBranchNote(made());
    expect(note).toContain(BRANCH);
    expect(note).toContain(`git branch -D ${BRANCH}`);
    expect(note).toMatch(/stays/i);
  });

  it("does not put a branch name that is not plain into a command", () => {
    const note = undoBranchNote(made({ branch: "x; rm -rf ~" }));
    expect(note).not.toContain("rm -rf");
    expect(note).toMatch(/stays/i);
  });
});

describe("one line for a commit", () => {
  it("says a branch was made, where, and the first characters of its commit", () => {
    const line = commitLine(made());
    expect(line).toMatch(/^Committed/);
    expect(line).toContain(BRANCH);
    expect(line).toContain("0123456789ab");
  });

  it("says a commit is being made", () => {
    expect(commitLine(made({ state: "committing", commit_id: "", committed_at: "" }))).toMatch(/being made/i);
  });

  it("says an interrupted try may have made the branch, naming it", () => {
    const line = commitLine(made({ state: "interrupted", commit_id: "", committed_at: "", error: "It may exist." }));
    expect(line).toMatch(/^Interrupted/);
    expect(line).not.toMatch(/committed/i); // an interrupted try is never worded as a commit that was made
    expect(line).toMatch(/may exist/i);
    expect(line).toContain(BRANCH);
  });

  it("says no branch was made after a clean refusal, and is silent when nothing was tried", () => {
    expect(commitLine(made({ state: "", branch: "", commit_id: "", committed_at: "", error: "git said no" }))).toMatch(/no branch was made/i);
    expect(commitLine(made({ state: "", branch: "", commit_id: "", committed_at: "", error: "" }))).toBe("");
  });
});

describe("when the section is shown", () => {
  const run = { proposed: 1, status: "done" };

  it("is for a local, ended run with proposals whose change is applied", () => {
    expect(showCommit(run, preview())).toBe(true);
    expect(showCommit({ proposed: 2, status: "stopped" }, preview())).toBe(true);
  });

  it("stays when a commit record exists, even after the change was kept or undone", () => {
    expect(showCommit(run, preview({ apply_status: "kept", commit: made() }))).toBe(true);
    expect(showCommit(run, preview({ apply_status: "undone", commit: made() }))).toBe(true);
  });

  it("stays for a change that was kept with no commit, so the page can say to commit by hand", () => {
    expect(showCommit(run, preview({ apply_status: "kept", commit: null }))).toBe(true);
    expect(showCommit({ proposed: 1, status: "working" }, preview({ apply_status: "kept" }))).toBe(false);
    expect(showCommit(run, preview({ apply_status: "kept", local: false }))).toBe(false);
  });

  it("is hidden until there is something to put on a branch", () => {
    expect(showCommit(run, null)).toBe(false);
    expect(showCommit(run, preview({ apply_status: "" }))).toBe(false); // never applied
    expect(showCommit(run, preview({ apply_status: "undone" }))).toBe(false);
    expect(showCommit(run, preview({ local: false }))).toBe(false); // a copy of a GitHub repository
    expect(showCommit({ proposed: 0, status: "done" }, preview())).toBe(false);
    expect(showCommit({ proposed: 1, status: "working" }, preview())).toBe(false);
  });
});

describe("what the section offers", () => {
  it("offers the form when nothing was tried, or when an earlier try was interrupted (the server says: delete the branch and try again)", () => {
    expect(offered(preview())).toBe("form");
    expect(offered(preview({ commit: made({ state: "", error: "git said no" }) }))).toBe("form"); // a clean failure: the person may try again
    expect(offered(preview({ commit: made({ state: "interrupted", error: "the branch may exist" }) }))).toBe("form");
  });

  it("offers only what became of it once a branch was made or is being made", () => {
    expect(offered(preview({ commit: made() }))).toBe("made");
    expect(offered(preview({ commit: made({ state: "committing" }) }))).toBe("made");
    expect(offered(preview({ apply_status: "undone", commit: made() }))).toBe("made"); // the branch stays after an undo
    expect(offered(preview({ apply_status: "kept", commit: made() }))).toBe("made");
  });

  it("offers a hint, and no button, for a change that was kept with no commit", () => {
    expect(offered(preview({ apply_status: "kept", commit: null }))).toBe("hint");
    expect(offered(preview({ apply_status: "kept", commit: made({ state: "interrupted" }) }))).toBe("hint"); // Keep removed the saved originals: the server refuses a new try, so only the by-hand way is left
    expect(offered(preview({ apply_status: "kept", commit: made({ state: "", error: "git said no" }) }))).toBe("hint");
  });
});

describe("no label claims the change works", () => {
  it("holds for every string and every function output here", () => {
    const strings: string[] = [COMMIT_CONFIRM, ...COMMIT_WILL_NOT, ...ACK_CODES.map((c) => COMMIT_ACK_LABEL(c)), COMMIT_ACK_LABEL("other")];
    for (const s of ["", "   ", "x".repeat(101), "two\nlines", "ok"]) strings.push(subjectProblem(s));
    const bad = preview({ check: check({ outcome: "tests_regressed", needs_acknowledge: true }) });
    for (const [p, c, a, s] of [[preview(), false, false, "ok"], [bad, true, false, "ok"], [bad, true, true, "two\nlines"], [preview({ allowed: false }), true, true, "ok"]] as const) {
      strings.push(canCommitNow(p, c, a, s).why);
    }
    for (const h of [...switchHelp(preview()), ...switchHelp(preview({ files: [{ path: "a.py", new: true, added: 1, removed: 0 }] }))]) strings.push(h.label, h.command);
    strings.push(...byHandCommands(preview()), logCommand(BRANCH));
    for (const c of [made(), made({ state: "committing" }), made({ state: "interrupted", error: "x" }), made({ state: "", error: "git said no" })]) strings.push(commitLine(c), undoBranchNote(c));
    expect(strings.length).toBeGreaterThan(20);
    for (const s of strings) expect(s, s).not.toMatch(OVERCLAIM);
  });
});
