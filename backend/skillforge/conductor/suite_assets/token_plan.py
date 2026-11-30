"""Prints the reading plan of an approved task plan and says when 80% of its token budget is used.

A fixed script: it is copied into every suite as it is, and the plan's numbers are in `../files/token-plan.json`, never in this file.
It reads that one JSON file and prints. It writes nothing, starts nothing and uses no network. Standard library only.

  python scripts/token_plan.py               the files to read, in order, with a running total and what is left of the budget
  python scripts/token_plan.py --used 4200   also says what share of the budget 4,200 tokens is; exits 2 at 80% or more

Token numbers are estimates (about 4 characters a token), not a measurement of what a model really used.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

STOP_AT_PERCENT = 80  # the plan's own stop trigger: "the reading budget is 80% used or exceeded"
DEFAULT_PLAN = Path(__file__).resolve().parent.parent / "files" / "token-plan.json"


def load(path: Path) -> dict:
    plan = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(plan, dict) or not isinstance(plan.get("budget"), int) or not isinstance(plan.get("reads"), list):
        raise ValueError("it has no budget or no list of files to read")
    return plan


def label(item: dict) -> str:
    return item["path"] + (f" {item['symbol']}" if item.get("symbol") else "") + (f" lines {item['lines']}" if item.get("lines") else "")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print the reading plan, and stop at 80% of its budget.")
    parser.add_argument("--plan", type=Path, default=DEFAULT_PLAN, help="the token-plan.json file (default: the one in this skill's files folder)")
    parser.add_argument("--used", type=int, default=None, help="tokens used so far")
    args = parser.parse_args(argv)
    try:
        plan = load(args.plan)
        reads = [(label(item), int(item["tokens"])) for item in plan["reads"]]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Could not read the token plan: {exc}", file=sys.stderr)
        return 1
    budget = plan["budget"]
    print(f"Reading plan (estimates, about 4 characters a token). Budget: {budget:,} tokens.")
    running = 0
    for number, (name, tokens) in enumerate(reads, 1):
        running += tokens
        print(f"{number:>3}. {name}  {tokens:,}  (running total {running:,})")
    if not reads:
        print("Nothing is planned to be read.")
    print(f"Planned reading: {running:,} of {budget:,} tokens; {max(budget - running, 0):,} left.")
    if args.used is None:
        return 0
    if budget <= 0 or args.used < 0:
        print("Cannot compare: the budget is not set, or the number used is negative.", file=sys.stderr)
        return 1
    print(f"Used so far: {args.used:,} of {budget:,} tokens ({args.used * 100 // budget}%).")
    if args.used * 100 >= budget * STOP_AT_PERCENT:
        print(f"STOP: {STOP_AT_PERCENT}% of the budget is used or exceeded. Ask the person before reading more.")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
