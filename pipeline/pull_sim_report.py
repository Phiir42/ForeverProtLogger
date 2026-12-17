"""Whole-pull simulation (model/pull_sim.py) from an fpl_export.py file.

  pull_sim_report.py --inputs EXPORT --validate [--report FILE] [--json FILE]
      Replay every recorded pull of the export and compare with the combat log. Each replay takes from the log
      what the dice do not decide: which enemies were there, their levels, armor, arrival and death, the times of
      their swings and the size of their hits before armor, your casts and their times, the stretches without
      your melee, which enemies stood in Consecration, and mana from outside (totems, potions). It simulates what
      the dice decide: your hits and crits, the enemies' misses, your dodges, parries and blocks, Holy Shield,
      Redoubt, Reckoning, Light's Fury absorbs and Shield Specialization's mana.

  pull_sim_report.py --inputs EXPORT --advise [--addon-data FILE] [--report FILE] [--json FILE]
      Play the same recorded pulls with every priority order instead of your casts, per encounter group (each
      boss, packs of 1, 2-4 and 5+ attackers), and pick the order with the most threat that takes no more damage
      than your recorded casts do in the same simulation. --addon-data writes the picks as the addon's
      RotationData.lua.

  pull_sim_report.py --inputs EXPORT [--mob-level 45] [--mobs 1 3 5] [--length 40] [--level 40] [--report FILE]
      Play a described pull with every priority order and rank them. --level plays it as a character of another
      level: the ranks, their costs and the abilities learned follow the level.

The character, talents and spellbook come from the export and SavedVariables. Ability damage comes from
ability_formulas.py (--values formula, the default) or from the export's log values (--values log).
"""
import argparse
from pathlib import Path
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import fpl_common
from pipeline import fpl_sv
from model import model_modes
from pipeline.generated import lua, write_atomic
from pipeline import recordings
from pipeline.replay_validation import validation_lines
from pipeline.priority_comparison import advice_lines, description_lines
from pipeline import rotation_observations as observations
from pipeline.rotation_cumulative import history_sessions
from pipeline import rotation_table
from pipeline import rotation_character as theory
from pipeline.pull_replay import advise, describe, report_json, validate


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inputs", required=True, help="an fpl_export.py file")
    ap.add_argument("--sv", help="SavedVariables file (default: config/constants.yaml paths.saved_variables)")
    ap.add_argument("--log", action="append", help="combat log file; repeat for several (default: the logs folder)")
    ap.add_argument("--validate", action="store_true", help="replay the export's recorded pulls against the log")
    ap.add_argument("--swing-check", action="store_true", help="also replay with recorded enemy outcomes in --validate")
    ap.add_argument("--weapon-check", action="store_true", help="also replay without using observed white hit sizes")
    ap.add_argument("--history", type=Path, default=Path(fpl_common.REPO) / "inputs/auto/dungeon-history.json",
                    help="dungeon history for identifying dual wielders in validation")
    ap.add_argument("--advise", action="store_true",
                    help="play the recorded pulls with every priority order and pick one per encounter group")
    ap.add_argument("--addon-data", help="with --advise: also write the picks as the addon's RotationData.lua")
    ap.add_argument("--values", choices=("formula", "log"), default="formula",
                    help="ability damage from ability_formulas.py or from the export's log values")
    ap.add_argument("--sheet", choices=("recorded", "buff_independent"), default="recorded",
                    help="the export's character sheet to use")
    ap.add_argument("--set", nargs="*", default=[], metavar="KEY=VALUE",
                    help="replace a character or fight value of the export, e.g. SP=150 MOB_RAW_HIT=300")
    ap.add_argument("--level", type=float, help="play a described pull as a character of this level")
    ap.add_argument("--mob-level", type=float, help="enemy level of a described pull (default: the export's)")
    ap.add_argument("--mobs", type=int, nargs="+", default=[1, 3, 5], help="enemy counts of the described pulls")
    ap.add_argument("--length", type=float, default=40.0, help="seconds a described pull lasts")
    ap.add_argument("--start-mana", type=float, default=0.8, help="share of your mana a described pull opens with")
    ap.add_argument("--armor", type=float, help="enemy armor of a described pull (default: the level's)")
    ap.add_argument("--runs", type=int, help="simulated runs per pull (default: 200 to validate, 30 to advise, 100 "
                    "for a described pull)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--report", help="write the report to this file instead of printing it")
    ap.add_argument("--json", help="also write the numbers to this file")
    args = ap.parse_args()
    if args.swing_check and not args.validate:
        ap.error("--swing-check requires --validate")
    if args.weapon_check and not args.validate:
        ap.error("--weapon-check requires --validate")
    consts = fpl_common.load_constants()
    data = model_modes.load_inputs(args.inputs)
    db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
    overrides = theory.parse_overrides(args.set)
    if args.level is not None:
        overrides["LEVEL"] = args.level
    formulas = args.values == "formula"
    try:
        if args.validate:
            sessions = history_sessions(args.history, consts["character"]["guid"])
            result = validate(data, db, consts, args.log, formulas, args.runs or 200, args.seed, args.sheet, overrides,
                              sessions=sessions, check_swings=args.swing_check, check_weapon=args.weapon_check)
            lines = validation_lines(result, Path(args.inputs).name)
        elif args.advise:
            result = advise(data, db, consts, args.log, formulas, args.runs or 30, args.seed, args.sheet, overrides)
            lines = advice_lines(result)
            if args.addon_data:
                snap, _, _ = recordings.saved_character(data, db, consts)
                table = rotation_table.addon_data(result, consts, observations.replay_spells(snap))
                write_atomic(Path(args.addon_data), "-- Generated locally by pipeline/pull_sim_report.py\n"
                                  "FPLRotationData = " + lua(table) + "\n")
        else:
            ch = theory.Character(data, db, consts, which=args.sheet, overrides=overrides)
            result = describe(ch, args.mob_level, args.mobs, args.length, args.start_mana, args.armor, formulas,
                              args.runs or 100, args.seed)
            lines = description_lines(result)
    except (ValueError, OSError, fpl_common.Stop) as exc:
        ap.exit(2, f"Cannot simulate: {exc}\n")
    text = "\n".join(lines) + "\n"
    if args.report:
        write_atomic(Path(args.report), text)
    else:
        print(text)
    if args.json:
        write_atomic(Path(args.json), report_json(result))


if __name__ == "__main__":
    main()
