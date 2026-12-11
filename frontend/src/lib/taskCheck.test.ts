import { describe, expect, it } from "vitest";
import {
  LIMITS_SENTENCE, NONE, OUTCOME_LABEL, allRanSentence, canCheck, canStart, checkLine, checkStatusLabel, checksLabel, copySentence, defaultChoice, installSentence, limitsSentence, notOfferedLine,
  offerKey, offerLabel, outcomeTone, outputCutNote, pollAfterCheck, requestLine, startBody, statusTone, suiteLine, testsLabel, workingSentence,
} from "./taskCheck";
import type { TaskCheck, TaskCheckInstall, TaskCheckOffer, TaskCheckOutcome, TaskCheckPreview } from "./types";

const OUTCOMES: TaskCheckOutcome[] = ["stale", "patch_fails", "syntax_errors", "tests_regressed", "nothing_found", "not_run"];

function install(over: Partial<TaskCheckInstall> = {}): TaskCheckInstall {
  return { kind: "python", files: ["requirements.txt"], packages: 12, install_scripts: 0, floating: false, refused: [], not_read: [], cached: null, needs_network: true, workspaces: 0, ...over };
}

function offer(over: Partial<TaskCheckOffer> = {}): TaskCheckOffer {
  return { id: "python-unittest", folder: "", label: "Python unittest (python -m unittest discover)", install: install(), ...over };
}

function preview(over: Partial<TaskCheckPreview> = {}): TaskCheckPreview {
  return {
    run_id: "r", files: ["src/util.py"], copy: { files: 12, bytes: 2048, skipped: { dependency_folder: 1, secret_name: 2, link: 0, hard_link: 0, too_large: 0, unreadable: 0 }, refused: "" },
    sandbox: { available: true, reason: "ok" }, tests: [offer()], not_offered: [], sends: "Nothing leaves this computer.", sends_packages: "Installing sends the names and versions of the packages.",
    limits: { tests_timeout_s: 120, tests_memory: "512m", install_timeout_s: 300, copy_max_files: 5000, copy_max_bytes: 50_000_000, output_chars: 4000 }, not_run: ["a"], ...over,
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
    expect(pollAfterCheck("stopped")).toBeNull(); // slice BT: a stopped check is final too
  });
});

describe("the test command", () => {
  it("is named in words, and the unittest one says unittest", () => {
    expect(testsLabel("none")).toBe("Do not run tests");
    expect(testsLabel("python-unittest")).toMatch(/unittest/);
    expect(testsLabel("python-pytest")).toMatch(/pytest/);
    expect(testsLabel("node-test")).toMatch(/Node/);
    expect(testsLabel("something-new")).toBe("something-new"); // a command this page has not heard of is shown as it came, never hidden
  });
});

describe("a choice is an offer: a folder and a command", () => {
  it("names each offer by its folder and its command, in words a person reads", () => {
    expect(offerLabel(offer({ id: "python-pytest", folder: "backend" }))).toBe("backend: Python pytest");
    expect(offerLabel(offer())).toBe("(project root): Python unittest");
    expect(offerLabel(offer({ id: "node-test", folder: "web/app" }))).toBe("web/app: Node test");
    expect(offerLabel({ id: "something-new", folder: "x" })).toBe("x: something-new"); // a command this page has not heard of is shown as it came
  });

  it("keeps two offers of one command in two folders apart, and one folder's two commands apart", () => {
    const keys = [offer(), offer({ folder: "backend" }), offer({ id: "python-pytest", folder: "backend" }), offer({ id: "python-pytest" })].map(offerKey);
    expect(new Set(keys).size).toBe(4);
    expect(offerKey(offer({ folder: "backend" }))).toBe(offerKey(offer({ folder: "backend", label: "another label" }))); // the key is the folder and the command, nothing else
  });

  it("defaults to the first offer the project has, or to none", () => {
    const p = preview({ tests: [offer({ folder: "backend" }), offer({ id: "node-test", folder: "web" })] });
    expect(defaultChoice(p)).toBe(offerKey(p.tests[0]));
    expect(defaultChoice(preview({ tests: [] }))).toBe(NONE);
  });

  it("lists what is not offered with the reason, as one line", () => {
    expect(notOfferedLine({ id: "python-pytest", folder: "backend", label: "x", reason: "pytest is not among the project's packages." })).toBe(
      "backend: Python pytest: pytest is not among the project's packages.",
    );
  });
});

describe("what is sent when a check is started", () => {
  const pytest = offer({ id: "python-pytest", folder: "backend" });
  const p = preview({ tests: [offer(), pytest, offer({ id: "node-test", folder: "web", install: install({ kind: "node", needs_network: false, cached: { installed_at: "2026-12-01T10:00:00+00:00", floating: false } }) })] });

  it("sends the folder and the command of the chosen offer, with no install unless it is asked for", () => {
    expect(startBody(p, offerKey(pytest), false, false)).toEqual({ tests: "python-pytest", folder: "backend", install: false, confirm_packages_sent: false });
    expect(startBody(p, offerKey(p.tests[0]), false, false)).toEqual({ tests: "python-unittest", folder: "", install: false, confirm_packages_sent: false });
  });

  it("sends no tests, no folder and no install for 'do not run tests', whatever was ticked", () => {
    expect(startBody(p, NONE, true, true)).toEqual({ tests: "none", folder: "", install: false, confirm_packages_sent: false });
  });

  it("sends the confirmation only for an install that would use the network", () => {
    expect(startBody(p, offerKey(pytest), true, true)).toEqual({ tests: "python-pytest", folder: "backend", install: true, confirm_packages_sent: true });
    expect(startBody(p, offerKey(pytest), true, false).confirm_packages_sent).toBe(false);
    expect(startBody(p, offerKey(p.tests[2]), true, true)).toEqual({ tests: "node-test", folder: "web", install: true, confirm_packages_sent: false }); // a saved copy: nothing is sent, so nothing is confirmed
  });

  it("never sends a confirmation for an install that was not asked for: a tick left behind is not consent", () => {
    expect(startBody(p, offerKey(pytest), false, true).confirm_packages_sent).toBe(false);
  });
});

describe("when a check with packages may be started", () => {
  const unittest = offer();
  const pytest = offer({ id: "python-pytest", folder: "backend" });
  const saved = offer({ folder: "svc", install: install({ needs_network: false, cached: { installed_at: "2026-12-01T10:00:00+00:00", floating: false } }) });
  const refused = offer({ folder: "bad", install: install({ refused: ["requirements.txt line 3: a package from a URL is not installed"], packages: 0, needs_network: false }) });
  const p = preview({ tests: [unittest, pytest, saved, refused] });
  const go = (o: TaskCheckOffer, installed: boolean, confirmed: boolean) => canStart(p, offerKey(o), installed, confirmed);

  it("allows tests with nothing installed, as before, and 'do not run tests'", () => {
    expect(go(unittest, false, false)).toEqual({ ok: true, why: "" });
    expect(canStart(p, NONE, false, false)).toEqual({ ok: true, why: "" });
  });

  it("does not allow an install that would use the network until the names and versions being sent are confirmed", () => {
    const blocked = go(unittest, true, false);
    expect(blocked.ok).toBe(false);
    expect(blocked.why).toMatch(/registry/i);
    expect(go(unittest, true, true)).toEqual({ ok: true, why: "" });
  });

  it("needs no confirmation for a saved copy: nothing is sent", () => {
    expect(go(saved, true, false)).toEqual({ ok: true, why: "" });
  });

  it("does not allow an install of a list that was refused, and says to clear the box", () => {
    const blocked = go(refused, true, true);
    expect(blocked.ok).toBe(false);
    expect(blocked.why).toMatch(/cannot be installed/i);
    expect(go(refused, false, false).ok).toBe(true); // without the install the tests may still be tried, and say what they could not do
  });

  it("does not allow pytest without the install, because pytest has to be one of the project's packages", () => {
    const blocked = go(pytest, false, false);
    expect(blocked.ok).toBe(false);
    expect(blocked.why).toMatch(/pytest/i);
    expect(go(pytest, true, true).ok).toBe(true);
  });

  it("does not allow a choice the project did not offer, or a project too large to copy, and every refusal has its own words", () => {
    const stranger = canStart(p, "python-unittest|nowhere", false, false);
    expect(stranger.ok).toBe(false);
    const big = canStart(preview({ copy: { files: 1, bytes: 1, skipped: {}, refused: "This project holds more than 5,000 files." } }), offerKey(unittest), false, false);
    expect(big).toEqual({ ok: false, why: "This project holds more than 5,000 files." });
    const reasons = [blockedWhy(go(unittest, true, false)), blockedWhy(go(refused, true, true)), blockedWhy(go(pytest, false, false)), stranger.why];
    expect(new Set(reasons).size).toBe(4);
  });

  function blockedWhy(r: { ok: boolean; why: string }): string {
    expect(r.ok).toBe(false);
    expect(r.why).not.toBe("");
    return r.why;
  }
});

describe("what an install would do, in words", () => {
  it("says how many packages, from which files, and that no package's setup code runs (Python: prebuilt wheels only)", () => {
    const s = installSentence(install({ files: ["requirements.txt", "requirements-dev.txt"], packages: 12 }));
    expect(s).toContain("12 packages");
    expect(s).toContain("requirements.txt, requirements-dev.txt");
    expect(s).toMatch(/wheels/i);
    expect(s).toMatch(/no package's setup code runs/i);
    expect(installSentence(install({ packages: 1 }))).toContain("1 package ");
  });

  it("says how many Node packages have an install script that will NOT be run, and says nothing of it when none does", () => {
    const node = install({ kind: "node", files: ["package.json", "package-lock.json"], packages: 40, install_scripts: 3 });
    expect(installSentence(node)).toMatch(/3 packages have an install script that will not be run/i);
    expect(installSentence({ ...node, install_scripts: 1 })).toMatch(/1 package has an install script that will not be run/i);
    expect(installSentence({ ...node, install_scripts: 0 })).not.toMatch(/install script that will not/i);
    expect(installSentence(node)).toMatch(/scripts switched off/i);
  });

  it("says when a saved copy is used and nothing is sent, or that nothing is saved yet", () => {
    const saved = installSentence(install({ needs_network: false, cached: { installed_at: "2026-12-01T10:00:00+00:00", floating: false } }));
    expect(saved).toMatch(/saved copy from 2026-12-01/);
    expect(saved).toMatch(/nothing is sent/i);
    expect(installSentence(install())).toMatch(/nothing is saved yet/i);
  });

  it("says when a list does not fix every version, because then a saved copy is replaced after seven days", () => {
    expect(installSentence(install({ floating: true }))).toMatch(/7 days/);
    expect(installSentence(install({ floating: false }))).not.toMatch(/7 days/);
  });

  it("says what a pyproject.toml lists that is left out of the install, and says nothing of it when nothing is (slice BC)", () => {
    expect(installSentence(install({ files: ["pyproject.toml"], not_read: ["docs", "lint", "and 2 more"] }))).toContain(" Left out of the install: docs, lint, and 2 more.");
    expect(installSentence(install({ files: ["pyproject.toml"], not_read: ["[tool.poetry]"] }))).toContain(" Left out of the install: [tool.poetry].");
    expect(installSentence(install({ files: ["pyproject.toml"], not_read: [] }))).not.toMatch(/left out/i);
    expect(installSentence(install({ refused: ["x"], packages: 0, not_read: ["docs"] }))).not.toMatch(/left out/i); // a refused list says it is refused and nothing else
  });

  it("says the project itself is not installed when the packages came from a pyproject.toml, and not otherwise", () => {
    expect(installSentence(install({ files: ["pyproject.toml"] }))).toContain(" The project itself is not installed, only the packages it lists.");
    expect(installSentence(install({ files: ["backend/pyproject.toml", "backend/requirements-dev.txt"] }))).toMatch(/project itself is not installed/i);
    expect(installSentence(install({ files: ["requirements.txt"] }))).not.toMatch(/project itself/i);
    expect(installSentence(install({ kind: "node", files: ["package.json", "package-lock.json"], packages: 3 }))).not.toMatch(/project itself/i);
  });

  it("says a Yarn or pnpm lockfile is turned into an npm one before installing, and what a Yarn file cannot tell (slice BP)", () => {
    const yarn = installSentence(install({ kind: "node", files: ["package.json", "yarn.lock"], packages: 374 }));
    expect(yarn).toContain("374 packages listed in package.json, yarn.lock");
    expect(yarn).toMatch(/Yarn lockfile is turned into an npm one before installing/);
    expect(yarn).toMatch(/does not say which packages have an install script or which systems a package is for/);
    expect(yarn).toMatch(/install scripts are not counted/);
    expect(yarn).toMatch(/packages for other systems are downloaded and then left out of the saved copy/);
    const pnpm = installSentence(install({ kind: "node", files: ["web/package.json", "web/pnpm-lock.yaml"], packages: 324 }));
    expect(pnpm).toMatch(/pnpm lockfile is turned into an npm one before installing/);
    expect(pnpm).not.toMatch(/does not say which packages/); // pnpm's file does carry both
    expect(installSentence(install({ kind: "node", files: ["package.json", "package-lock.json"], packages: 3 }))).not.toMatch(/turned into/i);
    expect(installSentence(install({ files: ["yarn.lock"], refused: ["x"], packages: 0 }))).not.toMatch(/turned into/i); // a refused list says it is refused and nothing else
    expect(installSentence(install({ kind: "python", files: ["requirements.txt"] }))).not.toMatch(/turned into/i);
  });

  it("says an npm workspaces project is installed together and that the tests are given the workspace packages from the copy (slice BQ)", () => {
    const files = ["package.json", "packages/a/package.json", "packages/b/package.json", "package-lock.json"];
    const ws = installSentence(install({ kind: "node", files, packages: 7, workspaces: 3 }));
    expect(ws).toContain("7 packages listed in package.json, packages/a/package.json, packages/b/package.json, package-lock.json");
    expect(ws).toContain(" The project uses npm workspaces (3 workspace packages): the packages of the project and of every workspace package are installed together,");
    expect(ws).toContain("the tests are given the workspace packages themselves from the copy, so a proposed change to one is seen by the others.");
    expect(installSentence(install({ kind: "node", workspaces: 1 }))).toContain("(1 workspace package)");
    expect(installSentence(install({ kind: "node", workspaces: 0 }))).not.toMatch(/workspace/i); // a project without them says nothing about them
    expect(installSentence(install({ kind: "node", workspaces: 3, refused: ["x"], packages: 0 }))).not.toMatch(/workspace/i); // a refused list says it is refused and nothing else
    const saved = installSentence(install({ kind: "node", workspaces: 2, needs_network: false, cached: { installed_at: "2026-12-01T10:00:00+00:00", floating: false } }));
    expect(saved).toMatch(/workspaces \(2 workspace packages\)/);
    expect(saved).toMatch(/saved copy from 2026-12-01 is used/); // both facts, whichever order
  });

  it("names the package manager of a workspaces project by its lockfile, never calling a Yarn or pnpm project an npm one (slice BR)", () => {
    const yarn = installSentence(install({ kind: "node", files: ["package.json", "packages/a/package.json", "yarn.lock"], packages: 4, workspaces: 1 }));
    expect(yarn).toContain(" The project uses Yarn workspaces (1 workspace package): the packages of the project and of every workspace package are installed together,");
    expect(yarn).not.toMatch(/\bnpm workspaces/); // `\b`: "pnpm workspaces" contains the letters "npm workspaces" too
    expect(yarn).toContain("The Yarn lockfile is turned into an npm one before installing.");
    const pnpm = installSentence(install({ kind: "node", files: ["package.json", "packages/a/package.json", "packages/b/package.json", "pnpm-workspace.yaml", "pnpm-lock.yaml"], packages: 4, workspaces: 2 }));
    expect(pnpm).toContain(" The project uses pnpm workspaces (2 workspace packages): ");
    expect(pnpm).not.toMatch(/\bnpm workspaces/);
    expect(pnpm).toContain("The pnpm lockfile is turned into an npm one before installing.");
    const inner = installSentence(install({ kind: "node", files: ["web/package.json", "web/packages/a/package.json", "web/yarn.lock"], workspaces: 1 }));
    expect(inner).toContain("The project uses Yarn workspaces"); // a lockfile in a sub-folder is still the project's
    expect(installSentence(install({ kind: "node", files: ["package.json", "package-lock.json"], workspaces: 2 }))).toContain("The project uses npm workspaces");
  });

  it("says a refused list cannot be installed, and leaves the reasons to be shown one by one as plain text", () => {
    const s = installSentence(install({ refused: ["requirements.txt line 3: x"], packages: 0 }));
    expect(s).toMatch(/cannot be installed/i);
    expect(s).not.toContain("line 3"); // the page lists each reason itself, as text
  });

  it("never calls an install safe, trusted or verified", () => {
    const all = [
      install(), install({ kind: "node", install_scripts: 2 }), install({ floating: true }), install({ refused: ["a"] }), install({ cached: { installed_at: "2026-12-01T10:00:00+00:00", floating: false } }),
      install({ files: ["pyproject.toml"], not_read: ["docs", "and 3 more"] }), install({ kind: "node", workspaces: 3 }),
    ];
    for (const i of all) expect(installSentence(i)).not.toMatch(/\b(safe|secure|trusted|verified|harmless)\b/i);
  });
});

describe("a check that works, and the list of what ran", () => {
  it("says an install comes first and may take minutes only for a check that asked for one", () => {
    expect(workingSentence({ request: { folder: "", install: true } })).toMatch(/Installing packages first \(this can take a few minutes\)/);
    const plain = workingSentence({ request: { folder: "", install: false } });
    expect(plain).toMatch(/running in the sandbox/);
    expect(plain).not.toMatch(/Installing/);
  });

  it("counts the checks in the heading and in the sentence for a check where all ran: four, or five with the packages", () => {
    expect(checksLabel(4)).toBe("The four checks");
    expect(checksLabel(5)).toBe("The five checks");
    expect(checksLabel(3)).toBe("The 3 checks");
    expect(allRanSentence(4)).toBe("Each of the four checks ran.");
    expect(allRanSentence(5)).toBe("Each of the five checks ran.");
  });

  it("says what a check was asked for: the command, the folder and whether packages were installed", () => {
    expect(requestLine("none", { folder: "", install: false })).toBe("Do not run tests");
    expect(requestLine("python-unittest", { folder: "", install: false })).toBe("Python unittest in the project root");
    expect(requestLine("python-pytest", { folder: "backend", install: true })).toBe("Python pytest in backend, with the project's packages installed");
    expect(requestLine("something-new", { folder: "x", install: false })).toBe("something-new in x"); // a command this page has not heard of is shown as it came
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

  it("names how long an install of the packages may take", () => {
    expect(limitsSentence(preview())).toContain("Installing the project's packages stops after 300 seconds.");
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
    id: "c", run_id: "r", status: "done", outcome: "tests_regressed", headline: "h", tests_choice: "python-unittest", request: { folder: "", install: false },
    created_at: "2026-12-02T10:00:00.000+00:00", updated_at: "2026-12-02T10:00:00.000+00:00", error: "", result: null, ...over,
  });

  it("gives the time, how it ended and which tests were chosen", () => {
    const line = checkLine(item());
    expect(line).toContain(OUTCOME_LABEL.tests_regressed);
    expect(line).toMatch(/unittest/i);
  });

  it("also gives the folder the tests started in and whether the packages were installed", () => {
    const line = checkLine(item({ tests_choice: "python-pytest", request: { folder: "backend", install: true } }));
    expect(line).toContain("Python pytest in backend, with the project's packages installed");
  });

  it("says a check that works is working and one that failed to finish failed, with no outcome to quote", () => {
    expect(checkLine(item({ status: "working", outcome: "" }))).toMatch(/Checking/);
    expect(checkLine(item({ status: "failed", outcome: "" }))).toMatch(/did not finish/i);
  });

  it("says a check the person stopped was stopped, not that it failed (slice BT)", () => {
    const line = checkLine(item({ status: "stopped", outcome: "" }));
    expect(line).toMatch(/You stopped this check/);
    expect(line).not.toMatch(/did not finish|failed/i);
  });

  it("never prints a word it has no label for: a finished check whose record holds no outcome is shown as one that did not finish", () => {
    const line = checkLine(item({ status: "done", outcome: "" }));
    expect(line).toMatch(/did not finish/i);
    expect(line).not.toMatch(/undefined/);
  });
});

// Slice BB task 5 (smaller issue "AU": the box of what a tool printed gave no clear sign that the start of it was cut off). The server keeps only the END of a long output and puts "..." in front
// (`check_parse.clean_output`: "..." plus exactly `limit` characters). Only that exact shape is called cut.
describe("outputCutNote", () => {
  const LIMIT = 4000;

  it("says the start was cut off, and how much is kept, for the shape the server makes", () => {
    const cut = "..." + "x".repeat(LIMIT);
    expect(outputCutNote(cut, LIMIT)).toBe("Only the last 4,000 characters are shown: whatever the tool printed before that was cut off.");
  });

  it("says nothing about output that was not cut", () => {
    expect(outputCutNote("x".repeat(LIMIT), LIMIT)).toBeNull(); // exactly the limit is not cut
    expect(outputCutNote("short", LIMIT)).toBeNull();
    expect(outputCutNote("", LIMIT)).toBeNull();
  });

  it("does not take a project's own leading dots for a cut: the length has to be the cut shape's too", () => {
    expect(outputCutNote("...and then it failed", LIMIT)).toBeNull();
    expect(outputCutNote("x".repeat(LIMIT + 3), LIMIT)).toBeNull(); // the right length with no dots in front
  });

  it("says nothing when the limit is not known: it never guesses", () => {
    expect(outputCutNote("..." + "x".repeat(LIMIT), undefined)).toBeNull();
    expect(outputCutNote("..." + "x".repeat(LIMIT), 0)).toBeNull();
  });
});

// Slice BD (finishes the half-fixed note of slice BB task 5). The sandbox itself keeps only the START of what a command printed, and the server then keeps the END of THAT: so the box can be
// missing the real end of the output, which "the last 4,000 characters" would hide. The server says so on the item (`output_cut`); a report saved before this slice has no such key.
describe("outputCutNote when the sandbox cut the run", () => {
  const LIMIT = 4000;
  const SANDBOX = "The sandbox keeps only the first part of what a tool prints, and this tool printed more, so the last part of its output is missing here.";
  const CLIPPED = "..." + "x".repeat(LIMIT);

  it("says the end is missing, even when what is left is short", () => {
    expect(outputCutNote("a short complaint", LIMIT, true)).toBe(SANDBOX);
  });

  it("says both things, in the order they happened, when the kept part was also clipped for the page", () => {
    expect(outputCutNote(CLIPPED, LIMIT, true)).toBe(`${SANDBOX} Of the part that was kept, only the last 4,000 characters are shown.`);
  });

  it("never says the old sentence as well: 'the last 4,000 characters' would call the end of the kept part the end of the output", () => {
    expect(outputCutNote(CLIPPED, LIMIT, true)).not.toContain("whatever the tool printed before that was cut off");
  });

  it("keeps the earlier sentence for a clipped output that the sandbox did not cut", () => {
    const old = "Only the last 4,000 characters are shown: whatever the tool printed before that was cut off.";
    expect(outputCutNote(CLIPPED, LIMIT, false)).toBe(old);
    expect(outputCutNote(CLIPPED, LIMIT, undefined)).toBe(old); // a report made before this slice: unknown, so nothing new is claimed
    expect(outputCutNote(CLIPPED, LIMIT)).toBe(old);
  });

  it("says nothing for output the sandbox did not cut and that is whole", () => {
    expect(outputCutNote("short", LIMIT, false)).toBeNull();
    expect(outputCutNote("short", LIMIT, undefined)).toBeNull();
  });

  it("does not need the page's limit to say what the sandbox did, and does not guess the clip without it", () => {
    expect(outputCutNote("short", undefined, true)).toBe(SANDBOX);
    expect(outputCutNote(CLIPPED, undefined, true)).toBe(SANDBOX);
  });

  it("does not take a project's own leading dots for the clip when the sandbox cut the run", () => {
    expect(outputCutNote("...and then it failed", LIMIT, true)).toBe(SANDBOX);
  });

  it("believes only a real true: a value that merely looks true is not a cut", () => {
    expect(outputCutNote("short", LIMIT, 1 as unknown as boolean)).toBeNull();
    expect(outputCutNote("short", LIMIT, "true" as unknown as boolean)).toBeNull();
  });
});
