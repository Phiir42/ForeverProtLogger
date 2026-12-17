"""Shared command line and level-weighted fights for conditional ability comparisons."""
import argparse
from pathlib import Path

from pipeline import enemy_lifetimes
from pipeline import score_tables as gear
from pipeline import pull_replay as replay
from pipeline import rotation_character as rt
from pipeline.generated import write_atomic
from pipeline import fpl_common
from pipeline import fpl_sv
from model import model_modes
from pipeline import rotation_cumulative as history


def bands(ch, sessions):
    """Use the same sampled pulls, character and checked priority for every spell."""
    if not sessions:
        raise ValueError("Need the character's dungeon history.")
    from pipeline import live_encounters
    level = ch.char["LEVEL"]
    summaries = history.summarize(history.weigh(sessions, level), level)
    cumulative = live_encounters.rotation_orders(ch, sessions)
    for label in history.PACKS:
        band = cumulative["bands"].get(label)
        if not band or band["faults"]:
            continue
        choice = live_encounters.choice(band)
        summary = summaries[label]
        fight = dict(ch.fight, **summary["fight"])
        fight.update(MOB_ARMOR=rt.af.mob_armor(fight["MOB_LVL"]), N_MOBS=summary["mobs"])
        setup = enemy_lifetimes.calibrated(replay.event_setup(ch, fight), summary)
        cases = [replay.described_pull(setup, fight, s["mobs"], s["seconds"], s["start"], first_death=1)
                 for s in summary["shapes"]]
        yield label, summary, choice, cases


def run(report, description, extra=()):
    """extra holds (flag, argparse keywords) pairs; each value goes to report as a keyword named by its dest."""
    parser = argparse.ArgumentParser(description=description)
    for flag, options in extra:
        parser.add_argument(flag, **options)
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--sv", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--runs", type=int, default=40, help="Paired trials per fight, a computation limit")
    parser.add_argument("--seed", type=int, default=0)
    gear.history_argument(parser)
    args = parser.parse_args()
    try:
        cfg = fpl_common.load_constants()
        data = model_modes.load_inputs(args.inputs)
        db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or cfg["paths"]["saved_variables"])
        sessions = history.planning_sessions(args.history, cfg["character"]["guid"])
        more = {flag.lstrip("-").replace("-", "_"): None for flag, _ in extra}
        more = {key: getattr(args, key) for key in more}
        text = report(rt.Character(data, db, cfg), sessions, args.runs, args.seed, **more)
        if args.report:
            write_atomic(args.report, text)
        else:
            print(text, end="")
    except (OSError, ValueError, fpl_common.Stop) as exc:
        parser.error(str(exc))
