"""Copy a folder into the cache entry, by plain writes only. Usage: copy_tree.py SOURCE TARGET

Runs INSIDE the install container, once, after pip has finished. The entry folder is on the host's own disk, which lets a non-root user create files and folders but refuses anything that
changes a file's permissions, owner or times, and the usual copy helpers all try that. So this program only opens, reads, writes and makes folders. Links and anything that is not a plain file
are skipped and counted, never followed. The last line says what was done: COPIED <files> SKIPPED <others>. Exit status 0 only when the whole tree was copied.
"""

import os
import sys

CHUNK = 1024 * 1024


def is_link(path):
    junction = getattr(os.path, "isjunction", None)
    return os.path.islink(path) or bool(junction and junction(path))


def main(argv):
    if len(argv) != 3:
        print("usage: copy_tree.py SOURCE TARGET", file=sys.stderr)
        return 2
    source, target = argv[1], argv[2]
    if not os.path.isdir(source) or is_link(source):
        print("the source is not a folder", file=sys.stderr)
        return 1
    copied = skipped = 0
    os.makedirs(target, exist_ok=True)
    for folder, folders, files in os.walk(source, followlinks=False):
        relative = os.path.relpath(folder, source)
        here = target if relative == "." else os.path.join(target, relative)
        os.makedirs(here, exist_ok=True)
        for name in list(folders):
            if is_link(os.path.join(folder, name)):
                folders.remove(name)  # not walked into
                skipped += 1
        for name in files:
            path = os.path.join(folder, name)
            if is_link(path) or not os.path.isfile(path):
                skipped += 1
                continue
            with open(path, "rb") as reader, open(os.path.join(here, name), "wb") as writer:
                while True:
                    block = reader.read(CHUNK)
                    if not block:
                        break
                    writer.write(block)
            copied += 1
    print("COPIED %d SKIPPED %d" % (copied, skipped))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
