# Design: jest and vitest as test commands for "Check the change" (slice BO)

2026-12-10. Written after the owner handed me the choice of the next step ("proceed as your best wish"). Where it fits: [install-packages.md](../../install-packages.md) (the install it builds on), [check-the-change.md](../../check-the-change.md) (the check it is a step of).

## Intent, and why

"Check the change" can already install a Node project's packages (slice AV), but the only Node test command it offers is Node's own `node --test`, and only for files named `*.test.js|mjs|cjs` or kept in a folder called `test`. Most real JavaScript projects test with **jest** or **vitest**, in files named `*.spec.ts`, `*.test.tsx` or kept in `__tests__`. So even with a perfect install such a project ends in "could not run: no test command", and a model that is told to check its own change (slice AW) has nothing to run.

The pending item on record was "yarn, pnpm and workspaces". Those are three more ways to *install*. Installing is only half of "the check says something about this project": without a test command that understands the project's runner, a yarn or pnpm project would install and still not be checked. So the order is: **a test command for jest and vitest first**, then the other lockfile readers.

## Goals

- A project that lists `jest` or `vitest` among its packages (and installs through the existing npm lockfile path) can have its tests run before and after a change, compared by name, and judged by code exactly as pytest's are.
- The runner's own **JSON report** is read as strictly as pytest's and TAP output are: a report that is not the runner's own, is cut off, or does not add up is "not read", never a pass.
- Nothing about the sandbox is loosened: no new flag, mount or limit; no new library.

## Non-goals

- **mocha, ava, tap, jasmine** and other runners (mocha's JSON has another shape; one more reader later if wanted).
- **yarn, pnpm, workspaces** (the next slices of the pending item).
- Running TypeScript files through a compiler of ours: the project's own runner config (`ts-jest`, `babel`, vite) does that, and if it needs something that is not installed the run says "could not run".
- A readable summary of vitest's report for the output box (it is shown as the runner printed it).
- Coverage, watch mode, snapshot writing, jest's own workers.

## Anti-goals (a failure even if it works)

- Saying a change is fine because a report could not be read, or was read as an empty list.
- A failing test being "new" only because its name carries a time or a path that changes between two runs.
- A test's own output forging the report, or making the reader hang or crash.

## Approaches considered

| | What | Trade-off |
|---|---|---|
| A. As recorded | Read pnpm, yarn and workspaces first. | A jest or vitest project installs and still says "no test command", so it unlocks almost nothing visible. |
| **B. Test command first (chosen)** | Add `node-jest` and `node-vitest`, then the lockfile readers one at a time. | A step sideways from the recorded item, but it is the part that decides whether the check says anything about a JavaScript project at all, and it works today for every npm-lockfile project. |
| C. Both at once | One slice. | Large; a review of it would be shallow. |

Inside B, three ways to get a result out of the box:

| | What | Trade-off |
|---|---|---|
| **B1. The runner's built-in JSON (chosen)** | jest `--json`, vitest `--reporter=json`; read the **last line of standard output**. | Both runners have it and it is documented. A big report (more than about 800 tests) is longer than the 200,000 bytes the sandbox keeps, so it is cut and **said** to be cut. |
| B2. A reporter of ours | A small fixed file, mounted read-only, that prints a compact result. | Solves the size, but it must match each runner's reporter API across versions (vitest 1, 2 and 3 differ) and it runs next to the project's code. More to break. |
| B3. TAP | What `node --test` already uses. | **Measured and rejected:** vitest's TAP puts a changing `# time=...ms` in every name, and mocha's has no ` - ` after `not ok`; the existing reader would misread both. jest has no TAP reporter. |

## What was measured (real box: Docker in WSL, the real install, the real network)

On 2026-12-10, a project with two passing tests and one failing test per runner, installed by `PackageInstaller` from a real lockfile (jest 29: 268 packages; vitest 3: 101), then run in the locked test box (no network, read-only root, packages mounted read-only at `/node_modules`):

- **Both runners work in the box as it is**, including vitest's native `esbuild` (the copier keeps no executable bit and skips links, so `node_modules/.bin/jest` does not exist: the runner is started by its real file, `node /node_modules/jest/bin/jest.js` and `node /node_modules/vitest/vitest.mjs`).
- **The JSON is one line on standard output** and jest's human report is on standard error; vitest prints nothing to standard error.
- **A test that writes to standard output (`process.stdout.write`) puts its line BEFORE the JSON.** So the reader takes the last line, never the whole of standard output. (`console.log` goes to standard error in jest, and is not printed in vitest's JSON mode.)
- **The two shapes are the same** where it matters: `numTotalTests`, `numFailedTests`, `numPassedTests`, and `testResults[]` with `name`, `status`, `message` and `assertionResults[]` (`fullName`, `status`). One reader serves both.
- **Versions.** jest 29.7 and 30.5 work with the command below. **vitest needs `--configLoader=runner`** (without it vite writes a temporary file next to `node_modules`, which is read-only in the box), and that option exists only from **vitest 3.1**: 3.0.9 and 2.x refuse it. **vitest 4.1 works. vitest 5.1 does not**: its JSON reporter makes a folder `.vitest/json` inside the project, which is read-only in the box, so it crashes and prints no report at all. So vitest is offered only from 3.1 up to 4.x, and the page says why when it is not (`runner_problem`).
- **jest with no test files prints no JSON at all**, only the line `No tests found, exiting with code 1` on standard error; a config that cannot load prints on standard error only. Neither can be told from "the report was lost" without reading standard error, so the check reads that one line (and says "jest found no tests.").
- A **test file that cannot be loaded** (a missing import) is a `testResults` entry with `status: "failed"`, **no** `assertionResults` and a message ("Cannot find module './x'"). It must be a named failure of its own, or a change that breaks an import would look like "fewer tests".
- jest calls a skipped test `pending`, vitest `skipped`; both have `todo`.
- `/tmp` use was 32 KB (jest) and 0 (vitest), far under the box's 16 MB.

## The design

**Commands** (`conductor/checks.py`, both with the Node image and `kind = "node"`):

- `node-jest`: `node /node_modules/jest/bin/jest.js --ci --json --runInBand --watchman=false --coverage=false --forceExit`. `--ci` never writes a snapshot (the copy is read-only); `--runInBand` runs in one process (the box has 512 MB and a process limit); no watchman; no coverage (a project's config may turn it on and it writes a folder); `--forceExit` so a test that leaves a handle open does not hold the run until the time limit after its results were printed. The project's own `jest.config` is used (that is what makes TypeScript work); it is the project's code, run only in the box.
- `node-vitest`: `node /node_modules/vitest/vitest.mjs run --reporter=json --no-color --no-file-parallelism --coverage.enabled=false --configLoader=runner`. `run` is one pass, not watch; the JSON reporter replaces the project's; files one at a time for the same memory reason; `--configLoader=runner` so the project's `vitest.config` is read without vite writing a file next to `node_modules` (measured, vitest 3.1 or newer).

**Reading** (`conductor/check_parse.py::parse_jest_json`): the last non-empty line of standard output must be one JSON object (no `NaN`, no number that is not finite, nesting and size bounded, any decode error is "not read"). Shape rules, all of them required: the three counts are real integers; `testResults` is a list of objects with a text `name`, a `status` and an `assertionResults` list; every assertion has a text `fullName` and a status from the runners' own set. Anything else is **not parsed**. A failing test is named `<path>::<full name>` (the box's `/skill/` prefix removed, so two runs name it alike); a test file that failed without a failing test is named `<path> (suite failed)`. The list of names is **incomplete** (and therefore never compared as if it were whole) when the number of failing tests read is not `numFailedTests`, or when a name is too long or not plain text. `ran` is the runner's `numTotalTests`. A missing module is read from the failed files' own messages.

**Streams** (`checks._run_suite`): a command that reports in JSON (`SuiteCommand.json_report`) is read from **standard output only**, so a line a test wrote to standard error can never be taken for the report; a missing module is also looked for in standard error (a config that cannot load prints there and no report follows). The output shown to the person is standard error when there is any (jest's own report) and otherwise standard output. When there is no report, standard error decides: jest's "No tests found" line is "no tests" (never a pass), and a missing module is read from it.

**A report that was cut**: when the sandbox kept only the start of a long report, the check says the report was longer than the bytes the sandbox keeps, instead of "not the test runner's own".

**Offers** (`conductor/check_copy.py`, `builder/check_request.py`): a folder with test files named like jest's and vitest's (`*.test.*` and `*.spec.*` for `js jsx mjs cjs ts tsx mts cts`, anything of those kinds in `__tests__`) is offered `node-jest` and `node-vitest`, and each is **offered only where that runner is among the project's own packages** (the check never adds a package the project did not list), exactly like `python-pytest`. One function, `check_request.package_problem`, answers for the page's list (`offers`) and for the server's refusal (`request_for`), so they cannot disagree (a test tries every combination). A vitest outside 3.1 to 4.x is listed as not offered with `runner_problem`'s sentence. The cap on offers is raised from 12 to **20**, because a folder of JavaScript tests can now be offered three commands and the cut is made before the project's packages are looked at. The packages come from the strict reader that already exists (`conductor/deps.py`): top-level `jest` and `vitest` in `dependencies` or `devDependencies` that the lockfile also holds. Because the runner comes from the install, **Install must be ticked** for these two, as for pytest. `node-test` is offered as before.

**The page** (`frontend/src/lib/taskCheck.ts`, `runChecks.ts`, `types.ts`): labels, short names, and the "has to be one of the project's packages, so tick Install" rule written once for pytest, jest and vitest.

## Limits, said out loud

- A file named just `test.js` or `spec.ts` (jest also finds these) is not recognised as a jest test: only `*.test.*`, `*.spec.*` and scripts in `__tests__`.
- vitest 5 and later, and vitest before 3.1, are refused with a sentence, not run.
- jest is not held to a version: it was measured at 29.7 and 30.5; any other version whose report cannot be read ends as "could not run", which is never a pass.
- A report longer than the sandbox's 200,000 bytes (roughly 800 tests) cannot be read: "could not run", with that reason.
- jest and vitest only; Python 3.13 / Node 22 only, whatever the project targets.
- vitest's output box shows the JSON the runner printed, not a summary.
- A project whose runner is not at `jest/bin/jest.js` or `vitest/vitest.mjs` (very old or very new majors) says "cannot find module" and "could not run".
- A project's tests that need a compiled native package, a database or the network are "could not run" or failures, like any other.

## Left to the builder

Names of the new test files and fixtures; the exact wording of the new sentences (pinned by tests); how the two runners' not-offered reasons are listed. **My call:** a runner the project does not list is shown with its reason, exactly as pytest already is for a Python project; hiding one runner's line when the other is offered would have been a second rule to explain, and the line is what tells a person why their runner is missing.
