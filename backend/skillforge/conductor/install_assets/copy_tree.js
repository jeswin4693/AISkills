'use strict';
// Copy a folder into the cache entry, by plain writes only. Usage: node copy_tree.js SOURCE TARGET
//
// Runs INSIDE the install container, once, after npm ci has finished. The entry folder is on the host's own disk, which lets a non-root user
// create files and folders but refuses anything that changes a file's permissions, owner or times, and Node's own copy functions try that.
// So this program only opens, reads, writes and makes folders. Links and anything that is not a plain file are skipped and counted, never
// followed. The last line says what was done: COPIED <files> SKIPPED <others>. Exit status 0 only when the whole tree was copied.

const fs = require('fs');
const path = require('path');

const CHUNK = 1024 * 1024;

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
  const buffer = Buffer.allocUnsafe(CHUNK);
  fs.mkdirSync(target, { recursive: true });
  const pending = [''];
  while (pending.length > 0) {
    const relative = pending.pop();
    const from = path.join(source, relative);
    const to = path.join(target, relative);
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
  console.log(`COPIED ${copied} SKIPPED ${skipped}`);
  return 0;
}

try {
  process.exitCode = main(process.argv);
} catch (error) {
  console.error('the copy stopped: ' + (error && error.code ? error.code : 'error'));
  process.exitCode = 1;
}
