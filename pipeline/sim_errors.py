"""Where the pull simulator disagrees with the log, by mechanic and by group of pulls.

Each recorded pull of an export is replayed with the recorded casts, swing times, hit sizes and facing, so
a difference comes from the simulator's rules (avoidance, block, armor, absorbs, procs, damage formulas)
and not from predicting the timeline. For each measure the log's value is one draw. If the rules are
right it comes from the simulated distribution, so over a group of pulls

    z = (sum of simulated means - sum of logged values) / sqrt(sum of simulated variances)

is approximately standard normal for independent pulls with enough observations. Small samples and rare
effects can violate this approximation. A separate table lists discrepancies with no simulated variation.

Run once per export to write that export's rows, then once more over the row files for the report.
"""
import json
from collections import Counter
from pathlib import Path
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import locations
from pipeline import fpl_common
from pipeline import fpl_sv
from model import model_modes
from pipeline.simulation_residuals import breakdown, lines, pull_rows


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--inputs", type=Path, help="A recorded export to replay; its rows go to the --rows file")
    parser.add_argument("--sv", type=Path, help="Intact SavedVariables matching the export")
    parser.add_argument("--runs", type=int, default=200, help="Trials per pull")
    parser.add_argument("--history", type=Path, default=locations.WORK / "dungeon-history.json",
                        help="Dungeon history that names the dual wielding enemies")
    parser.add_argument("--rows", type=Path, nargs="+", required=True,
                        help="With --inputs, the JSON file to write. Without it, the row files to report on")
    parser.add_argument("--out", type=Path, help="Write the report here instead of printing it")
    args = parser.parse_args()
    if args.inputs:
        if args.runs < 2 or len(args.rows) != 1:
            parser.error("--inputs needs one --rows file and at least 2 runs")
        consts = fpl_common.load_constants()
        data = model_modes.load_inputs(args.inputs)
        db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
        from pipeline import rotation_cumulative
        sessions = rotation_cumulative.history_sessions(args.history, consts["character"]["guid"])
        rows = pull_rows(data, db, consts, runs=args.runs, sessions=sessions)
        args.rows[0].write_text(json.dumps(dict(runs=args.runs, rows=rows)), encoding="utf-8")
        print(f"{len(rows)} pulls written to {args.rows[0]}")
        return
    files = [json.loads(path.read_text(encoding="utf-8")) for path in args.rows]
    rows = [row for f in files for row in f["rows"]]
    seen = Counter((r["log"], r["index"]) for r in rows)
    if any(n > 1 for n in seen.values()):
        raise SystemExit("A pull appears in more than one row file")
    text = "\n".join(lines(breakdown(rows), rows, min(f["runs"] for f in files))) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
