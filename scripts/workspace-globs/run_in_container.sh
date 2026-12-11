#!/bin/sh
# Asks the real tools (npm 10.9 from the image, Yarn 1.22.22, pnpm 9.15.9) which folders each list names. Run INSIDE node:22-slim with the network, the work folder mounted at /w:
#   docker run --rm -v <work folder>:/w -w /w node:22-slim sh /w/run_in_container.sh gout      (round one)
#   ... sh /w/run_in_container.sh gout2_                                                       (round two)
# The work folder holds ask_tools.js, drops.js, gc0..3.json and drops_in.json (make_cases.py writes the last five).
set -e
prefix="$1"
mkdir -p /tools && cd /tools && npm init -y >/dev/null 2>&1 && npm install --no-audit --no-fund yarn@1.22.22 pnpm@9.15.9 >/dev/null 2>&1
echo "tools: yarn $(/tools/node_modules/.bin/yarn --version) pnpm $(/tools/node_modules/.bin/pnpm --version) npm $(npm --version)"
cd /w
node drops.js drops_in.json drops_out.json
for i in 0 1 2 3; do
  node ask_tools.js gc$i.json "$prefix$i.json" /tmp/proj$i > "log_$prefix$i.txt" 2>&1 &
done
wait
echo ALLDONE
