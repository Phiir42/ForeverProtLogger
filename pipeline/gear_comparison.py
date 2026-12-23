"""Compare rate and event stat changes on the cumulative rotation's melee pulls."""
import argparse
from pathlib import Path
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import locations
from pipeline import rotation_cumulative as history
from pipeline import healer_observations
from pipeline import fpl_common
from pipeline import fpl_sv
from model import model_modes
from pipeline.gear_trials import CONTROLS, report, rt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--history", type=Path, default=locations.WORK / "dungeon-history.json")
    parser.add_argument("--exposure", action="store_true", help="Check attack power against every accepted roster")
    parser.add_argument("--sample-blocks", action="store_true", help="Use simulated blocked hits in the rate model")
    parser.add_argument("--control", action="append", choices=sorted(CONTROLS), default=[],
                        help="Remove one effect from the event simulation; repeat for several")
    parser.add_argument("--healer", action="store_true",
                        help="Model the group healer and measure survival by how low health falls")
    parser.add_argument("--runs", type=int, default=100)
    args = parser.parse_args()
    cfg = fpl_common.load_constants()
    data = model_modes.load_inputs(args.inputs)
    db = fpl_sv.load_sv(data.get("saved_variables") or cfg["paths"]["saved_variables"])
    sessions = history.planning_sessions(args.history, cfg["character"]["guid"])
    if args.runs < 1 or not sessions:
        parser.error("Positive run count and matching dungeon history required")
    print("\n".join(report(rt.Character(data, db, cfg), sessions, args.runs, args.sample_blocks, args.exposure,
                           tuple(args.control), healer_observations.GROUP_HEALER if args.healer else None)))
