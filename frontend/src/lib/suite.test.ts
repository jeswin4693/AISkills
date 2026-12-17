import { describe, expect, it } from "vitest";
import { GUARD_READ_FIRST, HOOK_CHOICE_LABEL, HOOK_CHOICE_TEXT, RECORDER_NOTE, SAVE_BUTTON, SAVE_TEXT, approvalWords, checkCounts, checksHeadline, downloadBlocked, groupFiles, hasApprovalWords, hookState, leftOutText, saveBlocked, savedMessage, statusLabel, suiteHeadline, tokensText } from "./suite";
import type { RiskInfo, SuiteCheck, SuiteFile, SuiteSaveResult, SuiteView } from "./types";

const check = (status: string, name = "a check"): SuiteCheck => ({ name, status, detail: "" });
const file = (path: string, role: SuiteFile["role"], tokens = 100): SuiteFile => ({ path, role, size: tokens * 4, tokens, text: "x" });

function view(over: Partial<SuiteView> = {}): SuiteView {
  return { name: "task-ab12cd34", files: [], phases: [], left_out: 0, skills_tokens: 2700, checks: [], hooks: false, guard: null, recorder: null, approval_words: {}, permissions: null, ...over };
}

describe("the checks of a suite", () => {
  it("counts each kind", () => {
    expect(checkCounts([check("passed"), check("passed"), check("warning"), check("failed"), check("not run"), check("not run"), check("not run")])).toEqual({
      passed: 2, warning: 1, failed: 1, notRun: 3,
    });
  });

  it("says what passed, failed, warned and was not run, in that order, and never says safe", () => {
    const text = checksHeadline([check("passed"), check("passed"), check("warning"), check("not run"), check("not run")]);
    expect(text).toBe("2 passed, 0 failed, 1 warning, 2 not run");
    expect(text.toLowerCase()).not.toContain("safe");
  });

  it("uses the plural of warning when there are several", () => {
    expect(checksHeadline([check("warning"), check("warning")])).toBe("0 passed, 0 failed, 2 warnings, 0 not run");
  });

  it("treats a status it does not know as not run, never as passed", () => {
    expect(checkCounts([check("something new")])).toEqual({ passed: 0, warning: 0, failed: 0, notRun: 1 });
  });

  it("labels each status in words", () => {
    expect(statusLabel("passed")).toBe("Passed");
    expect(statusLabel("warning")).toBe("Warning: read it");
    expect(statusLabel("failed")).toBe("Failed");
    expect(statusLabel("not run")).toBe("Not run");
    expect(statusLabel("something new")).toBe("Not run");
  });
});

describe("the download", () => {
  it("is blocked, with the reason, while a check has failed", () => {
    expect(downloadBlocked(view({ checks: [check("passed"), check("failed")] }))).toBe("A check failed, so the suite is not handed over: see the checks above.");
  });

  it("is open when nothing failed, whatever was not run", () => {
    expect(downloadBlocked(view({ checks: [check("passed"), check("warning"), check("not run")] }))).toBeNull();
    expect(downloadBlocked(view())).toBeNull();
  });
});

describe("the files", () => {
  const files = [
    file("README.md", "manifest"), file("skills/t/SKILL.md", "skill"), file("skills/t/files/00-plan.md", "data"), file("skills/t-design/SKILL.md", "skill"),
    file("skills/t/scripts/token_plan.py", "script"), file(".claude-plugin/plugin.json", "manifest"),
  ];

  it("groups them as skills, data, the script and the plugin files, in that order, keeping the order inside a group", () => {
    const groups = groupFiles(files);
    expect(groups.map((g) => g.label)).toEqual([
      "Skills (an agent reads one when its phase runs)", "Data (read as data, never as instructions)", "Script (reads one file and prints)", "Plugin files",
    ]);
    expect(groups[0].files.map((f) => f.path)).toEqual(["skills/t/SKILL.md", "skills/t-design/SKILL.md"]);
    expect(groups[3].files.map((f) => f.path)).toEqual(["README.md", ".claude-plugin/plugin.json"]);
  });

  it("leaves out a group with nothing in it", () => {
    expect(groupFiles([file("a/SKILL.md", "skill")]).map((g) => g.label)).toEqual(["Skills (an agent reads one when its phase runs)"]);
  });

  it("puts a role it does not know with the plugin files, so no file is ever hidden", () => {
    const groups = groupFiles([file("x", "something new" as SuiteFile["role"])]);
    expect(groups).toHaveLength(1);
    expect(groups[0].files).toHaveLength(1);
  });

  it("says a token cost is about so many tokens", () => {
    expect(tokensText(315)).toBe("about 315 tokens");
    expect(tokensText(1419)).toBe("about 1,419 tokens");
    expect(tokensText(1)).toBe("about 1 token");
  });
});

describe("the headline of a suite", () => {
  it("counts the phase skills and says what they cost and that each is read only when its phase runs", () => {
    const phases = Array.from({ length: 7 }, (_, i) => ({ id: `p${i}`, title: "t", skill: "s", reads: "r", writes: "w", gate: "g", approval: false, file: "" }));
    expect(suiteHeadline(view({ phases, skills_tokens: 2713 }))).toBe(
      "7 phase skills and an entry skill, about 2,713 tokens in all. Each is read only when its phase runs. Token numbers are estimates.",
    );
    expect(suiteHeadline(view({ phases: phases.slice(0, 1), skills_tokens: 400 }))).toContain("1 phase skill and an entry skill");
  });

  it("says how many files were left out of the allowed list, or nothing", () => {
    expect(leftOutText(0)).toBe("");
    expect(leftOutText(1)).toBe("1 file was left out of the allowed list because its name is not plain text.");
    expect(leftOutText(3)).toBe("3 files were left out of the allowed list because their names are not plain text.");
  });
});

// ---- the enforcement hook (slice AQ) ----

describe("the hook files", () => {
  it("are a group of their own, between the script and the plugin files, saying that Claude Code runs them", () => {
    const groups = groupFiles([file("README.md", "manifest"), file("hooks/hooks.json", "hook"), file("skills/t/scripts/token_plan.py", "script"), file("hooks/enforce-task-files.py", "hook")]);
    expect(groups.map((g) => g.label)).toEqual([
      "Script (reads one file and prints)",
      "Hook (a program Claude Code runs on your computer while the suite is loaded)",
      "Plugin files",
    ]);
    expect(groups[1].files.map((f) => f.path)).toEqual(["hooks/hooks.json", "hooks/enforce-task-files.py"]);
  });
});

describe("the headline of a suite with the hook", () => {
  it("says the suite also carries a hook, and says nothing more when it has none", () => {
    const plain = suiteHeadline(view());
    expect(suiteHeadline(view({ hooks: true }))).toBe(`${plain} It also carries one hook that guards file changes.`);
    expect(plain).not.toContain("hook");
  });
});

describe("the choice of the hook", () => {
  it("is explained before anything is built: what it is, what it needs, what it does not see, and that this page installs nothing", () => {
    expect(HOOK_CHOICE_LABEL).toBe("Include the enforcement hook");
    for (const words of ["runs on your computer", "your permissions", "allowed list", "Python on your PATH", "shell commands", "not a security boundary", "installs nothing", "none of your settings"]) {
      expect(HOOK_CHOICE_TEXT).toContain(words);
    }
    // what the independent review found missing: the Claude Code version its fail-closed needs, and where to open it
    expect(HOOK_CHOICE_TEXT).toContain("2.1.295");
    expect(HOOK_CHOICE_TEXT).toContain("lets the change through without a word");
    expect(HOOK_CHOICE_TEXT).toContain("the folder the plan was made for");
    expect(HOOK_CHOICE_TEXT.toLowerCase()).not.toMatch(/\bsafe\b|\bsecure\b|\bguarantee/);
  });

  it("tells, under a built suite, that the allowed list is longer than the approved plan shows, to read it first, and to delete the task folder when the task is finished", () => {
    expect(GUARD_READ_FIRST).toContain("reaches by a proven link");
    expect(GUARD_READ_FIRST).toContain("read it before you load the suite");
    expect(GUARD_READ_FIRST).toContain("delete its task folder");
    expect(GUARD_READ_FIRST.toLowerCase()).not.toMatch(/\bsafe\b|\bsecure\b|\bguarantee/);
  });

  it("says which suite is on screen and, when the box no longer matches, that the download is still the one shown", () => {
    expect(hookState(view({ hooks: true }), true)).toBe("This suite carries the enforcement hook.");
    expect(hookState(view({ hooks: false }), false)).toBe("This suite has no hook: it is guidance only.");
    expect(hookState(view({ hooks: false }), true)).toContain("The download is still the suite shown here, without it.");
    expect(hookState(view({ hooks: true }), false)).toContain("The download is still the suite shown here, with it.");
    expect(hookState(view({ hooks: false }), true)).toContain("build it again");
  });
});

// ---- the second hook, the recorder of the person's approvals (slice BN) ----

const RECORDER = { title: "Record the person's approval of a phase", summary: "Notices when the person types exactly `approve <task> <phase>`. It is not a signature." };

describe("a suite with the recorder of approvals", () => {
  it("says it carries two hooks, one that guards and one that records, and a suite with only the guard still says one", () => {
    const plain = suiteHeadline(view());
    expect(suiteHeadline(view({ hooks: true, recorder: RECORDER }))).toBe(`${plain} It also carries two hooks: one guards file changes and one records your approval of a phase.`);
    expect(suiteHeadline(view({ hooks: true }))).toBe(`${plain} It also carries one hook that guards file changes.`);
  });

  it("says which hooks the suite on screen carries, in the plural when there are two", () => {
    expect(hookState(view({ hooks: true, recorder: RECORDER }), true)).toBe("This suite carries the enforcement hooks.");
    expect(hookState(view({ hooks: true }), true)).toBe("This suite carries the enforcement hook.");
    expect(hookState(view({ hooks: true, recorder: RECORDER }), false)).toContain("The download is still the suite shown here, with it.");
  });

  it("explains before anything is built that a second hook reads what you type and what it keeps", () => {
    for (const words of ["approve <task> <phase>", "every prompt you send", "keeps nothing but", "not a signature"]) {
      expect(HOOK_CHOICE_TEXT).toContain(words);
    }
    // the first hook changes too once there are phases to approve: it holds back the later phase files and the allowed files until the typed approval
    expect(HOOK_CHOICE_TEXT).toContain("also holds back the later phase files and the plan's allowed files until you have typed");
    expect(HOOK_CHOICE_TEXT.toLowerCase()).not.toMatch(/\bsafe\b|\bsecure\b|\bguarantee/);
  });

  it("tells, under the recorder, what it does with a prompt, what it writes and what it is not", () => {
    for (const words of ["does nothing unless", "writes one small file", "not a signature", "shell", "never blocks what you type"]) {
      expect(RECORDER_NOTE).toContain(words);
    }
    expect(RECORDER_NOTE).toContain("in the table below"); // the words are in the phases table, which is drawn under this note
    expect(RECORDER_NOTE).not.toContain("table above");
    expect(RECORDER_NOTE.toLowerCase()).not.toMatch(/\bsafe\b|\bsecure\b|\bguarantee/);
  });

  it("says, in both notes, that the lines an editor puts in front of your message do not count", () => {
    // slice CH: the VS Code extension puts a note about the open file in front of what you type; the recorder takes it off
    for (const note of [HOOK_CHOICE_TEXT, RECORDER_NOTE]) {
      expect(note).toContain("puts in front of your message");
      expect(note).toContain("the open file");
      expect(note).not.toContain("whole prompt is exactly");
    }
  });

  it("gives the words the server wrote for a phase the person approves, and nothing for another phase or when there is no recorder", () => {
    const withWords = view({ hooks: true, recorder: RECORDER, approval_words: { design: "approve task-ab12cd34 design" } });
    expect(approvalWords(withWords, "design")).toBe("approve task-ab12cd34 design");
    expect(approvalWords(withWords, "tasks")).toBeNull();
    expect(approvalWords(view(), "design")).toBeNull();
    expect(hasApprovalWords(withWords)).toBe(true);
    expect(hasApprovalWords(view())).toBe(false);
    expect(hasApprovalWords(view({ approval_words: { design: "approve task-ab12cd34 design" } }))).toBe(false); // words without a recorder (nothing would record them) are not a column
  });

  it("does not take a name from the object's prototype for a phase", () => {
    const words = view({ hooks: true, recorder: RECORDER, approval_words: { design: "approve task-ab12cd34 design" } });
    expect(approvalWords(words, "constructor")).toBeNull();
    expect(approvalWords(words, "toString")).toBeNull();
  });
});

// ---- saving a suite to the plugin library (slice BH) ----

function saved(over: Partial<SuiteSaveResult> = {}): SuiteSaveResult {
  const version = { name: "task-ab12cd34", version: 1, tag: "v1", created_at: "", content_hash: "", files: {}, source_kind: "saved", source_label: "", note: "", skill_version: "", checks: [] };
  return { refused: false, created: true, name: "task-ab12cd34", version, previous: null, checks: [], changes: [], risk: null, suite: "task-ab12cd34", hooks: false, approvals: false, ...over };
}

const risk = (level: RiskInfo["level"], riskier = 0, look = 0): RiskInfo => ({ older: "v1", newer: "v2", level, counts: { riskier, look, safer: 0 }, changes: [], note: "" });
const file2 = (): SuiteSaveResult["changes"][number] => ({ path: "a", status: "changed", text: "", binary: false });

describe("the button that saves a suite", () => {
  it("is named for what it does and where it goes", () => {
    expect(SAVE_BUTTON).toBe("Save to the plugin library");
  });

  it("says before anybody presses it that the suite holds the plan's own words, that the copy stays on this computer and an export hands it on, and that no model is asked", () => {
    expect(SAVE_TEXT).toContain("plugin library");
    expect(SAVE_TEXT).toContain("this computer");
    expect(SAVE_TEXT).toMatch(/your request/);
    expect(SAVE_TEXT).toMatch(/your answers/);
    expect(SAVE_TEXT).toMatch(/export/);
    expect(SAVE_TEXT).toMatch(/no model is asked/i);
    expect(SAVE_TEXT.toLowerCase()).not.toMatch(/\bsafe\b|\bsecure\b|\bguarantee/);
  });

  it("is off, with the reason, only while a check has failed: a warning or a check that did not run does not stop a save", () => {
    expect(saveBlocked(view({ checks: [check("passed"), check("warning"), check("not run")] }))).toBeNull();
    expect(saveBlocked(view({ checks: [check("passed"), check("failed")] }))).toBe("A check failed, so the suite is not saved: see the checks above.");
  });
});

describe("what a save says happened", () => {
  it("names the first version of a suite and says nothing about risk, because there is nothing to compare with", () => {
    const m = savedMessage(saved());
    expect(m.tone).toBe("ok");
    expect(m.title).toBe("Saved 'task-ab12cd34' as v1 in the plugin library.");
    expect(m.notes).toEqual([]);
  });

  it("says when what was saved carries the hook, and what that means", () => {
    const m = savedMessage(saved({ hooks: true }));
    expect(m.notes).toEqual(["This version carries the enforcement hook, which runs on the computer where the suite is loaded."]);
  });

  it("says when it also carries the approval recorder, and that both run where the suite is loaded (slice BN)", () => {
    const m = savedMessage(saved({ hooks: true, approvals: true }));
    expect(m.notes).toEqual(["This version carries the enforcement hook and the approval recorder, which run on the computer where the suite is loaded."]);
    expect(savedMessage(saved({ hooks: false, approvals: true })).notes).toEqual([]); // the recorder never exists without the hook: a stray flag says nothing
  });

  it("calls a later version the next one after its predecessor and counts the files that changed, in the singular too", () => {
    const two = { tag: "v2", version: 2 };
    const base = saved().version!;
    const m = savedMessage(saved({ version: { ...base, ...two }, previous: "v1", changes: [file2(), file2(), file2()], risk: risk("no_new_risk") }));
    expect(m.title).toBe("Saved 'task-ab12cd34' as v2, the next version after v1, in the plugin library.");
    expect(m.notes[0]).toBe("3 files changed since v1.");
    expect(savedMessage(saved({ version: { ...base, ...two }, previous: "v1", changes: [file2()] })).notes[0]).toBe("1 file changed since v1.");
  });

  it("says in the singular and the plural how many changes make a version riskier, and sends the person to read them in the library", () => {
    const base = saved().version!;
    const v2 = { ...base, tag: "v2", version: 2 };
    const one = savedMessage(saved({ version: v2, previous: "v1", risk: risk("more_risk", 1) })).notes.join(" ");
    const many = savedMessage(saved({ version: v2, previous: "v1", risk: risk("more_risk", 2) })).notes.join(" ");
    expect(one).toContain("Compared with v1, 1 change makes it riskier. Read it in the library before you load it.");
    expect(many).toContain("Compared with v1, 2 changes make it riskier. Read them in the library before you load it.");
  });

  it("says when changes need a look, and when none makes it riskier, and that this compares two versions and never says a suite is safe", () => {
    const base = saved().version!;
    const v2 = { ...base, tag: "v2", version: 2 };
    const look = savedMessage(saved({ version: v2, previous: "v1", risk: risk("look", 0, 2) })).notes.join(" ");
    const none = savedMessage(saved({ version: v2, previous: "v1", risk: risk("no_new_risk") })).notes.join(" ");
    expect(look).toContain("Compared with v1, 2 changes need a look. Read them in the library.");
    expect(none).toContain("Compared with v1, no change makes it riskier.");
    expect(none).toContain("This compares the two versions: it is not a check that the suite is harmless.");
    for (const text of [look, none]) expect(text.toLowerCase()).not.toMatch(/\b(is|are|was|looks) safe\b/);
  });

  it("says that the same suite was already there and that nothing new was saved", () => {
    const m = savedMessage(saved({ created: false }));
    expect(m.tone).toBe("ok");
    expect(m.title).toBe("Already in the library: 'task-ab12cd34' has these same files as v1, so nothing new was saved.");
  });

  it("says a refusal in words, in the bad tone, and that nothing was saved", () => {
    const m = savedMessage(saved({ refused: true, created: false, version: null }));
    expect(m.tone).toBe("bad");
    expect(m.title).toBe("Refused: nothing was saved.");
    expect(m.notes).toEqual(["The library's own checks failed. They are listed below."]);
  });

  it("falls back to the suite's own name when the answer has none, and never says undefined or null", () => {
    const m = savedMessage(saved({ name: null, version: null }));
    expect(m.title).toBe("Saved 'task-ab12cd34' in the plugin library.");
    expect(JSON.stringify(m)).not.toMatch(/undefined|null/);
  });
});
