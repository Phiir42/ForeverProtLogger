#!/usr/bin/env python3
"""Line the addon's threat samples (0.3.0) up with the combat log.

    python pipeline/threat_join.py                          # every pull with threat samples
    python pipeline/threat_join.py --since 2026-12-12T20:00 --pull 31
    python pipeline/threat_join.py --lag-scan               # how well the samples line up, by time shift
    python pipeline/threat_join.py --csv threat.csv         # one row per interval, for your own analysis

For each pull that has threat samples and a combat log covering it, each change in your threat on your target is
shown beside what you did to that mob since the previous sample: damage by ability and school, misses, and what you
did that isn't aimed at a mob (heals, mana gains, buffs). Then, over all pulls, the intervals in which you did only
one kind of thing to the target give the threat change per point of damage for that ability.

The target of a sample is the mob its marker names. Forever's UnitGUID for a mob differs from the log's GUID for it
except in the unit type, map and NPC ID fields, so a marker is matched to a mob of its NPC ID that you touched in the
pull. When the game hides the GUID, the log can identify the mob you hit most with single-target attacks while that
target was set. The Righteous Fury check groups intervals by buff state.
"""
import argparse
import sys
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import fpl_common
from pipeline import fpl_sv
from pipeline.threat_observations import run


def main(argv=None):
    """Command line entry point."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sv", help="SavedVariables file (default: paths.saved_variables in constants.yaml)")
    ap.add_argument("--since", help="pulls starting at or after this local time, e.g. 2026-12-12T20:00")
    ap.add_argument("--until", help="pulls starting at or before this local time")
    ap.add_argument("--pull", type=int, nargs="+", help="only these pull ids")
    ap.add_argument("--logs", nargs="+", help="combat log files (default: the ones that cover the pulls)")
    ap.add_argument("--lag", type=float,
                    help="seconds added to sample times to meet log times (default in constants.yaml)")
    ap.add_argument("--lag-scan", action="store_true", help="how well the samples line up for a range of time shifts")
    ap.add_argument("--summary-only", action="store_true", help="only the summary, not every pull")
    ap.add_argument("--csv", help="write one row per interval to this file")
    ap.add_argument("--constants", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    consts = fpl_common.load_constants(args.constants)
    try:
        db = fpl_sv.load_sv(args.sv or consts["paths"]["saved_variables"])
        return run(db, consts, args)
    except fpl_common.Stop as e:
        print(f"threat_join: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
