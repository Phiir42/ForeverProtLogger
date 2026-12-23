"""Replays of dungeon pulls that have no addon record or snapshot, with the character sheet read from the log.

The addon started recording on 9 December; the combat logs go back to 7 November. Those older logs give, at each
boss start, a COMBATANT_INFO line with your Strength, Agility, Stamina, Intellect, Spirit, armor, talents and
equipped item IDs, and on every event of yours the health, maximum health, attack power, spell power, armor and
mana. They do not give dodge, parry or block chance, crit, hit, defense, block value or the weapon. Those come from
the other pulls of the same session at the same level (leave one out), so no pull is replayed with values measured
on itself:

  dodge, parry   share of the swings from the front, less the model's 0.2 points per level of the attackers
  block          the same over swings with no Holy Shield or Redoubt up
  defense        5 x level + g (g >= 0), the g whose predicted enemy misses (all swings, plus the dual wield extra)
                 and crits (from level ENEMY_CRIT_LEVEL on) come closest to the counted ones
  hit            the smallest value whose predicted white misses come closest to the counted ones
  crit           share of white swings that crit, less the model's level term
  block value    the commonest amount a partial block took off
  weapon         white swing range before armor, with intervals grouped by main hand and level
  costs          price the recorded rank first, then use other pulls for missing or ambiguous costs
  passive mana   small gains inside the five-second rule in nearby pulls, separate from Mana Well
  Retribution    mean damage per hit less the model's spell power term

Ability damage comes from ability_formulas with the ranks a character of that level has learned (or the highest
rank cast in the log), from the tooltips of a whole snapshot (the template export's). Talents come from
COMBATANT_INFO at one value per rank. Pulls before the class tuning of 4 December get the stated pre-tuning
values (config patches). Spirit regeneration comes from the Spirit in COMBATANT_INFO.

The rows have sim_errors' layout; run sim_errors.py --rows over them for the report. See docs/tools/calibration.md.
"""
import argparse
import json
from pathlib import Path
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from model import model_modes
from pipeline import locations
from pipeline import fpl_common
from pipeline import fpl_sv
from pipeline import rotation_cumulative
from pipeline.recorded_encounters import MIN_GROUP, Template, log_rows


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--template", type=Path, required=True,
                        help="An export whose snapshot is whole (its spellbook gives the ranks and tooltips)")
    parser.add_argument("--sv", type=Path, help="SavedVariables holding the template's snapshot")
    parser.add_argument("--logs", type=Path, nargs="+", required=True, help="Combat logs to replay")
    parser.add_argument("--zones", help="Comma-separated zones (default: the dungeon history's)")
    parser.add_argument("--history", type=Path, default=locations.WORK / "dungeon-history.json")
    parser.add_argument("--runs", type=int, default=200, help="Trials per pull")
    parser.add_argument("--min-group", type=int, default=MIN_GROUP)
    parser.add_argument("--rows", type=Path, required=True, help="JSON file for the rows (sim_errors.py --rows)")
    args = parser.parse_args()
    consts = fpl_common.load_constants()
    data = model_modes.load_inputs(args.template)
    db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
    sessions = rotation_cumulative.history_sessions(args.history, consts["character"]["guid"])
    if args.zones:
        zones = set(args.zones.split(","))
    elif sessions:
        zones = {r["zone"] for s in sessions.values() for r in s["rows"]}
    else:
        parser.error("no dungeon history: give --zones")
    template = Template(data, db, consts)
    rows = []
    for path in args.logs:
        rows += log_rows(template, path, zones, sessions, args.runs, args.min_group)
    args.rows.write_text(json.dumps(dict(runs=args.runs, rows=rows)), encoding="utf-8")
    print(f"{len(rows)} pulls written to {args.rows}")


if __name__ == "__main__":
    main()
