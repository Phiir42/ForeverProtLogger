#!/usr/bin/env python3
"""Measure how much of each recorded pull you spend under a condition an item line names ("while affected by a
Bleed", "while Stunned"), per pull band, from the combat logs.

Every debuff a creature put on you (debuff_lines.scan) is joined by time to the pulls of the dungeon history
(dungeon-history.json rows: t0, t1, profile). A pull's share for a condition is the seconds any effect of that
condition was on you inside the pull over the pull's seconds; a band's share is the pull-seconds weighted mean over
eligible pulls with rotation_cumulative level weights. Bleed IDs come from Forever spell records.
The report lists observed debuff names with unweighted seconds.

Writes JSON {"pulls", "bands": {condition: {band: share}}, "seconds": {band: pull seconds}, "effects": [...]}, which
pipeline/fpl_common.py loads into model/conditions.py (inputs/auto/conditions-on-you.json by default).

Usage: python pipeline/condition_uptime.py --logs "<WoW>/_forever_/Logs" --history inputs/auto/dungeon-history.json
       [--since 2026-11-01] [--min-level 41] [--out inputs/auto/conditions-on-you.json] [--report out.md]
"""
import argparse
import json
from pathlib import Path
import sys

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline.condition_shares import CONDITIONS, OUT, history_rows, summary
from pipeline import debuff_lines
from pipeline import fpl_common
from pipeline.generated import write_atomic


def report(data):
    lines = ["# Conditions on you in recorded pulls", "", f"{data['pulls']} pulls.", "",
             "| Condition | " + " | ".join(data["seconds"]) + " |", "|---|" + "---:|" * len(data["seconds"])]
    for c, shares in data["bands"].items():
        lines.append(f"| {c} | " + " | ".join(f"{shares.get(b, 0):.2%}" for b in data["seconds"]) + " |")
    lines.append("| Bleed damage/s | " + " | ".join(f"{data['bleed_dps'][b]:.3f}" for b in data["seconds"]) + " |")
    lines += ["", "Debuffs on you during pulls (seconds; the condition each counts for):", ""]
    for name, s in data["effects"][:80]:
        kind = next((c for c, n in CONDITIONS.items() if name in n), "")
        lines.append(f"- {name}: {s:.0f} s {kind}")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--logs", nargs="+", required=True, help="combat log files or folders")
    ap.add_argument("--history", type=Path, required=True, help="dungeon-history.json")
    ap.add_argument("--since", help="only logs started on or after this date (YYYY-MM-DD)")
    ap.add_argument("--min-level", type=int, default=0, help="only pulls at or above this level")
    ap.add_argument("--guid", help="your player GUID (default: the character in config/local.yaml)")
    ap.add_argument("--out", type=Path, default=OUT, help="the JSON file model/conditions.py reads")
    ap.add_argument("--report", type=Path, help="also write a Markdown report")
    args = ap.parse_args(argv)
    guid = args.guid or fpl_common.load_constants()["character"]["guid"]
    rows = history_rows(args.history, args.min_level)
    effects = []
    for path in debuff_lines.log_paths(args.logs, args.since):
        with open(path, encoding="utf-8", errors="replace") as fh:
            effects.extend(debuff_lines.scan(fh, guid)["effects"])
    data = summary(rows, effects)
    write_atomic(args.out, json.dumps(data, indent=1))
    text = report(data)
    if args.report:
        write_atomic(args.report, text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
