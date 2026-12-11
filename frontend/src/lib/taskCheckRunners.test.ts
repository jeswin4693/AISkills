import { describe, expect, it } from "vitest";
import { NONE, canStart, defaultChoice, notOfferedLine, offerKey, offerLabel, requestLine, startBody, testsLabel } from "./taskCheck";
import type { TaskCheckInstall, TaskCheckOffer, TaskCheckPreview } from "./types";

// Slice BO, task 6: jest and vitest as test commands of "Check the change". The server decides what is offered (builder/check_request.py); the page says it in words, and says before anyone clicks
// that a runner has to be one of the project's own packages, so the install has to be ticked for it, exactly as for pytest.

function install(over: Partial<TaskCheckInstall> = {}): TaskCheckInstall {
  return { kind: "node", files: ["package.json", "package-lock.json"], packages: 40, install_scripts: 0, floating: false, refused: [], not_read: [], cached: null, needs_network: true, workspaces: 0, ...over };
}

function offer(over: Partial<TaskCheckOffer> = {}): TaskCheckOffer {
  return { id: "node-jest", folder: "", label: "jest (jest --ci --json)", install: install(), ...over };
}

function preview(over: Partial<TaskCheckPreview> = {}): TaskCheckPreview {
  return {
    run_id: "r", files: ["src/util.js"], copy: { files: 12, bytes: 2048, skipped: { dependency_folder: 1, secret_name: 0, link: 0, hard_link: 0, too_large: 0, unreadable: 0 }, refused: "" },
    sandbox: { available: true, reason: "ok" }, tests: [offer()], not_offered: [], sends: "Nothing leaves this computer.", sends_packages: "Installing sends the names and versions of the packages.",
    limits: { tests_timeout_s: 120, tests_memory: "512m", install_timeout_s: 300, copy_max_files: 5000, copy_max_bytes: 50_000_000, output_chars: 4000 }, not_run: ["a"], ...over,
  };
}

describe("jest and vitest in words", () => {
  it("names each command with what it runs", () => {
    expect(testsLabel("node-jest")).toBe("jest (jest --ci --json)");
    expect(testsLabel("node-vitest")).toBe("vitest (vitest run --reporter=json)");
  });

  it("names an offer by its folder and the runner", () => {
    expect(offerLabel(offer({ folder: "web" }))).toBe("web: jest");
    expect(offerLabel(offer({ id: "node-vitest" }))).toBe("(project root): vitest");
  });

  it("says what a check was asked for", () => {
    expect(requestLine("node-jest", { folder: "web", install: true })).toBe("jest in web, with the project's packages installed");
    expect(requestLine("node-vitest", { folder: "", install: true })).toBe("vitest in the project root, with the project's packages installed");
    expect(requestLine("node-jest", { folder: "", install: false })).toBe("jest in the project root");
  });

  it("says why a runner is not offered, as one line of the server's own words", () => {
    const reason = "vitest 5.1.2 is newer than 4.x: from version 5 it writes its report into the project's own folder, which is read-only in the test box, so it cannot run here.";
    expect(notOfferedLine({ id: "node-vitest", folder: "web", label: "x", reason })).toBe(`web: vitest: ${reason}`);
    expect(notOfferedLine({ id: "node-jest", folder: "", label: "x", reason: "jest is not among the project's packages." })).toBe("(project root): jest: jest is not among the project's packages.");
  });
});

describe("when jest or vitest may be started", () => {
  const jest = offer({ folder: "web" });
  const vitest = offer({ id: "node-vitest", folder: "web", label: "vitest (vitest run --reporter=json)" });
  const builtIn = offer({ id: "node-test", folder: "web", label: "Node" });
  const saved = offer({ folder: "svc", install: install({ needs_network: false, cached: { installed_at: "2026-12-01T10:00:00+00:00", floating: false } }) });
  const refused = offer({ id: "node-vitest", folder: "bad", install: install({ refused: ["package-lock.json: a package comes from outside the registry"], packages: 0, needs_network: false }) });
  const p = preview({ tests: [jest, vitest, builtIn, saved, refused] });
  const go = (o: TaskCheckOffer, installed: boolean, confirmed: boolean) => canStart(p, offerKey(o), installed, confirmed);

  it("needs the install for each runner, because it has to be one of the project's packages, and says which one", () => {
    expect(go(jest, false, false)).toEqual({ ok: false, why: "jest has to be one of the project's packages, so tick \"Install the project's packages first\" to run it." });
    expect(go(vitest, false, true)).toEqual({ ok: false, why: "vitest has to be one of the project's packages, so tick \"Install the project's packages first\" to run it." });
  });

  it("does not need the install for Node's own runner, as before", () => {
    expect(go(builtIn, false, false)).toEqual({ ok: true, why: "" });
  });

  it("waits for the confirmation that names and versions are sent, and a saved copy needs none", () => {
    expect(go(jest, true, false).ok).toBe(false);
    expect(go(jest, true, false).why).toMatch(/registry/i);
    expect(go(jest, true, true)).toEqual({ ok: true, why: "" });
    expect(go(saved, true, false)).toEqual({ ok: true, why: "" });
  });

  it("does not install a list that was refused, and says why a person must clear the box", () => {
    const blocked = go(refused, true, true);
    expect(blocked.ok).toBe(false);
    expect(blocked.why).toMatch(/cannot be installed/i);
  });

  it("gives each of these refusals its own words, so a person can tell what to do", () => {
    const why = [go(jest, false, false), go(vitest, false, false), go(jest, true, false), go(refused, true, true)].map((r) => r.why);
    expect(new Set(why).size).toBe(4);
  });

  it("sends exactly what was chosen: the runner, the folder and the install, and the confirmation only with a network install", () => {
    expect(startBody(p, offerKey(jest), true, true)).toEqual({ tests: "node-jest", folder: "web", install: true, confirm_packages_sent: true });
    expect(startBody(p, offerKey(vitest), true, false)).toEqual({ tests: "node-vitest", folder: "web", install: true, confirm_packages_sent: false });
    expect(startBody(p, offerKey(saved), true, true).confirm_packages_sent).toBe(false); // a saved copy sends nothing, so nothing is confirmed
    expect(startBody(p, offerKey(jest), false, true).confirm_packages_sent).toBe(false); // a tick left behind after the install was cleared is never consent
    expect(startBody(p, NONE, true, true)).toEqual({ tests: "none", folder: "", install: false, confirm_packages_sent: false });
  });

  it("opens on the first offer the server listed", () => {
    expect(defaultChoice(p)).toBe(offerKey(jest));
  });
});
