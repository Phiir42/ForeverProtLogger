"""After each dungeon run, compare what the evidence before the run predicted with what the run did.

A run is one dungeon in one combat log (the dungeon history's session and zone) with MIN_RUN_PULLS or more pulls.
It counts as finished SETTLE_S after its last pull. For each finished run that has no row file yet,
holdout_runs.run_rows cuts the dungeon history, the enemy kinds and the projections of unrecorded dungeons at the
run's session and plays two predictions with the installed advice: "forecast", the run's dungeon (its catalog
projection on a first visit, its earlier pulls otherwise), and "planner", the near-level pulls the gear scores and
the advice are built from. The run's own pulls are played the same way, so the difference is the cost of not having
seen the run with the simulator held fixed, and once more with other seeds for the noise floor. The log's pulls are
replayed with the casts made and with the advice.

Outputs, under inputs/auto: after-run/rows/<session>_<zone>.json (holdout_runs rows), after-run/<session>_<zone>.md
(the run's summary), after-run.md (the newest summary and a list of the earlier ones) and weight-errors.json, each
stat's error in Stamina equivalents measured on every row file, which encounter_scores uses for the gear score
margins in place of its constants.

disagreement_report analyses each run before its report is written, because the review's tips come from it, and
disagreement_report.auto then does any run still without one: where your casts and the advice disagreed, what each
disagreement was worth in the replay and how far the log supports it (play_disagreements.py), written to
disagreements/<session>_<zone>.json and disagreements.md and added to the run's summary.

The background refresh (fpl_refresh.py --watch) starts `after_run.py --auto` while no save waits to be built and
stops it when one arrives; the next quiet moment starts it again.
"""
import argparse
import json
from pathlib import Path
import sys
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import disagreement_report
from pipeline.run_predictions import WORK, auto, pending, summary


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--auto", action="store_true", help="report every finished run that has no report yet")
    ap.add_argument("--pending", action="store_true", help="list the finished runs that have no report yet")
    ap.add_argument("--summary", type=Path, help="print the summary of a row file in after-run/rows")
    ap.add_argument("--disagreements", nargs="*", metavar="SESSION ZONE",
                    help="rebuild disagreements.md; with a session key and zone, analyse that run first")
    args = ap.parse_args()
    if args.pending:
        for r in pending():
            print(f"{r['session']} {r['zone']}: {r['pulls']} pulls")
    elif args.summary:
        errors = json.loads((WORK / "weight-errors.json").read_text(encoding="utf-8")) \
            if (WORK / "weight-errors.json").is_file() else None
        for row in json.loads(args.summary.read_text(encoding="utf-8"))["rows"]:
            print(summary(row, errors))
    elif args.disagreements is not None:
        disagreements(args.disagreements)
    elif args.auto:
        reported = auto(tips=disagreement_report.run_patterns)
        disagreement_report.auto()
        sys.exit(0 if reported is not None else 1)
    else:
        ap.print_help()


def disagreements(given):
    """Rebuild disagreements.md and add missing after-run sections, after analysing the run named by [session, zone]
    when given."""
    if given and len(given) != 2:
        sys.exit("--disagreements takes a session key and a zone, or nothing")
    if given:
        from pipeline import fpl_common
        sessions = json.loads((WORK / "dungeon-history.json").read_text(encoding="utf-8"))["sessions"]
        doc = disagreement_report.run_file(dict(session=given[0], zone=given[1]), fpl_common.load_constants(), sessions)
        print("no replayable pull" if doc is None else f"analysed {len(doc['pulls'])} pulls")
    disagreement_report.publish()
    dr = disagreement_report
    print(dr.WORK / dr.REPORT if dr.run_paths() else "no run files")


if __name__ == "__main__":
    main()
