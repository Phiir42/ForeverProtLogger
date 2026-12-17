#!/usr/bin/env python3
"""Build the stat model's inputs from ForeverProtLogger's saved data and the combat logs.

    python pipeline/fpl_export.py                    # latest snapshot; pulls since the last level-up or gear change
    python pipeline/fpl_export.py --list-snapshots   # saved snapshots and which pulls ran under each one
    python pipeline/fpl_export.py --since 2026-12-09T02:00 --instance "Zul'Farrak"
    python pipeline/fpl_export.py --snapshot 9 --min-mobs 3 --no-write

1. Reads ForeverProtLogger.lua from the SavedVariables path in constants.yaml (or --sv).
2. Takes the latest complete snapshot (or --snapshot) and a set of the addon's pulls: by default every pull
   since the last level-up or gear change; --since, --until, --instance and --min-mobs choose others. The
   combat numbers for those pulls come from the combat logs that cover them (parse_combatlog.py).
3. Writes inputs/fpl_inputs_<date>.json: CHAR as recorded and buff-independent, FIGHT, TALENTS and
   ASSUMPTIONS, the per-pull list (start mana, length) and the item records for the gear mode. Every value
   carries its source (snapshot, tooltip, items, snapshots:n=..., pulls:n=..., constants.yaml, model) and its
   sample size; values measured from the logs carry a standard error (bootstrap over pulls).
4. Prints how each value differs from the one hard-coded in model/forever_prot_weights_model.py, flagging
   changes larger than their standard error. It never edits the model.

Stops (exit status 2) and lists them when an active buff isn't in constants.yaml's buff table.
Exits with status 3 (run_rejected.EXIT_STATUS) when the selected run can't be exported: no matching pulls, none of
them in a combat log, or an unusable snapshot.
"""
import argparse
import sys

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import fpl_build


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sv", help="SavedVariables file (default: paths.saved_variables in constants.yaml)")
    snapshot_args = ap.add_mutually_exclusive_group()
    snapshot_args.add_argument("--snapshot", type=int, help="snapshot id (default: the latest complete one)")
    snapshot_args.add_argument("--list-snapshots", action="store_true",
                               help="list saved snapshots and their recorded pulls")
    ap.add_argument("--since", help="pulls starting at or after this local time, e.g. 2026-12-09T02:00")
    ap.add_argument("--until", help="pulls starting at or before this local time")
    ap.add_argument("--instance", help="only pulls in this instance (or zone); 'any' = any instance")
    ap.add_argument("--restored", action="store_true",
                    help="accept a slimmed --snapshot whose tooltips the text archive can fill (for replays only)")
    ap.add_argument("--min-mobs", type=int, default=0, help="only logged pulls with at least this many attackers")
    ap.add_argument("--logs", nargs="+",
                    help="explicit combat log files (default: overlapping current and archived logs)")
    ap.add_argument("--out", help="output file (default: inputs/fpl_inputs_<date>.json)")
    ap.add_argument("--no-write", action="store_true", help="don't write the JSON file")
    ap.add_argument("--no-diff", action="store_true", help="don't print the differences from the model")
    ap.add_argument("--bootstrap", type=int, help="bootstrap resamples (default: export.bootstrap_samples)")
    ap.add_argument("--model", help=argparse.SUPPRESS)
    ap.add_argument("--constants", help=argparse.SUPPRESS)
    return fpl_build.run(ap.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
