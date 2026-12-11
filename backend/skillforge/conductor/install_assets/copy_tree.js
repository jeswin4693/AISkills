'use strict';
// Copy a folder into the cache entry, by plain writes only. Usage: node copy_tree.js SOURCE TARGET
//
// Runs INSIDE the install container, once, after npm ci has finished. The entry folder is on the host's own disk, which lets a non-root user
// create files and folders but refuses anything that changes a file's permissions, owner or times, and Node's own copy functions try that.
// So this program only opens, reads, writes and makes folders. Links and anything that is not a plain file are skipped and counted, never
// followed. The last line says what was done: COPIED <files> SKIPPED <others>. Exit status 0 only when the whole tree was copied.
//
// One more thing is left out: a package whose own package.json says it is for another system (`os`, `cpu`, `libc`, with npm's meaning of the lists), because the tests run on THIS system and could never
// load it. npm skips such a package itself when its lockfile says so, but a lockfile made from a Yarn one cannot say it (Yarn's file does not hold it), so every system's native files arrive and
// only this copy step can leave them out. Only the root of a package is judged (node_modules/<name>, node_modules/@scope/<name>, and the same under another package's own node_modules), never a folder
// inside it. A package.json that cannot be read, is large, or has a list that is not a list of names never leaves a package out. When any package was left out a line says how many comes first.

const fs = require('fs');
const path = require('path');

const CHUNK = 1024 * 1024;
const MANIFEST_MAX = 2 * 1000 * 1000; // bytes of a package.json that is read to see what system a package is for
const PACKAGE_ROOT = /^(?:@[^/]+\/[^/]+|[^@/][^/]*)(?:\/node_modules\/(?:@[^/]+\/[^/]+|[^@/][^/]*))*$/;

let libcName; // 'glibc' or 'musl' once asked for, null when this node cannot say

function libc() {
  if (libcName === undefined) {
    try {
      libcName = process.report.getReport().header.glibcVersionRuntime ? 'glibc' : 'musl';
    } catch (error) {
      libcName = null;
    }
  }
  return libcName;
}

// npm's own rule for the `os`, `cpu` and `libc` lists: a name matches, `!name` blocks, `any` allows all. A value that is not a usable list never excludes anything.
function allowed(value, list) {
  if (typeof list === 'string') list = [list];
  if (!Array.isArray(list) || list.length === 0 || !list.every((entry) => typeof entry === 'string')) return true;
  if (list.length === 1 && list[0] === 'any') return true;
  let match = false;
  let blocks = 0;
  for (const entry of list) {
    if (entry.startsWith('!')) {
      blocks += 1;
      if (entry.slice(1) === value) return false;
    } else if (entry === value) {
      match = true;
    }
  }
  return match || blocks === list.length;
}

function notForThisSystem(folder, relative) {
  if (!PACKAGE_ROOT.test(relative.split(path.sep).join('/'))) return false;
  try {
    const file = path.join(folder, 'package.json');
    const info = fs.lstatSync(file);
    if (!info.isFile() || info.size > MANIFEST_MAX) return false;
    const manifest = JSON.parse(fs.readFileSync(file, 'utf8'));
    if (manifest === null || typeof manifest !== 'object' || Array.isArray(manifest)) return false;
    if (!allowed(process.platform, manifest.os) || !allowed(process.arch, manifest.cpu)) return true;
    if (process.platform === 'linux' && manifest.libc !== undefined) {
      const mine = libc();
      if (mine !== null && !allowed(mine, manifest.libc)) return true;
    }
    return false;
  } catch (error) {
    return false;
  }
}

function main(argv) {
  if (argv.length !== 4) {
    console.error('usage: node copy_tree.js SOURCE TARGET');
    return 2;
  }
  const source = argv[2];
  const target = argv[3];
  let top;
  try {
    top = fs.lstatSync(source);
  } catch (error) {
    console.error('the source cannot be read');
    return 1;
  }
  if (!top.isDirectory()) {
    console.error('the source is not a folder');
    return 1;
  }
  let copied = 0;
  let skipped = 0;
  let foreign = 0;
  const buffer = Buffer.allocUnsafe(CHUNK);
  fs.mkdirSync(target, { recursive: true });
  const pending = [''];
  while (pending.length > 0) {
    const relative = pending.pop();
    const from = path.join(source, relative);
    const to = path.join(target, relative);
    if (relative !== '' && notForThisSystem(from, relative)) {
      foreign += 1;
      continue;
    }
    fs.mkdirSync(to, { recursive: true });
    for (const entry of fs.readdirSync(from, { withFileTypes: true })) {
      const next = path.join(relative, entry.name);
      if (entry.isSymbolicLink()) {
        skipped += 1;
      } else if (entry.isDirectory()) {
        pending.push(next);
      } else if (entry.isFile()) {
        const input = fs.openSync(path.join(source, next), 'r');
        try {
          const output = fs.openSync(path.join(target, next), 'w');
          try {
            let count;
            while ((count = fs.readSync(input, buffer, 0, CHUNK, null)) > 0) {
              let written = 0;
              while (written < count) {
                written += fs.writeSync(output, buffer, written, count - written);
              }
            }
          } finally {
            fs.closeSync(output);
          }
        } finally {
          fs.closeSync(input);
        }
        copied += 1;
      } else {
        skipped += 1;
      }
    }
  }
  if (foreign > 0) console.log(`NOT FOR THIS SYSTEM ${foreign}`);
  console.log(`COPIED ${copied} SKIPPED ${skipped}`);
  return 0;
}

try {
  process.exitCode = main(process.argv);
} catch (error) {
  console.error('the copy stopped: ' + (error && error.code ? error.code : 'error'));
  process.exitCode = 1;
}
