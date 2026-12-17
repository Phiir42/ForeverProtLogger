#!/usr/bin/env python3
"""Measure Reckoning's proc chances from combat logs: procs per block and per critical hit taken, by talent rank.

Reckoning's tooltip (rank 5, 9 Dec): "a 40% chance after Blocking and a 100% chance after receiving a non-periodic
critical strike" to gain an extra attack; the 1.5 s lockout applies to blocks only. The gear and rotation models take
both chances from the tooltip (RECK_BLOCK, RECK_CRIT). This script checks them against the logs.

A proc is a Reckoning aura applied to you (SPELL_AURA_APPLIED or _APPLIED_DOSE). It is credited to a qualifying hit
you took within --window seconds before it that hasn't been credited yet: a crit first (non-periodic, melee or
spell, also one absorbed in full), else the latest block (a full block, or a hit with a blocked amount). A blocked
crit counts as a crit. A block within 1.5 s after a block proc can't proc and is left out of the blocks counted. A
hit absorbed in full that wasn't a crit doesn't say whether it was blocked: a proc after one is counted apart
("absorbed") and starts the block lockout, and such hits are in neither count.

The rank comes from the log's COMBATANT_INFO lines (written at boss pulls; Reckoning is talent node 105627). The
stretch of log between two of them has their rank when both agree; a stretch before the first one, after a rank
change, or in a log without one counts as rank "?".

Usage: python pipeline/reckoning_rate.py [--player Phiir] [--since 2026-12-09] [LOG ...]
Without LOG, every WoWCombatLog-*.txt in constants.yaml's combat_logs_dir.
"""
import argparse
import collections
import datetime as dt
import glob
import os
import sys
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import combatlog_lines
from pipeline.reckoning_observations import LOCKOUT_S, measure, row


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("logs", nargs="*")
    ap.add_argument("--player", default="Phiir")
    ap.add_argument("--since", help="only logs from this date on (YYYY-MM-DD, the log's first line)")
    ap.add_argument("--window", type=float, default=0.06, help="seconds between a hit and the proc it causes")
    args = ap.parse_args(argv)
    paths = args.logs
    if not paths:
        folder = combatlog_lines.read_constants()["paths"]["combat_logs_dir"]
        paths = sorted(glob.glob(os.path.join(folder, "WoWCombatLog-*.txt")))
    since = dt.date.fromisoformat(args.since) if args.since else None
    total: collections.defaultdict[int | str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    print(f"{'log, rank':40s} {'blocks':>6s} {'procs':>5s} {'per block':>16s} {'crits':>5s} {'procs':>5s} "
          f"{'per crit':>16s} {'absorbed':>8s} {'other':>5s}")
    for path in paths:
        m = measure(path, args.player, args.window)
        if not m["found_player"] or (since and m["date"] and dt.date.fromisoformat(m["date"]) < since):
            continue
        for rank, c in sorted(m["by_rank"].items(), key=lambda kv: str(kv[0])):
            if not any(c[k] for k in ("blocks", "crits", "full_absorbs", "unattributed_procs")):
                continue
            total[rank].update(c)
            print(row(f"{m['log']} r{rank}", c))
    for rank, c in sorted(total.items(), key=lambda kv: str(kv[0])):
        print(row(f"all, rank {rank}", c))
    lock = sum(c["blocks_in_lockout"] for c in total.values())
    print(f"Blocks left out for the {LOCKOUT_S} s lockout: {lock}. 'other': procs with no block or crit taken "
          f"within {args.window} s before them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
