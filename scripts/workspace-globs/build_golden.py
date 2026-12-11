"""Merge the real tools' answers into backend/tests/fixtures/workspace_globs/golden.json (data: never edited by hand)."""
import json, re, sys
from pathlib import Path
S = Path(sys.argv[1])
js = (S / "ask_tools.js").read_text(encoding="utf-8")
block = js[js.index("const MANIFESTS = ["): js.index("];", js.index("const MANIFESTS = ["))]
manifests = re.findall(r'"([^"]+)"', block)
cases = json.load(open(S / "stage1_all.json"))
seen = {tuple(c["list"]) for c in cases}
for i in range(4):
    for c in json.load(open(S / f"gout2_{i}.json")):
        if tuple(c["list"]) not in seen:
            seen.add(tuple(c["list"])); cases.append(c)
import random
drops_all = json.load(open(S / "drops_out.json"))
yes = [d for d in drops_all if d[2]]; no = [d for d in drops_all if not d[2]]
rng = random.Random(11)
drops = [[i, e, 1] for i, e, _ in yes[:1500]] + [[i, e, 0] for i, e, _ in rng.sample(no, min(len(no), 2500))]  # every kind of pair, kept small
index = {m: n for n, m in enumerate(manifests)}
def enc(answer):
    """A tool's answer as numbers into `manifests` (-1 is the project's own folder, written '' by npm); a string stays as it is (a tool that failed)."""
    return answer if isinstance(answer, str) else sorted(index[f] if f else -1 for f in answer)
out = {
    "about": "Answers of the REAL tools (npm 10.9.9 @npmcli/map-workspaces, Yarn 1.22.22 `workspaces info`, pnpm 9.15.9 `ls -r`) for the same tree; made by the scripts in docs/workspace-globs.md. Data: never edited by hand. "
            "npm lists '' (the project's own folder) when a list has `**` alone; pnpm's answers leave the project itself out. A yarn answer of \"SKIP\" means the list has a `!` entry, which Yarn 1 ignores, so it was not asked. "
            "Answers are numbers into `manifests` (-1 is the project itself). drops: [inclusion text, exclusion, whether npm's own minimatch says the exclusion's pattern matches the inclusion's text].",
    "manifests": manifests,
    "cases": [{"list": c["list"], "npm": enc(c["npm"]), "yarn": enc(c["yarn"]), "pnpm": enc(c["pnpm"])} for c in cases],
    "drops": drops,
}
target = Path(sys.argv[2])
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
print(len(manifests), "manifests;", len(out["cases"]), "cases;", len(drops), "drop pairs;", target.stat().st_size, "bytes")
