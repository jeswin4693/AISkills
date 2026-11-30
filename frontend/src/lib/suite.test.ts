import { describe, expect, it } from "vitest";
import { checkCounts, checksHeadline, downloadBlocked, groupFiles, leftOutText, statusLabel, suiteHeadline, tokensText } from "./suite";
import type { SuiteCheck, SuiteFile, SuiteView } from "./types";

const check = (status: string, name = "a check"): SuiteCheck => ({ name, status, detail: "" });
const file = (path: string, role: SuiteFile["role"], tokens = 100): SuiteFile => ({ path, role, size: tokens * 4, tokens, text: "x" });

function view(over: Partial<SuiteView> = {}): SuiteView {
  return { name: "task-ab12cd34", files: [], phases: [], left_out: 0, skills_tokens: 2700, checks: [], ...over };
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
