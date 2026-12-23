"""Build finite-health encounters from native enemy HP and damage, and audit recorded kill times."""
from pathlib import Path
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import locations
from pipeline import fpl_common
from pipeline import fpl_sv
from model import model_modes
from pipeline import rotation_cumulative as history
from pipeline.enemy_lifetimes import audit, validate_casts


if __name__ == "__main__":
    import argparse
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", type=Path, default=locations.WORK / "dungeon-history.json")
    parser.add_argument("--inputs", type=Path, help="Also validate simulated deaths on a recorded export")
    parser.add_argument("--sv", type=Path, help="Intact SavedVariables matching the export")
    parser.add_argument("--runs", type=int, default=200)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("Positive run count required")
    cfg = fpl_common.load_constants()
    sessions = history.history_sessions(args.history, cfg["character"]["guid"])
    rows = [r for session in (sessions or {}).values() for r in session["rows"]]
    if not rows or any("heals" not in e for r in rows for e in r["enemies"]):
        raise SystemExit("Refresh dungeon_history.py before the health audit")
    report = dict(sessions=len(sessions), **audit(rows))
    if args.inputs:
        data = model_modes.load_inputs(args.inputs)
        db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or cfg["paths"]["saved_variables"])
        report["recorded_casts"] = validate_casts(data, db, cfg, args.runs, sessions)
    print(json.dumps(report, indent=2))
