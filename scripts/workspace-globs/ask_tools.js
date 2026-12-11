// Which folders does each REAL tool choose for a `workspaces` list? Runs inside a node:22-slim container.
// Tools: npm's own @npmcli/map-workspaces (the library `npm` uses), Yarn 1.22.22 (`yarn workspaces info`), pnpm 9.15.9 (`pnpm ls -r --depth -1 --json`).
const fs = require("fs");
const path = require("path");
const cp = require("child_process");

const TOOLS = "/tools/node_modules/.bin";
const mapWorkspaces = require("/usr/local/lib/node_modules/npm/node_modules/@npmcli/map-workspaces");

// every folder that holds a package.json (name is made from the folder, unique)
const MANIFESTS = [
  "packages/a", "packages/b", "packages/a/sub", "packages/a/sub/deep", "packages/c/x/y", "packages/test/t",
  "packages/test", "packages/ab", "packages/a-b", "apps/web", "apps/web/node_modules/dep", "apps/api",
  ".hidden/h", "packages/.dot/d", "tools/gen", "tools/gen/tests/t", "packages/empty/inner", "libs/p/q/r",
  "libs", "packages/sub", "packages/Foo", "packages/v1.2", "packages/a/sub/x/sub",
];

function build(root) {
  fs.rmSync(root, { recursive: true, force: true });
  fs.mkdirSync(root, { recursive: true });
  for (const m of MANIFESTS) {
    fs.mkdirSync(path.join(root, m), { recursive: true });
    fs.writeFileSync(path.join(root, m, "package.json"), JSON.stringify({ name: "p-" + m.replace(/[^a-z0-9]/gi, "_"), version: "1.0.0" }));
  }
  fs.mkdirSync(path.join(root, "packages/empty"), { recursive: true }); // a folder with no manifest that holds one below
}

function rel(root, p) {
  const r = path.relative(root, p).split(path.sep).join("/");
  return r;
}

function run(cmd, args, cwd) {
  const r = cp.spawnSync(cmd, args, { cwd, encoding: "utf8", timeout: 120000, env: { ...process.env, CI: "1", NO_UPDATE_NOTIFIER: "1" } });
  return { code: r.status, out: r.stdout || "", err: r.stderr || "" };
}

async function npmSays(root, list) {
  try {
    const found = await mapWorkspaces({ cwd: root, pkg: { workspaces: list } });
    return [...found.values()].map((p) => rel(root, p)).sort();
  } catch (e) {
    return "ERR " + String(e.message).slice(0, 80);
  }
}

function yarnSays(root, list) {
  if (list.some((e) => e.startsWith("!"))) return "SKIP"; // Yarn 1 ignores an entry that starts with !, and this program refuses such a list for Yarn
  fs.writeFileSync(path.join(root, "package.json"), JSON.stringify({ name: "root", version: "1.0.0", private: true, workspaces: list }));
  fs.rmSync(path.join(root, "pnpm-workspace.yaml"), { force: true });
  const r = run(path.join(TOOLS, "yarn"), ["workspaces", "info", "--json"], root);
  if (r.code !== 0) return "ERR " + (r.err + r.out).replace(/\s+/g, " ").slice(0, 100);
  try {
    const text = r.out.slice(r.out.indexOf("{"), r.out.lastIndexOf("}") + 1); // the output is a header line, the JSON object, and "Done in ..."
    const data = JSON.parse(text);
    return Object.values(data).map((w) => w.location).sort();
  } catch (e) {
    return "ERR parse " + r.out.slice(0, 80);
  }
}

function pnpmSays(root, list) {
  fs.writeFileSync(path.join(root, "package.json"), JSON.stringify({ name: "root", version: "1.0.0", private: true }));
  const yaml = "packages:\n" + list.map((p) => "  - " + JSON.stringify(p)).join("\n") + "\n";
  fs.writeFileSync(path.join(root, "pnpm-workspace.yaml"), yaml);
  const r = run(path.join(TOOLS, "pnpm"), ["ls", "-r", "--depth", "-1", "--json"], root);
  if (r.code !== 0) return "ERR " + (r.err + r.out).replace(/\s+/g, " ").slice(0, 100);
  try {
    const arr = JSON.parse(r.out);
    return arr.map((w) => rel(root, w.path)).filter((p) => p !== "").sort();
  } catch (e) {
    return "ERR parse " + r.out.slice(0, 80);
  }
}

const CASES = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));

(async () => {
  const root = process.argv[4] || "/tmp/proj";
  build(root);
  const results = [];
  for (const list of CASES) {
    const n = await npmSays(root, list);
    const y = yarnSays(root, list);
    const p = pnpmSays(root, list);
    results.push({ list, npm: n, yarn: y, pnpm: p });
  }
  fs.writeFileSync(process.argv[3], JSON.stringify(results, null, 1));
  console.log("done", results.length);
})();
