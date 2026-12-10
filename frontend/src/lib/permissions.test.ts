import { describe, expect, it } from "vitest";
import {
  COPY_LABEL, PERMISSIONS_INTRO, PERMISSIONS_LIMITS, PERMISSIONS_TITLE, PERMISSIONS_WHERE, copyText, droppedText, permissionGroups, permissionsHeadline,
} from "./permissions";
import type { SuitePermissions } from "./types";

// Slice BM. The SERVER makes the suggestion and checks it; these rules only say what it holds, in words that never claim protection. Nothing here says a file or a project is safe.

const DENY = ["Read(**/.env)", "Edit(**/.env)", "Read(**/.env.*)", "Edit(**/.env.*)", "Read(**/*.pem)", "Edit(**/*.pem)", "Read(**/*.key)", "Edit(**/*.key)"];

function perms(over: Partial<SuitePermissions> = {}): SuitePermissions {
  return {
    path: "skills/task-ab12cd34/files/suggested-permissions.json",
    text: '{\n  "permissions": {\n    "allow": [],\n    "ask": [],\n    "deny": []\n  }\n}\n',
    allow: ["Edit(/src/a.py)", "Edit(/src/b.py)"], ask: ["Edit(/src/auth.py)"], deny: DENY, dropped: [], ...over,
  };
}

/** Words that would claim a protection nothing here gives. A sentence may say "not a security boundary"; a headline, a title or a button may not use these at all. */
const CLAIMS = /\b(safe|safely|secure|secured|protect|protects|protected|protection|guarantee|guarantees|guaranteed|prevent|prevents|prevented|enforce|enforces|enforced)\b/i;

describe("the headline", () => {
  it("counts the three groups", () => {
    expect(permissionsHeadline(perms())).toBe("2 files allowed without asking, 1 file asked about each time, and a general net of 8 rules for secrets.");
  });

  it("says one file with one word and none with a zero", () => {
    expect(permissionsHeadline(perms({ allow: ["Edit(/a.py)"], ask: [] }))).toBe("1 file allowed without asking, 0 files asked about each time, and a general net of 8 rules for secrets.");
    expect(permissionsHeadline(perms({ allow: [], ask: ["Edit(/a.py)"] }))).toContain("0 files allowed without asking, 1 file asked about each time");
  });

  it("counts the net as the server sent it, not as a fixed number", () => {
    expect(permissionsHeadline(perms({ deny: ["Read(**/.env)"] }))).toContain("a general net of 1 rule for secrets");
  });

  it("makes no claim about protection", () => {
    expect(permissionsHeadline(perms())).not.toMatch(CLAIMS);
    expect(PERMISSIONS_TITLE).not.toMatch(CLAIMS);
    expect(COPY_LABEL).not.toMatch(CLAIMS);
  });
});

describe("the three groups", () => {
  it("come in the order allow, ask, deny, each with its rules as the server sent them", () => {
    const groups = permissionGroups(perms());
    expect(groups.map((g) => g.key)).toEqual(["allow", "ask", "deny"]);
    expect(groups[0].rules).toEqual(["Edit(/src/a.py)", "Edit(/src/b.py)"]);
    expect(groups[1].rules).toEqual(["Edit(/src/auth.py)"]);
    expect(groups[2].rules).toEqual(DENY);
  });

  it("say in words what each group does, and that an ask rule beats an allow rule", () => {
    const [allow, ask, deny] = permissionGroups(perms());
    expect(allow.title).toBe("Allowed without asking");
    expect(ask.title).toBe("Allowed, but asked about each time");
    expect(ask.why).toContain("An ask rule beats an allow rule");
    expect(deny.title).toContain("general net, not from your plan");
    expect(deny.why).toContain(".env");
    expect(deny.why).toContain("*.pem");
  });

  it("make no claim about protection in a title or an explanation", () => {
    for (const g of permissionGroups(perms())) {
      expect(g.title).not.toMatch(CLAIMS);
      expect(g.why).not.toMatch(CLAIMS);
    }
  });

  it("say so when a group is empty, with a reason that is true of that group", () => {
    const [allow, ask] = permissionGroups(perms({ allow: [], ask: [] }));
    expect(allow.rules).toEqual([]);
    expect(allow.empty).toBe("None: the plan allows no file, or each one is sensitive or blocked by the general net.");
    expect(ask.empty).toBe("None: none of the files the plan allows was marked sensitive by its tier decision, apart from any the general net blocks.");
  });

  it("do not change what the server sent: a rule is drawn as it is", () => {
    const odd = "Edit(/src/<b>x</b>.py)";
    expect(permissionGroups(perms({ allow: [odd] }))[0].rules).toEqual([odd]);
  });
});

describe("the files the net left out", () => {
  it("is said only when there are some", () => {
    expect(droppedText(perms())).toBeNull();
  });

  it("names the file and says a deny rule wins", () => {
    expect(droppedText(perms({ dropped: [{ file: "deploy/.env.example", reason: "r" }] }))).toBe(
      "1 file the plan allows is left out of the rules above because the general net blocks it, and a deny rule wins: deploy/.env.example.",
    );
  });

  it("counts several and cuts a long list, saying how many were left out of the sentence", () => {
    const dropped = ["a/.env", "b/.env", "c/.env", "d/.env", "e/.env", "f/.env", "g/.env"].map((file) => ({ file, reason: "r" }));
    expect(droppedText(perms({ dropped }))).toBe(
      "7 files the plan allows are left out of the rules above because the general net blocks them, and a deny rule wins: a/.env, b/.env, c/.env, d/.env, e/.env (and 2 more).",
    );
  });

  it("does not repeat the server's reason: it is the net's own wording and the sentence already says it", () => {
    expect(droppedText(perms({ dropped: [{ file: "x/.env", reason: "SECRET-REASON-TEXT" }] }))).not.toContain("SECRET-REASON-TEXT");
  });
});

describe("the words around the file", () => {
  it("say the page changes nothing and your settings are not read", () => {
    expect(PERMISSIONS_INTRO).toContain("changes nothing");
    expect(PERMISSIONS_INTRO).toContain("never read or written");
  });

  it("say where to save it and why not the shared file, and who merges", () => {
    expect(PERMISSIONS_WHERE).toContain(".claude/settings.local.json");
    expect(PERMISSIONS_WHERE).toContain(".claude/settings.json");
    expect(PERMISSIONS_WHERE).toContain("shared");
    expect(PERMISSIONS_WHERE).toContain("merge the three lists by hand");
  });

  it("say what the rules do not stop, from the real test, and that it is not a security boundary", () => {
    const all = PERMISSIONS_LIMITS.join(" ");
    expect(all).toContain("Node script printed a file that a Read rule denied");
    expect(all).toContain("not a security boundary");
    expect(all).toContain("was not started");
    expect(all).toContain("gets no rule here");
  });

  it("copy exactly the file's text", () => {
    const text = '{\n  "permissions": {}\n}\n';
    expect(copyText(perms({ text }))).toBe(text);
  });
});
