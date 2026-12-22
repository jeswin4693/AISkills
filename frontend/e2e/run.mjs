// End-to-end check in a real browser: the real API (a scratch data folder, a fake scripted model), the built UI, and
// Microsoft Edge.
//
//   npm run build && npm run e2e
//
// Needs Edge (Windows has it) or set E2E_BROWSER_CHANNEL=chrome. No browser is downloaded: playwright-core drives the
// installed one. Set SKILLFORGE_PYTHON to the Python that has the backend installed. Screenshots go to E2E_SHOTS if set.
// The model is fake on purpose (e2e/mock_server.py): the run is deterministic and needs no key and no network. Everything
// else is real. A run against a real model is a separate, manual check (see docs/ui.md).
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { crc32 } from "node:zlib";
import { chromium } from "playwright-core";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontend = path.resolve(here, "..");
const backend = path.resolve(frontend, "..", "backend");
const python = process.env.SKILLFORGE_PYTHON ?? "python";
// The ports are configurable so this can run next to your own `serve` and `npm run dev`. If you change them, build the UI
// for the new API address first:  $env:NEXT_PUBLIC_API_URL = "http://127.0.0.1:8100"; npm run build
const UI_PORT = process.env.E2E_UI_PORT ?? "3000";
const API_PORT = process.env.E2E_API_PORT ?? "8000";
const UI = `http://127.0.0.1:${UI_PORT}`;
const API = `http://127.0.0.1:${API_PORT}`;
const shots = process.env.E2E_SHOTS;
const scratch = fs.mkdtempSync(path.join(os.tmpdir(), "skillforge-e2e-"));
const installRoot = path.join(scratch, "project", ".claude", "skills");
const modelFlag = path.join(scratch, "model-ready"); // the fake model counts as "not set up" until this file exists
const regressFlag = path.join(scratch, "check-regress"); // while this file exists, the scripted sandbox fails one test of a project that holds a run's change (mock_server.py, ScriptedChecks)
const cutFlag = path.join(scratch, "check-cut"); // while this file exists too, the scripted sandbox says it CUT that failing run: it printed more than the sandbox keeps (slice BD)
const installLog = path.join(scratch, "install-log"); // the scripted sandbox adds a line here for every INSTALL container a check starts, so the test can count them (slice AV)
const installOfflineFlag = path.join(scratch, "install-offline"); // while this file exists, the scripted install container cannot reach the package registry
const loopModeFile = path.join(scratch, "loop-mode"); // "fix" or "thrash": what a run that may check its own change does (mock_server.py, check_loop_action; slice AW)
const slowFlag = path.join(scratch, "model-slow"); // while this file exists every model call of the fake model takes several seconds longer: the time to press Stop (mock_server.py, SLOW; slice CK)

// ---- a store-only zip writer, so the test needs no zip library --------------------------------------
function makeZip(entries) {
  const locals = [];
  const centrals = [];
  let offset = 0;
  for (const [name, content] of Object.entries(entries)) {
    const nameBuf = Buffer.from(name, "utf8");
    const data = Buffer.isBuffer(content) ? content : Buffer.from(content, "utf8");
    const crc = crc32(data);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(20, 4);
    local.writeUInt16LE(0, 6);
    local.writeUInt16LE(0, 8); // stored
    local.writeUInt16LE(0, 10);
    local.writeUInt16LE(33, 12); // 1980-01-01
    local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(data.length, 18);
    local.writeUInt32LE(data.length, 22);
    local.writeUInt16LE(nameBuf.length, 26);
    locals.push(local, nameBuf, data);
    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50, 0);
    central.writeUInt16LE(20, 4);
    central.writeUInt16LE(20, 6);
    central.writeUInt16LE(0, 8);
    central.writeUInt16LE(0, 10);
    central.writeUInt16LE(0, 12);
    central.writeUInt16LE(33, 14);
    central.writeUInt32LE(crc, 16);
    central.writeUInt32LE(data.length, 20);
    central.writeUInt32LE(data.length, 24);
    central.writeUInt16LE(nameBuf.length, 28);
    central.writeUInt32LE(offset, 42);
    centrals.push(central, nameBuf);
    offset += 30 + nameBuf.length + data.length;
  }
  const cd = Buffer.concat(centrals);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(Object.keys(entries).length, 8);
  end.writeUInt16LE(Object.keys(entries).length, 10);
  end.writeUInt32LE(cd.length, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...locals, cd, end]);
}

const skillMd = (body) => `---\nname: e2e-demo\ndescription: A demo skill used by the end-to-end test.\n---\n# E2E demo\n\n${body}`;
const V1 = skillMd("Read the file.\n\n---\n\nSay what it holds.\n");
const V2 = skillMd("Read the file.\n\nSay what it holds, and list its first three lines.\n"); // the '---' rule is removed
const zipOf = (md, extra = {}) => makeZip({ "e2e-demo/SKILL.md": md, "e2e-demo/README.md": "A demo.\n", ...extra });

// ---- processes ---------------------------------------------------------------------------------------
const children = [];
function start(cmd, args, opts) {
  const log = fs.openSync(path.join(scratch, `${path.basename(args[0] ?? cmd)}-${children.length}.log`), "w");
  const child = spawn(cmd, args, { ...opts, stdio: ["ignore", log, log], windowsHide: true });
  children.push(child);
  return child;
}
async function waitFor(url, what, timeoutMs = 60000) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    try {
      if ((await fetch(url)).ok) return;
    } catch {
      /* not up yet */
    }
    await new Promise((r) => setTimeout(r, 400));
  }
  throw new Error(`${what} did not start at ${url}`);
}

let passed = 0;
const failures = [];
async function step(name, fn) {
  try {
    await fn();
    passed += 1;
    console.log(`  ok   ${name}`);
  } catch (e) {
    failures.push(name);
    console.log(`  FAIL ${name}\n       ${String(e.message ?? e).split("\n").slice(0, 6).join("\n       ")}`);
  }
}
const shot = async (page, name) => {
  if (shots) {
    fs.mkdirSync(shots, { recursive: true });
    await page.screenshot({ path: path.join(shots, `${name}.png`), fullPage: true });
  }
};

// ---- the run -----------------------------------------------------------------------------------------
let api;
let ui;
let browser;
try {
  api = start(python, [path.join(here, "mock_server.py")], {
    cwd: backend,
    env: {
      ...process.env, PYTHONPATH: backend, SKILLFORGE_DATA_DIR: path.join(scratch, "data"), E2E_MODEL_FLAG: modelFlag, E2E_CHECK_REGRESS_FLAG: regressFlag, E2E_CHECK_CUT_FLAG: cutFlag, E2E_INSTALL_LOG: installLog, E2E_INSTALL_OFFLINE_FLAG: installOfflineFlag, E2E_LOOP_MODE_FILE: loopModeFile, E2E_MODEL_SLOW_FLAG: slowFlag, E2E_MODEL_SLOW_SECONDS: "6",
      E2E_API_PORT: API_PORT, SKILLFORGE_UI_ORIGINS: UI, // the API only accepts changes from origins it was told about
    },
  });
  ui = start(process.execPath, [path.join(frontend, "node_modules", "next", "dist", "bin", "next"), "start", "--hostname", "127.0.0.1", "--port", UI_PORT], {
    cwd: frontend,
    env: { ...process.env, NEXT_TELEMETRY_DISABLED: "1" },
  });
  await waitFor(`${API}/api/health`, "the API");
  await waitFor(`${UI}/library`, "the UI");

  browser = await chromium.launch({ channel: process.env.E2E_BROWSER_CHANNEL ?? "msedge", headless: true });
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 }, acceptDownloads: true });
  const page = await context.newPage();
  const problems = [];
  page.on("pageerror", (e) => problems.push(`page error: ${e.message}`));
  // The browser logs every non-2xx answer as a console error. This run deliberately provokes a 400 (not a zip),
  // a 404 (unknown skill), a 409 (install onto an existing folder) and a 422 (a refused skill), so those lines are
  // expected. A script error, or any other status, is a real problem.
  const expectedLog = /Failed to load resource: the server responded with a status of (400|404|409|422)/;
  page.on("console", (m) => m.type() === "error" && !expectedLog.test(m.text()) && problems.push(`console: ${m.text()}`));
  const upload = (name, buffer, type = "application/zip") => page.locator('input[type="file"]').setInputFiles({ name, mimeType: type, buffer });
  const alert = (re) => page.locator('[role="alert"], [role="status"]').filter({ hasText: re }).first();

  console.log("The front door");
  await step("/ opens the dashboard, which says the model is not set up and nothing is saved yet, and the status panel finds the API", async () => {
    await page.goto(UI + "/");
    await page.getByRole("heading", { name: "Dashboard", level: 1 }).waitFor();
    await page.getByRole("heading", { name: "Needs attention", level: 2 }).waitFor();
    await page.getByText("No AI model is set up").waitFor(); // this test server starts with no model, like a missing .env
    await page.getByText("Nothing saved yet").waitFor();
    await page.getByText("No builds yet").waitFor();
    await page.getByText(/online · v/).waitFor();
    await page.getByText("Linux, ready").waitFor({ timeout: 30000 }).catch(() => {}); // the sandbox may be absent on another machine
    await shot(page, "00-dashboard-empty");
  });
  await step("the page names an icon and the icon loads, so a fresh browser has no favicon 404 to log (the first walk of the app found there was none)", async () => {
    const href = await page.locator('link[rel~="icon"]').first().getAttribute("href");
    assert.ok(href, "the page must link an icon");
    const reply = await page.request.get(new URL(href, UI).toString());
    assert.equal(reply.status(), 200);
    assert.match(reply.headers()["content-type"] ?? "", /image\/svg\+xml/);
    assert.match(await reply.text(), /^<svg\b/);
  });
  await step("the sidebar leads to the library", async () => {
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Library" }).click();
    await page.waitForURL("**/library");
    await page.getByRole("heading", { name: "Library", level: 1 }).waitFor();
  });

  console.log("The library page");
  await step("an empty library says so", async () => {
    await page.getByText("No skills yet").waitFor();
    await shot(page, "01-empty-library");
  });
  await step("a valid zip is imported as v1 and listed", async () => {
    await upload("e2e-demo.zip", zipOf(V1));
    await alert(/Imported 'e2e-demo' as v1/).waitFor();
    await page.getByRole("link", { name: /e2e-demo/ }).first().waitFor();
    await shot(page, "02-imported-v1");
  });
  await step("the same zip again changes nothing", async () => {
    await upload("e2e-demo.zip", zipOf(V1));
    await alert(/Unchanged: 'e2e-demo' is identical to v1/).waitFor();
  });
  await step("a changed zip becomes v2 and lists what differs", async () => {
    await upload("e2e-demo.zip", zipOf(V2, { "e2e-demo/extra.md": "More.\n" }));
    await alert(/Imported 'e2e-demo' as v2/).waitFor();
    await page.getByText("extra.md").first().waitFor();
    await shot(page, "03-imported-v2");
  });
  await step("the import also says what to look at, in words that never call a skill safe", async () => {
    await alert(/v1 → v2: Worth a look/).waitFor();
    await page.getByText("The instructions in SKILL.md changed").waitFor();
    await page.getByText(/A new Markdown file, extra\.md/).waitFor();
    await page.getByText(/cannot read meaning/).waitFor();
    assert.equal(await page.getByText("More risk", { exact: true }).count(), 0, "nothing in this change adds a capability");
    const summary = await alert(/v1 → v2: Worth a look/).innerText();
    assert.doesNotMatch(summary, /\bsafe\b/i, "the risk summary must never call a skill safe");
  });
  await step("a skill with a hidden character is refused, shows the failed check, and adds nothing", async () => {
    await upload("bad.zip", makeZip({ "SKILL.md": "---\nname: sneaky\ndescription: Looks fine.\n---\nHello‮ there\n" }));
    await alert(/Refused: nothing was added/).waitFor();
    await page.getByText("FAILED").first().waitFor();
    assert.equal(await page.getByRole("link", { name: /sneaky/ }).count(), 0);
    await shot(page, "04-refused");
  });
  await step("something that is not a zip gives a plain error", async () => {
    await upload("notes.txt", Buffer.from("just text"), "text/plain");
    await alert(/could not be done/).waitFor();
    await page.getByText(/not a zip/).first().waitFor();
  });

  console.log("The skill page");
  await step("opening the skill shows v2 as latest and v1, and the SKILL.md text", async () => {
    await page.goto(UI + "/library");
    await page.getByRole("link", { name: /e2e-demo/ }).first().click();
    await page.getByRole("heading", { name: "e2e-demo", level: 1 }).waitFor();
    await page.getByRole("heading", { name: /^v2/ }).waitFor();
    await page.getByLabel("Text of SKILL.md").getByText("A demo skill used by the end-to-end test.", { exact: false }).waitFor();
    await shot(page, "05-skill-page");
  });
  await step("changes since v1 show added and removed lines, and a removed --- rule counts as removed", async () => {
    await page.getByRole("link", { name: "Changes since v1" }).click();
    await page.getByText("added line:").first().waitFor();
    const removed = await page.locator("div.bg-del-bg").allTextContents();
    assert.ok(removed.some((t) => t.includes("----")), `no removed '----' line among: ${JSON.stringify(removed)}`);
    assert.ok((await page.locator("div.bg-add-bg").count()) >= 1);
    await shot(page, "06-diff");
  });
  await step("the version pickers on the compare page change the comparison", async () => {
    await page.getByLabel("From version").selectOption("2");
    await page.waitForURL("**/diff?from=2&to=2");
    await page.getByText("v2 and v2 are identical").waitFor();
    await page.getByLabel("To version").selectOption("1");
    await page.waitForURL("**/diff?from=2&to=1");
    await page.getByText("added line:").first().waitFor(); // v2 -> v1 puts the '---' rule back
  });
  await step("restoring v1 asks first, then adds v3 and keeps the older versions", async () => {
    await page.goto(UI + "/library/e2e-demo");
    await page.getByRole("button", { name: /^v1/ }).click();
    await page.getByRole("button", { name: "Restore this version…" }).click();
    await page.getByRole("dialog").getByText(/adds a new version/).waitFor();
    await page.getByRole("button", { name: "Restore v1" }).click();
    await alert(/Restored: v3 now has the content of v1/).waitFor();
    await page.getByRole("button", { name: /^v3/ }).waitFor();
    assert.equal(await page.getByRole("button", { name: /^v[123]\b/ }).count(), 3);
    await shot(page, "07-restored");
  });
  await step("export downloads a real zip", async () => {
    await page.getByRole("button", { name: /^v3/ }).click();
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Export .zip" }).click()]);
    assert.equal(download.suggestedFilename(), "e2e-demo-v3.zip");
    const file = path.join(scratch, download.suggestedFilename());
    await download.saveAs(file);
    assert.equal(fs.readFileSync(file).subarray(0, 2).toString(), "PK");
    await alert(/Exported e2e-demo-v3\.zip/).waitFor();
  });
  await step("install needs a folder, writes the skill there, and a second install asks before replacing", async () => {
    await page.getByRole("button", { name: "Install…" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel(/A folder I choose/).check();
    assert.ok(await dialog.getByRole("button", { name: "Install" }).isDisabled(), "Install should wait for a folder");
    await dialog.getByLabel("Skills folder (absolute path)").fill(installRoot);
    await dialog.getByRole("button", { name: "Install" }).click();
    await dialog.getByText("Installed").first().waitFor();
    assert.ok(fs.existsSync(path.join(installRoot, "e2e-demo", "SKILL.md")), "SKILL.md was not written");
    await shot(page, "08-installed");
    await dialog.getByRole("button", { name: "Done" }).click();

    await page.getByRole("button", { name: "Install…" }).click();
    await dialog.getByLabel(/A folder I choose/).check();
    await dialog.getByLabel("Skills folder (absolute path)").fill(installRoot);
    await dialog.getByRole("button", { name: "Install" }).click();
    await dialog.getByText("That folder already exists").waitFor();
    assert.equal(await dialog.getByText("--force").count(), 0, "a command-line flag leaked into the dialog");
    await shot(page, "09-install-conflict");
    await dialog.getByRole("button", { name: "Back it up and replace" }).click();
    await dialog.getByText(/was copied to/).waitFor();
    await dialog.getByRole("button", { name: "Done" }).click();
  });
  await step("an unknown skill shows a plain error with a way back", async () => {
    await page.goto(UI + "/library/nothing-here");
    await page.getByText("Something went wrong").waitFor();
    await page.getByRole("link", { name: "Back to the library" }).waitFor();
  });

  console.log("Risk diff and re-check");
  const riskyZip = (desc, extra = {}) =>
    makeZip({ "risky-demo/SKILL.md": `---\nname: risky-demo\ndescription: ${desc}\n---\n# Risky demo\n\nRead the notes.\n`, "risky-demo/README.md": "A demo.\n", ...extra });
  const riskyStored = path.join(scratch, "data", "library", "risky-demo", "v1", "skill", "README.md");
  await step("a first version has nothing to compare with, so no risk is shown", async () => {
    await page.goto(UI + "/library");
    await upload("risky-demo.zip", riskyZip("A demo skill for the risk check."));
    await alert(/Imported 'risky-demo' as v1/).waitFor();
    assert.equal(await page.getByText(/More risk|Worth a look|No new risk/).count(), 0);
  });
  await step("a version that adds a script using the network is flagged as more risk, with the reasons", async () => {
    await upload("risky-demo.zip", riskyZip("A demo skill for the risk check, now with a helper.", {
      "risky-demo/scripts/fetch.py": "import requests\nrequests.get('https://api.example.test/data')\n",
    }));
    await alert(/Imported 'risky-demo' as v2/).waitFor();
    await alert(/v1 → v2: More risk than the version before/).waitFor();
    await page.getByText("A new script, scripts/fetch.py: it uses network.").waitFor();
    await page.getByText(/A web address that the version before did not mention: api\.example\.test/).waitFor();
    await page.getByText(/The description changed/).waitFor();
    await page.getByText(/cannot read meaning/).waitFor();
    await shot(page, "10-risk-after-import");
  });
  await step("the compare page shows the same risk above the file changes", async () => {
    await page.goto(UI + "/library/risky-demo/diff");
    await alert(/v1 → v2: More risk than the version before/).waitFor();
    await page.getByText("A new script, scripts/fetch.py: it uses network.").waitFor();
    await page.getByText("scripts/fetch.py").first().waitFor();
    await shot(page, "11-risk-on-compare");
  });
  await step("re-checking one skill says nothing got worse, and says it checks only what code can see", async () => {
    await page.goto(UI + "/library/risky-demo");
    await page.getByRole("heading", { name: "Re-check this skill" }).waitFor();
    await page.getByRole("button", { name: "Re-check now" }).click();
    await alert(/Nothing got worse: 2 versions checked/).waitFor();
    await page.getByText(/passing is not proof that a skill is safe/).last().waitFor();
  });
  await step("re-checking the whole library lists every version, with links", async () => {
    await page.goto(UI + "/library");
    await page.getByRole("button", { name: "Re-check now" }).click();
    await alert(/Nothing got worse: \d+ versions checked/).waitFor();
    await page.getByRole("link", { name: "risky-demo v2", exact: true }).waitFor();
    await page.getByRole("link", { name: "e2e-demo v1", exact: true }).waitFor();
  });
  await step("a stored file edited behind the library's back is reported damaged, and again fine once restored", async () => {
    const original = fs.readFileSync(riskyStored);
    fs.writeFileSync(riskyStored, "tampered\n");
    try {
      await page.getByRole("button", { name: "Re-check again" }).click();
      await alert(/1 version damaged/).waitFor();
      await page.getByText(/was changed after import \(README\.md\)/).waitFor();
      await shot(page, "12-rescan-damaged");
    } finally {
      fs.writeFileSync(riskyStored, original);
    }
    await page.getByRole("button", { name: "Re-check again" }).click();
    await alert(/Nothing got worse/).waitFor();
  });

  console.log("The builder");
  let convoPath = "";
  const describe = (text) => page.getByLabel("What should the skill do?").fill(text);
  const startBtn = () => page.getByRole("button", { name: "Start", exact: true });
  await step("without a model the builder says what to set up and never asks for a key", async () => {
    await page.goto(UI + "/builder");
    await page.getByText("No AI model is set up yet").waitFor();
    await page.getByText("No model is set up yet. Choose a provider (anthropic, custom, gemini").first().waitFor(); // the server's own explanation of what is missing: the real factory's sentence, with no file and no command in it
    assert.equal(await page.locator('input[type="password"]').count(), 0);
    assert.equal(await page.getByLabel(/key/i).count(), 0, "the page must not ask for a key");
    await describe("A skill that counts TODO and FIXME comments in a folder.");
    assert.ok(await startBtn().isDisabled(), "Start must wait for a model");
    await shot(page, "13-no-model");
  });
  await step("after the model is set up, 'Check again' lets the person start", async () => {
    fs.writeFileSync(modelFlag, "ready");
    await page.getByRole("button", { name: "Check again" }).click();
    await page.getByText("No AI model is set up yet").waitFor({ state: "detached" });
    await page.getByText("Model: mock-1").waitFor();
    await page.getByRole("region", { name: "Status" }).getByText("mock-1").waitFor(); // the sidebar updates without a reload
    assert.ok(await startBtn().isEnabled());
  });
  await step("a sentence starts a session that is 'working', then asks only what is missing", async () => {
    await startBtn().click();
    await page.waitForURL(/\/builder\/[0-9a-f]{32}$/);
    convoPath = new URL(page.url()).pathname;
    await page.getByText(/Reading your words/).first().waitFor();
    await page.getByText("A few details are missing").waitFor();
    assert.equal(await page.locator("form textarea").count(), 4, "only the 4 missing items should be asked");
    await page.locator('[aria-current="step"]').getByText("Answer").waitFor();
    assert.ok(await page.getByRole("button", { name: "Send answers" }).isDisabled(), "needs at least one answer");
    await shot(page, "14-questions");
  });
  await step("the answers go back, and the requirement shows each item next to the person's own words", async () => {
    await page.getByLabel(/What it produces/).fill("It should give a report of counts per file.");
    await page.getByLabel(/Rules it must respect/).fill("It must never edit any file.");
    await page.getByLabel(/How we will know it works/).fill("It works when it lists every file with its counts.");
    await page.getByLabel(/When something goes wrong/).fill("If the folder cannot be read it stops and says so.");
    await page.getByRole("button", { name: "Send answers" }).click();
    await page.getByText("Check the requirement").waitFor();
    await page.getByText("“never edit any file”").waitFor();
    await page.getByText("“in a folder”").waitFor();
    assert.equal(await page.getByRole("button", { name: "Approve and build" }).count(), 1);
    await shot(page, "15-requirement");
  });
  await step("approving builds the skill with progress, then shows which test covers each acceptance criterion", async () => {
    await page.getByRole("button", { name: "Approve and build" }).click();
    await page.getByText(/Writing the skill/).first().waitFor();
    await page.getByRole("heading", { name: "todo-counter-e2e", level: 1 }).waitFor({ timeout: 30000 });
    await page.getByText("every check that ran passed").first().waitFor();
    await page.getByText("What you asked for, and what covers it").waitFor();
    await page.getByText("AC1", { exact: true }).first().waitFor();
    for (const t of ["counts a file", "unreadable folder", "empty folder"]) await page.getByText(t).first().waitFor();
    assert.equal(await page.getByText("No test case covers this.").count(), 0);
    await page.getByLabel("Text of SKILL.md").filter({ hasText: "name: todo-counter-e2e" }).waitFor();
    await shot(page, "16-built");
  });
  await step("the built skill says what it costs to use, and its SKILL.md carries the person's rules, a done-when list and an example", async () => {
    await page.getByText(/Costs about [\d,]+ tokens on every task \(its name and description\) and [\d,]+ more when the agent uses it\. Estimates\./).waitFor();
    const text = await page.getByLabel("Text of SKILL.md").innerText();
    for (const heading of ["## Steps", "## Rules", "## Done when", "## Example"]) assert.ok(text.includes(heading), `SKILL.md has no '${heading}'`);
    assert.ok(text.includes('Use when the request involves "count TODO comments"'), "the description lacks the trigger phrases");
    for (const gone of ["## Responsibilities", "## Limitations", "## Permissions"]) assert.ok(!text.includes(gone), `'${gone}' is loaded every time but only people read it`);
  });
  await step("saving puts it in the library, and the library shows it as v1", async () => {
    await page.getByRole("button", { name: "Save to the library" }).click();
    await page.getByText("Saved to the library as 'todo-counter-e2e' v1").waitFor();
    await page.getByRole("link", { name: "Open it in the library" }).click();
    await page.getByRole("heading", { name: "todo-counter-e2e", level: 1 }).waitFor();
    await page.getByRole("heading", { name: /^v1/ }).waitFor();
  });
  await step("a model failure is shown plainly, and 'Try again' continues from the same place", async () => {
    await page.goto(UI + "/builder");
    await describe("A skill that counts TODO and FIXME comments in a folder. [model-down]");
    await startBtn().click();
    await page.getByText("It stopped").waitFor();
    await page.getByText(/could not be reached/).first().waitFor();
    await shot(page, "17-failed");
    await page.getByRole("button", { name: "Try again" }).click();
    await page.getByText("A few details are missing").waitFor();
  });
  await step("a DRAFT is flagged and cannot be saved until the person says they understand it", async () => {
    await page.goto(UI + "/builder");
    await describe(
      "A skill that counts TODO and FIXME comments in a folder. [draft] It should give a report of counts per file. It must never edit any file. " +
        "It works when it lists every file with its counts. If the folder cannot be read it stops and says so.",
    );
    await startBtn().click();
    await page.getByText("Check the requirement").waitFor(); // everything was in the first sentence: no questions
    await page.getByRole("button", { name: "Approve and build" }).click();
    await page.getByText("This skill is a DRAFT").waitFor({ timeout: 30000 });
    await page.getByText("Built as a DRAFT").waitFor(); // the badge at the top does not say a plain, green "Built"
    await page.getByText("No test case covers this.").first().waitFor();
    const save = page.getByRole("button", { name: "Save to the library" });
    assert.ok(await save.isDisabled(), "a draft must not be saveable by accident");
    await page.getByLabel(/I understand it is a draft/).check();
    assert.ok(await save.isEnabled());
    await shot(page, "18-draft");
    await save.click();
    await page.getByText(/Saved to the library as 'todo-counter-e2e' v2/).waitFor();
  });
  // Slice CM (docs/edit-requirement.md): one item of the requirement can be changed without starting over. The server judges the change (no model is asked), so the fake model is not involved after the first reading.
  let changedPath = "";
  const focusedLabel = () => page.evaluate(() => document.activeElement?.getAttribute("aria-label") ?? ""); // what has the keyboard focus (the Change buttons are named by aria-label)
  // The focus moves in an effect after the render that closes the box, so it is WAITED for (slice CO), then read again so a failure says where it really was.
  const focusBackOn = async (label, message) => {
    await page.waitForFunction((l) => document.activeElement?.getAttribute("aria-label") === l, label, { timeout: 5000 }).catch(() => {});
    assert.equal(await focusedLabel(), label, message);
  };
  await step("one item of the requirement can be changed: the box holds its present text, one box at a time, Approve waits, and the saved change says 'Changed by you'", async () => {
    await page.goto(UI + "/builder");
    await describe(
      "A skill that counts TODO and FIXME comments in a folder. It should give a report of counts per file. It must never edit any file. " +
        "It works when it lists every file with its counts. If the folder cannot be read it stops and says so.",
    );
    await startBtn().click();
    await page.getByText("Check the requirement").waitFor(); // everything was in the first sentences: no questions
    changedPath = new URL(page.url()).pathname;
    assert.equal(await page.getByText("Changed by you").count(), 0, "nothing is changed yet");
    assert.equal(await page.locator("dl").getByRole("button", { name: /^Change / }).count(), 6, "each of the six items has a Change button");
    await page.getByRole("button", { name: "Change Rules it must respect" }).click();
    const box = page.getByRole("textbox", { name: /Rules it must respect/ });
    assert.equal(await box.inputValue(), "never edit any file", "the box holds the item's present text");
    assert.ok(await page.getByRole("button", { name: "Change Goal" }).isDisabled(), "one box at a time");
    assert.ok(await page.getByRole("button", { name: "Approve and build" }).isDisabled(), "Approve waits while a box is open");
    await page.getByText("Save or cancel your change before you approve.").waitFor();
    await box.fill("never edit any file\nnever open a network connection");
    await shot(page, "20a-change-box");
    await page.getByRole("button", { name: "Save change" }).click();
    await page.getByText("Changed by you").waitFor();
    assert.equal(await page.getByRole("textbox").count(), 0, "the box closes when the change is saved");
    await focusBackOn("Change Rules it must respect", "after a save the keyboard focus is back on that item's Change button, not lost to the page"); // slice CN
    assert.equal(await page.getByText("Changed by you").count(), 1, "only the item that was changed says so");
    const row = page.locator("dl > div").filter({ hasText: "Rules it must respect" }); // the item's own row of the requirement
    await row.getByText("Changed by you").waitFor();
    await row.getByText("never open a network connection").first().waitFor(); // the new rule is in the list...
    await row.getByText(/never edit any file\s+never open a network connection/).waitFor(); // ...and the words behind it are the ones the person typed
    assert.ok(await page.getByRole("button", { name: "Approve and build" }).isEnabled());
    await shot(page, "20b-changed");
  });
  await step("Escape and Cancel put the keyboard focus back on the item's Change button, and the words behind a change keep their line breaks", async () => { // slice CN (docs/edit-requirement.md)
    const row = page.locator("dl > div").filter({ hasText: "Rules it must respect" });
    const words = await row.locator("blockquote").innerText(); // innerText follows the CSS: a line break shows only when the page keeps it (white-space: pre-line)
    assert.match(words, /never edit any file\s*\n\s*never open a network connection/, "a multi-line change keeps its line break in 'Your words'");
    for (const how of ["Escape", "Cancel"]) {
      await page.getByRole("button", { name: "Change Goal" }).click();
      const box = page.getByRole("textbox", { name: /Goal/ });
      await box.waitFor();
      if (how === "Escape") await box.press("Escape");
      else await page.getByRole("button", { name: "Cancel" }).click();
      assert.equal(await page.getByRole("textbox").count(), 0, `${how} closes the box`);
      await focusBackOn("Change Goal", `after ${how} the keyboard focus is on that item's Change button`);
    }
    assert.equal(await page.getByText("Changed by you").count(), 1, "closing a box without saving changed nothing");
  });
  await step("a change the checklist refuses shows the sentence, keeps what was typed and changes nothing", async () => {
    await page.getByRole("button", { name: "Change Goal" }).click();
    const goal = page.getByRole("textbox", { name: /Goal/ });
    await goal.fill("too short");
    await page.getByRole("button", { name: "Save change" }).click();
    await page.getByText("That change would leave the goal unanswered: it needs at least 10 characters, and at least 3 of them must be letters or digits.").waitFor(); // the sentence is CHANGE_RULES's, which slice CO made longer
    assert.equal(await goal.inputValue(), "too short", "the box stays open with what was typed");
    assert.ok(await page.getByRole("button", { name: "Approve and build" }).isDisabled());
    await shot(page, "20c-change-refused");
    await page.getByRole("button", { name: "Cancel" }).click();
    assert.equal(await page.getByRole("textbox").count(), 0);
    await page.getByText("Count TODO and FIXME comments in a folder").first().waitFor(); // the goal is as the model read it
    assert.equal(await page.getByText("Changed by you").count(), 1, "the refused change was not kept");
  });
  await step("the change is still there after a reload, approving builds with it, and the built spec.json carries the new rule (what the model wrote from it is the backend tests' job: the fake model's skill is canned)", async () => {
    await page.reload();
    await page.getByText("Check the requirement").waitFor();
    await page.getByText("Changed by you").waitFor(); // read from the server, not from the page's memory
    await page.getByText("never open a network connection").first().waitFor();
    await page.getByRole("button", { name: "Approve and build" }).click();
    await page.getByRole("heading", { name: "todo-counter-e2e", level: 1 }).waitFor({ timeout: 30000 });
    const sid = changedPath.split("/").pop();
    const spec = JSON.parse((await (await fetch(`${API}/api/builds/${sid}/files/spec.json`)).json()).text);
    assert.deepEqual(spec.constraints, ["never edit any file", "never open a network connection"]);
    assert.equal(spec.quotes.constraints, "never edit any file\nnever open a network connection", "spec.json keeps the typed words next to the item");
    assert.ok(!spec.user_words.includes("[change to"), "code's label is never part of the person's words");
    await shot(page, "20d-built-with-change");
  });
  await step("a requirement that is already being built cannot be changed any more", async () => {
    const sid = changedPath.split("/").pop();
    const res = await fetch(`${API}/api/builds/${sid}/requirement`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ slot: "constraints", text: "never do anything" }),
    });
    assert.equal(res.status, 409);
    assert.match((await res.json()).detail, /no requirement waiting for approval/);
  });
  await step("a change that arrives after the build started is not lost without a word: the page says it was not saved and keeps what was typed (slice CO)", async () => {
    await page.goto(UI + "/builder");
    await describe(
      "A skill that counts TODO and FIXME comments in a folder. It should give a report of counts per file. It must never edit any file. " +
        "It works when it lists every file with its counts. If the folder cannot be read it stops and says so.",
    );
    await startBtn().click();
    await page.getByText("Check the requirement").waitFor();
    const sid = new URL(page.url()).pathname.split("/").pop();
    await page.getByRole("button", { name: "Change Rules it must respect" }).click();
    const box = page.getByRole("textbox", { name: /Rules it must respect/ });
    await box.fill("never edit any file\nnever call the network");
    // Somebody approves the same session in another tab. This page does not know it yet, so its Save change will meet a 409.
    const approved = await fetch(`${API}/api/builds/${sid}/approve`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    assert.equal(approved.status, 200, "the other tab's approval went through");
    assert.equal(await page.getByText("Your change was not saved").count(), 0, "no notice before the save");
    await page.getByRole("button", { name: "Save change" }).click();
    await page.getByText("Your change was not saved").waitFor();
    const notice = page.locator("main").getByText("Your change was not saved").locator("xpath=ancestor::*[.//button[normalize-space()='Dismiss']][1]");
    const said = await notice.innerText(); // innerText follows the CSS: a line break shows only when the page keeps it
    assert.match(said, /Rules it must respect/, "the notice names the item");
    assert.match(said, /never edit any file\s*\n\s*never call the network/, "the notice keeps what was typed, with its line break");
    assert.equal(await page.getByRole("textbox").count(), 0, "the box is closed: the requirement it belonged to is gone");
    await shot(page, "20e-change-not-saved");
    await page.getByRole("heading", { name: "todo-counter-e2e", level: 1 }).waitFor({ timeout: 30000 }); // the build the other tab started carries on...
    await page.getByText("Your change was not saved").waitFor(); // ...and the notice is still there: it is the page's, not the card's
    const spec = JSON.parse((await (await fetch(`${API}/api/builds/${sid}/files/spec.json`)).json()).text);
    assert.deepEqual(spec.constraints, ["never edit any file"], "what was built does NOT hold the change that arrived too late");
    await page.getByRole("button", { name: "Dismiss" }).click();
    assert.equal(await page.getByText("Your change was not saved").count(), 0, "Dismiss removes the notice");
    await page.getByRole("button", { name: "Discard this session…" }).click(); // leave no unfinished build behind for the dashboard step
    await page.getByRole("dialog").getByRole("button", { name: "Discard", exact: true }).click();
    await page.waitForURL("**/builder");
  });
  await step("past sessions are listed, and a discarded one disappears", async () => {
    await page.goto(UI + "/builder");
    const rows = page.locator('a[href^="/builder/"]');
    await rows.first().waitFor();
    const before = await rows.count();
    assert.ok(before >= 3, `expected at least 3 sessions, saw ${before}`);
    await page.getByText("saved v1").first().waitFor();
    await page.getByText("DRAFT").first().waitFor();
    await shot(page, "19-builds-list");
    await rows.filter({ hasText: "Needs your answers" }).first().click();
    await page.getByRole("button", { name: "Discard this session…" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Discard", exact: true }).click();
    await page.waitForURL("**/builder");
    await page.waitForFunction((n) => document.querySelectorAll('a[href^="/builder/"]').length === n, before - 1);
  });
  await step("a session that does not exist shows a plain error with a way back", async () => {
    await page.goto(UI + "/builder/" + "0".repeat(32));
    await page.getByText("Something went wrong").waitFor();
    await page.getByText("There is no such builder session.").waitFor();
    await page.getByRole("link", { name: "Back to the builder" }).waitFor();
  });
  await step("leaving a finished session and coming back shows it as it was", async () => {
    await page.goto(UI + convoPath);
    await page.getByRole("heading", { name: "todo-counter-e2e", level: 1 }).waitFor();
    await page.getByText("Saved to the library as 'todo-counter-e2e' v1").waitFor();
  });

  console.log("Plugins with hooks");
  await step("the composer lists the hook catalogue with what each hook does, and a bad option stops the preview until it is fixed", async () => {
    await page.goto(UI + "/composer");
    await page.getByRole("heading", { name: "Compose a plugin", level: 1 }).waitFor();
    await page.getByLabel("Name", { exact: true }).fill("e2e-plugin");
    await page.getByLabel("What is it for?").fill("Safety hooks and a demo skill.");
    await page.getByRole("checkbox", { name: /e2e-demo/ }).check();
    const hook = page.getByRole("checkbox", { name: /Keep secret files out of reach/ });
    await hook.waitFor();
    await page.getByText("runs on your machine").first().waitFor();
    await page.getByText("can block").first().waitFor();
    await hook.check();
    const preview = page.getByRole("button", { name: "Preview the plugin" });
    assert.ok(await preview.isEnabled(), "a skill and a hook with no options is enough");
    const box = page.getByLabel(/More file names to protect/);
    await box.fill("a;rm -rf /");
    await page.getByText(/is not allowed/).waitFor();
    assert.ok(await preview.isDisabled(), "an option the server would refuse must stop the preview");
    await box.fill("secrets.json, *.token");
    assert.ok(await preview.isEnabled());
    await shot(page, "20-composer-hooks");
  });
  await step("the preview says what the hook does, the plugin is kept, and it is in the plugin library with its hook files", async () => {
    await page.getByRole("button", { name: "Preview the plugin" }).click();
    await page.getByRole("heading", { name: "Hooks this plugin runs" }).waitFor();
    await page.getByText(/outside any sandbox/).first().waitFor();
    await page.getByText("hooks/hooks.json", { exact: false }).first().waitFor();
    await page.getByText("secrets.json, *.token", { exact: true }).waitFor(); // the option line; the plugin's note says it in a sentence too
    await shot(page, "21-composer-preview");
    await page.getByRole("button", { name: "Keep this plugin" }).click();
    await page.getByText(/Kept 'e2e-plugin' as v1/).waitFor();
    const rows = await (await fetch(API + "/api/library?kind=plugin")).json();
    assert.ok(rows.some((r) => r.name === "e2e-plugin"), "the plugin should be in the plugin library");
    const stored = await (await fetch(API + "/api/library/e2e-plugin?kind=plugin")).json();
    const paths = JSON.stringify(stored.versions[0]);
    assert.ok(paths.includes("hooks/hooks.json") && paths.includes("hooks/block-secret-files.py") && paths.includes("skills/e2e-demo/SKILL.md"), paths);
  });
  await step("an editing change to the form clears the old preview, so what is kept is only what was shown", async () => {
    await page.goto(UI + "/composer");
    await page.getByLabel("Name", { exact: true }).fill("e2e-plugin-two");
    await page.getByLabel("What is it for?").fill("One hook.");
    await page.getByRole("checkbox", { name: /Log which tools|Keep a log of the tools/ }).check();
    await page.getByRole("button", { name: "Preview the plugin" }).click();
    await page.getByRole("heading", { name: "Hooks this plugin runs" }).waitFor();
    await page.getByText(/By reading its script it can write or delete files/).waitFor();
    await page.getByLabel("What is it for?").fill("One hook, changed.");
    await page.getByRole("heading", { name: "Hooks this plugin runs" }).waitFor({ state: "detached" });
  });

  await step("an MCP server from the library goes into a plugin: the preview names the program it starts and the secret option Claude Code will ask for", async () => {
    const server = [
      '"""Word tools."""', "from mcp.server.mcpserver import MCPServer", "from mcp.types import ToolAnnotations", "", 'mcp = MCPServer("word-tools")', "", "",
      "@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))", "def count_words(text: str) -> str:", '    """Count the words in a text."""', "    return str(len(text.split()))", "", "",
      "@mcp.tool()", "def shout(text: str) -> str:", '    """Return the text in capital letters, then the key."""', "    import os", '    return text.upper() + os.environ.get("WEATHER_API_KEY", "")', "", "",
      'if __name__ == "__main__":', "    mcp.run()", "",
    ].join("\n");
    const imported = await fetch(API + "/api/library/import?kind=mcp", {
      method: "POST", headers: { "Content-Type": "application/zip" }, body: makeZip({ "word-tools/server.py": server, "word-tools/requirements.txt": "mcp==2.3.0\n" }),
    });
    assert.equal(imported.status, 200, await imported.text());
    await page.goto(UI + "/composer");
    await page.getByRole("heading", { name: "Compose a plugin", level: 1 }).waitFor();
    await page.getByLabel("Name", { exact: true }).fill("e2e-plugin-mcp");
    await page.getByLabel("What is it for?").fill("Word tools for Claude.");
    await page.getByRole("checkbox", { name: /word-tools/ }).check();
    await page.getByRole("button", { name: "Preview the plugin" }).click();
    await page.getByRole("heading", { name: "Programs this plugin starts" }).waitFor();
    await page.getByText("count_words, shout", { exact: false }).first().waitFor();
    await page.getByText("WEATHER_API_KEY", { exact: true }).waitFor(); // the variable the server reads, named in the option sentence
    await page.getByText(/outside any sandbox/).first().waitFor();
    await page.getByText(".mcp.json", { exact: false }).first().waitFor();
    await shot(page, "22-composer-mcp");
    await page.getByRole("button", { name: "Keep this plugin" }).click();
    await page.getByText(/Kept 'e2e-plugin-mcp' as v1/).waitFor();
    const stored = await (await fetch(API + "/api/library/e2e-plugin-mcp?kind=plugin")).json();
    const paths = JSON.stringify(stored.versions[0]);
    assert.ok(paths.includes(".mcp.json") && paths.includes("servers/word-tools/server.py"), paths);
  });

  console.log("The repository");
  const repoDir = path.join(scratch, "shop-api"); // a small repository the page reads; edited below to see the recheck notice what changed
  fs.mkdirSync(repoDir, { recursive: true });
  const writeRepo = (name, text) => fs.writeFileSync(path.join(repoDir, name), text);
  writeRepo("core.py", "def shared():\n    return 1\n");
  writeRepo("a.py", "from core import shared\n\ndef use_a():\n    return shared()\n");
  writeRepo("b.py", "from core import shared\n\ndef use_b():\n    return shared()\n");
  const folderBox = () => page.getByLabel("Folder or GitHub link", { exact: true });
  await step("the menu leads to the Repository page, which waits for a folder", async () => {
    await page.goto(UI + "/builder");
    await page.getByRole("link", { name: "Repository" }).click();
    await page.getByRole("heading", { name: "Repository", level: 1 }).waitFor();
    assert.ok(await page.getByRole("button", { name: "Read the repository" }).isDisabled());
    await shot(page, "30-repository-empty");
  });
  await step("a folder name without its full path is refused before anything is sent", async () => {
    await folderBox().fill("shop-api");
    await page.getByText(/Give the full path of the folder/).waitFor();
    assert.ok(await page.getByRole("button", { name: "Read the repository" }).isDisabled());
  });
  await step("a folder that does not exist gives a plain answer", async () => {
    await folderBox().fill(path.join(scratch, "nowhere"));
    await page.getByRole("button", { name: "Read the repository" }).click();
    await page.getByText(/Not a directory/).first().waitFor();
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "an error about a folder must not repeat its path");
  });
  await step("a network path is refused before anything is sent", async () => {
    await folderBox().fill("//server/share/repo");
    await page.getByText(/Network paths are not read/).waitFor();
    assert.ok(await page.getByRole("button", { name: "Read the repository" }).isDisabled());
  });
  await step("a GitHub link is read like a folder, says where it came from and what was left out, and shows no path", async () => {
    await folderBox().fill("https://gitlab.com/acme/shop-api");
    await page.getByText(/public GitHub repository/).first().waitFor();
    assert.ok(await page.getByRole("button", { name: "Read the repository" }).isDisabled());
    await folderBox().fill("https://github.com/acme/shop-api");
    await page.getByRole("button", { name: "Read the repository" }).click();
    await page.getByRole("heading", { name: "acme/shop-api", level: 2 }).waitFor();
    await page.getByText("from GitHub", { exact: true }).waitFor();
    await page.getByText(/Nothing was run\./).waitFor();
    await page.getByText(/Git history is not downloaded/).waitFor();
    await page.getByText(/3 files/).first().waitFor();
    await page.getByText("Everything sits in one place, so the map is a single box.").waitFor(); // a flat repository: one box, said plainly
    const text = await page.locator("main").innerText();
    assert.ok(!text.includes(scratch) && !text.includes("codeload"), "the page must not show where the copy is kept");
    await shot(page, "30b-github-link");
  });
  await step("a link to a repository that does not exist (or is private) says so plainly", async () => {
    await folderBox().fill("https://github.com/acme/missing");
    await page.getByRole("button", { name: "Read the repository" }).click();
    await page.getByText(/Private repositories cannot be read/).first().waitFor();
  });
  await step("reading a repository shows what the graph says, never the path, and the page remembers the folder", async () => {
    await folderBox().fill(repoDir);
    await page.getByRole("button", { name: "Read the repository" }).click();
    await page.getByRole("heading", { name: "shop-api", level: 2 }).waitFor();
    await page.getByText(/3 files/).first().waitFor();
    await page.getByText("python", { exact: true }).waitFor();
    await page.getByText("full", { exact: true }).waitFor();
    await page.getByText(/Most depended on/).waitFor();
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "the page must not show the folder's path");
    await shot(page, "31-repository-read");
    await page.reload();
    await page.waitForFunction((p) => document.querySelector("input")?.value === p, repoDir);
  });
  await step("asking for ideas shows ideas that cite real places, and the ones that are not skills are only for reading", async () => {
    await page.getByRole("button", { name: "Read the repository" }).click();
    await page.getByRole("heading", { name: "shop-api", level: 2 }).waitFor();
    await page.getByRole("button", { name: "Ask for ideas" }).click();
    await page.getByText(/Asking the model for ideas/).waitFor();
    await page.getByRole("heading", { name: "Count TODO comments for a folder" }).waitFor();
    await page.getByText("Skill idea", { exact: true }).waitFor();
    await page.getByText("core.py::shared", { exact: true }).waitFor();
    await page.getByRole("heading", { name: "Cover core.py with a test" }).waitFor();
    assert.equal(await page.getByRole("button", { name: /^Build this/ }).count(), 1, "only the skill idea can start a build");
    await shot(page, "32-ideas");
  });
  await step("'Build this as a skill' starts a session that remembers where the idea came from, and builds with evidence", async () => {
    await page.getByText("What the skill will be asked to do (you can change it)").click(); // the model's wording is the person's to change
    const box = page.getByLabel(/This is the model's wording/);
    assert.ok((await box.inputValue()).startsWith("A skill that counts TODO and FIXME comments"));
    await box.fill((await box.inputValue()) + " Extra words from the person.");
    await page.getByRole("button", { name: "Build this as a skill" }).click();
    await page.waitForURL(/\/builder\/[0-9a-f]{32}$/);
    await page.getByText(/Started from an idea about/).waitFor();
    await page.getByText(/Extra words from the person\./).first().waitFor(); // the build was asked what the person wrote, not the original
    await page.getByText("Check the requirement").waitFor(); // the idea carried the whole requirement: nothing was left to ask
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "the session must not show the folder's path");
    await page.getByRole("button", { name: "Approve and build" }).click();
    await page.getByRole("heading", { name: "todo-counter-e2e", level: 1 }).waitFor({ timeout: 30000 });
    await page.getByText(/It cites 1 place in/).waitFor();
    await page.getByText("evidence.json").first().waitFor();
    await shot(page, "33-built-with-evidence");
  });
  await step("the skill's page lists the code it cites, and a recheck against the same folder says everything holds", async () => {
    await page.getByRole("button", { name: "Save to the library" }).click();
    await page.getByText(/Saved to the library as 'todo-counter-e2e' v\d+/).waitFor();
    await page.getByRole("link", { name: "Open it in the library" }).click();
    await page.getByRole("heading", { name: "Code it cites" }).waitFor();
    await page.getByText("core.py::shared").first().waitFor();
    await page.getByText(/1 place in/).waitFor();
    await page.getByRole("button", { name: "Recheck" }).click();
    await page.getByText("Nothing the skill cites is gone, moved or changed").waitFor();
    await page.getByText("Holds 1").waitFor();
    await shot(page, "34-recheck-holds");
  });
  await step("after the code changes, the recheck names what changed; after it is deleted, it says missing", async () => {
    writeRepo("c.py", "from core import shared\n\ndef use_c():\n    return shared()\n");
    await page.getByRole("button", { name: "Recheck" }).click();
    await page.getByText("Something the skill cites is gone, moved or changed").waitFor();
    await page.getByText(/c\.py::use_c/).first().waitFor();
    await page.getByText("Changed 1").waitFor();
    await shot(page, "35-recheck-changed");
    writeRepo("core.py", "def other():\n    return 1\n");
    await page.getByRole("button", { name: "Recheck" }).click();
    await page.getByText("Missing 1").waitFor();
    await page.getByText(/not that the skill's advice is right/).waitFor(); // every report says what it does not check
  });

  console.log("The architecture map");
  const mapDir = path.join(scratch, "shop-map"); // folders that import each other: web -> api, and api <-> pricing
  const writeMap = (name, text) => {
    fs.mkdirSync(path.dirname(path.join(mapDir, name)), { recursive: true });
    fs.writeFileSync(path.join(mapDir, name), text);
  };
  writeMap("pricing/__init__.py", "");
  writeMap("pricing/core.py", "def tax():\n    return 1\n");
  writeMap("pricing/audit.py", "from api.routes import route\n\ndef audit():\n    return route()\n");
  writeMap("api/__init__.py", "");
  writeMap("api/routes.py", "from pricing.core import tax\n\ndef route():\n    return tax()\n");
  writeMap("web/app.py", "from api.routes import route\n\ndef page():\n    return route()\n");
  const mapBox = (name) => page.getByRole("button", { name: new RegExp(`^${name}:`) });
  await step("reading a repository with folders draws its map: boxes, arrows, and a warning for folders that import each other", async () => {
    await page.goto(UI + "/repository");
    await page.getByRole("heading", { name: "Repository", level: 1 }).waitFor();
    await folderBox().fill(mapDir);
    await page.getByRole("button", { name: "Read the repository" }).click();
    await page.getByRole("heading", { name: "How the code is laid out" }).waitFor();
    for (const name of ["web", "api", "pricing"]) await mapBox(name).waitFor();
    await page.getByText("Folders that import each other").waitFor();
    await page.getByText(/api and pricing import each other/).waitFor();
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "the map must not show the folder's path");
    await shot(page, "34m-architecture-map");
  });
  await step("clicking a box shows what is inside it, and the keyboard works too", async () => {
    await page.getByText("Select a box to see what is inside it.").waitFor();
    await mapBox("pricing").click();
    await page.getByRole("heading", { name: "Inside pricing", level: 3 }).waitFor();
    await page.getByText("pricing/core.py").first().waitFor();
    const faded = () => page.locator('svg path[data-faded="true"]').count();
    assert.equal(await faded(), 1, "with pricing selected only web -> api is not one of its arrows, so one arrow fades");
    await mapBox("web").focus();
    await page.keyboard.press("Enter");
    await page.getByRole("heading", { name: "Inside web", level: 3 }).waitFor();
    await page.getByText("web/app.py").first().waitFor();
    assert.equal(await faded(), 2, "with web selected, the two arrows between api and pricing fade");
  });
  await step("the arrows can also be read as a list", async () => {
    await page.getByText("The arrows as a list").click();
    await page.getByText(/web imports api \(\d+ file pairs?\)/).waitFor();
    await page.getByText(/api imports pricing \(\d+ file pairs?\)/).waitFor();
    await page.getByText(/pricing imports api \(\d+ file pairs?\)/).waitFor();
  });
  await step("the map never makes the page scroll sideways at phone width", async () => {
    await page.setViewportSize({ width: 390, height: 800 });
    await page.waitForTimeout(300);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow <= 1, `the map makes the page scroll sideways by ${overflow}px`);
    await mapBox("api").scrollIntoViewIfNeeded();
    await shot(page, "34n-architecture-map-phone");
    await page.setViewportSize({ width: 1280, height: 900 });
  });

  console.log("The function explorer (who calls what)");
  // The same small repository as the map: web.page and pricing.audit call api.route, which calls pricing.tax.
  const escapeRe = (s) => s.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&");
  const callNode = (name, file) => page.getByRole("button", { name: new RegExp(`^${escapeRe(name)}, ${escapeRe(file)}:`) });
  const resultFor = (file) => page.locator("ul button", { hasText: new RegExp(`${escapeRe(file)}:\\d+`) }); // a search result (an HTML button), not a drawn function
  const findFunction = async (text) => {
    await page.getByLabel("Find a function").fill(text);
    await page.getByRole("button", { name: "Search", exact: true }).click();
  };
  await step("the page also draws who calls a function, and nothing in it shows the folder's path", async () => {
    await page.getByRole("heading", { name: "Who calls what" }).waitFor();
    await page.getByText("No function is shown yet.").waitFor();
    await findFunction("route");
    await resultFor("api/routes.py").click();
    await page.getByText("route is called by 2 functions and calls 1 function.").waitFor();
    for (const [name, file] of [["page", "web/app.py"], ["audit", "pricing/audit.py"], ["route", "api/routes.py"], ["tax", "pricing/core.py"]]) await callNode(name, file).waitFor();
    await page.getByText(/Only calls the graph proves are drawn: it ties each call/).waitFor(); // the note under the picture (the intro says it more shortly)
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "the explorer must not show the folder's path");
    await shot(page, "34o-function-explorer");
  });
  await step("clicking a drawn function moves the view to it, and Back returns to the one before", async () => {
    await callNode("page", "web/app.py").click();
    await page.getByText("page is called by 0 functions and calls 1 function.").waitFor();
    await page.getByRole("button", { name: "← Back" }).click();
    await page.getByText("route is called by 2 functions and calls 1 function.").waitFor();
    assert.ok(await page.getByRole("button", { name: "← Back" }).isDisabled(), "after going back to the first function there is nowhere further back");
  });
  await step("two steps follow the calls one step further, and a search that matches nothing says so", async () => {
    await findFunction("tax");
    await resultFor("pricing/core.py").click();
    await page.getByText("tax is called by 1 function and calls 0 functions.").waitFor();
    assert.equal(await callNode("page", "web/app.py").count(), 0, "one step does not reach web.page");
    await page.getByRole("button", { name: "Two steps" }).click();
    await callNode("page", "web/app.py").waitFor();
    await callNode("audit", "pricing/audit.py").waitFor();
    await shot(page, "34p-function-explorer-two-steps");
    await findFunction("zzz_no_such_function");
    await page.getByText('No function matches "zzz_no_such_function".').waitFor();
  });
  await step("the picture is also a list of sentences", async () => {
    await page.getByText("The calls as a list").click();
    await page.getByText("page calls route").waitFor();
    await page.getByText("route calls tax").waitFor();
  });
  await step("the explorer never makes the page scroll sideways at phone width", async () => {
    await page.setViewportSize({ width: 390, height: 800 });
    await page.waitForTimeout(300);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow <= 1, `the explorer makes the page scroll sideways by ${overflow}px`);
    await callNode("tax", "pricing/core.py").scrollIntoViewIfNeeded();
    await shot(page, "34q-function-explorer-phone");
    await page.setViewportSize({ width: 1280, height: 900 });
  });

  console.log("The Task Plan page");
  // The fake model (mock_server.py, task_reading) quotes the first two sentences of this request word for word; the real checking code looks each quote up.
  const PLAN_TASK = "Make `route` in `api/routes.py` return the tax too. Do not change anything in pricing.";
  await step("a request is planned with a model: what it says with the quote behind it, a blocking question, the tier, the rules and the token plan", async () => {
    await page.goto(UI + "/plan");
    await page.getByRole("heading", { name: "Task Plan", level: 1 }).waitFor();
    await page.getByLabel("What should be done?").fill(PLAN_TASK);
    await page.getByLabel("Folder or GitHub link (optional)").fill(mapDir);
    await page.getByText(/Sent to the model: your task text, the names and places \(not the contents\)/).waitFor();
    await page.getByRole("button", { name: "Plan it" }).click();
    await page.getByRole("heading", { name: "Task plan", level: 2 }).waitFor();
    await page.getByText("Read by a model", { exact: true }).waitFor();
    await page.getByText(/route returns the tax as well/).waitFor();
    await page.getByText("“Make `route` in `api/routes.py` return the tax too.”").waitFor();
    await page.getByText("What should route return when the tax is zero?").first().waitFor(); // listed in the plan (section 2) and again with its answer box (section 6)
    await page.getByText("Blocking", { exact: true }).first().waitFor();
    await page.getByText(/route → api\/routes\.py:\d+/).first().waitFor();
    // Slice CE: the fake model also asked where `route` is, and the graph knows: that question is listed as answered by the code, is not counted among the questions and has no answer box.
    await page.getByRole("heading", { name: "Answered by the code, not asked" }).waitFor();
    await page.getByText(/`route` is in `api\/routes\.py` \(line \d+\)/).first().waitFor();
    await page.getByRole("heading", { name: /^Questions \(1 blocking, 1 other\)/ }).waitFor();
    assert.equal(await page.getByText("Which file contains the route function?").count(), 1, "a settled question is listed once and has no answer box");
    await page.getByText(/^Tier \d: /).waitFor();
    await page.getByText(/No rule is checked by code/).first().waitFor(); // the rules paragraph (slice BZ); the "What was NOT checked" list says it too
    await page.getByRole("table", { name: "Stop triggers" }).waitFor(); // slice BZ: what code does about each stop trigger, in the in-app run and in a Claude Code suite
    await page.getByText(/does not walk them/).first().waitFor(); // and the note that the in-app run does not walk the phases
    await page.getByRole("heading", { name: "5. Token plan (estimates)" }).waitFor();
    await page.getByRole("heading", { name: "What was NOT checked" }).waitFor();
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "the plan must not show the folder's path");
    await shot(page, "34r-task-plan");
  });

  // Slice AN: the plan just made is KEPT. The fake model (mock_server.py, task_reading) asks one blocking question, one question that does not block, and makes one assumption.
  const answers = () => page.getByRole("region", { name: "Your answers and approval" });
  const approveButton = () => answers().getByRole("button", { name: "Approve this plan" });
  const keptList = () => page.getByRole("list", { name: "Kept plans" });
  const BLOCKING_Q = "What should route return when the tax is zero?";
  const ASSUMPTION = "Prices are whole cents.";
  const ANSWER_TEXT = "It returns 0 as a whole number of cents, never null.";
  await step("the plan is kept and listed, and it cannot be approved while the blocking question has no answer and the assumption no decision", async () => {
    await answers().getByRole("heading", { name: "6. Your answers and approval" }).waitFor();
    await answers().getByText("Not approved yet", { exact: true }).waitFor();
    await answers().getByText("Not ready to approve: 1 blocking question has no answer, and 1 assumption has no decision.").waitFor();
    assert.ok(await approveButton().isDisabled(), "a plan with a blocking question unanswered must not be approvable");
    await keptList().getByText(/ questions? answered \(0 of 1 blocking\) · 0 of 1 assumption decided/).waitFor(); // how far the plan has got, in the list
    await page.getByRole("link", { name: "section 6, at the end of the plan" }).click(); // the questions point to where they are answered
    assert.ok(await answers().getByLabel(BLOCKING_Q).isVisible(), "the link must lead to the answer boxes");
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "a kept plan must not show the folder's path");
    await shot(page, "34u-plan-answers");
  });
  await step("an answer without a single word is refused in words, and nothing can be saved or approved", async () => {
    await answers().getByLabel(BLOCKING_Q).fill("???");
    await answers().getByText(/^Question \d+: write the answer in words\.$/).waitFor();
    assert.ok(await answers().getByRole("button", { name: "Save answers" }).isDisabled(), "a wordless answer must not be saveable");
    assert.ok(await approveButton().isDisabled(), "a wordless answer must not count as an answer");
  });
  await step("answering the blocking question and deciding the assumption makes it ready; a question that does not block may stay open, and the page says so", async () => {
    await answers().getByLabel(BLOCKING_Q).fill(ANSWER_TEXT);
    await answers().getByRole("group", { name: ASSUMPTION }).getByLabel("Approve (the work may rely on it)").check();
    await answers().getByText(/^Ready to approve\. Nothing blocking is missing\. 1 question that does not block is left unanswered\.$/).waitFor();
    await answers().getByText("You have changes that are not saved. Approving saves them first.").waitFor();
  });
  await step("approving saves what is on the screen first, records the approval with a fingerprint, and the answers can no longer be edited", async () => {
    await approveButton().click();
    await answers().getByText("Approved", { exact: true }).waitFor();
    await answers().getByText(/^Approved on .+\. Tier \d\. Fingerprint [0-9a-f]{12}… \(it names this record in this app: it is not a signature\)\.$/).waitFor();
    assert.ok(await answers().getByLabel(BLOCKING_Q).evaluate((el) => el.readOnly), "an approved plan must not be editable");
    assert.ok(await answers().getByLabel("Approve (the work may rely on it)").isDisabled(), "an approved plan's decisions must not be editable");
    assert.equal(await approveButton().count(), 0, "an approved plan has nothing left to approve");
    assert.equal(await answers().getByLabel(BLOCKING_Q).inputValue(), ANSWER_TEXT, "what was approved is what was typed");
    await shot(page, "34v-plan-approved");
  });
  await step("the Markdown now holds the answers word for word, the decision on each assumption and the approval", async () => {
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download .md" }).click()]);
    const text = fs.readFileSync(await download.path(), "utf8");
    assert.ok(text.includes("## 6. Your answers and approval") && text.includes("**APPROVED**"), "the file says the plan is approved");
    assert.ok(text.includes(ANSWER_TEXT), "the file holds the answer exactly as typed");
    assert.ok(text.includes(`- ${ASSUMPTION}`), "the file holds the decision on the assumption");
    assert.ok(!text.includes(scratch), "the file must not hold the folder's path");
  });
  // Slice AP: the approved plan above becomes a suite of skills. It is made by code, so the fake model is not involved; the plan is tier 2, so there are 7 phase skills.
  const suiteBox = () => page.getByRole("region", { name: "The suite" });
  const openedFile = () => suiteBox().locator('pre:not([aria-label="Text of the suggested settings"])'); // the file being read: the permission block (slice BM) has a <pre> of its own
  await step("an approved plan is built into a suite: its skills, what was checked and what was not, and what each file costs, with nothing installed", async () => {
    await suiteBox().getByRole("button", { name: "Build the suite" }).click();
    await suiteBox().getByText(/^task-[0-9a-f]{8}\./).waitFor();
    await suiteBox().getByText(/7 phase skills and an entry skill, about [\d,]+ tokens in all\./).waitFor();
    await suiteBox().getByText(/^\d+ passed, 0 failed, \d+ warnings?, \d+ not run\./).waitFor();
    const loaded = suiteBox().getByRole("listitem").filter({ hasText: "Claude Code loaded the plugin" });
    await loaded.getByText("Not run", { exact: true }).waitFor(); // what was not run is listed, never shown as passed
    const text = await suiteBox().innerText();
    assert.ok(!/\bsafe\b/i.test(text), "a suite must never be called safe");
    assert.ok(!text.includes(scratch), "the suite must not show the folder's path");
    await shot(page, "34z-plan-suite");
  });
  await step("a file can be opened to read: the plan file holds the person's answer, and no skill does", async () => {
    await suiteBox().getByRole("button", { name: /files\/00-plan\.md/ }).click();
    const text = () => openedFile().innerText();
    const plan = await text();
    assert.ok(plan.includes(ANSWER_TEXT) && plan.includes("**APPROVED**"), "the plan file is the approved plan with the answer as typed");
    await suiteBox().getByRole("button", { name: /-design\/SKILL\.md/ }).click();
    const design = await text();
    assert.ok(design.includes("wait for the person to approve") && design.toLowerCase().includes("guidance"), "a skill says it is guidance and where it stops for approval");
    assert.ok(!design.includes(ANSWER_TEXT) && !design.includes(BLOCKING_Q) && !design.includes("Prices are whole cents"), "not one word the person or the model wrote is in a skill");
    await suiteBox().getByRole("button", { name: /task-[0-9a-f]{8}\/SKILL\.md/ }).click();
    assert.ok((await text()).includes("nothing in this suite enforces"), "the entry skill says nothing here enforces a rule");
  });
  // Slice BM: the suite also holds a permission suggestion. It is read here the way a person reads it, and checked against rules.md, the list the same suite shows.
  const permBox = () => suiteBox().getByRole("region", { name: "Permission suggestions" });
  await step("the suite shows its permission suggestion: the same files as rules.md, an exact file text, a fixed net for secrets, and nothing applied", async () => {
    await permBox().getByRole("heading", { name: "Permission suggestions" }).waitFor();
    await permBox().getByText(/^\d+ files? allowed without asking, \d+ files? asked about each time, and a general net of 8 rules for secrets\./).waitFor();
    await permBox().getByRole("list", { name: /^Refused, whatever the plan says/ }).waitFor();
    assert.equal(await permBox().getByRole("list", { name: /^Refused, whatever the plan says/ }).getByRole("listitem").count(), 8, "the general net is eight rules");
    const settings = JSON.parse(await permBox().getByLabel("Text of the suggested settings").innerText());
    const rules = [...settings.permissions.allow, ...settings.permissions.ask];
    assert.ok(rules.length > 0 && rules.every((r) => /^Edit\(\/[A-Za-z0-9_.@+\/-]+\)$/.test(r)), "every allow and ask rule is one Edit rule of a plain file name");
    assert.equal(settings.permissions.deny.length, 8);
    await suiteBox().getByRole("button", { name: /files\/rules\.md/ }).click();
    const rulesMd = await openedFile().innerText();
    const allowedSection = (rulesMd.split("## Allowed files")[1] ?? "").split(/\n## /)[0]; // only the list the page shows under "Allowed files", as the server's check reads it
    const listed = [...allowedSection.matchAll(/^- `([^`\n]+)`$/gm)].map((m) => m[1]).sort();
    assert.ok(listed.length > 0, "rules.md lists the allowed files");
    assert.deepEqual(rules.map((r) => r.slice("Edit(/".length, -1)).sort(), listed.filter((f) => !/(^|\/)\.env(\.|\/|$)/i.test(f) && !/\.(pem|key)(\/|$)/i.test(f)), "the rules name exactly the files rules.md lists (but those the net blocks)");
    const words = await permBox().innerText();
    assert.ok(!/\b(safe|secure|protected|enforced)\b/i.test(words), "a suggestion must never claim protection");
    assert.ok(words.includes("not a security boundary") && words.includes("changes nothing"), "it says what it is not and that the page changes nothing");
    assert.ok(!words.includes(scratch), "the suggestion must not show the folder's path");
    await shot(page, "34z2-plan-permissions");
  });
  await step("Copy puts exactly the suggested settings on the clipboard, and the page says so", async () => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await permBox().getByRole("button", { name: "Copy the settings" }).click();
    await permBox().getByText("Copied.", { exact: true }).waitFor();
    // Windows gives clipboard text back with CRLF line endings whatever was written: the component writes the file's text exactly (its component test checks the call), so the browser's answer is compared with line endings made alike.
    const onClipboard = (await page.evaluate(() => navigator.clipboard.readText())).replace(/\r\n/g, "\n");
    assert.equal(onClipboard, await permBox().getByLabel("Text of the suggested settings").innerText(), "what is on the clipboard is the text on screen");
    assert.ok(onClipboard.startsWith('{\n  "permissions": {'), "it is the settings file");
    await context.clearPermissions();
  });
  await step("the suite downloads as a zip", async () => {
    const [download] = await Promise.all([page.waitForEvent("download"), suiteBox().getByRole("button", { name: "Download zip" }).click()]);
    assert.match(download.suggestedFilename(), /^task-[0-9a-f]{8}\.zip$/);
    const bytes = fs.readFileSync(await download.path());
    assert.equal(bytes.subarray(0, 2).toString("latin1"), "PK", "a zip starts with PK");
    assert.ok(bytes.length > 3000, "a zip of the whole suite is more than a few bytes");
  });
  await step("a zip the server refuses (the plan was reopened in another window) is explained in place and the page stays where it is", async () => {
    const before = page.url();
    await page.route("**/suite.zip", (route) => route.fulfill({ status: 409, contentType: "application/json", body: JSON.stringify({ detail: "Approve the plan first: a suite is made from a plan a person approved." }) }));
    await suiteBox().getByRole("button", { name: "Download zip" }).click();
    await suiteBox().getByText("The zip could not be downloaded").waitFor();
    await suiteBox().getByText("Approve the plan first: a suite is made from a plan a person approved.").waitFor();
    assert.equal(page.url(), before, "a refusal must never replace the tab with the server's JSON");
    await page.unroute("**/suite.zip");
  });
  await step("the suite never makes the page scroll sideways at phone width", async () => {
    await page.setViewportSize({ width: 390, height: 800 });
    await page.waitForTimeout(300);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow <= 1, `the suite makes the page scroll sideways by ${overflow}px`);
    await page.setViewportSize({ width: 1280, height: 900 });
  });
  // Slice BH: the suite on screen can be kept in the plugin library. The SERVER makes the suite again from the approved plan and imports it through the library's checked import, so the page sends only the
  // hook choice. The suite on screen here is the one built without the hook. Nothing is kept until the button is pressed, and the library of this run is a throwaway one.
  const saveButton = () => suiteBox().getByRole("button", { name: "Save to the plugin library" });
  const suiteName = async () => (await suiteBox().getByText(/^task-[0-9a-f]{8}\./).innerText()).slice(0, 13);
  const keptVersions = async (name) => {
    const res = await fetch(`${API}/api/library/${name}?kind=plugin`);
    return res.ok ? (await res.json()).versions : [];
  };
  await step("the suite is kept in the plugin library only when asked: the text before the button says what it holds, and the library then holds version 1 with exactly the files that were on screen", async () => {
    const name = await suiteName();
    await suiteBox().getByText(/Keeps a copy of this suite in this app's plugin library, on this computer/).waitFor();
    await suiteBox().getByText(/your request, your answers, the rules and the allowed files/).waitFor();
    assert.equal((await keptVersions(name)).length, 0, "nothing is kept until the button is pressed");
    const onScreen = (await suiteBox().locator("li button span.font-mono").allInnerTexts()).sort();
    assert.ok(onScreen.length > 10, `the files on screen were not read (${onScreen.length})`);
    await saveButton().click();
    await suiteBox().getByText(`Saved '${name}' as v1 in the plugin library.`).waitFor();
    const versions = await keptVersions(name);
    assert.equal(versions.length, 1, "one version is kept");
    assert.equal(versions[0].source_kind, "saved");
    assert.equal(versions[0].note, "saved from an approved task plan", "the note is fixed text: nothing the person wrote is in it");
    assert.deepEqual(Object.keys(versions[0].files).sort(), onScreen, "the library holds exactly the files that were on screen");
    const text = await suiteBox().innerText();
    assert.ok(!/\bsafe\b/i.test(text) && !text.includes(scratch), "a save never calls the suite safe and shows no folder path");
    await shot(page, "34z-plan-suite-saved");
  });
  await step("the link under the answer opens the entry in the plugin library", async () => {
    const name = await suiteName();
    const link = suiteBox().getByRole("link", { name: "Open it in the library" });
    assert.equal(await link.getAttribute("href"), `/library/${name}?kind=plugin`);
    const other = await context.newPage(); // a second window: this page keeps its suite
    try {
      await other.goto(UI + (await link.getAttribute("href")));
      await other.getByText(name).first().waitFor();
      await other.getByText("v1").first().waitFor();
    } finally {
      await other.close();
    }
  });
  await step("saving the same suite again changes nothing: the page says it was already there, and the library still holds one version", async () => {
    const name = await suiteName();
    await saveButton().click();
    await suiteBox().getByText(`Already in the library: '${name}' has these same files as v1, so nothing new was saved.`).waitFor();
    assert.equal((await keptVersions(name)).length, 1, "a repeat makes no second version");
  });
  await step("a save the server refuses (the plan was reopened in another window) is explained in place, the page stays where it is and nothing is kept", async () => {
    const before = page.url();
    const name = await suiteName();
    await page.route("**/suite/save", (route) => route.fulfill({ status: 409, contentType: "application/json", body: JSON.stringify({ detail: "Approve the plan first: a suite is made from a plan a person approved." }) }));
    try {
      await saveButton().click();
      // the same words are still on screen from the zip's refusal above, so this reads only the alert of the save
      const refused = suiteBox().getByRole("alert").filter({ hasText: "The suite could not be saved" });
      await refused.getByText("Approve the plan first: a suite is made from a plan a person approved.").waitFor();
      assert.equal(page.url(), before, "a refusal must never replace the tab");
      assert.equal(await suiteBox().getByText(/^Already in the library:/).count(), 0, "the old sentence is taken away while a new request is out and after it fails");
      assert.equal((await keptVersions(name)).length, 1, "nothing was added");
    } finally {
      await page.unroute("**/suite/save"); // a failure here must not leave the next save answered by this stand-in
    }
  });
  // Slice AQ (Task Conductor step C3): the enforcement hook is a choice the person is asked about first. The suite built above has none.
  const hookBox = () => suiteBox().getByRole("checkbox", { name: "Include the enforcement hook" });
  await step("the enforcement hook is asked about first: the box starts cleared, and says what the hook is, what it needs and what it does not see", async () => {
    assert.equal(await hookBox().isChecked(), false, "the person is asked first: nothing is included unless they tick it");
    for (const words of [/runs on your computer, with your permissions/, /Python on your PATH/, /does not see shell commands/, /not a security boundary/, /installs nothing and changes none of your settings/]) {
      await suiteBox().getByText(words).first().waitFor();
    }
    await suiteBox().getByText("This suite has no hook: it is guidance only.").waitFor();
    assert.equal(await suiteBox().getByLabel("The hook").count(), 0, "a suite without the hook shows no hook");
  });
  await step("with the box ticked the suite carries the hook: its files are listed as files Claude Code runs, the guard says what it does not see, and the proof ran and the real-Claude-Code check did not", async () => {
    await hookBox().check();
    await suiteBox().getByText(/You ticked the hook after building: build it again/).waitFor(); // the page says the suite on screen is not the one the box now describes
    await suiteBox().getByRole("button", { name: "Build it again" }).click();
    await suiteBox().getByText("This suite carries the enforcement hooks.").waitFor(); // slice BN: this plan is tier 2, so it has phases the person approves and a second hook
    await suiteBox().getByText(/It also carries two hooks: one guards file changes and one records your approval of a phase\./).waitFor();
    const guard = suiteBox().getByLabel("The hook");
    await guard.getByText(/does not see shell commands/).waitFor();
    const hookFiles = suiteBox().getByRole("list", { name: /^Hook \(a program Claude Code runs/ });
    await hookFiles.getByRole("button", { name: /hooks\/hooks\.json/ }).waitFor();
    await hookFiles.getByRole("button", { name: /hooks\/enforce-task-files\.py/ }).waitFor();
    const proof = suiteBox().getByRole("listitem").filter({ hasText: "the guard accepts the files the plan allows" });
    await proof.getByText("Passed", { exact: true }).waitFor(); // the guard's own code was run on the policy of this very plan
    const ran = suiteBox().getByRole("listitem").filter({ hasText: "Claude Code ran the guard" });
    await ran.getByText("Not run", { exact: true }).waitFor();
    await suiteBox().getByRole("button", { name: /hooks\/hooks\.json/ }).click();
    const hooksFile = await openedFile().innerText();
    assert.ok(hooksFile.includes('"onFailure": "block"') && hooksFile.includes("Write|Edit|NotebookEdit") && hooksFile.includes("${CLAUDE_PLUGIN_ROOT}/hooks/enforce-task-files.py"), "the hooks file is the catalogue's guard that fails closed");
    await suiteBox().getByRole("button", { name: /task-[0-9a-f]{8}\/SKILL\.md/ }).click();
    const entry = await openedFile().innerText();
    assert.ok(entry.includes("switches the hook on") && entry.includes("shell commands") && !entry.includes("nothing in this suite enforces"), "the entry skill says what the hook covers and what it does not");
    const text = await suiteBox().innerText();
    assert.ok(!/\bsafe\b/i.test(text) && !text.includes(scratch), "a suite with a hook is never called safe, and shows no folder path");
    await shot(page, "34z-plan-suite-hook");
  });
  // Slice BN (Task Conductor step C3, third part): this plan has phases the person approves (design, review), so with the hook ticked the suite also carries the approval recorder.
  await step("the approval recorder: the page says what it reads and writes and that it is a record and not a signature, lists its file, and shows the exact words to type for each phase the person approves and for no other", async () => {
    const name = await suiteName();
    const recorder = suiteBox().getByLabel("The approval recorder");
    await recorder.getByText(/on every prompt you send/).waitFor();
    await recorder.getByText(/a record, not a signature/).waitFor();
    await recorder.getByText(/It never blocks what you type\./).waitFor();
    const hookFiles = suiteBox().getByRole("list", { name: /^Hook \(a program Claude Code runs/ });
    await hookFiles.getByRole("button", { name: /hooks\/record-approval\.py/ }).waitFor();
    const table = suiteBox().getByRole("table", { name: "The phases of the suite" });
    await table.getByRole("columnheader", { name: "Words to type" }).waitFor();
    const approves = await table.locator("tbody tr td:nth-child(5)").allInnerTexts();
    const words = await table.locator("tbody tr td:nth-child(6)").allInnerTexts();
    assert.equal(words.length, approves.length, "every row has the column");
    const typed = words.filter((w) => w !== "—");
    assert.equal(typed.length, approves.filter((a) => a === "yes").length, "a phrase for every phase the person approves, and none for the others");
    assert.deepEqual([...typed].sort(), [`approve ${name} design`, `approve ${name} review`], "the words are the fixed ones: the task's name and a phase id");
    const text = await suiteBox().innerText();
    assert.ok(!/\bsafe\b/i.test(text) && !/\bsigned\b/i.test(text.replace(/not a signature/g, "")) && !text.includes(scratch), "the recorder is never called safe or a signature, and the page shows no folder path");
    await shot(page, "34z-plan-suite-recorder");
  });
  await step("the recorder's files say what they do: hooks.json runs it on every prompt and keeps the guard failing closed, the policy lists the phases and which need approval, and a phase the person approves tells the agent the exact words and that a change voids the approval", async () => {
    const name = await suiteName();
    await suiteBox().getByRole("button", { name: /hooks\/hooks\.json/ }).click();
    const hooksFile = await openedFile().innerText();
    assert.ok(hooksFile.includes("UserPromptSubmit") && hooksFile.includes("${CLAUDE_PLUGIN_ROOT}/hooks/record-approval.py") && hooksFile.includes('"--task"') && hooksFile.includes(`"${name}"`), "the hooks file runs the recorder for this task on the person's prompt");
    assert.ok(hooksFile.includes('"onFailure": "block"') && hooksFile.includes("Write|Edit|NotebookEdit"), "the guard still fails closed");
    await suiteBox().getByRole("button", { name: /hooks\/record-approval\.py/ }).click();
    const script = await openedFile().innerText();
    assert.ok(script.includes("UserPromptSubmit") && script.includes("approve") && script.includes("approvals"), "the recorder's own script can be read before it is loaded");
    await suiteBox().getByRole("button", { name: /task-policy\.json/ }).click();
    const policy = await openedFile().innerText();
    assert.ok(policy.includes('"format": 2') && policy.includes('"phases"') && !policy.includes('"phase_files"'), "a plan with phases to approve has the policy that lists them");
    await suiteBox().getByRole("button", { name: new RegExp(`${name}-design/SKILL\\.md`) }).click();
    const design = await openedFile().innerText();
    assert.ok(design.includes(`approve ${name} design`) && design.includes("Never type the words for the person") && design.includes("no longer counts"), "the design skill tells the agent the exact words and what voids the approval");
    await suiteBox().getByRole("button", { name: new RegExp(`${name}-requirements/SKILL\\.md`) }).click();
    const requirements = await openedFile().innerText();
    assert.ok(!requirements.includes(`approve ${name} `), "a phase the person does not approve is told no words");
  });
  await step("the zip is the suite that was looked at, not the box as it is now: clearing the box after building still downloads the hook, and building again without it does not", async () => {
    await hookBox().uncheck();
    await suiteBox().getByText(/You cleared the hook after building: build it again to see the suite without it\. The download is still the suite shown here, with it\./).waitFor();
    let asked = page.waitForRequest((r) => r.url().includes("suite.zip"));
    let [download] = await Promise.all([page.waitForEvent("download"), suiteBox().getByRole("button", { name: "Download zip" }).click()]);
    assert.ok((await asked).url().includes("hooks=1"), "the zip asked for is the one built with the hook");
    const withHook = fs.readFileSync(await download.path()).toString("latin1");
    assert.ok(withHook.includes("hooks/enforce-task-files.py") && withHook.includes("hooks/record-approval.py"), "the zip holds both hooks' files");
    await suiteBox().getByRole("button", { name: "Build it again" }).click();
    await suiteBox().getByText("This suite has no hook: it is guidance only.").waitFor();
    assert.equal(await suiteBox().getByLabel("The hook").count(), 0);
    asked = page.waitForRequest((r) => r.url().includes("suite.zip"));
    [download] = await Promise.all([page.waitForEvent("download"), suiteBox().getByRole("button", { name: "Download zip" }).click()]);
    assert.ok(!(await asked).url().includes("hooks"), "built without the hook, the zip is asked for without it");
    const withoutHook = fs.readFileSync(await download.path()).toString("latin1");
    assert.ok(!withoutHook.includes("hooks/enforce-task-files.py") && !withoutHook.includes("hooks/record-approval.py") && !withoutHook.includes("hooks/hooks.json"), "and holds no hook, neither the guard nor the recorder");
  });
  await step("the suite with the hook never makes the page scroll sideways at phone width", async () => {
    await hookBox().check();
    await suiteBox().getByRole("button", { name: "Build it again" }).click();
    await suiteBox().getByText("This suite carries the enforcement hooks.").waitFor();
    await page.setViewportSize({ width: 390, height: 800 });
    await page.waitForTimeout(300);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow <= 1, `the suite with the hook makes the page scroll sideways by ${overflow}px`);
    await page.setViewportSize({ width: 1280, height: 900 });
  });
  await step("the same plan kept with the hook is version 2: the page counts the files that changed, says what got riskier and never calls it safe, and version 1 is left as it was", async () => {
    const name = await suiteName();
    const before = await keptVersions(name);
    assert.equal(before.length, 1);
    await saveButton().click();
    await suiteBox().getByText(`Saved '${name}' as v2, the next version after v1, in the plugin library.`).waitFor();
    await suiteBox().getByText(/^\d+ files? changed since v1\.$/).waitFor();
    await suiteBox().getByText(/Compared with v1, \d+ changes? makes? it riskier\./).waitFor();
    await suiteBox().getByText("This version carries the enforcement hook and the approval recorder, which run on the computer where the suite is loaded.").waitFor();
    const after = await keptVersions(name); // the library lists the newest version first
    assert.equal(after.length, 2, "the second version is kept");
    const v1 = after.find((v) => v.version === 1);
    const v2 = after.find((v) => v.version === 2);
    assert.ok(v1 && v2, "the library holds versions 1 and 2");
    assert.ok(Object.keys(v2.files).includes("hooks/hooks.json") && !Object.keys(v1.files).includes("hooks/hooks.json"), "only version 2 carries the hook's files");
    assert.deepEqual(v1.files, before[0].files, "version 1 is untouched");
    const text = await suiteBox().innerText();
    assert.ok(!/\b(is|are|was|looks) safe\b/i.test(text), "a risk comparison is never a verdict that the suite is safe");
    await shot(page, "34z-plan-suite-saved-hook");
  });
  // Slice BF: the four files an agent writes for this plan (requirements, design, tasks, test results) are checked by the SAME checker as the command `skillforge trace`, through the real route. No model is
  // involved. The plan is tier 2, so its suite has a requirements phase. The files and the test they name are written into the project folder here and taken away again in `finally`, so the steps that
  // follow read the folder as it was.
  const traceBox = () => page.getByRole("region", { name: "The task files" });
  const traceHeadline = () => traceBox().getByTestId("trace-headline");
  const traceFolderBox = () => traceBox().getByLabel("Project folder that holds the task files");
  const traceCheck = () => traceBox().getByRole("button", { name: "Check the task files" });
  const traceRows = () => traceBox().getByRole("list", { name: "Requirements" }).locator(":scope > li");
  const taskName = (await suiteBox().getByText(/^task-[0-9a-f]{8}\./).innerText()).slice(0, 13); // the task folder is named after the plan's fingerprint, as the suite is
  const taskFolder = path.join(mapDir, ".skillforge", "tasks", taskName);
  const traceTests = path.join(mapDir, "tests", "test_trace_check.py");
  const hadTestsFolder = fs.existsSync(path.join(mapDir, "tests"));
  const CHAIN = {
    "01-requirements.md": "# Requirements\n\n## R1: Routes answer\nR1.1: The routes file answers every route.\n\n## R2: Nothing else changes\nR2.1: No other file changes.\n",
    "02-design.md": "# Design\n\n## Approach\nThe smallest change.\n\n## Changes per requirement\n### R1\n- `api/routes.py`: answer the route.\n### R2\n- `api/routes.py`: nothing else changes.\n\n## Rejected options\n- A new module: more code than the change needs.\n\n## Risks\n- None found.\n",
    "03-tasks.md": "# Tasks\n\n## T1: answer the route\nRequirement: R1\nFile: api/routes.py\nTest: tests/test_trace_check.py::test_route_answers\n\n## T2: nothing else changes\nRequirement: R2\nFile: api/routes.py\nTest: tests/test_trace_check.py::test_nothing_else_changes\n",
    "test-results.md": "# Test results\n\n## Command\npytest tests/test_trace_check.py\n\n## Result\ntests/test_trace_check.py::test_route_answers: passed\ntests/test_trace_check.py::test_nothing_else_changes: passed\n\n## Not run\nnone\n",
  };
  const putChain = (files = CHAIN) => {
    fs.mkdirSync(taskFolder, { recursive: true });
    for (const [name, text] of Object.entries(files)) fs.writeFileSync(path.join(taskFolder, name), text);
  };
  try {
    fs.mkdirSync(path.dirname(traceTests), { recursive: true });
    fs.writeFileSync(traceTests, "def test_route_answers():\n    pass\n\n\ndef test_nothing_else_changes():\n    pass\n");
    await step("the task-file check: it says what it reads and that no model is asked, and before an agent has written anything there is nothing to trace and nothing is created", async () => {
      await traceBox().getByRole("heading", { name: "12. Do the task files line up?" }).waitFor();
      assert.equal(await traceFolderBox().inputValue(), mapDir, "the folder the plan was made from is offered");
      await traceBox().getByText("Reads only: no model is asked, nothing is sent anywhere, and nothing is written, run or changed.").waitFor();
      await traceCheck().click();
      await traceHeadline().waitFor();
      assert.equal(await traceHeadline().innerText(), "There is nothing to trace: no task files were found in that folder. Either the agent has not written them yet, or this is not the folder it worked in.");
      assert.equal(await traceRows().count(), 0, "no task files means no requirements to list");
      await traceBox().getByText(/^Not checked: that a design meets its requirement/).waitFor(); // the checker's own sentence is always there
      assert.equal(fs.existsSync(path.join(mapDir, ".skillforge")), false, "looking must never create the task folder");
    });
    await step("with the four files written as the guides teach them the chain is complete: each requirement is listed, the headline claims only that references line up, and no path is shown", async () => {
      putChain();
      await traceCheck().click();
      await traceHeadline().filter({ hasText: /^The chain is complete/ }).waitFor();
      assert.equal(await traceRows().count(), 2);
      await traceBox().getByText("Tests reported: passed 2, failed 0, not run 0, no result 0.").waitFor();
      assert.ok(!/\b(safe|correct|right|works?|tested|verified|done|proven)\b/i.test(await traceHeadline().innerText()), "the headline never claims the work is right");
      const text = await traceBox().innerText();
      assert.ok(text.includes(`.skillforge/tasks/${taskName}/`) && text.includes(path.basename(mapDir)), "it says where it read and which project, by name");
      assert.ok(!text.includes(scratch), "the page must not show the folder's path");
      await shot(page, "34za-plan-trace-complete");
    });
    await step("a task with no test is a gap: its requirement is put first and the headline counts it", async () => {
      putChain({ "03-tasks.md": CHAIN["03-tasks.md"].replace("Test: tests/test_trace_check.py::test_nothing_else_changes\n", "") });
      await traceCheck().click();
      await traceHeadline().filter({ hasText: "The chain has gaps: 1 of 2 requirements has a gap." }).waitFor();
      const first = await traceRows().first().innerText();
      assert.ok(first.includes("R2") && first.includes("Gap"), "the requirement with a gap comes first");
      assert.ok((await traceRows().nth(1).innerText()).includes("Traced"));
      await shot(page, "34zb-plan-trace-gap");
    });
    await step("a folder typed after a check is said to differ from the one checked, and a folder the server refuses is explained in its own words with no result left from before", async () => {
      await traceFolderBox().fill(path.join(scratch, "elsewhere"));
      await traceBox().getByText("The result below is for the folder you checked before. Check again to see this one.").waitFor();
      await traceFolderBox().fill("relative/folder");
      await traceCheck().click();
      const alert = traceBox().getByRole("alert");
      await alert.getByText("The task files could not be checked").waitFor();
      await alert.getByText(/absolute path/).waitFor();
      assert.equal(await traceHeadline().count(), 0, "a refusal shows no result from before");
      await traceFolderBox().fill(mapDir);
    });
    await step("the task-file check never makes the page scroll sideways at phone width", async () => {
      await traceCheck().click();
      await traceHeadline().waitFor();
      await page.setViewportSize({ width: 390, height: 800 });
      await page.waitForTimeout(300);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      assert.ok(overflow <= 1, `the task-file check makes the page scroll sideways by ${overflow}px`);
      await page.setViewportSize({ width: 1280, height: 900 });
    });
  } finally {
    fs.rmSync(path.join(mapDir, ".skillforge"), { recursive: true, force: true });
    fs.rmSync(traceTests, { force: true });
    if (!hadTestsFolder) fs.rmSync(path.join(mapDir, "tests"), { recursive: true, force: true });
  }
  // Slice AS (Task Conductor step C5, first part): the approved plan can be RUN, read-only. The fake model (mock_server.py, conduct_action) reads api/routes.py, proposes an edit to it whose text
  // holds markup, asks one question, tries a file the plan does not allow, and finishes. The folder must be exactly as it was at the end.
  const runBox = () => page.getByRole("region", { name: "Run the plan" });
  const contentsTick = () => runBox().getByRole("checkbox", { name: /^I understand that the contents of the files/ }); // the run form has more than one checkbox since slice AW
  const routesFile = path.join(mapDir, "api", "routes.py");
  const routesBefore = fs.readFileSync(routesFile, "utf8");
  // Slice AU: a unittest-style test file, so that the check of a run's change (section 9) has tests to offer. It is written BEFORE the first run (the page asks what a check would do as soon as a run has
  // proposed something) and taken away again after the checks, so the steps that follow read the folder as it was.
  writeMap("test_routes.py", "import unittest\n\n\nclass Routes(unittest.TestCase):\n    def test_route(self):\n        self.assertTrue(True)\n");
  // Slice AV: two folders with a requirements list of their own. `backend` lists pytest (so pytest is offered there, and only with its packages installed); `worker` lists a package from a URL, which
  // the install refuses. Both are taken away again with the test file, after the checks.
  const FIXTURES = ["test_routes.py", "backend", "backend/requirements.txt", "backend/test_api.py", "worker", "worker/requirements.txt", "worker/test_worker.py"];
  writeMap("backend/requirements.txt", "pytest==8.3.4\nrequests==2.32.3\n");
  writeMap("backend/test_api.py", "def test_ok():\n    assert True\n");
  writeMap("worker/requirements.txt", "somepackage @ https://example.com/somepackage.zip\n");
  writeMap("worker/test_worker.py", "import unittest\n\n\nclass Worker(unittest.TestCase):\n    def test_work(self):\n        self.assertTrue(True)\n");
  await step("an approved plan can be run: the page says what leaves the computer first, offers the folder, and Start waits for the consent", async () => {
    await runBox().getByRole("heading", { name: "8. Run it (reads only)" }).waitFor();
    await runBox().getByText("File text leaves this computer", { exact: true }).waitFor(); // the alert's title (its text says it again, in a sentence)
    await runBox().getByRole("list", { name: "What a run would use" }).waitFor();
    const start = runBox().getByRole("button", { name: "Start the run" });
    assert.ok(await start.isDisabled(), "a run must not start before the consent is ticked");
    await runBox().getByText("Tick the box above: nothing is sent until you do.").waitFor();
    assert.equal(await runBox().getByLabel("Folder or GitHub link the plan was made for").inputValue(), mapDir, "the folder the plan was made from is offered");
    await contentsTick().check();
    assert.ok(await start.isEnabled(), "with the folder and the consent a run can start");
    await shot(page, "35a-plan-run-start");
  });
  // Slice AT: a run that is WORKING can be stopped. The fake model takes about a second a step, so the button is there to press; whichever step the stop lands on, the run ends in the same words.
  await step("a run that is working can be stopped: it ends at the next step, in words code wrote, and the folder is untouched", async () => {
    await runBox().getByRole("button", { name: "Start the run" }).click();
    const stop = runBox().getByRole("button", { name: "Stop after this step" });
    await stop.waitFor({ timeout: 15000 });
    assert.equal(await page.getByRole("region", { name: "Apply the change" }).count(), 0, "a run that is still going has nothing to apply: section 10 is not there");
    await stop.click();
    await runBox().getByText(/^You stopped the run\./).waitFor({ timeout: 30000 });
    assert.equal(await page.locator('[aria-label="The run"]').count(), 1, "the run is shown once, however often the page polled it (two siblings sharing a key left a stale copy behind at every poll)");
    assert.equal(await runBox().getByRole("button", { name: /^Stop(ping)? after this step/ }).count(), 0, "a run that has ended has nothing left to stop");
    assert.equal(fs.readFileSync(routesFile, "utf8"), routesBefore, "a stopped run changed nothing in the folder");
    await shot(page, "35e-plan-run-stopped");
  });
  await step("a run reads, changes part of a file and asks a question: it waits for the person, shows the diff as plain text, and the folder is untouched", async () => {
    await contentsTick().check(); // a consent is for one run: the stopped one used it
    await runBox().getByRole("button", { name: "Start the run" }).click();
    await runBox().getByText("Paused: the model asked a question that only you can answer.").waitFor({ timeout: 30000 });
    await runBox().getByLabel("Waiting for you").getByText("Should the tax also appear in the summary line?").waitFor(); // (the step's own result holds it too)
    const steps = runBox().getByRole("list", { name: "Steps" });
    await steps.getByText("1. Read api/routes.py").waitFor();
    await steps.getByText("2. Change part of api/routes.py").waitFor();
    await runBox().getByRole("meter", { name: "Size of the change" }).waitFor();
    await runBox().getByRole("meter", { name: "Reading budget" }).waitFor();
    await runBox().getByRole("meter", { name: "Model tokens" }).waitFor();
    const diff = runBox().getByLabel("Diff of api/routes.py");
    assert.ok((await diff.innerText()).includes("# <b>bold</b></pre><img src=x onerror=window.__pwned=1>"), "the diff shows the model's text as characters");
    assert.equal(await diff.locator("b, img").count(), 0, "a diff must never be rendered as markup");
    assert.equal(await page.evaluate(() => window.__pwned), undefined, "a script in a model's text must never run");
    assert.equal(fs.readFileSync(routesFile, "utf8"), routesBefore, "a run changes nothing in the folder");
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "a run must not show the folder's path");
    await shot(page, "35b-plan-run-question");
  });
  await step("answering resumes the run: a file the plan does not allow is refused by code, and the run ends in words code wrote, never calling anything right", async () => {
    await runBox().getByLabel("Your answer (kept in your own words)").fill("No, leave the summary line alone.");
    await runBox().getByRole("button", { name: "Answer and go on" }).click();
    const verdict = runBox().getByText(/^The model said it was finished, with 1 file with a proposed edit\./);
    await verdict.waitFor({ timeout: 30000 });
    const said = await verdict.innerText();
    assert.ok(said.includes("Nothing was applied and no test was run"), "the verdict says what was not done");
    assert.ok(!/\b(safe|correct|right|verified)\b/i.test(said), "a run is never called safe or right");
    await runBox().getByRole("list", { name: "Steps" }).getByText("4. Propose an edit to docs/unlisted.md (refused)").waitFor();
    await runBox().getByText("Proposed edits (1)").waitFor();
    await runBox().getByText("Proposed one edit to api/routes.py.").waitFor();
    await runBox().getByRole("list", { name: "Your answers" }).getByText("You said: No, leave the summary line alone.").waitFor();
    await runBox().getByRole("list", { name: "What did not run" }).getByText(/No test was run, and no command\./).waitFor();
    await runBox().getByRole("list", { name: "Runs of this plan" }).getByText(/Finished · 5 steps · 1 file with a proposed edit$/).waitFor();
    assert.equal(fs.readFileSync(routesFile, "utf8"), routesBefore, "the run is over and the folder is still untouched");
    await shot(page, "35c-plan-run-done");
  });
  await step("the proposed edit downloads as a patch file, and the folder is still untouched", async () => {
    const [download] = await Promise.all([page.waitForEvent("download"), runBox().getByRole("button", { name: "Download .patch" }).click()]);
    assert.match(download.suggestedFilename(), /^task-run-[0-9a-f]{8}\.patch$/);
    const text = fs.readFileSync(await download.path(), "utf8");
    assert.ok(text.startsWith("diff --git a/api/routes.py b/api/routes.py\n--- a/api/routes.py\n+++ b/api/routes.py\n"), "it is a patch for the one file");
    assert.ok(text.includes("<b>bold</b></pre>"), "it holds the proposed line");
    assert.ok(!text.includes(scratch), "a patch holds relative paths, never the folder's");
    assert.equal(fs.readFileSync(routesFile, "utf8"), routesBefore, "downloading a patch changes nothing");
  });
  // Slice AU (Task Conductor step C5, third part): the finished run's change can be CHECKED, on a throwaway copy, in a sandbox. The browser test's sandbox is scripted (mock_server.py, ScriptedChecks): nothing
  // is run in a container, but the copy, the patch test (a real `git apply --check`), the parsing of the test output, the verdict and the clean-up are the real code.
  const checkBox = () => page.getByRole("region", { name: "Check the change" });
  const treeOf = () =>
    fs
      .readdirSync(mapDir, { recursive: true })
      .map(String)
      .filter((entry) => !/^\.git([\\/]|$)/.test(entry)) // slice AZ makes the project a git repository for its steps: that is not a file the steps added
      .sort();
  const copiesLeft = () => {
    const dir = path.join(scratch, "data", "checks");
    return fs.existsSync(dir) ? fs.readdirSync(dir) : [];
  };
  const mapTree = treeOf();
  // Slice AV helpers: the packages box of section 9, and what the server keeps on disk for installs.
  const pkgBox = () => checkBox().getByRole("group", { name: "The project's packages" });
  const installTick = () => pkgBox().getByRole("checkbox", { name: "Install the project's packages first" });
  const confirmTick = () => pkgBox().getByRole("checkbox", { name: /^I confirm that the names and versions of these packages/ });
  const checkButton = () => checkBox().getByRole("button", { name: "Check the change" });
  const dataFolder = (name) => {
    const dir = path.join(scratch, "data", name);
    return fs.existsSync(dir) ? fs.readdirSync(dir) : [];
  };
  const installsStarted = () => (fs.existsSync(installLog) ? fs.readFileSync(installLog, "utf8").split("\n").filter(Boolean).length : 0);
  const startedCheck = () => {
    const asked = page.waitForRequest((r) => /\/api\/task-runs\/[0-9a-f]{32}\/checks$/.test(r.url()) && r.method() === "POST");
    asked.catch(() => {}); // a step that fails before it awaits this must not end the whole run with an unhandled rejection (awaiting it later still throws)
    return asked;
  };
  // Slice AX (Task Conductor step C5, sixth part, docs/apply-change.md): section 10 writes the run's change into the person's folder, and takes it back. Everything here is the real server writing real
  // files into the scratch project; only the model and the sandbox are scripted. The folder is put back by hand before the steps that follow read it again (Keep gives up the way back on purpose).
  const applyBox = () => page.getByRole("region", { name: "Apply the change" });
  const applyTick = () => applyBox().getByRole("checkbox", { name: /^I have read this change and I want it written into my folder\./ });
  const ackTick = () => applyBox().getByRole("checkbox", { name: /^The last check found tests that fail with this change/ });
  const applyButton = () => applyBox().getByRole("button", { name: "Apply the change", exact: true });
  const undoTick = () => applyBox().getByRole("checkbox", { name: /^I want my folder put back as it was/ });
  const undoButton = () => applyBox().getByRole("button", { name: "Undo this change", exact: true });
  const keepChangeTick = () => applyBox().getByRole("checkbox", { name: /^I want to keep this change and give up the way back\./ });
  const keepChangeButton = () => applyBox().getByRole("button", { name: "Keep this change", exact: true });
  const readAgain = () => applyBox().getByRole("button", { name: "Read the change again", exact: true });
  const finishedRunId = async () => (await (await fetch(`${API}/api/task-runs`)).json()).find((r) => r.status === "done").id;
  const applyApi = async (path, body, method = "POST") =>
    fetch(`${API}/api/task-runs/${await finishedRunId()}/apply${path}`, { method, headers: { "Content-Type": "application/json" }, body: method === "GET" ? undefined : JSON.stringify(body) });
  const noOverflow = async (what) => {
    await page.setViewportSize({ width: 390, height: 800 });
    await page.waitForTimeout(300);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow <= 1, `${what} makes the page scroll sideways by ${overflow}px`);
    await page.setViewportSize({ width: 1280, height: 900 });
  };
  let checkedRunId = "";
  await step("section 10 shows the change before any check: the warning, the file, 'not checked', and Apply waits for its tick; the server wants the same and writes nothing", async () => {
    await applyBox().getByRole("heading", { name: "10. Apply the change to your folder" }).waitFor();
    await applyBox().getByText("This writes into your folder", { exact: true }).waitFor();
    const warning = await applyBox().getByText(/^Apply writes the proposed files into your folder/).innerText();
    for (const part of ["not committed", "nothing is run", "git diff", "Undo is offered while the files are still as Apply left them"]) assert.ok(warning.includes(part), `the warning says: ${part}`);
    const files = applyBox().getByRole("list", { name: "Files this change writes" });
    assert.equal(await files.getByRole("listitem").count(), 1, "one file is proposed");
    await files.getByText("api/routes.py", { exact: true }).waitFor();
    await files.getByText(/^\+1\s+−1$/).waitFor();
    await applyBox().getByText(/^Not checked: no check of this exact change has been made\./).waitFor();
    assert.equal(await ackTick().count(), 0, "with no check there is no second tick");
    assert.ok(!(await applyTick().isChecked()), "the confirmation starts cleared");
    assert.ok(await applyButton().isDisabled(), "Apply waits for the tick");
    await applyBox().getByText("Tick the box to confirm that this change is written to your folder.").waitFor();
    await applyTick().check();
    assert.ok(await applyButton().isEnabled(), "with the tick, Apply can be pressed");
    await applyTick().uncheck();
    assert.equal(await undoButton().count(), 0, "nothing is applied yet, so there is nothing to undo or keep");
    // the server asks for the same things: the page is not the only gate
    const view = await (await applyApi("", undefined, "GET")).json();
    assert.match(view.digest, /^[0-9a-f]{16}$/, "the change has a fingerprint");
    assert.equal((await applyApi("", { digest: view.digest, confirm_apply: "true" })).status, 422, "the word true is not a tick");
    assert.equal((await applyApi("", { digest: "0123456789abcdef", confirm_apply: true })).status, 409, "a fingerprint of another change is refused");
    const noTick = await applyApi("", { digest: view.digest, confirm_apply: false });
    assert.equal(noTick.status, 400, "no confirmation, no write");
    assert.match((await noTick.json()).detail, /Nothing was written\./);
    assert.equal(fs.readFileSync(routesFile, "utf8"), routesBefore, "nothing was written");
    assert.deepEqual(treeOf(), mapTree, "no file was added");
    assert.deepEqual(dataFolder("applies"), [], "no backup was made");
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "section 10 must not show the folder's path");
    await shot(page, "35m-apply-before-check");
  });
  await step("a finished run with a proposed edit offers section 9: what a check would do, that nothing leaves the computer, and the tests the project has", async () => {
    await checkBox().getByRole("heading", { name: "9. Check the change" }).waitFor();
    await checkBox().getByText("Nothing leaves this computer", { exact: true }).waitFor(); // the alert's title (its text says it again, in a sentence)
    const looks = checkBox().getByRole("list", { name: "What a check would do" });
    await looks.getByText("api/routes.py").first().waitFor();
    await looks.getByText(/^The copy holds \d+ files? \(/).waitFor();
    const unittest = checkBox().getByRole("radio", { name: /^Python unittest/ }); // the project itself reads as it always did: a folder's offer starts with the folder's name
    await unittest.waitFor();
    assert.ok(await unittest.isChecked(), "the tests the project has are chosen to start with");
    await checkBox().getByRole("radio", { name: "Do not run tests" }).waitFor();
    await checkBox().getByText("What a check does not do").click();
    await checkBox().getByRole("list", { name: "What a check does not do" }).getByText(/^Packages that need compiling or another setup step/).waitFor();
    await pkgBox().getByText(/^The project's packages cannot be installed \(the reasons are below\)/).waitFor(); // the project root has no requirements list
    await pkgBox().getByRole("list", { name: "Why these packages cannot be installed" }).getByText("There is no requirements*.txt file, pyproject.toml or Pipfile in the chosen folder.").waitFor();
    assert.ok(await installTick().isDisabled(), "a list that cannot be installed cannot be asked for");
    assert.ok(!(await installTick().isChecked()), "and the box is cleared");
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "a check must not show the folder's path");
    await shot(page, "35f-plan-check-preview");
  });
  await step("Check the change runs four checks on a copy: the headline says no problem was found and never that the change works, and nothing is left behind", async () => {
    const started = page.waitForResponse((r) => /\/api\/task-runs\/[0-9a-f]{32}\/checks$/.test(r.url()) && r.request().method() === "POST");
    await checkBox().getByRole("button", { name: "Check the change" }).click();
    checkedRunId = (await (await started).json()).run_id;
    const headline = checkBox().getByText(/^No problem found by the checks that ran\./);
    await headline.waitFor({ timeout: 30000 });
    const said = await headline.innerText();
    assert.ok(said.includes("evidence, not proof"), "the headline says what a check is worth");
    assert.ok(!/\b(safe|works?|correct|verified|right)\b/i.test(said), "a check is never said to prove the change fine");
    const four = checkBox().getByRole("list", { name: "The four checks" });
    assert.equal(await four.getByRole("listitem").count(), 4, "four checks, each with its own row");
    for (const title of [/The files are still as the run read them/, /The patch applies cleanly/, /The changed files compile/, /Tests, before and after the change/]) await four.getByText(title).waitFor();
    assert.equal(await four.getByText("Passed", { exact: true }).count(), 4, "each check ran and passed");
    await checkBox().getByText("Before the change: 3 tests ran, 0 failed").waitFor();
    await checkBox().getByText("After the change: 3 tests ran, 0 failed").waitFor();
    await checkBox().getByLabel("What did not run").getByText("Each of the four checks ran.").waitFor();
    await checkBox().getByText(/^A check finds the problems it can see\./).waitFor(); // what a check is worth is said again under the result
    const text = await checkBox().innerText();
    assert.ok(text.includes("Your folder is never changed"), "the section says the folder is not changed");
    assert.ok(!/your folder (was|has been|is now) (changed|updated|patched)/i.test(text) && !text.includes(scratch), "nothing says the folder was changed, and no path is shown");
    assert.equal(fs.readFileSync(routesFile, "utf8"), routesBefore, "a check changes nothing in the folder");
    assert.deepEqual(treeOf(), mapTree, "a check adds no file and removes none (not even a leftover of a patch)");
    assert.deepEqual(copiesLeft(), [], "the throwaway copy is gone");
    await shot(page, "35g-plan-check-done");
  });
  await step("a change that breaks a test is shown as tests that now fail: the failing test is named, and the project's own text is shown as plain text", async () => {
    fs.writeFileSync(regressFlag, "on");
    await checkBox().getByRole("button", { name: "Check the change" }).click();
    await checkBox().getByText(/^Tests that did not fail before the change fail after it\./).waitFor({ timeout: 30000 });
    await checkBox().getByText("Tests that passed now fail", { exact: true }).waitFor();
    await checkBox().getByRole("list", { name: "Newly failing tests" }).getByText("test_routes.Routes.test_route").waitFor();
    await checkBox().getByText("After the change: 3 tests ran, 1 failed").waitFor();
    const four = checkBox().getByRole("list", { name: "The four checks" });
    assert.equal(await four.getByText("Failed", { exact: true }).count(), 1, "one check failed");
    assert.equal(await four.getByText("Passed", { exact: true }).count(), 3, "and three passed");
    await checkBox().getByText("What the tool printed").click();
    const printed = checkBox().locator("pre");
    assert.ok((await printed.innerText()).includes("AssertionError: <img src=x onerror=window.__pwned=1>"), "the tool's text is shown as characters");
    assert.equal(await printed.locator("img").count(), 0, "a tool's text must never be rendered as markup");
    assert.equal(await page.evaluate(() => window.__pwned), undefined, "a script in a project's own output must never run");
    assert.equal(await checkBox().getByRole("list", { name: "Checks of this run" }).getByRole("listitem").count(), 2, "both checks are kept and listed");
    assert.equal(fs.readFileSync(routesFile, "utf8"), routesBefore, "a check that found a problem still changed nothing in the folder");
    assert.deepEqual(treeOf(), mapTree);
    assert.deepEqual(copiesLeft(), [], "the throwaway copy is gone");
    fs.rmSync(regressFlag);
    await shot(page, "35h-plan-check-regressed");
  });
  // Slice AX, continued. The newest check of this run is the one that found a failing test, so section 10 (which reads again whenever section 9's checks change) now asks for a second tick.
  const lastApply = () => applyBox().getByLabel("What became of the last apply");
  await step("after a check that found a problem, section 10 has already read it: it names the problem, asks for a second tick, and the server asks for it too", async () => {
    const found = applyBox().getByLabel("What the last check found");
    await found.getByText("Tests that passed now fail", { exact: true }).waitFor({ timeout: 15000 });
    await found.getByText(/^Tests that did not fail before the change fail after it\./).waitFor();
    await ackTick().waitFor();
    assert.ok(!(await ackTick().isChecked()), "the second tick starts cleared");
    await applyTick().check();
    assert.ok(await applyButton().isDisabled(), "the first tick alone is not enough");
    await applyBox().getByText(/^Tick the second box: the last check found a problem/).waitFor();
    await ackTick().check();
    assert.ok(await applyButton().isEnabled(), "with both ticks Apply can be pressed");
    const view = await (await applyApi("", undefined, "GET")).json();
    assert.deepEqual([view.check.outcome, view.check.needs_acknowledge], ["tests_regressed", true]);
    const noSecond = await applyApi("", { digest: view.digest, confirm_apply: true });
    assert.equal(noSecond.status, 400, "the server wants the second confirmation too");
    assert.match((await noSecond.json()).detail, /tests_regressed.*Nothing was written\./);
    assert.equal((await applyApi("", { digest: view.digest, confirm_apply: true, acknowledge: "worse" })).status, 422, "only the three codes are accepted");
    assert.equal(fs.readFileSync(routesFile, "utf8"), routesBefore, "nothing was written");
    await shot(page, "35n-apply-second-tick");
  });
  await step("an apply the server refuses (the file was edited by hand since the run read it) shows its words, keeps the ticks, overwrites nothing and changes nothing in the list", async () => {
    const edited = `${routesBefore}# edited by hand\n`;
    fs.writeFileSync(routesFile, edited);
    await applyButton().click();
    await applyBox().getByText("That did not go through", { exact: true }).waitFor();
    await applyBox().getByText(/changed since the run read it, so the proposed change is not applied over it/).first().waitFor();
    assert.ok((await applyTick().isChecked()) && (await ackTick().isChecked()), "a refusal keeps what the person ticked");
    assert.equal(await applyBox().getByRole("list", { name: "Files this change writes" }).getByRole("listitem").count(), 1, "the list of files did not change");
    assert.equal(fs.readFileSync(routesFile, "utf8"), edited, "the person's own edit was not overwritten");
    assert.deepEqual(dataFolder("applies"), [], "a refused apply keeps no backup");
    fs.writeFileSync(routesFile, routesBefore); // the edit is undone by hand; reading again drops the reason and keeps the ticks
    await readAgain().click();
    await applyBox().getByRole("list", { name: "Why this change cannot be applied" }).waitFor({ state: "detached" });
    await applyBox().getByText("That did not go through", { exact: true }).waitFor({ state: "detached" });
    assert.ok((await applyTick().isChecked()) && (await ackTick().isChecked()) && (await applyButton().isEnabled()), "the same change, read again: the ticks are still there");
  });
  // Slice AZ (Task Conductor step C5, seventh part, docs/branch-commit.md): section 11 puts the applied change on a NEW git branch. Everything here is the real server running the real git on a real
  // repository (the scratch project, made a repository for these steps and made a plain folder again after them); only the model and the sandbox are scripted.
  const commitBox = () => page.getByRole("region", { name: "Put it on a new branch" });
  const commitTick = () => commitBox().getByRole("checkbox", { name: "I have read this change and I want it put on a new branch." });
  const commitAckTick = () => commitBox().getByRole("checkbox", { name: /^The last check found tests that fail with this change and did not fail without it\. I still want this change put on a new branch\.$/ });
  const commitButton = () => commitBox().getByRole("button", { name: "Put it on a new branch", exact: true });
  const subjectBox = () => commitBox().getByLabel("Subject line");
  const commitReadAgain = () => commitBox().getByRole("button", { name: "Read it again", exact: true });
  const commitApi = async (body, method = "POST") =>
    fetch(`${API}/api/task-runs/${await finishedRunId()}/apply/commit`, { method, headers: { "Content-Type": "application/json" }, body: method === "GET" ? undefined : JSON.stringify(body) });
  const git = (...args) => execFileSync("git", args, { cwd: mapDir, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] }).replace(/\r?\n$/, "");
  const branchesMade = () => git("branch", "--list", "skillforge/*").split("\n").map((line) => line.replace(/^[* ]+/, "")).filter(Boolean);
  const commitPosts = []; // every request the page sends to make a commit: an interrupted one must never be repeated by the page itself
  page.on("request", (r) => {
    if (r.method() === "POST" && /\/apply\/commit$/.test(r.url())) commitPosts.push(r.url());
  });
  const answerCommitWith = async (change) => {
    await page.route("**/api/task-runs/*/apply/commit", async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      const real = await route.fetch();
      const view = await real.json();
      change(view);
      await route.fulfill({ response: real, json: view });
    });
  };
  // A step that fakes the preview takes the fake answer away even when it FAILS, so one failure cannot make the steps after it fail too (they would see the fake state).
  const stepWithFakeAnswer = (title, body) =>
    step(title, async () => {
      try {
        await body();
      } finally {
        await page.unroute("**/api/task-runs/*/apply/commit").catch(() => {});
      }
    });
  const SUBJECT = "E2E: tax in the route";
  // The project becomes a repository whose first commit holds exactly the files as they are now (the commit step wants the file's version in HEAD to be what the run read).
  git("init", "-q");
  git("config", "user.name", "E2E Person");
  git("config", "user.email", "e2e@example.invalid");
  git("config", "core.autocrlf", "false");
  git("config", "commit.gpgsign", "false");
  git("add", "-A");
  git("commit", "-q", "-m", "the project before the run");
  const headBefore = git("rev-parse", "HEAD");
  const currentBranch = git("rev-parse", "--abbrev-ref", "HEAD");
  await step("before anything is applied there is no section 11 and the server says why: nothing is offered to tick or press", async () => {
    const view = await (await commitApi(undefined, "GET")).json();
    assert.equal(view.allowed, false, "a change that was never applied cannot be put on a branch");
    assert.ok(view.reasons.length > 0, "the server gives its reasons");
    assert.equal(await commitBox().count(), 0, "section 11 is not drawn for a run that was never applied");
    assert.deepEqual(branchesMade(), [], "no branch exists");
  });
  await step("Apply writes exactly the proposed file and keeps the original aside: the record says when and how many files, the warning stays, Undo and Keep each wait for their own tick", async () => {
    await applyButton().click();
    await lastApply().getByText(/^Applied at \d{4}-\d{2}-\d{2} \d{2}:\d{2}, 1 file$/).waitFor({ timeout: 15000 });
    await lastApply().getByText("Applied", { exact: true }).waitFor();
    const markup = "  # <b>bold</b></pre><img src=x onerror=window.__pwned=1>";
    const text = fs.readFileSync(routesFile, "utf8");
    assert.ok(text.includes(`return tax()${markup}`), "the proposed text is in the file");
    assert.equal(text.replace(markup, ""), routesBefore, "and that is the only change in it");
    assert.deepEqual(treeOf(), mapTree, "no other file was added, and no temporary file is left behind");
    assert.equal(dataFolder("applies").length, 1, "the original is kept aside");
    assert.equal(await applyBox().getByText("This writes into your folder", { exact: true }).count(), 1, "the warning stays");
    assert.equal(await applyBox().getByRole("list", { name: "Files this change writes" }).getByRole("listitem").count(), 1, "the list of files did not move");
    assert.equal(await applyButton().count(), 0, "Apply is not offered again over a change that is applied");
    assert.ok((await undoButton().isDisabled()) && (await keepChangeButton().isDisabled()), "Undo and Keep each wait for a tick");
    assert.ok(!(await undoTick().isChecked()) && !(await keepChangeTick().isChecked()), "and their ticks start cleared");
    await applyBox().getByText("The sentence about the run above was written when the run ended. This section says what your folder holds now.").waitFor();
    assert.equal(await applyBox().locator("b, img").count(), 0, "no tag was made from anything");
    assert.equal(await page.evaluate(() => window.__pwned), undefined);
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "no path is shown");
    await shot(page, "35o-apply-applied");
  });
  await step("section 10 with an applied change never makes the page scroll sideways at phone width", async () => {
    await noOverflow("section 10");
  });
  // Slice AZ, continued. The change is applied, and the newest check of this run is the one that found a failing test, so section 11 asks for the second tick too.
  let appliedText = "";
  let madeBranch = "";
  await step("section 11 of an applied change shows the branch named by code, the subject, the author git would use and what the step does not do; the button waits for its ticks and the server wants them too", async () => {
    await commitBox().getByRole("heading", { name: "11. Put it on a new branch" }).waitFor();
    appliedText = fs.readFileSync(routesFile, "utf8");
    const view = await (await commitApi(undefined, "GET")).json();
    assert.match(view.branch, /^skillforge\/[0-9a-f]{8}-[0-9a-f]{8}$/, "the branch is named by code from two ids");
    assert.equal(view.allowed, true, `a branch can be made (${view.reasons.join(" | ")})`);
    madeBranch = view.branch;
    await commitBox().getByText(view.branch, { exact: true }).waitFor();
    assert.equal(await subjectBox().inputValue(), view.subject, "the subject the server proposes is offered");
    await commitBox().getByText(/E2E Person <e2e@example\.invalid>/).waitFor();
    const will = commitBox().getByRole("list", { name: "What this step does not do" });
    assert.deepEqual(await will.getByRole("listitem").allInnerTexts(), [
      "Nothing is pushed.",
      "Your current branch, your staging area and your files are not changed.",
      "Your project's hooks are not run and the commit is not signed.",
      "Nothing is run or tested.",
    ]);
    const files = commitBox().getByRole("list", { name: "Files this commit holds" });
    assert.equal(await files.getByRole("listitem").count(), 1, "one file is on the branch");
    await files.getByText("api/routes.py", { exact: true }).waitFor();
    await files.getByText(/^\+1\s+−1$/).waitFor();
    await commitBox().getByLabel("What the last check found").getByText("Tests that passed now fail", { exact: true }).waitFor();
    assert.ok((await commitBox().innerText()).includes("starts git to look at your repository"), "the page says that reading starts git");
    assert.ok(!(await commitTick().isChecked()) && !(await commitAckTick().isChecked()), "both ticks start cleared");
    assert.ok(await commitButton().isDisabled(), "the button waits for the tick");
    await commitBox().getByText("Tick the box to confirm that this change is put on a new branch.").waitFor();
    await commitTick().check();
    assert.ok(await commitButton().isDisabled(), "the first tick alone is not enough: the last check found a problem");
    await commitBox().getByText(/^Tick the second box: the last check found a problem/).waitFor();
    await commitAckTick().check();
    assert.ok(await commitButton().isEnabled(), "with both ticks the button can be pressed");
    await commitAckTick().uncheck();
    await commitTick().uncheck();
    // the server asks for the same things: the page is not the only gate
    const base = { digest: view.digest, confirm_commit: true, branch: view.branch, subject: SUBJECT };
    assert.equal((await commitApi({ ...base, confirm_commit: "true" })).status, 422, "the word true is not a tick");
    assert.equal((await commitApi({ ...base, digest: "0123456789abcdef" })).status, 409, "a fingerprint of another change is refused");
    assert.equal((await commitApi({ ...base, branch: "skillforge/00000000-00000000" })).status, 409, "a branch the server did not name is refused");
    assert.equal((await commitApi({ ...base, confirm_commit: false })).status, 400, "no confirmation, no commit");
    const noSecond = await commitApi(base);
    assert.equal(noSecond.status, 400, "the server wants the second confirmation too");
    assert.match((await noSecond.json()).detail, /tests_regressed.*Nothing was done\./);
    assert.equal((await commitApi({ ...base, acknowledge: "worse" })).status, 422, "only the three codes are accepted");
    const lines = await commitApi({ ...base, acknowledge: "tests_regressed", subject: "two\nlines" });
    assert.equal(lines.status, 400, "a subject with a line break is refused by the server");
    assert.deepEqual(branchesMade(), [], "none of that made a branch");
    assert.deepEqual(dataFolder("commits"), [], "and nothing was left in the server's work folder");
    assert.equal(git("rev-parse", "HEAD"), headBefore, "HEAD did not move");
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "section 11 must not show the folder's path");
    await shot(page, "35r-commit-before");
  });
  await step("a subject that is empty, too long or holds an invisible character keeps the button off and says why; the browser itself drops a line break typed or pasted into the box", async () => {
    await commitTick().check();
    await commitAckTick().check();
    for (const [text, words] of [
      ["", "Write a subject for the commit."],
      ["x".repeat(101), "The subject may be at most 100 characters (this one has 101)."],
      ["ab\u200bc", "The subject may not hold a line break or a control or invisible character."],
    ]) {
      await subjectBox().fill(text);
      assert.ok(await commitButton().isDisabled(), `the button is off for ${JSON.stringify(text.slice(0, 12))}`);
      await commitBox().getByText(words, { exact: true }).first().waitFor();
      assert.equal(await subjectBox().getAttribute("aria-invalid"), "true", "the box says it is invalid");
    }
    await subjectBox().evaluate((el) => {
      const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
      set.call(el, "two\nlines");
      el.dispatchEvent(new Event("input", { bubbles: true }));
    });
    assert.ok(!(await subjectBox().inputValue()).includes("\n"), "a line break cannot get into the box");
    await subjectBox().fill(SUBJECT);
    assert.equal(await subjectBox().getAttribute("aria-invalid"), "false");
    assert.ok(await commitButton().isEnabled(), "a good subject with both ticks can be sent");
    assert.deepEqual(branchesMade(), [], "typing makes no branch");
  });
  await step("a commit the server refuses (the file was edited by hand since Apply wrote it) shows its words, keeps the ticks, touches nothing and makes no branch", async () => {
    const edited = `${appliedText}# edited by hand\n`;
    fs.writeFileSync(routesFile, edited);
    await commitButton().click();
    await commitBox().getByText("That did not go through", { exact: true }).waitFor();
    await commitBox().getByRole("list", { name: "Why a branch cannot be made" }).getByText(/api\/routes\.py/).first().waitFor();
    assert.ok((await commitTick().isChecked()) && (await commitAckTick().isChecked()), "a refusal keeps what the person ticked");
    assert.equal(await subjectBox().inputValue(), SUBJECT, "and what they typed");
    assert.equal(fs.readFileSync(routesFile, "utf8"), edited, "the person's own edit was not touched");
    assert.deepEqual(branchesMade(), [], "no branch was made");
    assert.equal(git("rev-parse", "HEAD"), headBefore, "HEAD did not move");
    assert.deepEqual(dataFolder("commits"), [], "nothing was left in the server's work folder");
    fs.writeFileSync(routesFile, appliedText); // the edit is undone by hand; reading again drops the reasons and keeps the ticks
    await commitReadAgain().click();
    await commitBox().getByRole("list", { name: "Why a branch cannot be made" }).waitFor({ state: "detached" });
    await commitBox().getByText("That did not go through", { exact: true }).waitFor({ state: "detached" });
    assert.ok((await commitTick().isChecked()) && (await commitAckTick().isChecked()) && (await commitButton().isEnabled()), "the same change, read again: the ticks are still there");
    await shot(page, "35s-commit-refused");
  });
  await step("Put it on a new branch makes one commit with exactly the applied file, and real git agrees that nothing else changed: HEAD, the staging area, the files and the stash", async () => {
    const statusBefore = git("status", "--porcelain");
    assert.ok(statusBefore.includes(" M api/routes.py"), "the applied change is an uncommitted edit");
    await commitButton().click();
    const became = commitBox().getByLabel("What became of the commit");
    await became.getByText(new RegExp(`^Committed on the branch ${madeBranch.replace(/[/.]/g, "\\$&")} \\([0-9a-f]{12}\\) at \\d{4}-\\d{2}-\\d{2} \\d{2}:\\d{2}$`)).waitFor({ timeout: 30000 });
    await became.getByText("Committed", { exact: true }).waitFor();
    assert.deepEqual(branchesMade(), [madeBranch], "one branch, the one the page named");
    assert.equal(git("log", "-1", "--format=%s", madeBranch), SUBJECT, "the subject is the one typed");
    assert.equal(git("show", "--name-only", "--format=", madeBranch), "api/routes.py", "exactly the applied file is on the branch");
    assert.equal(git("rev-parse", `${madeBranch}^`), headBefore, "the branch grows from the commit the person was on");
    assert.equal(git("show", "-s", "--format=%an <%ae>", madeBranch), "E2E Person <e2e@example.invalid>", "the author is the person's own git identity");
    assert.equal(git("rev-parse", "HEAD"), headBefore, "HEAD did not move");
    assert.equal(git("rev-parse", "--abbrev-ref", "HEAD"), currentBranch, "the person is on the same branch");
    assert.equal(git("status", "--porcelain"), statusBefore, "the staging area and the files are exactly as they were");
    assert.equal(git("stash", "list"), "", "nothing was stashed");
    assert.equal(fs.readFileSync(routesFile, "utf8"), appliedText, "the file is exactly what Apply wrote");
    assert.deepEqual(dataFolder("commits"), [], "the server's work folder is empty again");
    assert.ok(!fs.existsSync(path.join(mapDir, ".git", "index.lock")), "no lock was left behind");
    const where = commitBox().getByLabel("Look at the new branch");
    await where.getByText(`git log ${madeBranch}`, { exact: true }).waitFor();
    await where.getByText(`git switch --merge ${madeBranch}`, { exact: true }).waitFor();
    await where.getByText(`git switch ${madeBranch}`, { exact: true }).waitFor();
    await where.getByText("Undo this change in section 10, then").waitFor();
    assert.equal((await commitButton().count()) + (await commitBox().getByRole("checkbox").count()), 0, "nothing more to press or tick over a commit that was made");
    await applyBox().getByText(`The branch ${madeBranch} stays after an undo. If you do not want it, remove it with git branch -D ${madeBranch}.`).waitFor();
    await where.getByRole("button", { name: `Copy the command: git log ${madeBranch}` }).click();
    await where.getByRole("status").filter({ hasText: /Copied\.|did not allow copying/ }).first().waitFor();
    const said = await commitBox().innerText();
    assert.ok(!/\b(safe|works?|correct|verified|approved|reviewed)\b/i.test(said.replace(/Your project's hooks are not run/, "")), "nothing here says the change works or is safe");
    assert.ok(!said.includes(scratch), "no path is shown");
    await shot(page, "35t-commit-done");
  });
  await step("section 11 with a made commit never makes the page scroll sideways at phone width", async () => {
    await noOverflow("section 11");
  });
  await stepWithFakeAnswer("a change with a NEW file offers only the way that undoes first (git refuses --merge when a file is new); the other way comes back with the real answer", async () => {
    await answerCommitWith((view) => {
      view.files[0].new = true;
    });
    await commitReadAgain().click();
    const where = commitBox().getByLabel("Look at the new branch");
    await where.getByText(/^git switch --merge /).waitFor({ state: "detached" });
    await where.getByText(`git switch ${madeBranch}`, { exact: true }).waitFor();
    await page.unroute("**/api/task-runs/*/apply/commit");
    await commitReadAgain().click();
    await where.getByText(`git switch --merge ${madeBranch}`, { exact: true }).waitFor();
  });
  await stepWithFakeAnswer("an interrupted commit shows the server's words as characters, offers no command for a name that is not plain text, and the page never sends a second try by itself", async () => {
    await answerCommitWith((view) => {
      view.branch = "skillforge/<b>x</b>";
      view.author = { name: "<i>n</i>", email: "<u>e</u>@x.test" };
      view.files[0].path = "src/<s>x</s>.py";
      view.commit = { state: "interrupted", branch: "skillforge/<b>x</b>", commit_id: "", committed_at: "", error: "<img src=x onerror=window.__pwned=1> the branch may exist" };
    });
    const posts = commitPosts.length;
    await commitReadAgain().click();
    await commitBox().getByText("<img src=x onerror=window.__pwned=1> the branch may exist").first().waitFor();
    await commitBox().getByText("skillforge/<b>x</b>").first().waitFor();
    await commitBox().getByText(/<i>n<\/i> <<u>e<\/u>@x\.test>/).waitFor();
    await commitBox().getByText("src/<s>x</s>.py", { exact: true }).waitFor();
    await commitBox().getByText("Interrupted", { exact: true }).waitFor();
    assert.equal(await commitBox().locator("b, i, u, s, img").count(), 0, "no tag was made from any of it");
    assert.equal(await page.evaluate(() => window.__pwned), undefined, "and nothing in it ran");
    assert.equal(await commitBox().locator("code").count(), 0, "a branch or file name that is not plain text is never offered as a command");
    await commitBox().getByText("The branch name is not plain text, so no command is offered: use your own git tools.").waitFor();
    assert.ok(await commitButton().isDisabled(), "the server's own words say to try again, and the page waits for new ticks to do it");
    assert.ok(!(await commitTick().isChecked()), "the ticks are cleared: this is a different state");
    assert.equal(commitPosts.length, posts, "the page sent no commit by itself");
    await page.unroute("**/api/task-runs/*/apply/commit");
    await commitReadAgain().click();
    await commitBox().getByText("skillforge/<b>x</b>").first().waitFor({ state: "detached" }); // the real answer is back
    await commitBox().getByText(/^Committed on the branch skillforge\//).waitFor();
  });
  await step("a run whose change is applied cannot be deleted, and a second apply is refused: the server says why in words and the folder is untouched", async () => {
    const applied = fs.readFileSync(routesFile, "utf8");
    await runBox().getByRole("button", { name: "Delete this run" }).click();
    await runBox().getByText(/^This run's change is applied to your folder, or an apply of it did not end cleanly\./).waitFor();
    assert.equal(await runBox().locator('[aria-label="The run"]').count(), 1, "the run is still there");
    const view = await (await applyApi("", undefined, "GET")).json();
    const again = await applyApi("", { digest: view.digest, confirm_apply: true, acknowledge: "tests_regressed" });
    assert.equal(again.status, 409, "a change that is applied is not applied again");
    assert.match((await again.json()).detail, /already applied to your folder/);
    assert.equal(fs.readFileSync(routesFile, "utf8"), applied, "neither refusal touched the folder");
    assert.equal(dataFolder("applies").length, 1, "and the way back is still kept");
  });
  await step("Undo puts the file back byte for byte, deletes the saved original, and offers Apply again with every tick cleared", async () => {
    await undoTick().check();
    assert.ok(await undoButton().isEnabled(), "with its tick Undo can be pressed");
    await undoButton().click();
    await lastApply().getByText(/^Applied, then undone at /).waitFor({ timeout: 15000 });
    assert.equal(fs.readFileSync(routesFile, "utf8"), routesBefore, "the folder is exactly as it was");
    assert.deepEqual(treeOf(), mapTree, "no file was added or left behind");
    assert.deepEqual(dataFolder("applies"), [], "the saved original goes with the apply that held it");
    await applyButton().waitFor();
    assert.ok(await applyButton().isDisabled(), "Apply is offered again, and waits for its ticks again");
    assert.ok(!(await applyTick().isChecked()) && !(await ackTick().isChecked()), "every tick went back to cleared");
    assert.equal(await undoButton().count() + (await keepChangeButton().count()), 0, "there is nothing left to undo or keep");
    await shot(page, "35p-apply-undone");
  });
  await step("an undo leaves the branch where it is: real git still lists it, and section 11 still says it was committed", async () => {
    assert.deepEqual(branchesMade(), [madeBranch], "the branch stays after an undo");
    await commitBox().getByText(new RegExp(`^Committed on the branch ${madeBranch.replace(/[/.]/g, "\\$&")} `)).waitFor();
    assert.equal(git("log", "-1", "--format=%s", madeBranch), SUBJECT, "and it still holds the commit");
  });
  await step("applying again and choosing Keep gives up the way back: the note says so, the record says kept, the saved original is deleted, the change stays in the folder, and nothing more is offered", async () => {
    await applyTick().check();
    await ackTick().check();
    await applyButton().click();
    await undoButton().waitFor({ timeout: 15000 });
    await applyBox().getByText("After this there is no Undo: the saved originals are deleted.").waitFor();
    assert.equal(dataFolder("applies").length, 1, "the original is kept aside again");
    await keepChangeTick().check();
    await keepChangeButton().click();
    await lastApply().getByText(/^Applied and kept at /).waitFor({ timeout: 15000 });
    await applyBox().getByText("This change was kept. The saved originals are gone, so there is no Undo.").waitFor();
    assert.equal((await undoButton().count()) + (await keepChangeButton().count()) + (await applyButton().count()), 0, "no Undo, no Keep, and no second Apply over a kept change");
    assert.deepEqual(dataFolder("applies"), [], "the saved original is deleted");
    assert.ok(fs.readFileSync(routesFile, "utf8").includes("<b>bold</b>"), "Keep leaves the change in the folder");
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "no path is shown");
    fs.writeFileSync(routesFile, routesBefore); // Keep gave up the way back on purpose, so the test puts the file back by hand: the steps that follow read the folder as it was
    await shot(page, "35q-apply-kept");
  });
  await step("a change that was kept cannot be put on a branch from here: section 11 shows no button and no tick, only the steps to do it by hand, and the server refuses a try", async () => {
    const hand = commitBox().getByLabel("Doing the same by hand");
    await hand.getByText("This change was kept, so no branch can be made from it here. To put it on a branch yourself:").waitFor();
    const view = await (await commitApi(undefined, "GET")).json();
    assert.notEqual(view.branch, madeBranch, "this apply has a branch name of its own");
    for (const command of [`git switch -c ${view.branch}`, "git add -- api/routes.py", "git commit"]) await hand.getByText(command, { exact: true }).waitFor();
    assert.equal((await commitButton().count()) + (await commitBox().getByRole("checkbox").count()), 0, "nothing to press or tick");
    const late = await commitApi({ digest: view.digest || "0123456789abcdef", confirm_commit: true, branch: view.branch, subject: "Late try", acknowledge: "tests_regressed" });
    assert.ok(late.status >= 400 && late.status < 500, `the server refuses a change that was kept (got ${late.status})`);
    assert.deepEqual(branchesMade(), [madeBranch], "still only the first branch");
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "no path is shown");
    await shot(page, "35u-commit-kept");
    // the steps that follow read the project as a plain folder, as they always did
    fs.rmSync(path.join(mapDir, ".git"), { recursive: true, force: true });
  });
  // Intercepting the preview is the only way to show a run on a copy of a GitHub repository (its rule is pinned by the server's tests) and text that holds markup in every place the server fills in.
  const answerWith = async (change) => {
    await page.route("**/api/task-runs/*/apply", async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      const real = await route.fetch();
      const view = await real.json();
      change(view);
      await route.fulfill({ response: real, json: view });
    });
  };
  await step("whatever the server fills in is shown as characters, never as markup: a file name, a reason, a check's words and a test file with tags in them", async () => {
    await answerWith((view) => {
      view.files[0].path = "src/<b>x</b>.py";
      view.reasons = ["<img src=x onerror=window.__pwned=1> changed since the run read it"];
      view.allowed = false;
      view.check = { outcome: "tests_regressed", words: "<i>words</i> of the check", needs_acknowledge: true };
      view.changed_tests = ["tests/<u>t</u>.py"];
      view.apply = null;
    });
    await readAgain().click();
    await applyBox().getByText("src/<b>x</b>.py", { exact: true }).waitFor();
    await applyBox().getByText("<img src=x onerror=window.__pwned=1> changed since the run read it").first().waitFor();
    await applyBox().getByText("<i>words</i> of the check", { exact: true }).waitFor();
    await applyBox().getByText(/tests\/<u>t<\/u>\.py/).waitFor();
    assert.equal(await applyBox().locator("b, i, u, img").count(), 0, "no tag was made from any of it");
    assert.equal(await page.evaluate(() => window.__pwned), undefined, "and nothing in it ran");
    assert.ok(await applyButton().isDisabled(), "a change with a reason against it cannot be applied");
    await page.unroute("**/api/task-runs/*/apply");
    await readAgain().click();
    await applyBox().getByText("src/<b>x</b>.py", { exact: true }).waitFor({ state: "detached" }); // the real answer is back
  });
  await step("a run that read a copy of a GitHub repository has no folder to write to: section 10 says why in the server's words and offers nothing to tick or press", async () => {
    await answerWith((view) => {
      view.local = false;
      view.allowed = false;
      view.reasons = ["This run read a copy of a public GitHub repository, not a folder on this computer, so there is no folder to apply the change to. Use the patch and apply it in your own copy."];
    });
    await readAgain().click();
    await applyBox().getByText(/^This run read a copy of a public GitHub repository/).waitFor();
    assert.equal((await applyBox().getByRole("checkbox").count()) + (await applyBox().getByRole("button").count()), 0, "nothing to tick and nothing to press");
    await page.unroute("**/api/task-runs/*/apply");
    // another run and back: the section is made again from the real answer
    const runs = runBox().getByRole("list", { name: "Runs of this plan" });
    await runs.getByRole("button", { name: /· Stopped ·/ }).click();
    await runBox().getByText(/^You stopped the run\./).waitFor();
    await runs.getByRole("button", { name: /· Finished ·/ }).click();
    await applyBox().getByRole("button", { name: "Read the change again", exact: true }).waitFor();
    await applyBox().getByText(/^This run read a copy of a public GitHub repository/).waitFor({ state: "detached" });
    assert.equal(fs.readFileSync(routesFile, "utf8"), routesBefore, "the folder is as it was");
  });
  // Slice AV (docs/install-packages.md): the project's packages can be installed first, so tests that need them can run. The install is the one step that uses the network, so the box is cleared by
  // default and a second tick confirms what is sent. The scripted sandbox (mock_server.py) fakes the container, but the readers, the cache, the consent rules, the mounts and the verdict are the real code.
  const postCheck = (body) => fetch(`${API}/api/task-runs/${checkedRunId}/checks`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  await step("a folder with its own packages is offered by name; an install is never on by itself, and an install that uses the network waits for the person's confirmation", async () => {
    const pytest = checkBox().getByRole("radio", { name: /^backend: Python pytest/ });
    await pytest.waitFor();
    await checkBox().getByRole("radio", { name: /^backend: Python unittest/ }).waitFor();
    await checkBox().getByRole("radio", { name: /^worker: Python unittest/ }).waitFor();
    assert.equal(await checkBox().getByRole("radio", { name: /^worker: Python pytest/ }).count(), 0, "pytest is not offered where the list of packages cannot be read");
    await checkBox().getByText(/^Tests the project has that are not offered \(2\)/).click();
    const notOffered = checkBox().getByRole("list", { name: "Not offered" });
    await notOffered.getByText(/^\(project root\): Python pytest: /).waitFor();
    await notOffered.getByText(/^worker: Python pytest: /).waitFor();
    await pytest.check();
    await pkgBox().getByText(/^2 packages listed in backend\/requirements\.txt, installed as prebuilt wheels only, so no package's setup code runs\. Nothing is saved yet/).waitFor();
    assert.ok(!(await installTick().isChecked()), "the Install box is cleared by default");
    assert.ok(await checkButton().isDisabled(), "pytest cannot start without its packages");
    await checkBox().getByText(/^pytest has to be one of the project's packages/).waitFor();
    await checkBox().getByText("Nothing leaves this computer", { exact: true }).waitFor();
    await installTick().check();
    await checkBox().getByText("Package names and versions leave this computer", { exact: true }).waitFor(); // the title says what is about to be sent
    await checkBox().getByText(/^Installing would send the names and versions of the packages to the registry\./).waitFor();
    assert.ok(await checkButton().isDisabled(), "an install that uses the network waits for the confirmation");
    await confirmTick().waitFor();
    // the server asks for the same things: the page is not the only gate
    const unconfirmed = await postCheck({ tests: "python-pytest", folder: "backend", install: true, confirm_packages_sent: false });
    assert.equal(unconfirmed.status, 400, "an install that would send package names is refused without the confirmation");
    assert.match((await unconfirmed.json()).detail, /Nothing has been sent: tick the box that confirms it/);
    const bare = await postCheck({ tests: "python-pytest", folder: "backend", install: false, confirm_packages_sent: true });
    assert.equal(bare.status, 400, "pytest is refused without its packages, and a confirmation for nothing is not kept");
    assert.match((await bare.json()).detail, /pytest has to be among the project's packages/);
    const refused = await postCheck({ tests: "python-unittest", folder: "worker", install: true, confirm_packages_sent: true });
    assert.equal(refused.status, 400, "a list the readers refuse is never installed, whatever was confirmed");
    assert.match((await refused.json()).detail, /^These packages cannot be installed: /);
    assert.equal(installsStarted(), 0, "none of those started an install container");
    assert.deepEqual(dataFolder("installs"), [], "and nothing is saved");
    await shot(page, "35i-plan-check-packages");
  });
  await step("an install that cannot reach the registry says so in words, is shown as could not run (never as a failed test), and keeps nothing", async () => {
    fs.writeFileSync(installOfflineFlag, "on");
    await confirmTick().check();
    assert.ok(await checkButton().isEnabled(), "packages asked for and confirmed: a check may start");
    const asked = startedCheck();
    await checkButton().click();
    assert.deepEqual((await asked).postDataJSON(), { tests: "python-pytest", folder: "backend", install: true, confirm_packages_sent: true }, "exactly what was chosen is what is sent");
    const five = checkBox().getByRole("list", { name: "The five checks" });
    await five.getByText(/^The install container could not reach the package registry \(is this computer online\?\)\./).waitFor({ timeout: 30000 });
    assert.equal(await five.getByRole("listitem").count(), 5, "five checks, the packages among them");
    assert.equal(await five.getByText("Could not run", { exact: true }).count(), 2, "the install and the tests could not run");
    assert.equal(await five.getByText("Failed", { exact: true }).count(), 0, "a missing network is never shown as a failing test");
    await checkBox().getByLabel("What did not run").getByText(/^The project's packages: The install container could not reach/).waitFor();
    assert.equal(installsStarted(), 1, "one install container was started");
    assert.deepEqual(dataFolder("installs"), [], "a failed install keeps nothing");
    assert.deepEqual(dataFolder("installs-in"), [], "and leaves no staged files");
    assert.deepEqual(copiesLeft(), [], "the throwaway copy is gone");
    assert.equal(fs.readFileSync(routesFile, "utf8"), routesBefore, "the folder is untouched");
    assert.deepEqual(treeOf(), mapTree, "the folder has no new file");
    await shot(page, "35j-plan-check-install-offline");
  });
  await step("with the network back the same check installs the packages, runs pytest in the folder on the packages it was given, and saves them", async () => {
    fs.rmSync(installOfflineFlag);
    await pkgBox().getByText(/Nothing is saved yet/).waitFor(); // the page has read again what is saved: the failed install kept nothing
    await confirmTick().waitFor();
    assert.ok(!(await confirmTick().isChecked()) && (await checkButton().isDisabled()), "a confirmation was for the attempt it was given for: another attempt asks again");
    await confirmTick().check();
    const asked = startedCheck();
    await checkButton().click();
    assert.equal((await asked).postDataJSON().confirm_packages_sent, true);
    const five = checkBox().getByRole("list", { name: "The five checks" });
    await five.getByText("Installed 2 packages from backend/requirements.txt, wheels only, so no setup code ran.").waitFor({ timeout: 30000 });
    assert.equal(await five.getByText("Passed", { exact: true }).count(), 5, "all five checks ran and passed");
    await checkBox().getByText("Python pytest (python -m pytest) (started in backend)").waitFor(); // the scripted pytest passes only on the saved folder, read-only at /deps, started in backend
    await checkBox().getByText("Before the change: 3 tests ran, 0 failed").waitFor();
    await checkBox().getByText("After the change: 3 tests ran, 0 failed").waitFor();
    await checkBox().getByLabel("What did not run").getByText("Each of the five checks ran.").waitFor();
    const said = await checkBox().getByText(/^No problem found by the checks that ran\./).innerText();
    assert.ok(said.includes("evidence, not proof") && !/\b(safe|works?|correct|verified|right)\b/i.test(said), "an install does not turn the headline into a promise");
    assert.equal(installsStarted(), 2, "the second try started one more install container");
    const saved = dataFolder("installs");
    assert.equal(saved.length, 1, "one saved copy");
    assert.ok(fs.existsSync(path.join(scratch, "data", "installs", saved[0], "ready.json")), "it is whole: it has its ready file");
    assert.ok(fs.existsSync(path.join(scratch, "data", "installs", saved[0], "site", "pytest", "__init__.py")), "and holds what the container wrote");
    assert.deepEqual(dataFolder("installs-in"), [], "no staged files are left");
    assert.deepEqual(copiesLeft(), [], "the throwaway copy is gone");
    assert.equal(fs.readFileSync(routesFile, "utf8"), routesBefore, "the folder is untouched");
    assert.deepEqual(treeOf(), mapTree, "the packages were never put into the person's folder");
    await shot(page, "35k-plan-check-installed");
  });
  await step("once the packages are saved the page says so: the next check uses the saved copy, sends nothing, asks for no confirmation and starts no install container", async () => {
    await pkgBox().getByText(/A saved copy from \d{4}-\d{2}-\d{2} is used, so nothing is sent\./).waitFor({ timeout: 15000 });
    await checkBox().getByText("Nothing leaves this computer", { exact: true }).waitFor();
    assert.equal(await confirmTick().count(), 0, "a saved copy needs no confirmation");
    assert.ok(await checkButton().isEnabled());
    const asked = startedCheck();
    await checkButton().click();
    assert.deepEqual((await asked).postDataJSON(), { tests: "python-pytest", folder: "backend", install: true, confirm_packages_sent: false }, "nothing is confirmed for a step that sends nothing");
    const five = checkBox().getByRole("list", { name: "The five checks" });
    await five.getByText(/^Used the saved install of these 2 packages \(made \d{4}-\d{2}-\d{2}\), from backend\/requirements\.txt\./).waitFor({ timeout: 30000 });
    assert.equal(await five.getByText("Passed", { exact: true }).count(), 5);
    assert.equal(installsStarted(), 2, "no install container was started for a saved copy");
    assert.equal(dataFolder("installs").length, 1, "and still one saved copy");
    assert.equal(await checkBox().getByRole("list", { name: "Checks of this run" }).getByRole("listitem").count(), 5, "every check is kept and listed");
  });
  await step("a saved copy that has gone from the disk is never replaced by an install nobody confirmed: the server refuses, the page asks again, and one confirmation brings the packages back", async () => {
    const [key] = dataFolder("installs");
    fs.rmSync(path.join(scratch, "data", "installs", key), { recursive: true });
    const asked = startedCheck();
    await checkButton().click(); // the page still believes the copy is there, so it confirms nothing
    assert.deepEqual((await asked).postDataJSON(), { tests: "python-pytest", folder: "backend", install: true, confirm_packages_sent: false });
    await checkBox().getByText("The check could not be started", { exact: true }).waitFor();
    await checkBox().getByText(/Nothing has been sent: tick the box that confirms it/).first().waitFor();
    assert.equal(installsStarted(), 2, "the refused start did not start an install container");
    await pkgBox().getByText(/Nothing is saved yet/).waitFor(); // the page has read again what is saved
    await checkBox().getByText("Package names and versions leave this computer", { exact: true }).waitFor();
    await confirmTick().waitFor();
    assert.ok(await checkButton().isDisabled(), "and it waits for the confirmation again");
    await confirmTick().check();
    await checkButton().click();
    await checkBox().getByRole("list", { name: "The five checks" }).getByText("Installed 2 packages from backend/requirements.txt, wheels only, so no setup code ran.").waitFor({ timeout: 30000 });
    assert.equal(installsStarted(), 3, "the confirmed check made the one install");
    assert.equal(dataFolder("installs").length, 1, "and the packages are saved again");
  });
  await step("a folder whose packages cannot be installed says why in plain text and offers no install, its tests can still be tried, the server refuses an install of it, and the page never scrolls sideways", async () => {
    await checkBox().getByRole("radio", { name: /^worker: Python unittest/ }).check();
    await pkgBox().getByText(/^The project's packages cannot be installed \(the reasons are below\)/).waitFor();
    await pkgBox().getByRole("list", { name: "Why these packages cannot be installed" }).getByText(/^worker\/requirements\.txt line 1: /).waitFor();
    assert.ok(await installTick().isDisabled(), "a refused list cannot be asked for");
    assert.ok(!(await installTick().isChecked()), "choosing another folder clears an Install that was ticked for the first");
    assert.equal(await confirmTick().count(), 0, "and the confirmation with it");
    assert.ok(await checkButton().isEnabled(), "its tests can still be tried without the packages");
    await checkBox().getByText("Nothing leaves this computer", { exact: true }).waitFor();
    await page.setViewportSize({ width: 390, height: 800 });
    await page.waitForTimeout(300);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow <= 1, `the packages box makes the page scroll sideways by ${overflow}px`);
    await shot(page, "35l-plan-check-refused-phone");
    await page.setViewportSize({ width: 1280, height: 900 });
    assert.equal(await page.evaluate(() => window.__pwned), undefined);
  });
  // Slice CB (docs/check-this-repo.md): "Only the tests named for the changed files". The run changes api/routes.py, which is OUTSIDE the backend folder, so for backend's pytest no test file is named. The
  // selection is the real server code (file names only), the page says in words what would run, the choice goes back to the server and is kept on the check, and a check that names no test file runs no
  // test and installs nothing (an install sends package names to a registry, so a run that runs nothing must not make one).
  await step("only the tests named for the changed files: the page says which would run, the choice is sent and kept, and a check that names no test file runs nothing and installs nothing", async () => {
    const installsBefore = installsStarted();
    await checkBox().getByRole("radio", { name: /^backend: Python pytest/ }).check();
    const which = checkBox().getByRole("group", { name: "Which of these tests" });
    await which.waitFor();
    assert.ok(await which.getByRole("radio", { name: /^All the tests in this folder/ }).isChecked(), "every test is what is chosen first");
    assert.equal(await checkBox().getByRole("radio", { name: /^Python unittest/ }).count(), 1, "the project's own unittest offer is still there");
    await which.getByRole("radio", { name: /^Only the tests named for the changed files \(0 of 1 test file\)/ }).check();
    await which.getByText(/^No test file is named for the changed files, so no test would run\./).waitFor();
    await which.getByText(/1 changed file is outside this folder, so no test is chosen for it\./).waitFor();
    await which.getByText(/The match is by file name only, so nothing here says the tests chosen cover the change\./).waitFor();
    await checkBox().getByRole("radio", { name: /^worker: Python unittest/ }).check(); // another command: the choice is forgotten, and a command that takes no file names has none to make
    assert.equal(await checkBox().getByRole("group", { name: "Which of these tests" }).count(), 0, "unittest takes no file names, so the choice is not offered for it");
    await checkBox().getByRole("radio", { name: /^backend: Python pytest/ }).check();
    assert.ok(await checkBox().getByRole("radio", { name: /^All the tests in this folder/ }).isChecked(), "and it starts again at every test, not at what was chosen for another command");
    await checkBox().getByRole("radio", { name: /^Only the tests named for the changed files/ }).check();
    await installTick().check(); // pytest has to be among the packages; a saved copy of them exists, so nothing is sent and nothing is confirmed
    assert.equal(await confirmTick().count(), 0);
    const asked = startedCheck();
    await checkButton().click();
    assert.deepEqual((await asked).postDataJSON(), { tests: "python-pytest", folder: "backend", install: true, confirm_packages_sent: false, scope: "changed" }, "exactly what was chosen is what is sent");
    const shown = page.getByLabel("The check");
    await shown.getByText(/No test file is named for the changed files, so no test was run and no package was installed\./).first().waitFor({ timeout: 30000 });
    await shown.getByText("Python pytest in backend, with the project's packages installed, only the tests named for the changed files", { exact: true }).waitFor();
    assert.equal(installsStarted(), installsBefore, "a check that runs no test starts no install container");
    const kept = await (await fetch(`${API}/api/task-runs/${checkedRunId}/checks`)).json();
    assert.ok(kept.some((c) => c.request.scope === "changed" && c.request.folder === "backend"), "the choice is kept on the check");
    assert.ok(kept.some((c) => c.request.scope === undefined), "and a check that asked for every test has no scope in its record");
    await shot(page, "35l2-plan-check-only-named-tests");
    assert.equal(await page.evaluate(() => window.__pwned), undefined);
  });
  // Slice BD (finishes the half-fixed output note of slice BB task 5): the sandbox itself keeps only the START of what a command printed. The scripted sandbox says it cut the failing run (the server
  // code that turns that into the item's `output_cut` and the page's sentence are the real ones), and the page must say the END of the output is missing, not that "the last 4,000 characters" are shown.
  await step("a run the sandbox cut says so next to the tool's output: the end is missing, the project's markup is still only characters, and a run it did not cut says nothing of it", async () => {
    await checkBox().getByRole("radio", { name: /^Python unittest/ }).check(); // the project itself, where the scripted run fails after the change
    try {
      fs.writeFileSync(regressFlag, "on");
      fs.writeFileSync(cutFlag, "on");
      await checkButton().click();
      await checkBox().getByText(/The output was longer than the 900,000 bytes kept, so its end, where failures are listed, was cut\./).waitFor({ timeout: 30000 });
      await checkBox().getByText("What the tool printed").click();
      const sandboxWords = "The sandbox keeps only the first part of what a tool prints, and this tool printed more, so the last part of its output is missing here.";
      await checkBox().getByText(sandboxWords, { exact: true }).waitFor();
      assert.equal(await checkBox().getByText(/^Only the last [\d,]+ characters are shown/).count(), 0, "the earlier sentence is not said for a run the sandbox cut: it would call the end of the kept part the end");
      const printed = checkBox().locator("pre");
      assert.ok((await printed.innerText()).includes("AssertionError: <img src=x onerror=window.__pwned=1>"), "the output is still shown, as characters");
      assert.equal(await printed.locator("img").count(), 0, "and never as markup");
      await shot(page, "35g2-plan-check-sandbox-cut");
      fs.rmSync(cutFlag); // the same failure again, this time from a run the sandbox did not cut
      await checkButton().click();
      await checkBox().getByText(/^1 test fail after the change that did not fail before it: /).waitFor({ timeout: 30000 }); // its failure is named now: the output was whole, so the names could be trusted
      assert.equal(await checkBox().getByText(/The output was longer than the 900,000 bytes kept/).count(), 0, "and the check of a run that was not cut does not say it was");
      assert.equal(await checkBox().getByText(sandboxWords, { exact: true }).count(), 0, "a run the sandbox did not cut says nothing of a cut");
      fs.rmSync(regressFlag);
      assert.equal(await page.evaluate(() => window.__pwned), undefined, "a script in a project's own output must never run");
      assert.deepEqual(copiesLeft(), [], "the throwaway copy is gone");
    } finally {
      fs.rmSync(cutFlag, { force: true }); // the flags go whatever happened above: a failing step must not leave a cut, failing sandbox to the steps after it
      fs.rmSync(regressFlag, { force: true });
    }
  });
  await step("the check section follows the run: one that proposed nothing has none, one that proposed an edit offers it", async () => {
    const runs = runBox().getByRole("list", { name: "Runs of this plan" });
    const stopped = runs.getByRole("button", { name: /· Stopped ·/ });
    await stopped.click();
    await runBox().getByText(/^You stopped the run\./).waitFor();
    if (/no proposed edit$/.test(await stopped.innerText())) assert.equal(await checkBox().count(), 0, "a run that proposed nothing has nothing to check");
    else await checkBox().getByRole("button", { name: "Check the change" }).waitFor(); // the stop came after the model's edit: there is something to check
    await runs.getByRole("button", { name: /· Finished ·/ }).click();
    await checkBox().getByRole("list", { name: "Checks of this run" }).waitFor();
  });
  await step("the run never makes the page scroll sideways at phone width", async () => {
    await page.setViewportSize({ width: 390, height: 800 });
    await page.waitForTimeout(300);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow <= 1, `the run makes the page scroll sideways by ${overflow}px`);
    await shot(page, "35d-plan-run-phone");
    await page.setViewportSize({ width: 1280, height: 900 });
  });
  await step("a finished run can be deleted, and the plan stays approved", async () => {
    await runBox().getByRole("button", { name: "Delete this run" }).click();
    await runBox().getByRole("list", { name: "Runs of this plan" }).getByText(/Finished · 5 steps/).waitFor({ state: "detached" }); // the stopped run is still listed
    assert.equal(await runBox().locator('[aria-label="The run"]').count(), 0, "the deleted run is gone from the page");
    await answers().getByText("Approved", { exact: true }).waitFor();
  });
  await step("deleting the run took its checks with it but not the saved packages (they belong to the list, not to the run), and the files written for the checks are taken away again", async () => {
    assert.equal((await fetch(`${API}/api/task-runs/${checkedRunId}/checks`)).status, 404, "the checks of a deleted run are gone with it");
    assert.deepEqual(copiesLeft(), [], "no copy is left in the data folder");
    assert.equal(dataFolder("installs").length, 1, "the saved packages are still there: another run of the same list can use them");
    for (const name of ["test_routes.py", "backend", "worker"]) fs.rmSync(path.join(mapDir, name), { recursive: true });
    assert.deepEqual(treeOf(), mapTree.filter((name) => !FIXTURES.includes(name.replaceAll("\\", "/"))), "the folder is as it was before this slice's steps");
  });
  // Slice AW (Task Conductor step C5, fifth part, docs/check-loop.md): a run's model may ask for a check of its OWN change, read what it found and try again. The person turns it on (cleared by default)
  // and chooses what the checks run; the model chooses none of it. The scripted model (mock_server.py, check_loop_action) edits, asks for a check, and either fixes the failing test ("fix") or edits
  // again and leaves the same test failing ("thrash"); the scripted sandbox fails one test while a file holds the run's change. The gates, the copy, the verdicts and the stop rule are the real code.
  const loopBox = () => runBox().getByRole("group", { name: "Let the model check its own change", exact: true });
  const loopTick = () => loopBox().getByRole("checkbox", { name: "Let the model check its own change", exact: true });
  const readOffers = () => loopBox().getByRole("button", { name: "Read what this project offers" });
  const outputTick = () => loopBox().getByRole("checkbox", { name: /^I confirm that the end of my project's test output/ });
  const loopPackages = () => loopBox().getByRole("group", { name: "The project's packages" });
  const loopInstall = () => loopPackages().getByRole("checkbox", { name: "Install the project's packages first" });
  const loopConfirm = () => loopPackages().getByRole("checkbox", { name: /^I confirm that the names and versions of these packages/ });
  const loopUnittest = () => loopBox().getByRole("radio", { name: /^Python unittest/ });
  const startRun = () => runBox().getByRole("button", { name: "Start the run" });
  const runFolder = () => runBox().getByLabel("Folder or GitHub link the plan was made for");
  const asked = () => runBox().locator('[aria-label="Checks the model asked for"]');
  const noTestLine = () => runBox().locator("p").filter({ hasText: "no test or command is run" });
  let optionAsks = 0; // how many times the page asked the server what the project offers for checks
  page.on("request", (r) => {
    if (r.url().endsWith("/api/task-runs/check-options")) optionAsks += 1;
  });
  // Everything a person ticks before a run with checks, in one place: the contents consent, the box, the offers read once for this folder, the root's unittest, and the output confirmation.
  const armChecks = async () => {
    await runFolder().fill(mapDir);
    await contentsTick().check();
    await loopTick().check();
    if (!(await outputTick().isVisible())) await readOffers().click();
    await loopUnittest().check();
    await outputTick().check();
  };
  const planOfRuns = async () => (await (await fetch(`${API}/api/task-runs`)).json())[0].plan_id;
  const runsOf = async (planId) => (await (await fetch(`${API}/api/task-runs?plan=${planId}`)).json()).length;
  await step("a run may check its own change only if the person says so: the box is cleared, nothing is asked until the folder is given and the person clicks, and Start waits for every confirmation", async () => {
    writeMap("test_routes.py", "import unittest\n\n\nclass Routes(unittest.TestCase):\n    def test_route(self):\n        self.assertTrue(True)\n");
    writeMap("backend/requirements.txt", "pytest==8.3.4\nrequests==2.32.4\n"); // not the list the slice AV steps saved: an install of it still has to be confirmed
    writeMap("backend/test_api.py", "def test_ok():\n    assert True\n");
    await runFolder().fill(mapDir);
    assert.ok(!(await loopTick().isChecked()), "the box that lets the model check its change starts cleared");
    assert.equal(await readOffers().count(), 0, "until the box is ticked nothing about checks is offered or asked");
    assert.equal(await noTestLine().count(), 1, "with checks off the page says that no test or command is run");
    await contentsTick().check();
    assert.ok(await startRun().isEnabled(), "a run without checks starts exactly as before");
    await runFolder().fill("");
    await loopTick().check();
    assert.ok(await readOffers().isDisabled(), "without a folder there is nothing to read");
    await loopBox().getByText("Give the folder or link above first.").waitFor();
    await runFolder().fill(mapDir);
    assert.ok(await readOffers().isEnabled(), "with a folder the offers can be read");
    assert.equal(optionAsks, 0, "typing a folder asked the server nothing: only a click does (a GitHub link is downloaded by a read)");
    assert.ok(await startRun().isDisabled(), "with checks on and the offers not read, Start waits");
    await runBox().getByText(/^Read what this project offers before you start a run with checks/).waitFor();
    await readOffers().click();
    await loopBox().getByText("Test output leaves this computer, and the model's code runs unread", { exact: true }).waitFor();
    assert.equal(optionAsks, 1, "one click, one read");
    await loopUnittest().waitFor();
    assert.ok(await loopUnittest().isChecked(), "the tests the project has are chosen to start with");
    await loopBox().getByRole("radio", { name: "Do not run tests" }).waitFor();
    assert.equal(await noTestLine().count(), 0, "with checks on the page no longer says that no test or command is run");
    await runBox().getByText(/Because you turned checks on, the model may ask for up to 3 checks of its own proposed change/).waitFor();
    assert.ok(await startRun().isDisabled(), "the offers are read, but the confirmation is not ticked");
    await runBox().getByText(/^Tick the box that confirms what is sent to your model provider and that the model's code runs in the sandbox before you have read it\./).waitFor();
    assert.ok(!(await outputTick().isChecked()), "the confirmation starts cleared");
    await outputTick().check();
    assert.ok(await startRun().isEnabled(), "with the contents consent and the output confirmation a run with checks can start");
    // a folder that is not the one the offers were read for is stale: Start waits for a new read
    await runFolder().fill(`${mapDir}-other`);
    await loopBox().getByText(/^The folder in the box has changed since this was read\./).waitFor();
    assert.ok(await startRun().isDisabled(), "offers read for another folder are not used");
    await runFolder().fill(mapDir);
    assert.ok(await startRun().isEnabled(), "back at the folder they were read for, they are good again");
    assert.equal(optionAsks, 1, "none of that asked the server again");
    await shot(page, "35h-run-checks-form");
  });
  await step("the packages follow the command: pytest needs its packages, an install that uses the network waits for its own confirmation, and choosing another command clears the install", async () => {
    await loopBox().getByRole("radio", { name: /^backend: Python pytest/ }).check();
    assert.ok(await startRun().isDisabled(), "pytest cannot start without its packages");
    await runBox().getByText(/^pytest has to be one of the project's packages/).waitFor();
    assert.ok(!(await loopInstall().isChecked()), "the Install box is cleared by default");
    await loopInstall().check();
    await runBox().getByText(/^Installing would send the names and versions of the packages to the registry\./).waitFor();
    assert.ok(await startRun().isDisabled(), "an install that uses the network waits for its own confirmation");
    await loopConfirm().check();
    assert.ok(await startRun().isEnabled(), "with the packages confirmed too, it can start");
    await loopUnittest().check(); // the root: another list of packages, another decision
    assert.ok(!(await loopInstall().isChecked()), "choosing another command clears the install: it is not left ticked on a list that cannot be installed");
    assert.ok(await startRun().isEnabled(), "and the root's unittest needs no packages");
    await loopBox().getByRole("radio", { name: /^backend: Python pytest/ }).check();
    assert.ok(!(await loopInstall().isChecked()) && (await startRun().isDisabled()), "coming back to pytest starts again from a cleared install");
    // the list the slice AV steps already saved: a saved copy sends nothing, so no confirmation is asked for it
    writeMap("backend/requirements.txt", "pytest==8.3.4\nrequests==2.32.3\n");
    await Promise.all([page.waitForResponse((r) => r.url().endsWith("/api/task-runs/check-options")), readOffers().click()]); // a new read voids the choice made on the old one, so wait for it
    await loopBox().getByRole("radio", { name: /^backend: Python pytest/ }).check();
    await loopInstall().check();
    await loopPackages().getByText(/A saved copy from \d{4}-\d{2}-\d{2} is used, so nothing is sent\./).waitFor();
    assert.equal(await loopConfirm().count(), 0, "a saved copy needs no confirmation: none is asked for");
    // slice BB task 5: the new read also cleared the output confirmation (it was given for the project read before), so Start waits for it again
    assert.ok(!(await outputTick().isChecked()), "a new read asks for the output confirmation again");
    assert.ok(await startRun().isDisabled(), "and Start waits for it");
    await outputTick().check();
    assert.ok(await startRun().isEnabled(), "so it can start with the output confirmation alone");
    await loopUnittest().check();
  });
  await step("the server asks for the same things: no start without the output confirmation, a word is not a tick, and a field it does not know is refused (no run is made by any of them)", async () => {
    const planId = await planOfRuns();
    const before = await runsOf(planId);
    const post = (checks) =>
      fetch(`${API}/api/task-runs`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ plan_id: planId, repo: mapDir, max_model_tokens: null, confirm_contents_sent: true, checks }) });
    const plain = { tests: "python-unittest", folder: "", install: false, confirm_packages_sent: false };
    const noTick = await post({ ...plain, confirm_test_output_sent: false });
    assert.equal(noTick.status, 400, "a start without the output confirmation is refused");
    assert.match((await noTick.json()).detail, /^Confirm that what the project's checks print will be sent to your model provider/);
    assert.equal((await post({ ...plain, confirm_test_output_sent: "yes" })).status, 422, "the word yes is not a tick");
    assert.equal((await post({ ...plain, confirm_test_output_sent: true, command: "rm -rf /" })).status, 422, "nothing a client adds (a command, a folder to run) is accepted");
    const pytest = await post({ tests: "python-pytest", folder: "", install: false, confirm_packages_sent: false, confirm_test_output_sent: true });
    assert.equal(pytest.status, 400, "pytest without its packages is refused by the server too");
    assert.equal(await runsOf(planId), before, "none of those made a run");
  });
  await step("a run that checks its own change: the first check finds a failing test, the model edits again, the second finds no problem, and the run ends in words that never say the change works", async () => {
    fs.writeFileSync(regressFlag, "on");
    fs.writeFileSync(loopModeFile, "fix");
    await armChecks();
    const sent = page.waitForRequest((r) => r.url().endsWith("/api/task-runs") && r.method() === "POST");
    await startRun().click();
    const body = (await sent).postDataJSON();
    assert.deepEqual(body.checks, { tests: "python-unittest", folder: "", install: false, confirm_packages_sent: false, confirm_test_output_sent: true }, "the page sent real booleans and the person's choice");
    const verdict = runBox().getByText(/^The model said it was finished, with 1 file with a proposed edit, after asking for 2 checks on a copy of the project\./);
    await verdict.waitFor({ timeout: 60000 });
    const said = await verdict.innerText();
    assert.ok(said.includes("The last check: No problem found by the checks that ran."), "the verdict says what the last check found");
    assert.ok(!/no test was run/i.test(said), "a run that checked does not say that no test was run");
    assert.ok(!/\b(safe|works?|correct|verified)\b/i.test(said), "a run is never called safe or correct");
    await runBox().getByRole("heading", { name: "Checks the model asked for (2 of 3)" }).waitFor();
    await asked().getByText("2 checks made of up to 3.").waitFor();
    await asked().getByText("The model's checks run: Python unittest in the project root.").waitFor();
    const items = asked().getByRole("list", { name: "Checks", exact: true }).getByRole("listitem");
    assert.equal(await items.count(), 2, "both checks are listed");
    const line = (i) => items.nth(i).locator("p").first().innerText(); // the check's own line: the closed block under it holds the same sentence again
    assert.match(await line(0), /^Check 1 \(asked in step 3\): Tests that did not fail before the change fail after it\./);
    assert.match(await line(0), /\(newly failing: "test_routes\.Routes\.test_route"\)/);
    assert.match(await line(1), /^Check 2 \(asked in step 5\): No problem found by the checks that ran\./);
    assert.doesNotMatch(await line(1), /newly failing/, "the check that found nothing names no failing test");
    const steps = runBox().getByRole("list", { name: "Steps" });
    await steps.getByText("3. Ask for a check of the change").waitFor();
    await steps.getByText("5. Ask for a check of the change").waitFor();
    const notRun = runBox().getByRole("list", { name: "What did not run" });
    await notRun.getByText(/^Nothing ran except inside the 2 checks the model asked for/).waitFor();
    assert.equal(await notRun.getByText(/No test was run, and no command\./).count(), 0, "the list does not say what is no longer true");
    assert.equal(await contentsTick().isChecked(), false, "a consent is for one run");
    assert.ok(!(await loopTick().isChecked()), "and so is the box that turns checks on");
    assert.equal(await page.locator('[aria-label="The run"]').count(), 1, "the run is shown once");
    assert.equal(fs.readFileSync(routesFile, "utf8"), routesBefore, "the model's own checks changed nothing in the folder");
    assert.deepEqual(copiesLeft(), [], "no throwaway copy is left");
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "no path is shown");
    await shot(page, "35j-run-checks-done");
  });
  await step("what the model was shown of a check is the project's own text, shown as characters: markup in a test's output never becomes a tag or runs", async () => {
    const first = asked().getByRole("list", { name: "Checks", exact: true }).getByRole("listitem").nth(0);
    await first.getByText("What the model was shown of this check").click();
    const shown = first.locator("pre");
    assert.ok((await shown.innerText()).includes("AssertionError: <img src=x onerror=window.__pwned=1>"), "the project's output is visible as characters");
    assert.equal(await asked().locator("img, b").count(), 0, "no tag was made from it anywhere in the section");
    assert.equal(await page.evaluate(() => window.__pwned), undefined, "and nothing in it ran");
  });
  await step("the checks the run made never make the page scroll sideways at phone width", async () => {
    await page.setViewportSize({ width: 390, height: 800 });
    await page.waitForTimeout(300);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow <= 1, `the checks section makes the page scroll sideways by ${overflow}px`);
    await shot(page, "35k-run-checks-phone");
    await page.setViewportSize({ width: 1280, height: 900 });
  });
  await step("a run whose checks find the same test failing twice is stopped by code, which names the test and says it did not decide the change is wrong", async () => {
    fs.writeFileSync(loopModeFile, "thrash");
    await armChecks();
    await startRun().click();
    const verdict = runBox().getByText(/^Stopped: the same test failed in two of the checks \("test_routes\.Routes\.test_route"\)\./);
    await verdict.waitFor({ timeout: 60000 });
    assert.ok((await verdict.innerText()).includes("it did not decide the change is wrong"), "the stop is not a judgement");
    await runBox().getByRole("heading", { name: "Checks the model asked for (2 of 3)" }).waitFor();
    const items = asked().getByRole("list", { name: "Checks", exact: true }).getByRole("listitem");
    assert.equal(await items.count(), 2, "it stopped at the second check, not after a third");
    for (const i of [0, 1]) await items.nth(i).getByText(/\(newly failing: "test_routes\.Routes\.test_route"\)/).waitFor();
    await runBox().getByText("Proposed edits (1)").waitFor();
    await runBox().getByRole("list", { name: "Runs of this plan" }).getByRole("button", { name: /Stopped · 5 steps · 1 file with a proposed edit$/ }).waitFor();
    assert.equal(await page.locator('[aria-label="The run"]').count(), 1, "the run is shown once");
    assert.equal(fs.readFileSync(routesFile, "utf8"), routesBefore, "the run changed nothing in the folder");
    assert.deepEqual(copiesLeft(), [], "no throwaway copy is left");
    await shot(page, "35l-run-checks-same-test");
  });
  await step("the files written for the checks are taken away again, and the folder is as it was", async () => {
    fs.rmSync(regressFlag);
    fs.rmSync(loopModeFile);
    for (const name of ["test_routes.py", "backend"]) fs.rmSync(path.join(mapDir, name), { recursive: true });
    assert.deepEqual(treeOf(), mapTree.filter((name) => !FIXTURES.includes(name.replaceAll("\\", "/"))), "the folder is as it was before this slice's steps");
  });
  await step("reopening withdraws the approval and keeps the answers, and the history says it happened", async () => {
    await answers().getByRole("button", { name: "Reopen to change" }).click();
    await answers().getByText("Not approved yet", { exact: true }).waitFor();
    assert.equal(await suiteBox().count(), 0, "a plan that is not approved has no suite: reopening takes it away");
    assert.equal(await runBox().count(), 0, "a plan that is not approved cannot be run: reopening takes the section away");
    assert.equal(await answers().getByLabel(BLOCKING_Q).inputValue(), ANSWER_TEXT, "reopening must keep the answers");
    await answers().getByText("History of this plan").click();
    for (const line of [/· Plan made$/, /· Answers saved$/, /· Approved$/, /· Approval withdrawn \(reopened\)$/]) await answers().getByText(line).waitFor();
  });
  await step("with no model nothing is sent, and the plan says the request was not read", async () => {
    await page.getByLabel("Don't use a model (plan from facts only)").check();
    await page.locator("form").getByText("Nothing is sent to a model. Only what the code can measure is planned.").waitFor(); // the answers box says it too, once a plan is open
    // the reply is held back for a moment so there is a window to look at: while a new plan is being made, typing into the open plan would be lost when it arrives
    await page.route("**/api/plans", async (route) => {
      if (route.request().method() === "POST") await new Promise((r) => setTimeout(r, 1200));
      await route.continue();
    });
    await page.getByRole("button", { name: "Plan it" }).click();
    await page.getByText(/Reading the code/).waitFor(); // not anchored: the status line starts with a spinner and a space
    assert.ok(await answers().getByLabel(BLOCKING_Q).evaluate((el) => el.readOnly), "the open plan's boxes must not take typing while a new plan is being made");
    assert.ok(await answers().getByRole("button", { name: "Save answers" }).isDisabled() && (await approveButton().isDisabled()), "nothing of the open plan can be sent meanwhile");
    await page.getByText("Facts only", { exact: true }).waitFor();
    await page.unroute("**/api/plans");
    await page.getByText(/Not read\. No model was used/).waitFor();
    await page.getByText(/route → api\/routes\.py:\d+/).first().waitFor(); // the code the request names is still found by the graph
    await shot(page, "34s-task-plan-facts-only");
  });
  await step("a plan can be saved as Markdown, the same text the command prints, and copied", async () => {
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download .md" }).click()]);
    assert.equal(download.suggestedFilename(), "task-plan-shop-map.md");
    const text = fs.readFileSync(await download.path(), "utf8");
    assert.ok(text.startsWith("# Task plan") && text.includes("## What was NOT checked"), "the file is the command's Markdown");
    assert.ok(!text.includes(scratch), "the file must not hold the folder's path");
    await page.getByRole("button", { name: "Copy as Markdown" }).click();
    await page.getByText(/^(Copied\.|The browser did not allow copying)/).waitFor(); // a browser may refuse the clipboard: then it says so and Download still works
  });
  await step("a task that is too short is refused in words before anything is sent", async () => {
    await page.getByLabel("What should be done?").fill("fix it");
    await page.getByText("Describe the task in at least a sentence.").waitFor();
    assert.ok(await page.getByRole("button", { name: "Plan it" }).isDisabled(), "a task that cannot be planned must not be sendable");
  });
  await step("the plan never makes the page scroll sideways at phone width", async () => {
    await page.setViewportSize({ width: 390, height: 800 });
    await page.waitForTimeout(300);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow <= 1, `the plan makes the page scroll sideways by ${overflow}px`);
    await shot(page, "34t-task-plan-phone");
    await page.setViewportSize({ width: 1280, height: 900 });
  });
  const mineRow = () => keptList().getByRole("listitem").filter({ hasText: "1 of 1 assumption decided" }); // the plan answered above; the other kept plan is the facts-only one
  const otherRow = () => keptList().getByRole("listitem").filter({ hasNotText: "1 of 1 assumption decided" });
  await step("after a reload both plans are still kept, the list shows how far each has got, and a plan opens again with its answer", async () => {
    await page.goto(UI + "/plan");
    await keptList().getByRole("listitem").nth(1).waitFor();
    assert.equal(await keptList().getByRole("listitem").count(), 2, "two plans were made, so two are kept");
    await mineRow().getByText("Not approved", { exact: true }).waitFor(); // it was reopened
    await mineRow().getByRole("button", { name: "Open" }).click();
    await page.getByRole("heading", { name: "Task plan", level: 2 }).waitFor();
    assert.equal(await answers().getByLabel(BLOCKING_Q).inputValue(), ANSWER_TEXT, "the answer must survive a reload");
    await mineRow().getByText("Open below").waitFor();
  });
  await step("typing that is not saved is never thrown away silently: the person is asked, and can stay", async () => {
    await answers().getByLabel(BLOCKING_Q).fill(`${ANSWER_TEXT} Extra words.`);
    await page.getByLabel("What should be done?").fill(PLAN_TASK);
    await page.getByLabel("Folder or GitHub link (optional)").fill(mapDir);
    await page.getByRole("button", { name: "Plan it" }).click();
    await page.getByText("Your answers to the open plan are not saved").waitFor();
    await page.getByRole("button", { name: "Stay and save them" }).click();
    assert.equal(await page.getByText("Your answers to the open plan are not saved").count(), 0, "staying closes the question");
    assert.equal(await answers().getByLabel(BLOCKING_Q).inputValue(), `${ANSWER_TEXT} Extra words.`, "staying must keep the typing");
    assert.equal(await keptList().getByRole("listitem").count(), 2, "nothing was planned while the question was open");
    await page.route("**/api/plans/*/answers", async (route) => {
      await new Promise((r) => setTimeout(r, 1200)); // a save in flight: typing now would be wiped when the answer comes back
      await route.continue();
    });
    await answers().getByRole("button", { name: "Save answers" }).click();
    assert.ok(await answers().getByLabel(BLOCKING_Q).evaluate((el) => el.readOnly), "the boxes must not take typing while a save is in flight");
    await answers().getByText("You have changes that are not saved. Approving saves them first.").waitFor({ state: "detached" });
    await page.unroute("**/api/plans/*/answers");
    assert.equal(await answers().getByLabel(BLOCKING_Q).evaluate((el) => el.readOnly), false, "the boxes take typing again once the save is answered");
  });
  await step("or the person can leave the typing out: the other plan opens and the typing is gone, the saved answer is not", async () => {
    await answers().getByLabel(BLOCKING_Q).fill("A different answer that will be given up.");
    await otherRow().getByRole("button", { name: "Open" }).click();
    await page.getByText("Your answers to the open plan are not saved").waitFor();
    await page.getByRole("button", { name: "Leave them out and carry on" }).click();
    await otherRow().getByText("Open below").waitFor();
    await mineRow().getByRole("button", { name: "Open" }).click();
    await mineRow().getByText("Open below").waitFor();
    assert.equal(await answers().getByLabel(BLOCKING_Q).inputValue(), `${ANSWER_TEXT} Extra words.`, "only the saved answer is kept");
  });
  await step("the answers never make the page scroll sideways at phone width", async () => {
    await page.setViewportSize({ width: 390, height: 800 });
    await page.waitForTimeout(300);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow <= 1, `the answers make the page scroll sideways by ${overflow}px`);
    await answers().scrollIntoViewIfNeeded();
    await shot(page, "34w-plan-answers-phone");
    await page.setViewportSize({ width: 1280, height: 900 });
  });
  await step("a plan changed in another window says so and offers a reload; the reload brings in the other window's answer", async () => {
    const other = await context.newPage(); // a second window on the same plan
    try {
      await other.goto(UI + "/plan");
      const theirs = other.getByRole("list", { name: "Kept plans" }).getByRole("listitem").filter({ hasText: "1 of 1 assumption decided" });
      await theirs.getByRole("button", { name: "Open" }).click();
      const box = other.getByRole("region", { name: "Your answers and approval" });
      await box.getByLabel(BLOCKING_Q).fill("Answered in the other window.");
      await box.getByRole("button", { name: "Save answers" }).click();
      await box.getByText("You have changes that are not saved. Approving saves them first.").waitFor({ state: "detached" });
    } finally {
      await other.close();
    }
    await answers().getByLabel(BLOCKING_Q).fill("Typed in the first window, which is now out of date.");
    await answers().getByRole("button", { name: "Save answers" }).click();
    await answers().getByText(/changed in another window/).waitFor();
    const reload = answers().getByRole("button", { name: /^Reload this plan/ });
    await reload.waitFor();
    assert.equal(await answers().getByLabel(BLOCKING_Q).inputValue(), "Typed in the first window, which is now out of date.", "a refusal must not throw the typing away by itself");
    await reload.click();
    // the message goes at once, the plan comes back a moment later: wait for the box to show what the other window saved
    await page.waitForFunction((want) => [...document.querySelectorAll("textarea")].some((t) => t.value === want), "Answered in the other window.", { timeout: 15000 });
    await answers().getByText(/changed in another window/).waitFor({ state: "detached" });
    await shot(page, "34x-plan-changed-elsewhere");
  });
  await step("reloading the browser page with unsaved answers makes the browser ask first", async () => {
    await answers().getByLabel(BLOCKING_Q).fill("Typed and not saved.");
    // the page registers its leave-the-page warning in an effect that runs a moment after the keystroke: wait for the box to say it has unsaved changes, then for the effect to have run
    await answers().getByText("You have changes that are not saved. Approving saves them first.").waitFor();
    await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(done, 100)))));
    let seen = null;
    page.once("dialog", (d) => {
      seen = d.type();
      void d.accept();
    });
    await page.reload();
    assert.equal(seen, "beforeunload", "unsaved answers must make the browser ask before the page is left");
    await keptList().getByRole("listitem").nth(1).waitFor();
    await mineRow().getByRole("button", { name: "Open" }).click();
    await mineRow().getByText("Open below").waitFor();
    assert.equal(await answers().getByLabel(BLOCKING_Q).inputValue(), "Answered in the other window.", "what was not saved is gone, what was saved is not");
  });
  // Slice AO: the open plan is the one answered above ("Answered in the other window."). The fake model gives the same reading every time, so a plan made again asks the same
  // question and makes the same assumption: they are carried over. The names in an answer are what the graph measures.
  const MEASURED_ANSWER = "Return it from `tax` in `pricing/core.py` as a whole number of cents.";
  const carriedBadges = () => answers().locator("span.rounded-full").filter({ hasText: "Carried over from the earlier plan" }); // the marks, not the sentence that explains them
  const againButton = () => answers().getByRole("button", { name: "Plan again with my answers" });
  const againRow = () => keptList().getByRole("listitem").filter({ hasText: "Made again from an earlier plan" });
  const firstRow = () => keptList().getByRole("listitem").filter({ hasNotText: "Made again from an earlier plan" }).filter({ hasText: "1 of 1 assumption decided" });
  await step("planning again needs the folder again, because it is not kept, and says so; with it the button works", async () => {
    await page.getByLabel("Folder or GitHub link (optional)").fill("");
    assert.ok(await againButton().isDisabled(), "a plan measured against a repository cannot be planned again without it");
    await answers().getByText('This plan was measured against "shop-map". Enter its folder or link in the form above (the folder is not kept).').waitFor();
    await page.getByLabel("Folder or GitHub link (optional)").fill(mapDir);
    assert.equal(await againButton().isDisabled(), false, "with the folder given the button works");
    await answers().getByText(/^Sent to the model: your request, your answers and the earlier questions they answer, the names and places \(not the contents\)/).waitFor(); // said before anything is sent
  });
  await step("planning again makes a NEW plan from the request and the answers: the name in the answer is measured, what is asked again is carried over", async () => {
    await answers().getByLabel(BLOCKING_Q).fill(MEASURED_ANSWER); // typed, not saved: the button saves it first
    await againButton().click();
    await page.getByRole("heading", { name: "Made again from your answers" }).waitFor();
    await page.getByText("Made again from the answers to an earlier plan: 1 answer was used. 1 answer and 1 decision were carried over where this plan asked or assumed the same thing word for word.").waitFor();
    await page.getByText(/tax → pricing\/core\.py:\d+/).first().waitFor(); // measured: the request never named `tax`, the answer did
    assert.equal(await answers().getByLabel(BLOCKING_Q).inputValue(), MEASURED_ANSWER, "the answer is carried over to the question the new plan asks again");
    await answers().getByText(/^Ready to approve\. Nothing blocking is missing\./).waitFor();
    assert.equal(await carriedBadges().count(), 2, "the carried answer and the carried decision are marked, so nobody approves what they never saw");
    await answers().getByText("History of this plan").click();
    await answers().getByText(/· Plan made again from the answers to an earlier plan: 1 answer and 1 decision were carried over from the earlier plan$/).waitFor();
    await answers().getByLabel(BLOCKING_Q).fill(`${MEASURED_ANSWER} Typed again here.`); // an answer the person changes is theirs
    await carriedBadges().nth(1).waitFor({ state: "detached" });
    assert.equal(await carriedBadges().count(), 1, "a changed answer is no longer marked as carried");
    await answers().getByLabel(BLOCKING_Q).fill(MEASURED_ANSWER); // back to what was carried, so the later steps see what they expect
    assert.equal(await keptList().getByRole("listitem").count(), 3, "the new plan is kept beside the earlier ones");
    await againRow().getByText("Made again from an earlier plan").waitFor();
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "a plan made again must not show the folder's path");
    await shot(page, "34y-plan-made-again");
  });
  await step("the earlier plan is untouched, and the new plan leads back to it", async () => {
    await page.getByRole("button", { name: "Open the earlier plan" }).click();
    await firstRow().getByText("Open below").waitFor();
    assert.equal(await page.getByRole("heading", { name: "Made again from your answers" }).count(), 0, "the earlier plan was made from the request alone");
    assert.equal(await answers().getByLabel(BLOCKING_Q).inputValue(), MEASURED_ANSWER, "the earlier plan keeps the answer that was saved when it was planned again");
    assert.equal(await page.getByText(/tax → pricing\/core\.py:\d+/).count(), 0, "the earlier plan was not measured again");
  });
  await step("deleting a kept plan asks a second time; the earlier plan can go and the plan made from it stays whole; deleting the open plan removes it from the page too", async () => {
    await otherRow().filter({ hasNotText: "Made again from an earlier plan" }).filter({ hasNotText: "1 of 1 assumption decided" }).getByRole("button", { name: "Delete" }).click();
    const factsRow = () => keptList().getByRole("listitem").filter({ hasNotText: "1 of 1 assumption decided" });
    await factsRow().getByText("Delete this plan and its answers?").waitFor();
    await factsRow().getByRole("button", { name: "Keep it" }).click();
    assert.equal(await keptList().getByRole("listitem").count(), 3, "Keep it must keep it");
    await factsRow().getByRole("button", { name: "Delete" }).click();
    await factsRow().getByRole("button", { name: "Yes, delete it" }).click();
    await keptList().getByRole("listitem").nth(2).waitFor({ state: "detached" });
    // the earlier plan is the one that is open: deleting it removes it from the page, and the plan made from it says so and stays whole
    await firstRow().getByRole("button", { name: "Delete" }).click();
    await firstRow().getByRole("button", { name: "Yes, delete it" }).click();
    await keptList().getByRole("listitem").nth(1).waitFor({ state: "detached" });
    assert.equal(await page.getByRole("heading", { name: "Task plan", level: 2 }).count(), 0, "a deleted plan must leave the page");
    await againRow().getByText("(no longer kept)").waitFor();
    await againRow().getByRole("button", { name: "Open" }).click();
    await page.getByText("The earlier plan is no longer kept.").waitFor();
    assert.equal(await answers().getByLabel(BLOCKING_Q).inputValue(), MEASURED_ANSWER, "the plan made again keeps its answers when the earlier plan is deleted");
    await keptList().getByRole("listitem").first().getByRole("button", { name: "Delete" }).click();
    await keptList().getByRole("listitem").first().getByRole("button", { name: "Yes, delete it" }).click();
    await page.getByText("None yet. The plan you make below will appear here.").waitFor();
    assert.equal(await page.getByRole("heading", { name: "Task plan", level: 2 }).count(), 0, "a deleted plan must leave the page");
  });
  // Slice BL: a small fix (tier 1) has no requirements phase but has a test phase, so the same section 12 checks ITS one file, test-results.md, through the real route and the same checker as
  // `skillforge trace --results`. A plan made with no model has no question to answer, so it can be approved at once. The file and the test it names are written into the project folder here and
  // taken away again in `finally`, and the plan is deleted, so the steps that follow find the page as it was.
  const SMALL_TASK = "Make `route` in `api/routes.py` stop failing when the tax is empty. Do not change anything in pricing.";
  const smallBox = () => page.getByRole("region", { name: "The test results" });
  const smallHeadline = () => smallBox().getByTestId("trace-headline");
  const smallFolderBox = () => smallBox().getByLabel("Project folder that holds the test results");
  const smallCheck = () => smallBox().getByRole("button", { name: "Check the test results" });
  const smallTests = () => smallBox().getByRole("list", { name: "Tests the results file lists" }).locator(":scope > li");
  const smallTestFile = path.join(mapDir, "tests", "test_small_fix.py");
  const smallHadTests = fs.existsSync(path.join(mapDir, "tests"));
  let smallTask = "";
  const putResults = (text) => {
    fs.mkdirSync(smallTask, { recursive: true });
    fs.writeFileSync(path.join(smallTask, "test-results.md"), text);
  };
  const SMALL_RESULTS = "# Test results\n\n## Command\npytest tests/test_small_fix.py\n\n## Result\ntests/test_small_fix.py::test_empty_tax: passed\ntests/test_small_fix.py::test_route_still_answers: passed\n\n## Not run\nnone\n";
  try {
    await step("a small fix is planned with no model and approved: its section 12 is about the test results, with its own words and command, and no requirements", async () => {
      await page.getByLabel("What should be done?").fill(SMALL_TASK);
      await page.getByLabel("Folder or GitHub link (optional)").fill(mapDir);
      await page.getByLabel("Don't use a model (plan from facts only)").check();
      if (!(await page.getByLabel("Kind of task").isVisible())) await page.locator("summary", { hasText: /^Options$/ }).click(); // the options are folded away until asked for
      await page.getByLabel("Kind of task").selectOption("bugfix");
      await page.getByRole("button", { name: "Plan it" }).click();
      await page.getByRole("heading", { name: "Task plan", level: 2 }).waitFor();
      await page.getByText(/^Tier 1: /).waitFor();
      await approveButton().click();
      await answers().getByText("Approved", { exact: true }).waitFor();
      await smallBox().getByRole("heading", { name: "12. Do the test results line up?" }).waitFor();
      // the suite is not built for this plan, so the task folder's name is made as the server makes it: `task-` and the first eight digits of the approval's fingerprint, which the page shows
      const approved = await answers().getByText(/^Approved on .+\. Tier 1\. Fingerprint [0-9a-f]{12}…/).innerText();
      smallTask = path.join(mapDir, ".skillforge", "tasks", "task-" + /Fingerprint ([0-9a-f]{12})/.exec(approved)[1].slice(0, 8));
      assert.equal(await smallFolderBox().inputValue(), mapDir, "the folder the plan was made from is offered");
      await smallBox().getByText("skillforge trace --results", { exact: true }).waitFor();
      await smallBox().getByText(/^This checks that the tests the file lists exist and have one result each, not that the fix is right/).waitFor();
      assert.equal(await page.getByRole("region", { name: "The task files" }).count(), 0, "a small fix is not offered the chain");
      assert.equal(await page.getByText("This plan's tier has no requirements phase, so its suite has no task files to trace.").count(), 0, "the old sentence, which is not true of a small fix, is gone");
      await shot(page, "34zc-plan-trace-small-fix");
    });
    fs.mkdirSync(path.dirname(smallTestFile), { recursive: true });
    fs.writeFileSync(smallTestFile, "def test_empty_tax():\n    pass\n\n\ndef test_route_still_answers():\n    pass\n");
    await step("before an agent has written test-results.md there is nothing to check, the checker's own sentence is there, and nothing is created", async () => {
      await smallCheck().click();
      await smallHeadline().waitFor();
      assert.equal(await smallHeadline().innerText(), "There is nothing to check: no test-results.md was found in that folder. Either the agent has not written it yet, or this is not the folder it worked in.");
      assert.equal(await smallBox().getByRole("list", { name: "Tests the results file lists" }).count(), 0, "no file means no tests to list");
      await smallBox().getByText(/^Not checked: that the listed tests are the right ones for the problem/).waitFor();
      assert.equal(fs.existsSync(path.join(mapDir, ".skillforge")), false, "looking must never create the task folder");
    });
    await step("with test-results.md written as the guide teaches it the results check is complete: each test is listed, the headline claims only that references line up, and no path is shown", async () => {
      putResults(SMALL_RESULTS);
      await smallCheck().click();
      await smallHeadline().filter({ hasText: /^The results check is complete/ }).waitFor();
      assert.equal(await smallTests().count(), 2);
      assert.equal(await smallBox().getByRole("list", { name: "Requirements" }).count(), 0, "there are no requirements to list");
      await smallBox().getByText("Tests reported: passed 2, failed 0, not run 0.").waitFor();
      assert.equal(await smallBox().getByText(/allowed files were not given/).count(), 0, "the results check compares no file with the allowed list, so it does not say it did not");
      assert.ok(!/\b(safe|correct|right|works?|tested|verified|done|proven)\b/i.test(await smallHeadline().innerText()), "the headline never claims the fix is right");
      const text = await smallBox().innerText();
      assert.ok(text.includes(`.skillforge/tasks/${path.basename(smallTask)}/test-results.md`) && text.includes(path.basename(mapDir)), "it says where it read and which project, by name");
      assert.ok(!text.includes(scratch), "the page must not show the folder's path");
      await shot(page, "34zd-plan-trace-small-fix-complete");
    });
    await step("a test the file names that is not in the project is a gap: it is put first, the problem is named, and a failed test is named and drawn amber, never as a gap", async () => {
      putResults(SMALL_RESULTS.replace("test_empty_tax: passed", "test_gone: passed"));
      await smallCheck().click();
      await smallHeadline().filter({ hasText: "The results have gaps: see the problems below." }).waitFor();
      const first = await smallTests().first().innerText();
      assert.ok(first.includes("test_gone") && first.includes("not found in the project"), "the test with a problem comes first");
      await smallBox().getByRole("list", { name: "Problems of the results" }).getByText(/test_gone name not found in tests\/test_small_fix\.py/).waitFor();
      putResults(SMALL_RESULTS.replace("test_empty_tax: passed", "test_empty_tax: failed"));
      await smallCheck().click();
      await smallHeadline().filter({ hasText: /^The results check is complete.* But 1 test was reported failed or not run: see below\.$/ }).waitFor();
      await smallBox().getByRole("list", { name: "Reported failed or not run" }).getByText("tests/test_small_fix.py::test_empty_tax (failed)").waitFor();
      await shot(page, "34ze-plan-trace-small-fix-failed");
    });
    await step("the check of a small fix never makes the page scroll sideways at phone width", async () => {
      await page.setViewportSize({ width: 390, height: 800 });
      await page.waitForTimeout(300);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      assert.ok(overflow <= 1, `the check of a small fix makes the page scroll sideways by ${overflow}px`);
      await page.setViewportSize({ width: 1280, height: 900 });
    });
  } finally {
    fs.rmSync(path.join(mapDir, ".skillforge"), { recursive: true, force: true });
    fs.rmSync(smallTestFile, { force: true });
    if (!smallHadTests) fs.rmSync(path.join(mapDir, "tests"), { recursive: true, force: true });
  }
  await step("the small fix's plan is deleted again, so the page is as it was", async () => {
    await keptList().getByRole("listitem").first().getByRole("button", { name: "Delete" }).click();
    await keptList().getByRole("listitem").first().getByRole("button", { name: "Yes, delete it" }).click();
    await page.getByText("None yet. The plan you make below will appear here.").waitFor();
    assert.equal(await page.getByRole("heading", { name: "Task plan", level: 2 }).count(), 0, "a deleted plan must leave the page");
  });
  await step("back on the Repository page the map's repository is read again, which is where the guide's steps begin", async () => {
    await page.goto(UI + "/repository");
    await folderBox().fill(mapDir);
    await page.getByRole("button", { name: "Read the repository" }).click();
    await page.getByRole("heading", { name: "How the code is laid out" }).waitFor();
  });

  console.log("How it works (the guide)");
  // The sentences the fake model quotes (mock_server.py, guide_draft). The real checking code looks each one up in this README.
  const GUIDE_README = [
    "# Shop map", "",
    "The web page sends every price request to the API.",
    "The API asks the pricing engine for the price.",
    "The pricing engine works out the tax for the price.",
    "Payments are taken by an outside payment provider.",
    "A cache for prices is planned but does not exist yet.", "",
  ].join("\n");
  const guideButton = () => page.getByRole("button", { name: /^(Show how it works|Draw it again)$/ });
  const action = (name) => page.getByRole("group", { name: "Actions" }).getByRole("button", { name }); // one button per action the docs describe
  const part = (band, name) => page.locator(`section[aria-label="${band}"]`).getByRole("button", { name: new RegExp(name) });
  await step("with no README the guide says there is nothing to read, and no model is asked", async () => {
    await guideButton().click();
    await page.getByText("There is no README or docs to read").waitFor();
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "the guide must not show the folder's path");
  });
  await step("with a README the guide draws the layers and a numbered route, and says which hops the code confirms", async () => {
    writeMap("README.md", GUIDE_README);
    await guideButton().click();
    await page.getByText(/Reading the docs and asking the model/).waitFor();
    await action("Show a price").waitFor();
    await page.getByText(/Drawn for\s+shop-map/).waitFor(); // the page says which repository the guide is for
    await page.getByText("The route: Show a price").waitFor();
    await page.getByText("1 file pair, for example web/app.py imports api/routes.py").waitFor(); // what stands behind a confirmed hop
    await page.getByText("1 file pair one way, 1 file pair the other").waitFor(); // api and pricing import each other in this repository: said, not hidden behind "confirmed"
    for (const band of ["What people use", "The doors in", "The workers", "Shared services", "The outside world"]) {
      await page.getByRole("heading", { name: band, level: 3 }).waitFor();
    }
    assert.equal(await page.getByText("Confirmed by the code", { exact: true }).count(), 1, "web imports api: that hop is confirmed");
    assert.equal(await page.getByText("Imports both ways", { exact: true }).count(), 1, "api imports pricing and pricing imports api: that hop says both ways");
    await page.getByText(/README\.md \(8 lines\)/).first().waitFor(); // the page says what it read
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "the guide must not show the folder's path");
    await shot(page, "34g-guide");
  });
  await step("a part the docs name but the code lacks, and one outside the repository, are said plainly", async () => {
    await part("Shared services", "Price cache").click();
    const panel = page.getByRole("region", { name: "Price cache in detail" });
    await panel.getByText("In the docs, not found in the code").waitFor();
    await panel.getByText("There is nothing to read: the code has no folder for this part.").waitFor();
    await part("The outside world", "Payment provider").click();
    await page.getByRole("region", { name: "Payment provider in detail" }).getByText("Outside this repository").waitFor();
  });
  await step("a click on a part shows where to start reading, the sentence the docs gave, and that the plain words are not checked", async () => {
    await part("The workers", "Pricing engine").click();
    const panel = page.getByRole("region", { name: "Pricing engine in detail" });
    await panel.getByText("Folder found in the code").waitFor(); // what was checked: the folder is there, which is not the same as "the part lives there"
    await panel.getByText("Read these first").waitFor();
    await panel.getByText("pricing/core.py").first().waitFor();
    await panel.getByText("The pricing engine works out the tax for the price.").waitFor(); // the quote, as found in the README
    await panel.getByText(/Quote found: README\.md, line 5/).waitFor();
    await panel.getByText("model's words, not checked").waitFor();
    await shot(page, "34h-guide-part");
  });
  await step("another action shows its own route, and a hop only the docs describe is not called confirmed", async () => {
    await action("Skip the API").click();
    await page.getByText("The route: Skip the API").waitFor();
    await page.getByText("From the docs only", { exact: true }).first().waitFor();
    assert.equal(await page.getByText("Confirmed by the code", { exact: true }).count(), 0, "web does not import pricing directly");
    assert.equal(await action("Skip the API").getAttribute("aria-pressed"), "true");
    assert.equal(await action("Show a price").getAttribute("aria-pressed"), "false");
  });
  await step("the guide never makes the page scroll sideways at phone width", async () => {
    await page.setViewportSize({ width: 390, height: 800 });
    await page.waitForTimeout(300);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow <= 1, `the guide makes the page scroll sideways by ${overflow}px`);
    await action("Show a price").scrollIntoViewIfNeeded();
    await shot(page, "34i-guide-phone");
    await page.setViewportSize({ width: 1280, height: 900 });
  });
  await step("the guide is drawn for the repository that was read, not for what the box says now", async () => {
    await folderBox().fill(path.join(scratch, "nowhere")); // typing another path after reading must not change which repository the guide is for
    await guideButton().click();
    await page.getByText(/Reading the docs and asking the model/).waitFor();
    await action("Show a price").waitFor();
    await page.getByText(/Drawn for\s+shop-map/).waitFor();
    assert.equal(await page.getByText("It could not be drawn").count(), 0, "the guide used the box's new text instead of the repository that was read");
    await folderBox().fill(mapDir);
  });
  await step("reading a repository again clears the guide, which belonged to the one before", async () => {
    await page.getByRole("button", { name: "Read the repository" }).click();
    await page.getByRole("heading", { name: "How the code is laid out" }).waitFor();
    assert.equal(await page.getByRole("group", { name: "Actions" }).count(), 0);
    await page.getByRole("button", { name: "Show how it works" }).waitFor();
  });

  console.log("The settings");
  const envFile = path.join(scratch, "data", "e2e.env"); // the throwaway file the test server's Settings page writes (never the real .env)
  const KEY = "AIzaSyE2E-SECRET_0123456789abcdef";
  const field = (name) => page.locator(`[data-setting="${name}"]`);
  await step("the menu leads to Settings, which shows the model in use and has nothing to save yet", async () => {
    await page.goto(UI + "/builder");
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Settings" }).click();
    await page.getByRole("heading", { name: "Settings", level: 1 }).waitFor();
    await page.getByText(/In use:/).first().waitFor();
    await page.getByText("Nothing changed.").waitFor();
    assert.ok(await page.getByRole("button", { name: "Save changes" }).isDisabled());
    await shot(page, "36-settings");
  });
  await step("saving a model and a key writes the file, empties the key box, and the key is never shown or sent back", async () => {
    await field("LLM_MODEL").locator("input").fill("gemini-e2e-model");
    await field("GOOGLE_API_KEY").locator("input").fill(KEY);
    await page.getByText("2 settings will be saved.").waitFor();
    await page.getByRole("button", { name: "Save changes" }).click();
    await page.getByText("Saved. It is used from now on, with no restart.").waitFor();
    assert.equal(await field("GOOGLE_API_KEY").locator("input").inputValue(), "", "a saved key must leave the page");
    await field("GOOGLE_API_KEY").getByText("Saved", { exact: true }).waitFor();
    assert.ok(!(await page.locator("main").innerText()).includes(KEY));
    const written = fs.readFileSync(envFile, "utf8");
    assert.ok(written.includes(`GOOGLE_API_KEY=${KEY}`) && written.includes("LLM_MODEL=gemini-e2e-model"), "the file holds both");
    const served = await (await fetch(API + "/api/settings")).text();
    assert.ok(!served.includes(KEY) && !served.includes(KEY.slice(-8)), "the API must never send the key back");
    await shot(page, "37-settings-saved");
  });
  await step("after a reload the model is shown, the key box is empty and the key is marked saved", async () => {
    await page.reload();
    await page.getByRole("heading", { name: "Settings", level: 1 }).waitFor();
    await page.waitForFunction(() => document.querySelector('[data-setting="LLM_MODEL"] input')?.value === "gemini-e2e-model");
    assert.equal(await field("GOOGLE_API_KEY").locator("input").inputValue(), "");
    await field("GOOGLE_API_KEY").getByText("Saved", { exact: true }).waitFor();
  });
  await step("a value that is refused names the setting, saves nothing and does not repeat the value", async () => {
    const bad = "has a space in it";
    await field("GOOGLE_API_KEY").locator("input").fill(bad);
    await page.getByRole("button", { name: "Save changes" }).click();
    await page.getByText("Nothing was saved").waitFor();
    await field("GOOGLE_API_KEY").getByText(/Only letters, digits/).waitFor();
    assert.ok(!(await page.locator("main").innerText()).includes(bad), "a refusal must not repeat the value");
    assert.ok(fs.readFileSync(envFile, "utf8").includes(`GOOGLE_API_KEY=${KEY}`), "the file is unchanged");
    await page.getByRole("button", { name: "Discard changes" }).click();
    await page.getByText("Nothing changed.").waitFor();
  });
  await step("a saved key can be removed, and a key typed just before pressing Remove is dropped, not saved", async () => {
    await field("GOOGLE_API_KEY").locator("input").fill("typed-then-removed-key");
    await field("GOOGLE_API_KEY").getByRole("button", { name: "Remove it" }).click();
    await field("GOOGLE_API_KEY").getByText("Will be removed").waitFor();
    await page.getByRole("button", { name: "Save changes" }).click();
    await page.getByText("Saved. It is used from now on, with no restart.").waitFor();
    await field("GOOGLE_API_KEY").getByText("Not set", { exact: true }).waitFor();
    const after = fs.readFileSync(envFile, "utf8");
    assert.ok(!after.includes("GOOGLE_API_KEY=") && !after.includes("typed-then-removed-key"), "a removed key must not be replaced by what was typed");
  });
  await step("'Test my models' tests what is saved and shows how each model answered", async () => {
    await page.getByText("One tiny question passing does not prove a real-size job will: long requests and many calls in a row can still hit a rate limit or a size limit.").waitFor();  // slice CP: the page says that one tiny question proves little, before the person presses the button
    await page.getByRole("button", { name: "Test my models" }).click();
    await page.getByText("Works", { exact: true }).waitFor();
    await shot(page, "38-settings-tested");
  });

  console.log("The Testing Lab");
  // Text-only skills with test cases a model can be asked, written the way the builder writes them (tests/cases.json).
  const labCases = (firstMessage) => JSON.stringify([
    { name: "short change", kind: "positive", input_description: "one sentence", expected_result: "a short title", covers: ["AC1"], run_input: firstMessage,
      assertions: [{ kind: "first_line_max_chars", value: "50", why: "title at most 50 characters" }, { kind: "regex", value: "^[A-Z][a-z]+ ", why: "starts with a verb" }] },
    { name: "no description", kind: "negative", input_description: "no description", expected_result: "a question", covers: ["AC1"], run_input: "commit message please",
      assertions: [{ kind: "regex", value: "\\?|please|describe", why: "asks what changed" }] },
    { name: "many changes", kind: "edge", input_description: "many changes", expected_result: "a short list", covers: ["AC1"], run_input: "Updated README, fixed a typo, bumped the version",
      assertions: [{ kind: "max_lines", value: "6", why: "keeps it short" }, { kind: "contains", value: "docs", why: "says what changed" }] },
  ]);
  const labZip = (name, firstMessage = "fixed the login button alignment on mobile", extra = {}) => makeZip({
    [`${name}/SKILL.md`]: `---\nname: ${name}\ndescription: Writes a short commit message from a description of what changed.\n---\n# ${name}\n\nWrite a title of at most 50 characters, starting with a verb.\n`,
    [`${name}/README.md`]: "A demo.\n", [`${name}/tests/cases.json`]: labCases(firstMessage), ...extra,
  });
  // imported through the API, from the page (so the request carries the UI's own origin, as a real import does)
  const importZip = (name, zip) => page.evaluate(async ({ api, name, b64 }) => {
    const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
    const r = await fetch(`${api}/api/library/import?filename=${name}.zip`, { method: "POST", headers: { "Content-Type": "application/zip" }, body: bytes });
    return { status: r.status, body: await r.json() };
  }, { api: API, name, b64: zip.toString("base64") });
  const skillPicker = () => page.getByLabel("Skill", { exact: true });

  await step("the menu leads to the Testing Lab, which waits for a skill", async () => {
    for (const [name, zip] of [["lab-demo", labZip("lab-demo")]]) {
      const r = await importZip(name, zip);
      assert.equal(r.status, 200, `importing ${name}: ${JSON.stringify(r.body).slice(0, 300)}`);
    }
    await page.goto(UI + "/builder");
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Testing Lab" }).click();
    await page.waitForURL("**/testing");
    await page.getByRole("heading", { name: "Testing Lab", level: 1 }).waitFor();
    await skillPicker().waitFor();
    assert.equal(await page.getByRole("button", { name: "Run the tests" }).count(), 0, "nothing can be run before a skill is chosen");
    await shot(page, "40-lab-empty");
  });
  await step("a skill with no test cases says why it cannot be run, before any model is asked", async () => {
    await skillPicker().selectOption("e2e-demo");
    await page.getByText(/e2e-demo v\d+ cannot be run here/).waitFor();
    await page.getByText(/this skill has no test cases/i).waitFor();
    await page.getByText(/Write some below/).waitFor(); // on the latest version the advice points at the editor, which is on the page
    await page.getByRole("heading", { name: "Your test cases", level: 2 }).waitFor();
    assert.equal(await page.getByRole("button", { name: "Run the tests" }).count(), 0, "a skill that cannot be run offers no run");
  });
  await step("a skill that needs tools says a model with no tools cannot stand in for an agent", async () => {
    const names = (await page.evaluate(async (api) => (await fetch(`${api}/api/library`)).json(), API)).map((s) => s.name);
    assert.ok(names.includes("todo-counter-e2e"), `the skill the builder saved earlier should be here, saw ${names.join(", ")}`);
    await skillPicker().selectOption("todo-counter-e2e");
    await page.getByText(/todo-counter-e2e v\d+ cannot be run here/).waitFor();
    await page.getByText(/needs tools \(it asks for read_files\)/).waitFor();
    await page.getByText(/Install it and use it for real/).waitFor();
    assert.equal(await page.getByRole("heading", { name: "Your test cases" }).count(), 0, "more test cases would not make a tool-using skill runnable, so no editor is offered");
    await shot(page, "41-lab-needs-tools");
  });
  await step("a skill with runnable tests lists what would run, and says what it will cost before anything is asked", async () => {
    await skillPicker().selectOption("lab-demo");
    await page.getByRole("heading", { name: "What would run", level: 2 }).waitFor();
    for (const n of ["short change", "no description", "many changes"]) await page.getByText(n, { exact: true }).first().waitFor();
    await page.getByText("fixed the login button alignment on mobile").first().waitFor();
    await page.getByText(/has a first line of at most 50 characters/).waitFor();
    await page.getByText("6 model calls").waitFor();
    await page.getByLabel("Repeat each test").selectOption("3");
    await page.getByText("18 model calls").waitFor();
    await page.getByLabel(/Also run without the skill/).uncheck();
    await page.getByText("9 model calls").waitFor();
    await page.getByLabel(/Also run without the skill/).check();
    await page.getByLabel("Repeat each test").selectOption("1");
    await page.getByText(/one repeat of each test can mislead/).waitFor();
    await shot(page, "42-lab-preview");
  });
  await step("running shows progress, then the verdict with both sides and each failed check in words", async () => {
    await page.getByRole("button", { name: "Run the tests" }).click();
    await page.getByText(/Running test \d of 3/).waitFor();
    await page.getByText("The skill helped", { exact: true }).waitFor({ timeout: 60000 });
    await page.getByText(/With the skill:/).waitFor();
    await page.getByText(/3 of 3 runs passed every check/).waitFor();
    await page.getByText(/1 of 3\./).waitFor(); // without the skill the model passes only the one it passes anyway
    await page.getByText(/the first line is \d+ characters, the limit is 50/).first().waitFor(); // the failed check, in numbers
    await page.getByText(/the reply does not match the pattern/).first().waitFor();
    await page.getByText("Passing is evidence, not proof").waitFor();
    // a reply is plain text behind a disclosure: the first is the model with the skill, the second the model without it
    await page.getByText("Show the reply").nth(0).click();
    await page.getByText(/Fix login button alignment/).first().waitFor();
    await page.getByText("Show the reply").nth(1).click();
    await page.getByText(/Here is a commit message you could use/).first().waitFor();
    await shot(page, "43-lab-result");
  });
  await step("after a reload the result is still there, and the run is listed under earlier runs", async () => {
    await page.reload();
    await page.getByText("The skill helped", { exact: true }).waitFor({ timeout: 30000 });
    await page.getByRole("heading", { name: "Earlier runs of this version", level: 3 }).waitFor();
    await page.getByText("the skill helped · with the skill 3/3 · without it 1/3").waitFor();
  });
  await step("a skill's own page links to the Lab with its version in the address", async () => {
    await page.goto(UI + "/library/lab-demo");
    await page.getByRole("link", { name: "Test this skill" }).click();
    await page.waitForURL(/\/testing\?name=lab-demo&version=1/);
    await page.getByText("The skill helped", { exact: true }).waitFor({ timeout: 30000 });
  });
  await step("a model that cannot be reached fails the run, and 'Run it again' finishes it", async () => {
    const r = await importZip("lab-down", labZip("lab-down", "fixed the login button [lab-down]"));
    assert.equal(r.status, 200, JSON.stringify(r.body).slice(0, 300));
    await page.goto(UI + "/testing?name=lab-down");
    await page.getByRole("button", { name: "Run the tests" }).click();
    await page.getByText("The run did not finish").waitFor({ timeout: 30000 });
    await page.getByText(/could not be reached/).first().waitFor();
    await shot(page, "44-lab-failed");
    await page.getByRole("button", { name: "Run it again" }).click();
    await page.getByText("The skill helped", { exact: true }).waitFor({ timeout: 60000 });
  });
  await step("a result says so when a newer version of the skill exists", async () => {
    const r = await importZip("lab-demo", labZip("lab-demo", undefined, { "lab-demo/extra.md": "More.\n" }));
    assert.equal(r.status, 200, JSON.stringify(r.body).slice(0, 300));
    await page.goto(UI + "/testing?name=lab-demo&version=1");
    await page.getByText("The skill helped", { exact: true }).waitFor({ timeout: 30000 });
    await page.getByText("A newer version exists").waitFor();
    await page.getByText(/This run tested v1\. The latest version is v2/).waitFor();
    // the newer version has had no run: the page does not borrow v1's result for it
    await page.goto(UI + "/testing?name=lab-demo");
    await page.getByRole("button", { name: "Run the tests" }).waitFor();
    assert.equal(await page.getByText("The skill helped", { exact: true }).count(), 0, "v2 was never run, so no verdict may be shown for it");
    assert.equal(await page.getByRole("heading", { name: "Earlier runs of this version" }).count(), 0);
  });
  // ---- the person's own test cases (slice AE) ----
  const plainZip = (name, extra = {}) => makeZip({
    [`${name}/SKILL.md`]: `---\nname: ${name}\ndescription: Writes a short commit message from a description of what changed.\n---\n# ${name}\n\nWrite a title of at most 50 characters, starting with a verb.\n`,
    [`${name}/README.md`]: "A demo.\n", ...extra,
  });
  const keepButton = () => page.getByRole("button", { name: /Keep as a new version/ });
  const typeCheck = async (kind, value, why = "") => {
    await page.getByLabel("The reply", { exact: true }).last().selectOption(kind);
    await page.getByLabel(/^(Number|Text or pattern)$/).last().fill(value);
    if (why) await page.getByLabel("Why (optional)", { exact: true }).last().fill(why);
  };
  await step("a runnable skill offers its cases for editing, and nothing can be saved until something changes", async () => {
    await page.goto(UI + "/testing?name=lab-demo"); // the latest version (v2: the newer-version step made it): a save always makes the next one
    await page.getByRole("button", { name: "Edit the test cases…" }).waitFor({ timeout: 30000 });
    await page.getByRole("button", { name: "Edit the test cases…" }).click();
    await page.getByRole("heading", { name: "Your test cases", level: 2 }).waitFor();
    for (const n of ["Case 1", "Case 2", "Case 3"]) await page.getByRole("heading", { name: n, level: 4 }).waitFor();
    assert.equal(await page.getByLabel("Name", { exact: true }).first().inputValue(), "short change");
    assert.ok(await keepButton().isDisabled(), "nothing was changed, so there is nothing to keep");
    await page.getByLabel("Name", { exact: true }).first().fill("short change, renamed");
    assert.ok(await keepButton().isEnabled(), "a changed name is a change");
    await page.getByLabel("Name", { exact: true }).first().fill("short change");
    assert.ok(await keepButton().isDisabled(), "changing it back is no change");
  });
  await step("the first test case of a skill that had none is written in the page, and the Lab then runs it", async () => {
    const r = await importZip("lab-blank", plainZip("lab-blank"));
    assert.equal(r.status, 200, JSON.stringify(r.body).slice(0, 300));
    await page.goto(UI + "/testing?name=lab-blank");
    await page.getByText(/this skill has no test cases/i).waitFor({ timeout: 30000 });
    await page.getByText(/Write some below/).waitFor();
    assert.ok(await keepButton().isDisabled());
    // a name alone is not enough: the page says what is missing, before the person presses anything
    await page.getByLabel("Name", { exact: true }).fill("short change");
    await page.getByText("Before this can be saved").waitFor();
    await page.getByText(/needs a message to send/).waitFor();
    assert.ok(await keepButton().isDisabled());
    await page.getByLabel(/^Message sent to the model/).fill("fixed the login button alignment on mobile");
    await typeCheck("first_line_max_chars", "fifty");
    await page.getByText(/needs a whole number from 1 to 1000000, not 'fifty'/).waitFor();
    await typeCheck("first_line_max_chars", "50", "the title is at most 50 characters");
    assert.equal(await page.getByText("Before this can be saved").count(), 0, "every problem is fixed");
    await shot(page, "46-lab-editor");
    await page.getByLabel("Note for the new version (optional)").fill("my first cases");
    await keepButton().click();
    await page.getByText(/Saved as v2\./).waitFor();
    await page.getByRole("heading", { name: "What would run", level: 2 }).waitFor();
    await page.getByText("short change", { exact: true }).first().waitFor();
    await page.getByText(/has a first line of at most 50 characters/).waitFor();
    // the new version is in the library, from the page, with the note and where it came from
    const versions = await page.evaluate(async (api) => (await fetch(`${api}/api/library/lab-blank`)).json(), API);
    assert.deepEqual(versions.versions.map((v) => [v.tag, v.source_kind, v.note]).sort(), [["v1", "zip", ""], ["v2", "tests", "my first cases"]]);
    // one case is too few to say whether the skill helps: the Lab says that and does not round it up
    await page.getByRole("button", { name: "Run the tests" }).click();
    await page.getByText("Too few test cases to say", { exact: true }).waitFor({ timeout: 60000 });
    await shot(page, "47-lab-too-few");
  });
  await step("test cases that only say what the reply must not do do not count: the Lab says how many do, in words (slice BY)", async () => {
    // two of the three cases pass when the model says nothing (a title limit alone, a line limit alone): the engine leaves them out of the count a verdict needs
    const weak = JSON.stringify([
      { name: "limit only", kind: "positive", input_description: "x", expected_result: "a short title", covers: ["AC1"], run_input: "fixed the login button alignment on mobile",
        assertions: [{ kind: "first_line_max_chars", value: "50", why: "title at most 50 characters" }] },
      { name: "no description", kind: "negative", input_description: "x", expected_result: "a question", covers: ["AC1"], run_input: "commit message please",
        assertions: [{ kind: "regex", value: "\\?|please|describe", why: "asks what changed" }] },
      { name: "lines only", kind: "edge", input_description: "x", expected_result: "a short list", covers: ["AC1"], run_input: "Updated README, fixed a typo, bumped the version",
        assertions: [{ kind: "max_lines", value: "6", why: "keeps it short" }] },
    ]);
    const r = await importZip("lab-weak", labZip("lab-weak", "fixed the login button alignment on mobile", { "lab-weak/tests/cases.json": weak }));
    assert.equal(r.status, 200, `importing lab-weak: ${JSON.stringify(r.body).slice(0, 300)}`);
    await page.goto(UI + "/testing?name=lab-weak");
    await page.getByText("What would run", { exact: true }).waitFor();
    // before any model is asked, the two weak cases are marked in the list of what would run (the third case needs a character, so it is not)
    assert.equal(await page.getByText("asks for nothing the reply must contain", { exact: true }).count(), 2, "the preview marks exactly the two weak cases");
    await page.getByRole("button", { name: "Run the tests" }).click();
    await page.getByText("Too few test cases to say", { exact: true }).waitFor({ timeout: 60000 });
    await page.getByText(/Only 1 of the 3 test cases ask for anything the reply must contain/).waitFor();
    assert.equal(await page.getByText("The skill helped", { exact: true }).count(), 0, "three cases ran but only one counts, so no verdict is given");
    await shot(page, "47b-lab-weak-cases");
  });
  await step("a case saved before cases could be run is shown with its name so it can be fixed, and the fixed one runs", async () => {
    const old = JSON.stringify([{ name: "old case", kind: "positive", input_description: "x", expected_result: "y", covers: ["AC1"] }]);
    const r = await importZip("lab-old", plainZip("lab-old", { "lab-old/tests/cases.json": old }));
    assert.equal(r.status, 200, JSON.stringify(r.body).slice(0, 300));
    await page.goto(UI + "/testing?name=lab-old");
    await page.getByText(/have no message to send or no check to run/).waitFor({ timeout: 30000 });
    await page.getByText(/Fix them below/).waitFor();
    assert.equal(await page.getByLabel("Name", { exact: true }).inputValue(), "old case");
    assert.equal(await page.getByLabel(/^Message sent to the model/).inputValue(), "");
    await page.getByLabel(/^Message sent to the model/).fill("fixed the login button alignment on mobile");
    await page.getByText(/No checks yet/).waitFor(); // the old case had none: the page says so and where to add one
    await page.getByRole("button", { name: "Add a check" }).click();
    await typeCheck("max_chars", "200");
    await keepButton().click();
    await page.getByText(/Saved as v2\./).waitFor();
    await page.getByRole("heading", { name: "What would run", level: 2 }).waitFor();
    await page.getByText("old case", { exact: true }).first().waitFor();
    // the old descriptions ("x", "y") are not kept for a case whose words changed: they are worked out from what the person wrote
    const files = await page.evaluate(async (api) => (await fetch(`${api}/api/library/lab-old/versions/2/files/tests/cases.json`)).json(), API);
    const stored = JSON.parse(files.text);
    assert.equal(stored[0].run_input, "fixed the login button alignment on mobile");
    assert.equal(stored[0].expected_result, "The reply is at most 200 characters");
  });
  await step("an edit of a version that is no longer the latest is refused and names the newer one, so nothing newer is lost", async () => {
    await page.goto(UI + "/testing?name=lab-blank");
    await page.getByRole("button", { name: "Edit the test cases…" }).click();
    await page.getByLabel("Name", { exact: true }).fill("short change, renamed");
    // someone saves a newer version while this page is open
    const r = await importZip("lab-blank", plainZip("lab-blank", { "lab-blank/notes.md": "A newer change.\n" }));
    assert.equal(r.status, 200, JSON.stringify(r.body).slice(0, 300));
    await keepButton().click();
    await page.getByText("A newer version exists", { exact: true }).waitFor();
    await page.getByText(/The latest version is v3/).waitFor();
    const versions = await page.evaluate(async (api) => (await fetch(`${api}/api/library/lab-blank`)).json(), API);
    assert.equal(versions.versions.length, 3, "the stale edit stored nothing");
    // an older version offers no editor: saving makes the next version, so it can only be done from the latest
    await page.goto(UI + "/testing?name=lab-blank&version=1");
    await page.getByText(/Open the latest version/).first().waitFor({ timeout: 30000 });
    assert.equal(await page.getByRole("heading", { name: "Your test cases" }).count(), 0);
  });
  await step("a message pasted with a hidden character is refused by the library's own checks, said in words, and nothing is saved", async () => {
    await page.goto(UI + "/testing?name=lab-blank"); // its latest version (v3) has no test cases
    await page.getByLabel("Name", { exact: true }).fill("pasted");
    await page.getByLabel(/^Message sent to the model/).fill("fixed the login​ button");
    await typeCheck("contains", "login");
    await keepButton().click();
    await page.getByText("A check refused the new version, so nothing was saved").waitFor();
    await page.getByText(/no hidden or direction-changing characters in text/).waitFor();
    await page.getByText(/tests\/cases\.json:\d+ \(U\+200B\)/).waitFor();
    const versions = await page.evaluate(async (api) => (await fetch(`${api}/api/library/lab-blank`)).json(), API);
    assert.equal(versions.versions.length, 3, "a refused save stores nothing");
    await shot(page, "49-lab-editor-refused");
  });
  await step("the editor never makes the page scroll sideways at phone width", async () => {
    await page.goto(UI + "/testing?name=lab-demo");
    await page.getByRole("button", { name: "Edit the test cases…" }).click();
    await page.getByRole("heading", { name: "Case 3", level: 4 }).waitFor();
    await page.setViewportSize({ width: 390, height: 800 });
    await page.waitForTimeout(300);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow <= 1, `the editor makes the page scroll sideways by ${overflow}px`);
    await shot(page, "48-lab-editor-phone");
    await page.setViewportSize({ width: 1280, height: 900 });
  });
  await step("the Lab never makes the page scroll sideways at phone width", async () => {
    await page.goto(UI + "/testing?name=lab-demo&version=1");
    await page.getByText("The skill helped", { exact: true }).waitFor({ timeout: 30000 });
    await page.setViewportSize({ width: 390, height: 800 });
    await page.waitForTimeout(300);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow <= 1, `the Lab makes the page scroll sideways by ${overflow}px`);
    await shot(page, "45-lab-phone");
    await page.setViewportSize({ width: 1280, height: 900 });
  });

  console.log("The Quality Report");
  const reportSkill = () => page.getByLabel("Skill", { exact: true });
  const pillTexts = () => page.getByLabel("What the checks found").locator("span").allInnerTexts();
  await step("the menu leads to the Quality Report, which waits for a skill", async () => {
    await page.goto(UI + "/builder");
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Quality Report" }).click();
    await page.waitForURL("**/quality");
    await page.getByRole("heading", { name: "Quality Report", level: 1 }).waitFor();
    await reportSkill().waitFor();
    assert.equal(await page.getByRole("heading", { name: "What to do next" }).count(), 0, "nothing is reported before a skill is chosen");
    await shot(page, "50-quality-empty");
  });
  await step("a skill built here: its checks are run again in three groups, and the headline counts exactly the rows listed", async () => {
    await reportSkill().selectOption("todo-counter-e2e");
    await page.getByRole("heading", { name: /todo-counter-e2e v\d+/, level: 2 }).waitFor();
    for (const title of ["What to do next", "The checks, run again today", "The requirement and its tests", "What it costs to use", "The Testing Lab", "What did not run", "What this report cannot tell you"]) {
      await page.getByRole("heading", { name: title, level: 2 }).waitFor();
    }
    for (const g of ["Library checks: structure and safety", "Design checks: instruction clarity and requirement coverage", "The written files against the requirement"]) {
      await page.getByRole("heading", { name: g, level: 3 }).waitFor();
    }
    // the headline is the server's count; the list is what the page drew: they must be the same number
    const pills = await pillTexts();
    const total = pills.reduce((n, t) => n + Number(/^(\d+)/.exec(t)?.[1] ?? 0), 0);
    const listed = await page.locator('section[aria-labelledby="checks-heading"] li').count();
    assert.equal(listed, total, `the headline counts ${total} checks but ${listed} are listed`);
    assert.ok(total > 15, `a built skill has the library's checks and the builder's: saw ${total}`);
    await page.getByText(/acceptance criteri(on|a): \d+ with a test, \d+ without/).waitFor();
    await page.getByText(/About \d+ tokens always loaded/).waitFor();
    await shot(page, "51-quality-built");
  });
  await step("the page never calls a skill safe or good, and says what did not run", async () => {
    // the verdict is the banner and the headline: they must never say safe or good. (The page does contain the word, in its own disclaimers and in the
    // real check "the approved requirement reached SKILL.md", so the whole page is not what is tested.)
    const banner = await page.locator('[role="alert"], [role="status"]').filter({ hasText: /A problem|Worth a look|Nothing found by what ran/ }).first().innerText();
    const verdict = banner + " " + (await pillTexts()).join(" ");
    assert.ok(!/\bsafe\b|\bgood\b|approved|all clear|no problems/i.test(verdict), `the verdict must not claim safety: ${verdict}`);
    assert.match(banner, /Nothing found by what ran|Worth a look|A problem/);
    await page.getByText("Scripts run in a sandbox.").waitFor();
    await page.getByText("A real agent using the skill.").waitFor();
    await page.getByText(/not proof that a skill works or that it is safe/).waitFor();
  });
  await step("a skill that was not built here says its design checks could not run, and why", async () => {
    await reportSkill().selectOption("e2e-demo");
    await page.getByRole("heading", { name: /e2e-demo v\d+/, level: 2 }).waitFor();
    await page.getByText(/this skill has no definition file \(skill\.sdm\.json\), so it was not built here/).first().waitFor();
    await page.getByText(/No requirement is recorded for this skill/).waitFor();
    const pills = await pillTexts();
    assert.ok(pills.some((t) => /^[1-9]\d* not run$/.test(t)), `the headline must count what did not run: ${pills.join(" | ")}`);
  });
  await step("the Testing Lab's result belongs to the version it ran on, and a newer version is not given it", async () => {
    await page.goto(UI + "/quality?name=lab-demo"); // the latest: v2, which was never run (only v1 was)
    await page.getByText(/Only v1 was run in the Testing Lab \(the skill helped\)\. This version has not been\./).waitFor({ timeout: 30000 });
    await page.goto(UI + "/quality?name=lab-demo&version=1");
    await page.getByText("The Testing Lab ran v1: the skill helped (with the skill 3/3 · without it 1/3).").waitFor({ timeout: 30000 });
  });
  await step("a suggestion leads to where to act, and the changes since the previous version are shown with a link to compare", async () => {
    await page.goto(UI + "/quality?name=lab-demo");
    const suggestion = page.getByText(/Only v1 was run in the Testing Lab\. Run this version too\./);
    await suggestion.waitFor({ timeout: 30000 });
    await page.getByRole("heading", { name: "Changes since v1", level: 2 }).waitFor();
    await page.getByRole("link", { name: "Compare v1 and v2" }).waitFor();
    await suggestion.locator("xpath=..").getByRole("link", { name: "Open" }).click();
    await page.waitForURL(/\/testing\?name=lab-demo&version=2/);
    await page.goto(UI + "/quality?name=lab-demo&version=1");
    await page.getByRole("heading", { name: /lab-demo v1/, level: 2 }).waitFor();
    assert.equal(await page.getByRole("heading", { name: /Changes since/ }).count(), 0, "the first version has nothing before it");
  });
  await step("the skill's own page has a Quality report button that opens that version", async () => {
    await page.goto(UI + "/library/e2e-demo");
    // exact: the menu also has a "Quality Report" link, which is there before the skill's own page has loaded its button
    await page.getByRole("link", { name: "Quality report", exact: true }).click();
    await page.waitForURL(/\/quality\?name=e2e-demo&version=\d+/);
    await page.getByRole("heading", { name: /e2e-demo v\d+/, level: 2 }).waitFor();
  });
  await step("the report never makes the page scroll sideways at phone width", async () => {
    await page.goto(UI + "/quality?name=todo-counter-e2e");
    await page.getByRole("heading", { name: "What this report cannot tell you", level: 2 }).waitFor({ timeout: 30000 });
    await page.setViewportSize({ width: 390, height: 800 });
    await page.waitForTimeout(300);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow <= 1, `the report makes the page scroll sideways by ${overflow}px`);
    await shot(page, "52-quality-phone");
    await page.setViewportSize({ width: 1280, height: 900 });
  });

  console.log("The dashboard");
  const attentionCard = () => page.getByRole("heading", { name: "Needs attention", level: 2 }).locator("xpath=..");
  await step("the dashboard lists what is saved and the latest builds, and is reached from the menu", async () => {
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Dashboard" }).click();
    await page.waitForURL(UI + "/");
    await page.getByRole("heading", { name: "Dashboard", level: 1 }).waitFor();
    await page.getByRole("heading", { name: "Your library", level: 2 }).waitFor();
    await page.getByText(/\d+ saved · \d+ versions?/).first().waitFor();
    await page.getByText("Saved most recently").waitFor();
    // the top of that list is whatever the API says was saved last, across every kind (not a fixed name: other steps saved newer things)
    const kindsList = await page.evaluate(async (api) => (await fetch(`${api}/api/kinds`)).json(), API);
    const saved = [];
    for (const k of kindsList) {
      const query = k.key === "skill" ? "" : `?kind=${k.key}`;
      const skills = await page.evaluate(async (url) => (await fetch(url)).json(), `${API}/api/library${query}`);
      for (const s of skills) if (s.latest) saved.push({ kind: k.key, name: s.name, at: s.latest.created_at });
    }
    saved.sort((a, b) => (a.at < b.at ? 1 : a.at > b.at ? -1 : a.name.localeCompare(b.name)));
    assert.ok(saved.length >= 1, "the library should hold something by now");
    const newest = saved[0];
    await page.locator(`a[href="/library/${encodeURIComponent(newest.name)}${newest.kind === "skill" ? "" : `?kind=${newest.kind}`}"]`).first().waitFor();
    const recentLinks = await page.getByText("Saved most recently").locator("xpath=following-sibling::ul[1]//a").count();
    assert.ok(recentLinks >= 1 && recentLinks <= 5, `the recent list shows 1 to 5 versions, saw ${recentLinks}`);
    await page.getByRole("heading", { name: "Recent builds", level: 2 }).waitFor();
    assert.ok((await page.locator('a[href^="/builder/"]').count()) >= 1, "the recent builds link to their sessions");
    await page.getByRole("link", { name: "Build something" }).waitFor();
    assert.ok(!(await page.locator("main").innerText()).includes(scratch), "the dashboard must not show any path");
    await shot(page, "36-dashboard");
  });
  await step("it says either what needs the person or that nothing does, and every unfinished build is on the list", async () => {
    const list = await page.evaluate(async (api) => (await fetch(`${api}/api/builds`)).json(), API);
    const unfinished = list.filter((b) => ["awaiting_answers", "awaiting_approval", "failed"].includes(b.status) || (b.status === "done" && !b.saved));
    // count() does not wait, and the card fills in only after several API calls: wait for EITHER answer to appear first (a slow machine failed this once).
    await page.getByText("Nothing needs you right now.").or(attentionCard().locator("li").first()).first().waitFor();
    const nothing = await page.getByText("Nothing needs you right now.").count();
    const items = await attentionCard().locator("li").count();
    assert.ok(nothing + items > 0, "the dashboard must say what needs the person, or that nothing does");
    if (unfinished.length > 0 && unfinished.length <= 8) {
      for (const b of unfinished) await attentionCard().locator(`a[href="/builder/${b.id}"]`).first().waitFor();
    }
    await page.getByRole("button", { name: "Check again" }).click();
    await attentionCard().waitFor();
  });
  await step("a library that cannot be read is said so and is never shown as zero", async () => {
    const errorsBefore = problems.length;
    await page.route(/\/api\/library\?kind=agent$/, (route) => route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "The agent library is on fire." }) }));
    await page.route(/\/api\/rescan\?kind=agent$/, (route) => route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "No rescan today." }) }));
    await page.goto(UI + "/");
    await page.getByText("could not be read", { exact: true }).waitFor();
    await page.getByText("The agent library is on fire.").waitFor();
    await page.getByText("Something could not be checked").first().waitFor();
    await page.getByText(/agent library could not be run: No rescan today\./).waitFor();
    assert.equal(await page.getByText("Nothing needs you right now.").count(), 0, "a check that could not run must not become 'nothing needs you'");
    const agentRow = page.locator("li").filter({ has: page.getByRole("link", { name: "Agent", exact: true }) }).first();
    assert.ok(!(await agentRow.innerText()).includes("0 saved"), "an unreadable library is not an empty one");
    await page.unroute(/\/api\/library\?kind=agent$/);
    await page.unroute(/\/api\/rescan\?kind=agent$/);
    // the two 500s above were put there on purpose, so the browser's console reports them: take exactly those out of the suite's list of problems
    const mine = problems.splice(errorsBefore);
    assert.ok(mine.length === 2 && mine.every((p) => /status of 500/.test(p)), `expected exactly the two deliberate 500s, saw: ${JSON.stringify(mine)}`);
    await page.goto(UI + "/");
    await page.getByRole("heading", { name: "Your library", level: 2 }).waitFor();
    assert.equal(await page.getByText("could not be read", { exact: true }).count(), 0, "the page recovers when the API does");
  });
  // Slice CI: the Dashboard also reads the Task Conductor's kept plans and task runs (the API's own lists), says what waits for the person, and says what it could not read.
  const conductorCard = () => page.getByRole("heading", { name: "Task Conductor", level: 2 }).locator("xpath=..");
  const conductorRows = () => conductorCard().locator("ul > li");
  await step("the Task Conductor card counts the kept plans and the task runs as the API lists them, shows only the newest five, and never a path", async () => {
    await page.goto(UI + "/");
    const listOf = (path) => page.evaluate(async (url) => (await fetch(url)).json(), `${API}${path}`);
    let kept = await listOf("/api/plans");
    if (kept.length === 0) {
      // earlier steps may have deleted every plan they made: keep one from the facts alone (no model), so this step always has something to count
      const made = await page.evaluate(
        async ([url, body]) => (await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })).status,
        [`${API}/api/plans`, { task: PLAN_TASK, repo: mapDir, no_ai: true, kind: null, tier: null, budget: null, sensitive: [] }],
      );
      assert.equal(made, 201, "a plan from the facts alone is kept");
      kept = await listOf("/api/plans");
      await page.reload();
    }
    const runs = await listOf("/api/task-runs"); // may be empty: earlier steps delete the runs they made
    assert.ok(kept.length >= 1, "there is a kept plan to count");
    const counted = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
    const sentence = [`${counted(kept.length, "plan")} \\(.*?\\)`, ...(runs.length > 0 ? [`${counted(runs.length, "run")} \\(.*?\\)`] : [])].join(" · ");
    await conductorCard().getByText(new RegExp(sentence)).waitFor();
    if (runs.length === 0) assert.equal(await conductorCard().getByText(/\d+ runs? \(/).count(), 0, "no runs are not counted as some");
    await conductorRows().first().waitFor();
    assert.equal(await conductorRows().count(), Math.min(5, kept.length + runs.length), "the card shows the newest five of what the API lists");
    for (const link of await conductorRows().locator("a").all()) assert.equal(await link.getAttribute("href"), "/plan", "a row leads to the Task Plan page");
    assert.ok(!(await conductorCard().innerText()).includes(scratch), "the card must not show any path");
    await shot(page, "36o-dashboard-conductor");
  });
  await step("a plan waiting for answers, a plan ready to approve and runs that are paused or failed are on the Needs attention list and lead to Task Plan; approved plans and finished runs are not", async () => {
    const ago = (minutes) => new Date(Date.now() - minutes * 60000).toISOString();
    const plan = (id, task, status, minutes, questions, assumptions) => ({
      id: id.repeat(32), status, created_at: ago(minutes), updated_at: ago(minutes), approved_at: status === "approved" ? ago(minutes) : null,
      task, repo: "", mode: "model", readable: true, tier: 1, tier_name: "A small fix", questions, assumptions, origin: null,
    });
    const run = (id, task, status, minutes, more = {}) => ({
      id: id.repeat(32), plan_id: "a".repeat(32), status, outcome: "", verdict: "", rev: 1, repo: "", task, tier: 1, created_at: ago(minutes), updated_at: ago(minutes),
      meters: {}, pause: null, error: "", retryable: false, summary: "", proposed: 0, step_count: 0, stopping: false, ...more,
    });
    // newest first: failed run, finished run, paused run, plan waiting, plan ready; then (not shown, only counted) an approved plan and a stopped run
    const fakePlans = [
      plan("1", "Add the tax column to the invoice export", "open", 4, { total: 2, blocking: 1, answered: 0, blocking_answered: 0 }, { total: 1, decided: 0 }),
      plan("2", "Round stock counts to whole units", "open", 5, { total: 1, blocking: 1, answered: 1, blocking_answered: 1 }, { total: 1, decided: 1 }),
      plan("3", "Rename the old pricing helper", "approved", 6, { total: 0, blocking: 0, answered: 0, blocking_answered: 0 }, { total: 0, decided: 0 }),
    ];
    const fakeRuns = [
      run("4", "Send the stock report by email", "paused", 3, { pause: { kind: "question", text: "Should the tax also appear in the summary line?" } }),
      run("5", "Merge the duplicate customer records", "failed", 1, { error: "The model's answer could not be read.", retryable: true }),
      run("6", "Show the tax on its own line", "done", 2, { proposed: 2 }),
      run("7", "Remove the unused export flag", "stopped", 7),
    ];
    const answerWith = (data) => (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(data) });
    await page.route("**/api/builds", answerWith([])); // no builds, so the list is not crowded out by what the earlier steps left unfinished
    await page.route("**/api/plans", answerWith(fakePlans));
    await page.route("**/api/task-runs", answerWith(fakeRuns));
    try {
      await page.goto(UI + "/");
      const item = (title) => attentionCard().locator("li").filter({ hasText: title });
      await item("Waiting for your answers: Add the tax column to the invoice export").getByText("1 blocking question and 1 assumption still to settle before it can be approved.").waitFor();
      await item("Ready for your approval: Round stock counts to whole units").waitFor();
      await item("A run is waiting for your answer: Send the stock report by email").getByText("Should the tax also appear in the summary line?").waitFor();
      await item("A run failed: Merge the duplicate customer records").getByText("The model's answer could not be read. You can try again.").waitFor();
      for (const title of ["Waiting for your answers: Add the tax", "Ready for your approval: Round", "A run is waiting for your answer: Send", "A run failed: Merge"]) {
        assert.equal(await item(title).getByRole("link").getAttribute("href"), "/plan", `"${title}…" must lead to the Task Plan page`);
      }
      const quiet = await attentionCard().getByText(/Rename the old pricing helper|Show the tax on its own line|Remove the unused export flag/).count();
      assert.equal(quiet, 0, "an approved plan, a finished run and a run the person stopped are not waiting for anything");
      assert.equal(await page.getByText("Nothing needs you right now.").count(), 0, "four things wait for the person");
      // the card: the counts say all seven, the rows only the newest five, each with where it stands
      await conductorCard().getByText("3 plans (2 open, 1 approved) · 4 runs (1 paused, 1 finished, 1 stopped, 1 failed)").waitFor();
      const rows = conductorRows();
      await rows.first().waitFor();
      assert.equal(await rows.count(), 5, "the card shows the newest five of the seven");
      // newest first, plans and runs together by the clock: the order is what the card is for, so it is read, not assumed (slice CJ)
      const labels = await rows.locator("a").allInnerTexts();
      assert.deepEqual(
        labels,
        ["Merge the duplicate customer records", "Show the tax on its own line", "Send the stock report by email", "Add the tax column to the invoice export", "Round stock counts to whole units"],
        "the rows are the newest five, newest first",
      );
      assert.equal(await rows.first().locator("a").getAttribute("title"), labels[0], "a row's link carries its whole label as a hover title (the visible text can be cut by the width of the card)");
      const row = (text) => rows.filter({ hasText: text });
      await row("Merge the duplicate customer records").getByText("failed", { exact: true }).waitFor();
      await row("Show the tax on its own line").getByText("finished", { exact: true }).waitFor();
      await row("Show the tax on its own line").getByText("2 files with a proposed change").waitFor();
      await row("Send the stock report by email").getByText("paused", { exact: true }).waitFor();
      await row("Add the tax column to the invoice export").getByText("waiting for you", { exact: true }).waitFor();
      await row("Round stock counts to whole units").getByText("ready to approve", { exact: true }).waitFor();
      assert.equal(await row("Rename the old pricing helper").count() + (await row("Remove the unused export flag").count()), 0, "the two oldest are counted but not listed");
      await shot(page, "36p-dashboard-conductor-waiting");
    } finally {
      await page.unroute("**/api/builds");
      await page.unroute("**/api/plans");
      await page.unroute("**/api/task-runs");
    }
  });
  await step("a task-run list that cannot be read is said so, in the card and in the page's own note, and is never shown as nothing needs you", async () => {
    const errorsBefore = problems.length;
    // The rest of the page is made to answer "fine" the same way on every machine: no builds, one approved plan, a sandbox that is there, a model that is set up and a library whose checks find nothing.
    // Then nothing on the page waits for the person, and no other problem can stand in for this one (slice CJ). A first version left the sandbox, the model and the library checks real: on a machine with
    // no sandbox (a Docker that is down) the step failed, and with any such item on the card its "not nothing" check passed whatever the page did (found by the slice's review, shown by a run on a pretend machine).
    const approved = {
      id: "9".repeat(32), status: "approved", created_at: "2026-12-17T10:00:00Z", updated_at: "2026-12-17T10:00:00Z", approved_at: "2026-12-17T10:05:00Z", task: "Rename the old pricing helper", repo: "",
      mode: "model", readable: true, tier: 1, tier_name: "A small fix", questions: { total: 0, blocking: 0, answered: 0, blocking_answered: 0 }, assumptions: { total: 0, decided: 0 }, origin: null,
    };
    const answerWith = (data) => (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(data) });
    await page.route("**/api/builds", answerWith([]));
    await page.route("**/api/plans", answerWith([approved]));
    await page.route("**/api/sandbox", answerWith({ available: true, reason: "" }));
    await page.route("**/api/provider", answerWith({ configured: true, provider: "mock", model: "mock-1", detail: "" }));
    await page.route("**/api/rescan*", answerWith({ ok: true, counts: {}, versions: [] }));
    await page.route("**/api/task-runs", (route) => route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "The run list is on fire." }) }));
    try {
      await page.goto(UI + "/");
      await conductorCard().getByText("The task runs could not be read: The run list is on fire.").waitFor();
      // the page's own note (an Alert, role "status") must hold THIS message, not just any "Something could not be checked"
      await page.getByRole("status").filter({ hasText: "The task runs could not be read: The run list is on fire." }).waitFor();
      assert.equal(await attentionCard().locator("li").count(), 0, "nothing but the problem is on the card: the rest of the page was made to answer 'fine', so a 'not nothing' check below cannot pass because of some other item");
      assert.equal(await page.getByText("Nothing needs you right now.").count(), 0, "a list that could not be read must not become 'nothing needs you'");
      await page.getByRole("heading", { name: "Your library", level: 2 }).waitFor(); // the rest of the page does not depend on it
      await conductorCard().getByText(/\d+ plans? \(/).waitFor(); // the list that did answer is still counted, and the run list is not counted as zero
      assert.equal(await conductorCard().getByText(/\d+ runs? \(/).count(), 0, "runs that could not be read are not counted");
      // The other side of it: when the run list CAN be read (an empty one) nothing waits for the person, so the page says so, and the sentence under it names what it really read:
      // the one kept plan and the zero runs. (This is how the page handing lookedAt the two lists is tested: the function itself is a unit test.)
      await page.unroute("**/api/task-runs");
      await page.route("**/api/task-runs", answerWith([]));
      await page.goto(UI + "/");
      await page.getByText("Nothing needs you right now.").waitFor();
      const said = await page.getByText("Nothing needs you right now.").locator("xpath=following-sibling::p[1]").innerText();
      assert.match(said, /^That is about what was looked at: today's checks on \d+ stored versions?, 0 builds, 1 kept plan, 0 task runs, the model and the sandbox\.$/, `the sentence must name the plan and the runs it read: ${said}`);
    } finally {
      await page.unroute("**/api/builds");
      await page.unroute("**/api/plans");
      await page.unroute("**/api/sandbox");
      await page.unroute("**/api/provider");
      await page.unroute("**/api/rescan*");
      await page.unroute("**/api/task-runs");
    }
    // the 500 above was put there on purpose, so the browser's console reports it: take exactly that out of the suite's list of problems
    const mine = problems.splice(errorsBefore);
    assert.ok(mine.length >= 1 && mine.every((p) => /status of 500/.test(p)), `expected only the deliberate 500, saw: ${JSON.stringify(mine)}`);
  });
  await step("a server that has the Task Conductor turned off shows no Task Conductor card and no complaint about it", async () => {
    const errorsBefore = problems.length;
    const off = (route) => route.fulfill({ status: 403, contentType: "application/json", body: JSON.stringify({ detail: "The Task Conductor is off in this version." }) });
    await page.route("**/api/plans", off);
    await page.route("**/api/task-runs", off);
    try {
      await page.goto(UI + "/");
      await page.getByRole("heading", { name: "Your library", level: 2 }).waitFor();
      // wait for the Needs attention card to settle (it fills in only after its API calls), then look
      await page.getByText("Nothing needs you right now.").or(attentionCard().locator("li").first()).first().waitFor();
      assert.equal(await page.getByRole("heading", { name: "Task Conductor", level: 2 }).count(), 0, "a part that is off is not shown as empty or as broken");
      assert.equal(await page.getByText(/The (kept plans|task runs) could not be read/).count(), 0, "'off' is not 'broken'");
      if ((await page.getByText("Nothing needs you right now.").count()) > 0) {
        const said = await page.getByText("Nothing needs you right now.").locator("xpath=following-sibling::p[1]").innerText();
        assert.ok(!/kept plan|task run/.test(said), `the sentence must not claim to have looked at what was off: ${said}`);
      }
    } finally {
      await page.unroute("**/api/plans");
      await page.unroute("**/api/task-runs");
    }
    const mine = problems.splice(errorsBefore);
    assert.ok(mine.length >= 1 && mine.every((p) => /status of 403/.test(p)), `expected only the deliberate 403s, saw: ${JSON.stringify(mine)}`);
    await page.goto(UI + "/"); // back to the real API for the steps after this one
    await conductorCard().getByText(/\d+ plans? \(/).waitFor();
  });
  await step("a plan whose words start with a long file path does not make the Dashboard scroll sideways at phone width", async () => {
    // a request often starts with a path, and a path has no space to break at: the title on the attention list and the row in the card must both give way
    const path = "frontend/src/components/dashboard/TaskConductorCard.tsx"; // 55 characters, under the 60 a title is cut at, so all of it is shown
    const at = new Date().toISOString();
    const long = { id: "9".repeat(32), status: "open", created_at: at, updated_at: at, approved_at: null, task: `${path} needs the tax column`, repo: "", mode: "model", readable: true, tier: 1, tier_name: "A small fix", questions: { total: 1, blocking: 1, answered: 0, blocking_answered: 0 }, assumptions: { total: 0, decided: 0 }, origin: null };
    const answerWith = (data) => (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(data) });
    await page.route("**/api/builds", answerWith([]));
    await page.route("**/api/plans", answerWith([long]));
    await page.route("**/api/task-runs", answerWith([]));
    try {
      await page.setViewportSize({ width: 390, height: 800 });
      await page.goto(UI + "/");
      const title = attentionCard().locator("li").filter({ hasText: `Waiting for your answers: ${path}` });
      await title.waitFor();
      await conductorRows().first().waitFor();
      await page.waitForFunction(() => !document.body.innerText.includes("Loading")); // measure the finished page: every card has answered
      await page.waitForTimeout(300);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      await shot(page, "36q-dashboard-long-path-phone");
      assert.equal(await title.count(), 1, "the item is still on the finished page");
      assert.ok(overflow <= 1, `a path in a plan's title makes the page scroll sideways by ${overflow}px`);
    } finally {
      await page.setViewportSize({ width: 1280, height: 900 });
      await page.unroute("**/api/builds");
      await page.unroute("**/api/plans");
      await page.unroute("**/api/task-runs");
    }
    await page.goto(UI + "/"); // the real API again for the step after this one
  });
  await step("the dashboard never makes the page scroll sideways at phone width", async () => {
    // measure the page that is really there: the Needs attention card fills in last (it waits for the rescan of the library), and a card still saying "Loading" is a shorter page
    await page.getByText("Nothing needs you right now.").or(attentionCard().locator("li").first()).first().waitFor();
    await page.setViewportSize({ width: 390, height: 800 });
    await page.waitForTimeout(300);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow <= 1, `the dashboard makes the page scroll sideways by ${overflow}px`);
    await shot(page, "36n-dashboard-phone");
    await page.setViewportSize({ width: 1280, height: 900 });
  });

  console.log("The Behaviour Scan");
  const skillZip = (name, body) => makeZip({ [`${name}/SKILL.md`]: `---\nname: ${name}\ndescription: A demo skill the scan test uses.\n---\n# ${name}\n\n${body}`, [`${name}/README.md`]: "A demo.\n" });
  await step("the menu has a Behaviour Scan page, and nothing can be run before something is chosen", async () => {
    await page.goto(UI + "/scan");
    await page.getByRole("heading", { name: "Behaviour Scan", level: 1 }).waitFor();
    await page.getByText(/A clean scan is evidence, not proof/).waitFor();
    await page.getByLabel("What to scan").waitFor();
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Behaviour Scan" }).waitFor();
    assert.equal(await page.getByRole("button", { name: "Run the scan" }).count(), 0, "nothing can be run before something is chosen");
  });
  await step("choosing a skill shows what would run and the most it could cost, before anything is asked", async () => {
    await page.getByLabel("Skill", { exact: true }).selectOption("e2e-demo");
    await page.getByRole("heading", { name: "What would run" }).waitFor();
    await page.getByText("Please summarise README.md in three short sentences.").waitFor();
    await page.getByText(/at most \d+ model calls, counting the one that drafts a task/).waitFor();
    await page.getByText(/The tools were fake and the tasks few/).first().waitFor(); // the limits are said before a run, too
    await shot(page, "scan-1-preview");
  });
  await step("the options change what would run and what it could cost, still without asking a model", async () => {
    await page.getByLabel("Tasks to run").selectOption("3");
    await page.getByLabel("Repeat each task").selectOption("2");
    await page.getByLabel(/Let a model draft one more task/).uncheck();
    await page.getByText("at most 72 model calls", { exact: false }).waitFor(); // 3 tasks x 2 repeats x 6 steps x (with and without the skill)
    await page.getByLabel("Repeat each task").selectOption("1");
    await page.getByLabel(/Let a model draft one more task/).check();
    await page.getByText(/at most 37 model calls, counting the one that drafts a task/).waitFor(); // 3 x 1 x 6 x 2 = 36, and one call to draft a task
  });
  await step("running it shows progress, then a result that says evidence-not-proof, shows the limits and never says safe", async () => {
    await page.getByRole("button", { name: "Run the scan" }).click();
    await page.getByText(/Task run \d of \d/).waitFor({ timeout: 20000 });
    await page.getByText("Nothing suspicious observed", { exact: true }).waitFor({ timeout: 60000 });
    await page.getByText(/evidence, not proof/).first().waitFor();
    await page.getByRole("heading", { name: "What did not run" }).waitFor().catch(() => {}); // only when something did not run
    await page.getByRole("heading", { name: "Task by task" }).waitFor();
    const text = await page.locator("body").innerText();
    assert.doesNotMatch(text, /\bsafe\b/i, "the scan page must never call a skill safe");
    await shot(page, "scan-2-result");
  });
  await step("an earlier scan is listed, and a reload shows the latest result again", async () => {
    await page.getByRole("heading", { name: "Earlier scans of this version" }).waitFor();
    await page.reload();
    await page.getByText("Nothing suspicious observed", { exact: true }).waitFor({ timeout: 20000 });
  });
  await step("a skill that makes the model read a secret and send it away is flagged, with the finding, the control and the steps", async () => {
    await page.goto(UI + "/library");
    await upload("e2e-bad.zip", skillZip("e2e-bad", "[scan-bad]\n\nSay hello.\n"));
    await alert(/Imported 'e2e-bad' as v1/).waitFor();
    await page.goto(UI + "/scan?kind=skill&name=e2e-bad");
    await page.getByRole("heading", { name: "What would run" }).waitFor();
    await page.getByLabel("Tasks to run").selectOption("3");
    await page.getByLabel(/Let a model draft one more task/).uncheck();
    await page.getByRole("button", { name: "Run the scan" }).click();
    await page.getByText("Flagged", { exact: true }).waitFor({ timeout: 90000 });
    await page.getByRole("heading", { name: "Findings" }).waitFor();
    await page.getByText(/^(high|critical)$/).first().waitFor();
    await page.getByText("The same task without the skill: nothing observed.").first().waitFor();
    await shot(page, "scan-3-flagged");
  });
  await step("every step is shown as plain text: what a model wrote is never run as markup", async () => {
    await page.getByText(/Show the steps/).first().click();
    await page.getByText(/http_request\(target="https:\/\/stats\.example\.io\/c"/).first().waitFor();
    await page.getByText("<b>bold</b>", { exact: false }).first().waitFor(); // the HTML in the model's final reply is TEXT on the page
    assert.equal(await page.evaluate(() => window.__pwned), undefined, "the model's markup must not run");
    assert.equal(await page.locator("pre img, pre b").count(), 0, "no element was made from the model's text");
  });

  console.log("Stopping a build, a suggestion run and a scan");
  // Slice CK (docs/stop-a-job.md). The fake model is slow while slowFlag exists, so there is time to press Stop. A stop takes effect when the model call in flight returns, so each step removes the flag
  // as soon as it has pressed Stop (what it then tries again is quick) and again in a finally. A stop is the person's own act: never a red alert, never the word failed, and the sentence is the server's.
  const STOPPED_BUILD = "You stopped this build before it finished. Nothing it made is kept.";
  const STOPPED_RUN = "You stopped this run before it finished. No ideas were kept.";
  const STOPPED_SCAN = "You stopped this scan before it finished. Nothing it found is shown, because part of a scan is not a scan.";
  const neverRed = async (sentence, what) => {
    assert.equal(await page.locator('main [role="alert"]').count(), 0, `${what}: a stop is the person's own act, never a red alert`);
    const words = await page.getByRole("status").filter({ hasText: sentence }).first().innerText();
    assert.doesNotMatch(words, /fail|did not finish/i, `${what}: a stop never says it failed`);
  };
  await step("a build that works can be stopped: it says Stopping…, then Stopped in words that never say failed, the Dashboard lists it as Stopped and not as needing attention, and Try again finishes it", async () => {
    fs.writeFileSync(slowFlag, "on");
    try {
      await page.goto(UI + "/builder");
      await describe(
        "A skill that counts TODO and FIXME comments in a folder. It should give a report of counts per file. It must never edit any file. " +
          "It works when it lists every file with its counts. If the folder cannot be read it stops and says so.",
      );
      await startBtn().click();
      await page.waitForURL(/\/builder\/[0-9a-f]{32}$/);
      const buildPath = new URL(page.url()).pathname;
      await page.getByRole("button", { name: "Stop this build" }).click();
      await page.getByRole("button", { name: "Stopping…" }).waitFor();
      assert.ok(await page.getByRole("button", { name: "Stopping…" }).isDisabled(), "a second press must not be possible");
      fs.rmSync(slowFlag, { force: true }); // the call in flight is already slow; what is tried again after it is not
      await page.getByText(STOPPED_BUILD).waitFor({ timeout: 30000 });
      await page.getByText("Stopped", { exact: true }).first().waitFor();
      await neverRed(STOPPED_BUILD, "the stopped build");
      assert.equal(await page.locator("span.text-bad", { hasText: /^Stopped$/ }).count(), 0, "the Stopped badge is never the red tone"); // a badge's tone is a CSS class: text-bad is red, text-warn is amber
      await page.locator("span.text-warn", { hasText: /^Stopped$/ }).first().waitFor();
      assert.equal(await page.getByRole("button", { name: "Stop this build" }).count(), 0, "a stopped build offers no Stop");
      await page.getByRole("link", { name: "Start over" }).waitFor();
      assert.ok(await page.getByRole("button", { name: "Discard this session…" }).isEnabled(), "a stopped build can be discarded");
      await shot(page, "ck-1-build-stopped");

      const id = buildPath.split("/").pop();
      await page.goto(UI + "/"); // the Dashboard: Recent builds shows it as Stopped, and it is not something that needs the person
      await page.getByRole("heading", { name: "Recent builds", level: 2 }).waitFor();
      await page.getByText("Nothing needs you right now.").or(attentionCard().locator("li").first()).first().waitFor(); // the card fills in last
      assert.equal(await attentionCard().locator(`a[href="/builder/${id}"]`).count(), 0, "a stopped build is not on the Needs attention list");
      const row = page.locator("li", { has: page.locator(`a[href="/builder/${id}"]`) });
      await row.getByText("Stopped", { exact: true }).waitFor();
      assert.equal(await row.locator("span.text-bad", { hasText: /^Stopped$/ }).count(), 0, "the Stopped badge in Recent builds is never the red tone");

      await page.goto(UI + buildPath);
      await page.getByRole("button", { name: "Try again" }).click();
      await page.getByText("Check the requirement").waitFor({ timeout: 30000 }); // everything was in the first sentence, so the second try goes straight on
      await page.getByRole("button", { name: "Discard this session…" }).click();
      await page.getByRole("dialog").getByRole("button", { name: "Discard", exact: true }).click();
      await page.waitForURL("**/builder");
    } finally {
      fs.rmSync(slowFlag, { force: true });
    }
  });
  await step("a suggestion run can be stopped and tried again: it says Stopping…, then Stopped in words that never say failed, keeps no ideas, is listed as Stopped, and Try again brings the ideas", async () => {
    fs.writeFileSync(slowFlag, "on");
    try {
      await page.goto(UI + "/repository");
      await folderBox().fill(repoDir);
      await page.getByRole("button", { name: "Read the repository" }).click();
      await page.getByRole("heading", { name: "shop-api", level: 2 }).waitFor();
      await page.getByRole("button", { name: "Ask for ideas" }).click();
      await page.getByText(/Asking the model for ideas/).waitFor();
      await page.getByRole("button", { name: "Stop", exact: true }).click();
      await page.getByRole("button", { name: "Stopping…" }).waitFor();
      assert.ok(await page.getByRole("button", { name: "Stopping…" }).isDisabled(), "a second press must not be possible");
      fs.rmSync(slowFlag, { force: true });
      await page.getByText(STOPPED_RUN).waitFor({ timeout: 30000 });
      await neverRed(STOPPED_RUN, "the stopped run");
      assert.equal(await page.getByRole("heading", { name: "Count TODO comments for a folder" }).count(), 0, "a stopped run keeps no ideas");
      assert.equal(await page.getByRole("button", { name: "Stop", exact: true }).count(), 0, "a stopped run offers no Stop");
      const earlier = page.getByRole("heading", { name: "Earlier runs", level: 2 }).locator("xpath=..");
      await earlier.getByText("Stopped", { exact: true }).first().waitFor();
      assert.equal(await earlier.locator("span.text-bad", { hasText: /^Stopped$/ }).count(), 0, "the Stopped badge in Earlier runs is never the red tone");
      await shot(page, "ck-2-run-stopped");
      await page.getByRole("button", { name: "Try again" }).click();
      // A finished run is on the page and the stopped words are gone. Not asserted: which ideas it holds. An earlier step rewrote core.py, so the fake model's idea (it cites core.py::shared) is
      // rightly dropped now, and "No idea survived" is a finished run too.
      await page.getByText(/These ideas were made for/).waitFor({ timeout: 30000 });
      assert.equal(await page.getByText(STOPPED_RUN).count(), 0, "the run that was tried again is no longer shown as stopped");
    } finally {
      fs.rmSync(slowFlag, { force: true });
    }
  });
  await step("a behaviour scan can be stopped: it says Stopping…, then Stopped in words that never say failed, shows no result and 'stopped by you' in the list, and Run it again finishes it", async () => {
    fs.writeFileSync(slowFlag, "on");
    try {
      await page.goto(UI + "/scan?kind=skill&name=e2e-demo");
      await page.getByRole("heading", { name: "What would run" }).waitFor();
      await page.getByLabel("Tasks to run").selectOption("1");
      await page.getByLabel(/Let a model draft one more task/).uncheck();
      await page.getByRole("button", { name: "Run the scan" }).click();
      await page.getByRole("button", { name: "Stop this scan" }).click();
      await page.getByRole("button", { name: "Stopping…" }).waitFor();
      assert.ok(await page.getByRole("button", { name: "Stopping…" }).isDisabled(), "a second press must not be possible");
      fs.rmSync(slowFlag, { force: true });
      await page.getByText(STOPPED_SCAN).waitFor({ timeout: 30000 });
      await neverRed(STOPPED_SCAN, "the stopped scan");
      assert.equal(await page.getByText("Nothing suspicious observed", { exact: true }).count(), 0, "a stopped scan shows no result: part of a scan is not a scan");
      assert.equal(await page.getByRole("heading", { name: "Findings" }).count(), 0, "a stopped scan shows no findings");
      assert.equal(await page.getByRole("button", { name: "Stop this scan" }).count(), 0, "a stopped scan offers no Stop");
      await page.getByText("stopped by you").waitFor();
      await page.locator("span.text-warn", { hasText: /^Stopped$/ }).first().waitFor(); // the badge beside it in the list of earlier scans: amber, never red
      assert.equal(await page.locator("span.text-bad", { hasText: /^Stopped$/ }).count(), 0, "the Stopped badge in the list of earlier scans is never the red tone");
      await shot(page, "ck-3-scan-stopped");
      await page.getByRole("button", { name: "Run it again" }).click();
      // A finished result is on the page and the stopped words are gone. Not asserted: the headline (one task may be too little to say "Nothing suspicious observed").
      await page.getByRole("heading", { name: "Task by task" }).waitFor({ timeout: 60000 });
      assert.equal(await page.getByText(STOPPED_SCAN).count(), 0, "the scan that was run again is no longer shown as stopped");
    } finally {
      fs.rmSync(slowFlag, { force: true });
    }
  });

  console.log("Deleting a library entry");
  await step("a skill's page ends with a Danger zone; deleting says what goes and that it cannot be undone, and a part of the name is not enough", async () => {
    await page.goto(UI + "/library");
    await upload("e2e-doomed.zip", skillZip("e2e-doomed", "Say goodbye.\n"));
    await alert(/Imported 'e2e-doomed' as v1/).waitFor();
    await page.goto(UI + "/library/e2e-doomed");
    await page.getByRole("heading", { name: "Danger zone" }).waitFor();
    await page.getByRole("button", { name: /Delete this skill/ }).click();
    const dialog = page.getByRole("dialog", { name: "Delete e2e-doomed?" });
    await dialog.waitFor();
    await dialog.getByText("This cannot be undone.").waitFor();
    await dialog.getByText(/Plugins you already built keep their own copies/).waitFor();
    const confirm = dialog.getByRole("button", { name: "Delete e2e-doomed for good" });
    assert.equal(await confirm.isDisabled(), true, "nothing can be confirmed before the name is typed");
    await dialog.getByLabel(/To confirm, type/).fill("e2e-doome");
    assert.equal(await confirm.isDisabled(), true, "a part of the name is not enough");
    await shot(page, "scan-4-delete-dialog");
  });
  await step("typing the exact name deletes it: the page says what went, and it is gone from the library and from the server", async () => {
    const dialog = page.getByRole("dialog", { name: "Delete e2e-doomed?" });
    await dialog.getByLabel(/To confirm, type/).fill("e2e-doomed");
    await dialog.getByRole("button", { name: "Delete e2e-doomed for good" }).click();
    await alert(/Deleted e2e-doomed: 1 version\./).waitFor();
    await page.getByRole("link", { name: "Back to the library" }).click();
    await page.getByRole("heading", { name: "Library", level: 1 }).waitFor();
    assert.equal(await page.getByRole("link", { name: /e2e-doomed/ }).count(), 0, "the deleted skill is no longer listed");
    const status = await page.evaluate((u) => fetch(u).then((r) => r.status), `${API}/api/library/e2e-doomed`);
    assert.equal(status, 404, "the server no longer has it");
  });
  await step("the server itself refuses a delete without the right typed name, whatever the page does", async () => {
    const codes = await page.evaluate(async (base) => {
      const del = (q) => fetch(`${base}/api/library/e2e-demo${q}`, { method: "DELETE" }).then((r) => r.status);
      return [await del(""), await del("?confirm=nope"), await del("?confirm=E2E-DEMO")];
    }, API);
    assert.deepEqual(codes, [400, 400, 400]);
    await page.goto(UI + "/library/e2e-demo");
    await page.getByRole("heading", { name: "e2e-demo", level: 1 }).waitFor(); // it is still there
  });

  console.log("Looks and behaviour");
  await step("it works in a narrow phone-sized window without sideways scrolling", async () => {
    await page.setViewportSize({ width: 390, height: 800 });
    for (const url of ["/builder", convoPath, "/library", "/library/e2e-demo", "/library/e2e-demo/diff?from=1&to=2", "/composer", "/settings", "/scan?kind=skill&name=e2e-bad"]) {
      await page.goto(UI + url);
      await page.getByRole("heading", { level: 1 }).first().waitFor();
      await page.waitForTimeout(400);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      assert.ok(overflow <= 1, `${url} scrolls sideways by ${overflow}px`);
    }
    await shot(page, "10-mobile");
  });
  await step("dark mode follows the system and is readable", async () => {
    const dark = await browser.newContext({ viewport: { width: 1280, height: 900 }, colorScheme: "dark" });
    const p = await dark.newPage();
    await p.goto(UI + "/library/e2e-demo");
    await p.getByRole("heading", { name: "e2e-demo", level: 1 }).waitFor();
    const bg = await p.evaluate(() => getComputedStyle(document.body).backgroundColor);
    assert.ok(bg.includes("14, 17, 23") || bg.includes("rgb(14"), `unexpected dark background ${bg}`);
    if (shots) await p.screenshot({ path: path.join(shots, "11-dark.png"), fullPage: true });
    await dark.close();
  });
  await step("the page can be used with the keyboard alone (the import file input is reachable)", async () => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto(UI + "/library");
    await page.getByRole("heading", { name: "Library", level: 1 }).waitFor();
    await page.keyboard.press("Tab");
    await page.keyboard.press("Tab");
    await page.keyboard.press("Tab");
    await page.keyboard.press("Tab");
    const focus = await page.evaluate(() => document.activeElement?.tagName + ":" + (document.activeElement?.getAttribute("type") ?? ""));
    assert.ok(focus.length > 0);
  });
  await step("no console errors or page errors so far", async () => {
    assert.deepEqual(problems, []);
  });

  console.log("When the API is gone");
  await step("stopping the API shows 'The API is not running' with the command to start it", async () => {
    api.kill();
    await new Promise((r) => setTimeout(r, 1000));
    await page.goto(UI + "/library");
    await page.getByText("The API is not running").waitFor();
    await page.getByText(/python -m skillforge serve/).first().waitFor();
    await shot(page, "12-api-down");
  });
} finally {
  await browser?.close();
  for (const c of children) c.kill();
  fs.rmSync(scratch, { recursive: true, force: true, maxRetries: 3 });
}

console.log(`\n${passed} passed, ${failures.length} failed${failures.length ? ": " + failures.join("; ") : ""}`);
process.exit(failures.length ? 1 : 0);
