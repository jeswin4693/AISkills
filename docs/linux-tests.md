# Running the tests on Linux

The backend is developed on Windows. Some things are different on Linux (the executable bit, folder names that end in a space, a backslash that is only a letter), so this repository can run the same tests on **real Linux git**,
in a throwaway container, with one command. Design and what it found: [the design](superpowers/specs/2026-12-08-linux-git-design.md).

## Run it

You need Docker inside WSL ([sandbox-wsl.md](sandbox-wsl.md)). From the repository folder, in PowerShell:

```powershell
powershell -File scripts\linux-tests.ps1                                   # the whole suite, 6 workers: about 6 minutes (5:53 measured on 2026-12-16)
powershell -File scripts\linux-tests.ps1 -PytestArgs "-n 6 -m real_git"    # only the tests that start a real git: about a minute
powershell -File scripts\linux-tests.ps1 -PytestArgs "tests/test_commit_make.py -k trailing"
```

- The first run builds an image (about a minute, it downloads Python packages); later runs reuse it. The image's tag is made from `backend/requirements*.txt`, so a change to them builds a new one.
- A value with a space needs single quotes inside the double quotes: `-PytestArgs "-n 6 -m 'not real_git'"`.
- The exit code is pytest's, so a script can use it. Another distribution: `-Distro NAME` or the setting `SKILLFORGE_WSL_DISTRO`.

## What it does

1. Exports **the last commit** (`git archive HEAD`, with no line-ending conversion, so the files are what a Linux checkout holds). **Uncommitted changes are not tested**: commit first.
2. Builds the image once: Python 3.13 (Debian 13), git, a user that is not root (root ignores file permissions, which would make some tests fail for the wrong reason) and the development requirements.
3. Starts a container that is removed afterwards (`--rm`), mounts the export **read-only**, copies it inside and runs `python -m pytest <your arguments> -rfEs` (the `s` makes pytest print the reason of every skipped test; [run-every-gate.md](run-every-gate.md) reads them). No secret and no folder of yours is in the container.
   Before pytest it fetches every grammar the graph can use (`python -m skillforge languages --download-all`, up to three tries; the command exits 0 even when one grammar failed, so the script reads its `FAIL` lines). The grammar pack otherwise downloads each grammar the first time a test needs it, and a network that fails then (six workers at once) skips that test with a reason nobody listed, so [the gates tool](run-every-gate.md) says `unclear`. A grammar that still cannot be fetched after three tries is still reported that way: nothing is hidden.

Nothing in your repository is changed. The export stays in `%TEMP%\skillforge-linux-tests` (so a failure can be looked at) and is replaced by the next run.

## What the numbers mean (commit `78827c8`, 2026-12-08)

`6,136 passed, 49 skipped, 0 failed` in 3 min 16 s. The skips are expected on Linux: 35 tests need the Docker sandbox (the container has none; they run on Windows through WSL), 7 are Windows-only, 3 need `node`, 3 need the
internet (`SKILLFORGE_LIVE_NETWORK=1`), and 1 is the backslash form of a test that only means something on Windows. A **failure** on Linux that passes on Windows is a real difference: look at the test first (a Windows-shaped test
is the usual cause), then at the product.

## Clean up

```powershell
wsl -d skillforge-ubuntu --exec docker images aiskills-linux-tests          # the images the script built
wsl -d skillforge-ubuntu --exec docker rmi aiskills-linux-tests:<tag>        # remove one
Remove-Item -Recurse $env:TEMP\skillforge-linux-tests                        # the last export
```

## Limits

One Linux and one git version (2.47.3). Not macOS, not an older git (the "never fetch a missing file" guarantee needs git 2.45 or newer; Debian 12 has 2.39), and not a hosted CI. It is a check you run, not something that runs by itself.
