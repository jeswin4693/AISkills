# jest and vitest in "Check the change" (slice BO)

"Check the change" (slices AU to AW) tries a run's proposed edit on a throwaway copy of the project and runs the project's tests before and after, in the sandbox. Until now the only JavaScript test command it knew was Node's own `node --test`. This slice adds the two runners most JavaScript projects really use: **jest** and **vitest**.

**It never says a change works.** A pass is evidence, not proof, and a report the code cannot read is "could not run", never a pass.

## In plain words

| Question | Answer |
|---|---|
| What is it? | Two new test commands for the check: `node-jest` and `node-vitest`. Each runs the project's own runner in the sandbox and reads the runner's own **JSON report**. |
| Why is it needed? | Most JavaScript projects test with jest or vitest, in files named `*.test.ts` or `*.spec.tsx`. Without them a perfectly installed project still ended in "no test command", and a model told to check its own change had nothing to run. |
| How does it work inside? | The project's packages are installed once (slice AV) into a read-only cache. The test box then starts the runner by its real file (`node /node_modules/jest/bin/jest.js`, `node /node_modules/vitest/vitest.mjs`), the runner prints one JSON line, and code reads that line strictly. A failing test is named `file::title`, so "before" and "after" can be compared by name. |
| Where is it used? | The **Check the change** panel of a finished run (section 9 of the Task Plan page), and the checks a run's model asks for itself (slice AW). The command line has no check command, so nothing changes there. |
| A simple example | A project lists `jest` in its packages and has `sum.test.js` with two tests. The change makes `subtract` add instead. The check installs the packages, runs jest before and after, and says: *tests regressed*, newly failing: `sum.test.js::subtracts`. |

## What is offered, and when

The names of the files decide what **could** run; the project's own package list decides what **may**:

| Command | A folder is a candidate when it holds | It is offered only when |
|---|---|---|
| `node-jest` | `*.test.*` or `*.spec.*` in `js jsx mjs cjs ts tsx mts cts`, or any such script inside a `__tests__` folder | `jest` is among the project's own packages, and **Install** is ticked |
| `node-vitest` | the same names | `vitest` is among them, its locked version is **3.1 up to 4.x**, and Install is ticked |
| `node-test` (unchanged) | `*.test.js\|mjs\|cjs`, or scripts in a `test` folder | always; it needs no package |

- **The check never adds a package the project did not list.** Without the runner among the project's own packages (`dependencies` or `devDependencies`, and the lockfile holds it at an exact version), the command is listed under *not offered* with the reason, exactly as `python-pytest` already was.
- **One rule for the page and the server.** `builder/check_request.py::package_problem` answers for the list the page shows and for the refusal the server gives, so they cannot disagree (a test tries every combination of jest and vitest versions).
- The cap on offers is **20** (it was 12): one folder can now be offered three Node commands.

## The commands

```
node /node_modules/jest/bin/jest.js --ci --json --runInBand --watchman=false --coverage=false --forceExit
node /node_modules/vitest/vitest.mjs run --reporter=json --no-color --no-file-parallelism --coverage.enabled=false --configLoader=runner
```

| Option | Why |
|---|---|
| `--ci` (jest) | never writes a snapshot: the copy is read-only |
| `--runInBand` / `--no-file-parallelism` | one process at a time: the box has 512 MB |
| `--watchman=false`, `--coverage=false`, `--coverage.enabled=false` | no watcher and no coverage folder (a project's config may turn either on) |
| `--forceExit` (jest) | a test that leaves a handle open must not hold the run until the time limit after its results were printed |
| `--configLoader=runner` (vitest) | without it vite writes a temporary file next to `node_modules`, which is read-only in the box. The option exists from vitest **3.1** |

The runners are started by their real files because the copier keeps no executable bit and skips links, so `node_modules/.bin/jest` does not exist in the box. **The project's own config is used** (that is what makes TypeScript work): it is the project's code, run only in the box with no network.

## Reading the report (`conductor/check_parse.py::parse_jest_json`)

- **Only the last non-empty line of standard output is read.** A test can print lines of its own first (measured: `process.stdout.write` puts its line before the report), and every name in the report is the project's text. The line is split on `\n` only, because JSON written by JavaScript may contain U+2028, which `splitlines` would cut at.
- The line must be one JSON object with exactly the shape both runners print: the three counts are real integers, `testResults` is a list of files with a text `name`, a status and a list of `assertionResults`, and each test has a text `fullName` and a status from the runners' own set. No `NaN`, nothing infinite, bounded size and depth. Anything else is **not parsed**.
- A failing test is named `<file>::<full name>` with the box's `/skill/` prefix removed. A **file that cannot be loaded** (a missing import, a test file with no tests) has no tests of its own, so it is named `<file> (suite failed)`: without that, a change that breaks an import would look like "fewer tests".
- The list of names is marked **incomplete**, and so never compared as if it were whole, when the number of failing tests read is not the runner's own `numFailedTests`, or when a name is too long or not plain text.
- **Standard error is read only when there is no report.** jest with no test files prints no JSON, only `No tests found, exiting with code 1`, which becomes "jest found no tests." (never a pass); a config that cannot load prints on standard error only; a missing module is read from there too.
- A report longer than the 200,000 bytes the sandbox keeps is cut at its end, where the report is. The check then says the output was longer than the sandbox keeps, not "not the runner's own report".

## Measured in the real box

Real runs on 2026-12-10: Docker in WSL, the real install, the real registry, the locked test box (no network, read-only root).

| Runner | Result |
|---|---|
| jest 29.7, 30.5 | work with the command above |
| vitest 3.0.9, 2.x | refuse `--configLoader=runner`: not offered (older than 3.1) |
| vitest 3.1 to 4.1 | work |
| vitest 5.1 | **crashes** with no report: its JSON reporter creates `.vitest/json` inside the project, which is read-only. Not offered, with that reason |
| mocha | has a different JSON shape: out of scope |

## How it was checked

- **Real runs** (opt-in, `SKILLFORGE_LIVE_NETWORK=1`: the real registry, a real install, the real locked box): jest **29.7.0** and **30.5.2**, vitest **3.2.4** and **4.1.12**, each with a passing and a failing test, and the "no tests found" case for both runners. Two things only a real run showed: the first jest 30 run failed because **the computer went into Windows Modern Standby** (the System log confirmed it; the same test passed when the PC stayed awake, so the test was not changed), and npm 10.9.9 in the container **crashes while making vitest 4's lockfile** unless `--legacy-peer-deps` is given (only the test's own lockfile step uses it; the product's install is unchanged).
- **76 deliberate breaks** of the rules (a wrong shape accepted, the last line not the one read, a name not cut, the version window moved by one, the package rule only on one side, and so on): **72 caught the first time**, 3 weak tests of mine strengthened (a version at the very edge of the window, a runner only named in the lockfile, a second package folder), 1 break was an equivalent change whose dead condition was deleted; **all caught in the end**.
- **A bug found by writing the offers test:** `offers()` read the package files again for every command; it now reads them once per (kind, folder).
- **Tests:** backend **7,336 passed / 35 skipped / 0 failed** on Windows with `-n 6` in 8 min 47 s (323 new; 6 of the skips are these opt-in live tests, which passed on their own), **7,310 passed / 61 skipped / 0 failed** on Linux git 2.47.3 in 3 min 46 s, web **1,006** and a clean typecheck, browser **214 of 214** (the same steps as before; the UI was rebuilt first). No independent review: the slice adds readers and rules over code that was reviewed twice.

## Limits

- **vitest 5 and later, and vitest older than 3.1, are refused with a sentence, not run.** jest is not held to a version: it was measured at 29.7 and 30.5, and any other version whose report cannot be read ends as "could not run".
- **A file named just `test.js` or `spec.ts`** (jest also finds these) is not recognised as a jest test: only `*.test.*`, `*.spec.*` and scripts inside `__tests__`.
- **A report longer than about 800 tests** is cut by the sandbox's output limit and cannot be read: "could not run", with that reason.
- **vitest's output box shows the JSON the runner printed**, not a summary (it prints nothing else).
- **Python 3.13 and Node 22 only**, whatever the project targets; tests that need a compiled native package, a database or the network are "could not run" or failures, like any other.
- **Not here:** mocha, ava, tap and jasmine; Yarn and pnpm projects are read since slice BP, [yarn-pnpm.md](yarn-pnpm.md), and workspaces of all three since slices BQ and BR, [npm-workspaces.md](npm-workspaces.md), [yarn-pnpm-workspaces.md](yarn-pnpm-workspaces.md); running TypeScript through a compiler of ours.
- A test's name is the project's text. It reaches a person only as a plain name (printable, bounded), never as markup.

## Files

| File | What it holds |
|---|---|
| `conductor/check_parse.py` | `parse_jest_json`, `says_no_tests` |
| `conductor/checks.py` | the two `SuiteCommand`s, the stream rules in `_run_suite`, `runner_problem` |
| `conductor/deps.py`, `conductor/install.py` | the runners found among the project's packages (`NodeDeps.runners`, `InstallPlan.node_runners`) |
| `conductor/check_copy.py` | `is_js_runner_test`, the offers |
| `builder/check_request.py` | `package_problem`, the one rule for the list and the refusal |
| `api/task_runs.py`, `frontend/src/lib/taskCheck.ts`, `types.ts` | the two ids, labels and the "has to be one of the project's packages" rule |

Design: [the design record](superpowers/specs/2026-12-10-js-test-runners-design.md). The install it builds on: [install-packages.md](install-packages.md). The check it is part of: [check-the-change.md](check-the-change.md).
