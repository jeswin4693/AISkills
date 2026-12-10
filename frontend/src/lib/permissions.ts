import { plural } from "./format";
import type { SuitePermissions } from "./types";

// The page's own rules for showing the permission suggestion of a suite (slice BM, Task Conductor step C3, second part). The SERVER makes the suggestion by code from the approved plan and checks
// it against rules.md; this only says what it holds. Nothing here says a file or a project is protected, secure or safe: the rules are a suggestion the person copies, they apply to Claude's own
// file tools, and a program Claude starts can still read what a Read rule denies (seen in a real run). Everything the server sent is drawn as plain text.

export const PERMISSIONS_TITLE = "Permission suggestions";
export const COPY_LABEL = "Copy the settings";
const LISTED_AT_MOST = 5; // files named in the sentence about the net; the rest are counted

/** Said first: what this is, and that the page changes nothing. */
export const PERMISSIONS_INTRO =
  "Rules for Claude Code's own permissions, made by code from this approved plan with no model: the same list of files that rules.md shows and the hook enforces. This page changes nothing: " +
  "nothing here is applied, and your settings are never read or written. If you agree with the rules, you copy them into a settings file yourself.";

/** Said under the settings text: where it goes. */
export const PERMISSIONS_WHERE =
  "Save it as .claude/settings.local.json in your project. That file is yours alone and is normally kept out of git; .claude/settings.json is shared with everyone who clones the project, and a plan's " +
  "files belong to one task, not to the team. If you already have that file, merge the three lists by hand.";

/** Said last, in plain words: what these rules do not do. The first is from a real run, not a guess. */
export const PERMISSIONS_LIMITS: string[] = [
  "These rules apply to Claude's own file tools. A shell command, or a program Claude starts, can still read or change these files: in a test, a one-line Node script printed a file that a Read rule " +
    "denied. So the rules cut the questions and ask you about sensitive code. They are not a security boundary.",
  "Claude Code was not started to try this file when the suite was made: the check above reads the file, it does not apply it. Try it in a scratch project first.",
  "A file the plan does not list gets no rule here: this file adds nothing for it.",
];

export interface PermissionGroup {
  key: "allow" | "ask" | "deny";
  title: string;
  why: string;
  rules: string[];
  /** What to say when the group has no rule: true whatever the plan holds. */
  empty: string;
}

/** The headline: how many files are in each group. The net's size is what the server sent. */
export function permissionsHeadline(p: SuitePermissions): string {
  return `${plural(p.allow.length, "file")} allowed without asking, ${plural(p.ask.length, "file")} asked about each time, and a general net of ${plural(p.deny.length, "rule")} for secrets.`;
}

/** The three groups in a fixed order, with their rules as the server sent them. */
export function permissionGroups(p: SuitePermissions): PermissionGroup[] {
  return [
    {
      key: "allow",
      title: "Allowed without asking",
      why: "Claude Code may change these files with its file tools without asking you each time. They are files the plan lets the work change that its tier decision did not mark sensitive.",
      rules: p.allow,
      empty: "None: the plan allows no file, or each one is sensitive or blocked by the general net.",
    },
    {
      key: "ask",
      title: "Allowed, but asked about each time",
      why: "The plan lets the work change these files, but its tier decision marked them sensitive (for example authentication, payments, migrations, an environment file or a CI workflow), so Claude Code " +
        "still asks you before each change. An ask rule beats an allow rule.",
      rules: p.ask,
      empty: "None: none of the files the plan allows was marked sensitive by its tier decision, apart from any the general net blocks.",
    },
    {
      key: "deny",
      title: "Refused, whatever the plan says (a general net, not from your plan)",
      why: "Claude Code refuses to read or edit these with its file tools, anywhere in the project: environment files (.env, .env.*) and private keys or certificates (*.pem, *.key). The same four patterns " +
        "go in every suite; they do not come from your plan.",
      rules: p.deny,
      empty: "None.",
    },
  ];
}

/** The sentence about files the plan allows that the net blocks, or null when there are none. It names the files and does not repeat the server's reason. */
export function droppedText(p: SuitePermissions): string | null {
  const n = p.dropped.length;
  if (n === 0) return null;
  const shown = p.dropped.slice(0, LISTED_AT_MOST).map((d) => d.file).join(", ");
  const more = n > LISTED_AT_MOST ? ` (and ${n - LISTED_AT_MOST} more)` : "";
  const lead = n === 1 ? "1 file the plan allows is left out of the rules above because the general net blocks it" : `${n} files the plan allows are left out of the rules above because the general net blocks them`;
  return `${lead}, and a deny rule wins: ${shown}${more}.`;
}

/** What Copy puts on the clipboard: exactly the file's text, so what is copied is what the suite holds. */
export function copyText(p: SuitePermissions): string {
  return p.text;
}
