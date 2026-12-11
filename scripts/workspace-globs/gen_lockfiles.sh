#!/bin/sh
# Real npm 10, Yarn 1 and pnpm 9 lockfiles for a project whose workspace list uses `**` and `!` (run inside node:22-slim with the network).
set -e
tree() {
  # $1 = target dir, $2 = npm | yarn | pnpm
  d="$1"; mgr="$2"
  mkdir -p "$d/packages/a" "$d/packages/b" "$d/packages/nested/c" "$d/packages/skip"
  case "$mgr" in
    npm)  printf '{"name":"root","version":"1.0.0","private":true,"workspaces":["packages/**","!packages/skip"],"devDependencies":{"ms":"2.0.0"}}' > "$d/package.json"
          A='"b":"1.0.0"'; C='"@demo/a":"^1.0.0"' ;;
    yarn) printf '{"name":"root","version":"1.0.0","private":true,"workspaces":["packages/**"],"devDependencies":{"ms":"2.0.0"}}' > "$d/package.json"
          A='"b":"1.0.0"'; C='"@demo/a":"^1.0.0"' ;;
    pnpm) printf '{"name":"root","version":"1.0.0","private":true,"devDependencies":{"ms":"2.0.0"}}' > "$d/package.json"
          printf 'packages:\n  - "packages/**"\n  - "!packages/skip"\n' > "$d/pnpm-workspace.yaml"
          A='"b":"workspace:*"'; C='"@demo/a":"workspace:^"' ;;
  esac
  printf '{"name":"@demo/a","version":"1.0.0","dependencies":{%s,"ms":"2.0.0"}}' "$A" > "$d/packages/a/package.json"
  printf '{"name":"b","version":"1.0.0","dependencies":{"ms":"2.1.3"}}' > "$d/packages/b/package.json"
  printf '{"name":"c","version":"1.0.0","dependencies":{%s,"is-odd":"3.0.1"}}' "$C" > "$d/packages/nested/c/package.json"
  # a folder the list leaves out: it asks for a package nothing else asks for, so the lockfile shows at once whether the tool counted it
  if [ "$mgr" = yarn ]; then
    rm -rf "$d/packages/skip"
  else
    printf '{"name":"skipped","version":"1.0.0","dependencies":{"is-number":"7.0.0"}}' > "$d/packages/skip/package.json"
  fi
}
rm -rf /w/out && mkdir -p /w/out
tree /w/out/npm npm
(cd /w/out/npm && npm --version && npm install --package-lock-only --ignore-scripts 2>&1 | tail -3)
tree /w/out/yarn yarn
(cd /w/out/yarn && yarn --version && yarn install --ignore-scripts --non-interactive 2>&1 | tail -3)
tree /w/out/pnpm pnpm
(cd /w/out/pnpm && npx --yes pnpm@9.15.9 --version && npx --yes pnpm@9.15.9 install --lockfile-only 2>&1 | tail -3)
rm -rf /w/out/yarn/node_modules /w/out/yarn/packages/*/node_modules /w/out/yarn/packages/nested/*/node_modules /w/out/npm/node_modules
echo DONE
