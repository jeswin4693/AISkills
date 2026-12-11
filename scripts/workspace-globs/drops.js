// npm's own minimatch: does the pattern of a `!` entry match the TEXT of an inclusion entry? (what `appendNegatedPatterns` of @npmcli/map-workspaces asks)
const fs = require("fs");
const { minimatch } = require("/usr/local/lib/node_modules/npm/node_modules/minimatch");
const pairs = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const out = pairs.map(([inc, exc]) => [inc, exc, minimatch.match([inc], exc).length > 0]);
fs.writeFileSync(process.argv[3], JSON.stringify(out));
console.log("drops", out.length, "true:", out.filter((x) => x[2]).length);
