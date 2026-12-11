# Scripts that made the evidence of slice BS (workspace lists with `**` and `!`)

These are the programs that asked the REAL npm, Yarn 1 and pnpm what a `workspaces` list means, and wrote down their answers. The tests in `backend/tests/` only read what they wrote
(`backend/tests/fixtures/workspace_globs/golden.json` and the three `*-workspaces-globs` lockfile projects); nothing here runs in a test, and nothing here is part of the product. The story and the
numbers are in [docs/workspace-globs.md](../../docs/workspace-globs.md).

Everything runs inside a `node:22-slim` container (npm 10.9.9 is in the image; Yarn 1.22.22 and pnpm 9.15.9 are installed from the public registry), so it needs a Docker that runs Linux containers and the network.
The work folder holds only generated files; use a new one each time.

## The three lockfile projects (`backend/tests/fixtures/lockfiles/{npm-workspaces,yarn1-workspaces,pnpm9-workspaces}-globs`)

```
docker run --rm -v <work folder>:/w -w /w node:22-slim sh /w/gen_lockfiles.sh      # copy gen_lockfiles.sh into the work folder first
```

It writes `out/npm`, `out/yarn` and `out/pnpm`: one project each (`packages/a`, `packages/b`, `packages/nested/c`, and `packages/skip`, left out by the list for npm and pnpm; Yarn 1 ignores `!`, so its
project has no `skip` folder), with the lockfile the tool wrote. The fixtures are those folders without `node_modules`.

## The golden file (`backend/tests/fixtures/workspace_globs/golden.json`)

From `backend/`, with a work folder `W` that holds `ask_tools.js`, `drops.js` and `run_in_container.sh` (copy them there):

```
PYTHONPATH=. python ../scripts/workspace-globs/make_cases.py stage1 W        # the lists (gc0..3.json) and the pairs (drops_in.json)
docker run --rm -v W:/w -w /w node:22-slim sh /w/run_in_container.sh gout    # the tools' answers: gout0..3.json, drops_out.json
PYTHONPATH=. python ../scripts/workspace-globs/make_cases.py stage2 W        # round two: more lists, and the form npm is given for a `**` alone
docker run --rm -v W:/w -w /w node:22-slim sh /w/run_in_container.sh gout2_  # gout2_0..3.json
python ../scripts/workspace-globs/build_golden.py W tests/fixtures/workspace_globs/golden.json
```

`stage1` reproduces the same 693 lists and 14,400 pairs every time (seeds are fixed); `stage2` makes the same 126 more from round one's answers. A new version of a tool may answer differently: that is
the point of keeping the data and the scripts, and a changed answer is a finding to read, not a file to overwrite.
