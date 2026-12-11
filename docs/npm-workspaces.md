# npm workspaces in "Check the change" (slice BQ)

A **workspaces** project keeps many packages in one repository. The root `package.json` lists the folders that hold them (`"workspaces": ["packages/*"]`), npm keeps **one** lockfile at the root, installs
every package's third-party packages together, and joins the packages to each other with symbolic links (`node_modules/b` → `../packages/b`). Before this slice such a project was refused
("describes a project with workspaces ... not supported"). Now **Check the change** installs it and the tests of a workspace package run in the sandbox with:

1. every third-party package the whole workspace needs, as npm resolved them in the project's own lockfile, and
2. the **other workspace packages**, taken from the **copy that holds the proposed change**, so a change proposed to package `b` is what the tests of package `a` import.

Design and the measurements behind it: [design](superpowers/specs/2026-12-11-npm-workspaces-design.md). Related: [install-packages.md](install-packages.md) (the install, the cache, the sandbox),
[yarn-pnpm.md](yarn-pnpm.md) (the other lockfiles), [yarn-pnpm-workspaces.md](yarn-pnpm-workspaces.md) (Yarn and pnpm workspaces, slice BR, which reuse all of this), [check-the-change.md](check-the-change.md).

## What a person sees

- The test list offers the project root and each workspace package folder that has tests (up to three folders down, as before). Choosing any of them with **Install the project's packages first**
  ticked installs the **whole** workspace once; one saved copy then serves every folder of the project.
- The page says, before anything is sent: *"The project uses npm workspaces (3 workspace packages): the packages of the project and of every workspace package are installed together, and the tests are
  given the workspace packages themselves from the copy, so a proposed change to one is seen by the others."* What is sent to the public registry is the same as for any npm project: package names and versions.
- A refusal names the file, the folder or the rule, in fixed words. Of what the project wrote, **only a folder name or a package name that already passed the strict reader** (letters, digits, `_`, `.`
  and `-`, at most 100 characters a name: no markup, no line break) is ever repeated; every other string is never shown, because a hostile project chose it. (The first version of this page said
  nothing was repeated; the review showed that was not true of these plain names, so the claim was made exact.)

## What is read, and how strictly

`conductor/workspaces.py` (the pure rules) and `conductor/deps.py` (`read_node`):

| Thing | Rule |
|---|---|
| The list | A list of at most 50 strings. Each is plain names of letters, digits, `_`, `.` and `-` (never starting with a dot), at most 4 deep, optionally ending in one `/*`. A leading `./` and a trailing `/` are accepted. **Since slice BS** (see [workspace-globs.md](workspace-globs.md)) a `*` or `**` may also stand as a whole name anywhere in an entry and an entry may start with `!`; what is said here about "plain names and one `/*`" is the slice BQ rule. Still refused: a star inside a name, `{a,b}`, `..`, an absolute path, the object form (`{"packages": [...]}`: npm reads it too, this reader does not), an empty list. |
| Matching | `packages/*` matches the folders **directly** below `packages` that hold a `package.json`; hidden folders and `node_modules` are never matched; a link or junction is never followed; a literal entry must hold a `package.json`. |
| Spelling | A folder is read only **under the name it has on disk**: `Packages/a` does not find `packages/a`, although Windows would open it (both sides are made real by the system and compared exactly), so the box is told the name the lockfile and the disk agree on. |
| How many | At most **20** workspace packages (each is a mount in the test box and the box's command line has a size limit on Windows). Zero matches is a refusal. At most 2,000 entries of one folder and **5,000 in all** are looked at: 50 patterns over big folders were about ten seconds for one preview (measured), and the preview reads once for each folder it offers. |
| Each package | Its `package.json` is read like the root's (size limit, strict JSON, no link), judged by the same request checks (no git, file or http packages, ...), and **written again** from what was understood: npm is given the checked text, never the project's. A package needs a plain **name** (with an optional `@scope/`, each part at most 100 characters, never `node_modules`) because the name is a folder in the box. Two packages with one name, or a package with `workspaces` of its own, are refused. **A name Windows cannot make a folder of** (a device name such as `nul`, `con` or `com1`, also with an extension, or a name that ends in a dot) is refused on every system, and so are **two names that differ only in capitals** (one folder on Windows and macOS): the host makes an empty folder with each name in the cache, and two names would share one mount point, so one package's tests would run against the other's files. |
| Which project a folder belongs to | A folder with a lockfile of its own is read on its own. Otherwise the nearest ancestor whose `workspaces` list matches the folder is the workspace root, and the whole project is read from there. |
| The lockfile | It must say what the folders say: the root entry lists the same workspaces; each workspace folder has an entry (no address, no hash, no link) and each `node_modules/<name>` is exactly `{"resolved": "<folder>", "link": true}`; a package below a workspace (`packages/b/node_modules/ms`) is judged like any other package (registry only, integrity hash). Those entries are not counted as packages. The project's own entry (`""`) must be there: without it the list in `package.json` would be compared with nothing. |
| Yarn and pnpm | read since slice BR: their lockfile is turned into the npm one and goes through these same rules ([yarn-pnpm-workspaces.md](yarn-pnpm-workspaces.md)). |

## How it is installed

One fixed script (`NODE_WS_INSTALL_SCRIPT`, a constant: nothing the project wrote is part of it) runs in the same locked install container as every other Node install, with `npm ci --ignore-scripts`:
**no package's own script runs**. The staged input holds only the rebuilt root manifest, each workspace's rebuilt manifest and the lockfile; no source file of the project is given to the container.

Our copier then copies **every top-level `node_modules`** it finds: the root's to `node_modules` (exactly where it has always gone), each workspace package's own to `ws/<folder>/node_modules`. It still writes plain
files only and **skips every symbolic link**, so the three links npm made are not in the cache entry; the host adds an **empty mount-point folder** for each workspace link (`node_modules/b`).
A `node_modules` inside a `node_modules` is part of its package and is never looked into, and a folder that is itself a link is never followed (both proven in the real container).

Before the container starts, the host path of each empty mount-point folder must be at most **240 characters** (`MOUNT_POINT_PATH_MAX`; a folder path on Windows ends near 248 and a scoped name alone can be 203),
so a project the disk cannot hold is refused at once and not after minutes of npm. A folder that still cannot be made is said in its own words, never as "the disk may be full".

The cache key adds each workspace's folder and rebuilt manifest, length-prefixed. **A project without workspaces keeps byte for byte the key, script and entry it had.**

## How the test box gets the packages

npm's links cannot be in a read-only cache, so the box rebuilds them as **read-only bind mounts** (`workspaces.mounts_for`, wired in `checks.run_checks`):

| Mount | From | Why |
|---|---|---|
| `/node_modules` | the cache entry | the hoisted packages (as before) |
| `/node_modules/<name>` | the **copy's** `<folder>` | a sibling is found by name, and it is the files under test, so a proposed change to it is seen |
| `/skill/<folder>/node_modules` | the cache's `ws/<folder>/node_modules` | the packages npm installed **below** this workspace package (a version that differs from the hoisted one), for tests started there |
| `/node_modules/<name>/node_modules` | the same cache folder | the same packages, for when a sibling imports this package (Node looks for a package's own `node_modules` beside the path it ran it from) |

The empty `node_modules` folders that a mount needs are made in the **copy** (thrown away afterwards, never in the person's folder). The sandbox's flags, limits and the no-network rule are unchanged; its
mount-target rule gained exactly two narrow shapes (`/node_modules/<package>[/node_modules]` and `/skill/<up to 8 plain folders>/node_modules`), and a test generates names to prove that **a name the reader
accepts is a name the box accepts, and the other way round**. A folder the copy lacks (for example one the copy leaves out), or nested deeper than the box takes, is "could not run" in fixed words, never a crash.

The box's command is **one Windows command line, which ends at 32,767 characters**, so the workspace mounts are bounded by code: each mount's host path, its target and 12 characters added up must be at most
**28,000** (`MOUNT_TEXT_MAX`), and more is "could not run" in words. The rest of the command measures about 440 characters plus the test command, and a test pins that the two together stay well under
the limit. (A first version only measured one worst case, about 26,000 of the 32,767, with short `/skill` targets; the independent review showed that real-length targets, or a system with long paths
switched on, get past it.)

## What was proven, in what

- Reader and validator tables for every refused shape; the lockfile checks against the **real lockfile npm 10.9 wrote** for three packages (`backend/tests/fixtures/lockfiles/npm-workspaces`).
- The copier's new mode with real `node`, and again in the real Linux container with links built inside it.
- A **real box with the real mounts** (Docker only, no internet): from a workspace package, from the root and from `/skill`, Node found a sibling by name, found each package's own version of `ms`
  (`2.1.3` below `b`, `2.0.0` hoisted) and every mount refused a write.
- With the internet (`SKILLFORGE_LIVE_NETWORK=1`): the real `npm ci --ignore-scripts` of that lockfile in the install container, our copier, and `node --test` in the box through the page's own
  `run_checks`: the test that sees a sibling's proposed change failed before the change and passed after it, and the second look used the saved copy.

## Checks, in numbers

- **Backend:** 8,023 passed / 40 skipped / 0 failed on Windows (about 300 new tests); Linux git 7,951 passed / 112 skipped / 0 failed (the copier tests skip there: that container has no `node`). Web 1,008 and a clean typecheck,
  browser 214 of 214.
- **Deliberate breaks, one per rule:** 154 in all. Of the first 130, 102 were caught at once; the 27 that survived were weak tests of mine (a bound with no boundary test, a refusal hidden behind another, a lockfile
  rule nobody exercised) and were strengthened, and one break whose anchor spanned two lines was re-anchored; all 26 were then caught. Two survivors are **equivalents** and are explained where they sit in the copier
  (a listing entry that is a link already says "not a directory"; the sort only fixes the order of copying). After the review, 24 more breaks of the fixes: 23 caught at once, 1 strengthened and caught.
- **A full backend run is only evidence if the machine was awake:** the first full run of this slice was frozen for 68 minutes by Windows Modern Standby (the System log shows it) and its five failures were timeouts across
  the sleep; it was thrown away and run again with the PC kept awake.

## The independent review

One fresh reviewer (a model that had not seen this work, told the properties that must hold and not what I believed) read the code, fuzzed the reader with about 8,000 mutated projects and compared the
reader with the box's own rule on 300,000 random names. **No Critical finding and no way out of the sandbox.** It found two Important and six smaller things; each was fixed test-first (the tests failed on
the old code first), then broken on purpose.

| Finding | What was wrong | Fixed by |
|---|---|---|
| Important: names the disk folds or refuses | `nul`, `a.`, and `Foo` beside `foo` passed the reader; the host then made a folder with each name only **after** the network install: `nul` cannot be made on Windows (shown as "the disk may be full"), and two names that are one folder would share a mount point so one package's tests ran against the other's files | `usable_on_windows` and `same_folder`, applied in the reading on every system; a path-length check before the container starts; the folder failure has its own words |
| Important: cost | 50 patterns times 2,000 entries is 100,000 directory entries (about ten seconds) for one preview, and the preview reads once for each folder it offers | one **total** of 5,000 entries for the whole list: 0.31 s a read, 7.8 s for the 20 reads of the worst case (measured) |
| Minor: no root entry | a workspaces lockfile without the project's own entry skipped the "same list as package.json" check | refused in words (a project **without** workspaces is read as before) |
| Minor: a claim that was too strong | "a name the project wrote is never repeated": plain names that passed the strict reader are | the claim is now exact (here and in the code's own comment) |
| Minor: the object form | the words said `{"packages": [...]}` is Yarn's form; npm reads it too | words corrected; it is still not read here |
| Minor: spelling | on Windows `Packages/a` found `packages/a`, and the box could be told the wrong spelling | a folder is read only under the name it has on disk, both in the reading and when the box is given it |
| Minor: command length | the one measured worst case used short `/skill` targets; long paths could still pass it | a bound by code (28,000 characters of mount text) and a test that it fits beside the rest of the command |
| Test gaps | no test for the above, nor for the package count leaving out workspace entries and links | one test for each |

Not changed, on purpose: the reads are **not shared** between the folders a preview offers (that would restructure the reader for a cost that is now bounded; see the limits).

## Limits, plainly

- **npm workspaces only, in this slice.** Yarn and pnpm workspaces were added by slice BR, [yarn-pnpm-workspaces.md](yarn-pnpm-workspaces.md).
- A sibling is reached at `/node_modules/<name>`, not at its real folder. A runner that skips files under `node_modules` (jest's default `transformIgnorePatterns`) will not transform a sibling's TypeScript
  source, and a sibling loaded both by name and by a relative path is two module instances. Such failures appear in the "before" run too, and the before run decides what is compared.
- A package that needs a sibling's **built output** (`dist/`) fails in both runs: nothing is built, because nothing of the project may run while installing.
- At most 20 workspace packages, no nested workspaces, no `overrides` in a workspace manifest (`**` and `!` in the list are read since slice BS: [workspace-globs.md](workspace-globs.md)). Root scripts such as `npm test --workspaces` are never used: the test commands are the fixed ones.
- A change that edits a workspace's `package.json` (or any file the install read) is not tested after the change: the packages were installed from the old lists, as for every other project.
- "Installed" never means "safe": the registry is trusted to serve what a name says, as before.
- A preview reads the project's package files once for **each folder it offers**, not once in all. The listing budget bounds one read (0.31 s measured on a hostile tree), so the worst case of 20 offered folders is about 8 seconds, local only, but it is not free.
- A name Windows cannot make a folder of, or two names that differ only in capitals, are refused **on every system**, including Linux where they would work: the same project gets the same answer wherever it is read.
- No browser step shows the new sentence: the browser suite's scripted sandbox runs only a Python project. The sentence is a pure function with unit tests, and a test pins that the preview carries the count.
- The preview's JSON gained a `workspaces` key (0 for every other project); that, and some refusal sentences, are the only things a project without workspaces can see changed.
