"""Order for the talent points from the saved build to level 60, priced on the event simulator (pull_sim).

The search in talent_planning.py compares builds on complete recorded and projected pulls near the character's
level. The event simulator uses the group healer, each band's installed order and each pull's level weight.
Every build uses the same trials. The differences can still vary with the sample and seed.

A build's value against the saved build is in the gear scores' unit, Stamina equivalents, per band:
    (scale x S + LAM x T) / (scale x S1)
- S = 100 x ln(survival cost of the saved build / the build's), the survival cost being live_encounters'
  (healer mana + lowest health missing + the group's damage, 15 December 2026).
- T = percent change in threat net of mana per second (mana at the rotation tables' threat per mana).
- S1 = S for one point of Stamina, measured the same way (STAMINA_STEP points, divided).
- scale = the danger scale (SURVIVAL_MEASURE "danger"): the enemies' damage per pull before mitigation over your
  health, at most 1.
The bands weigh by their pulls' level weights. A band whose installed order leaves Holy Strike out
also plays it with Holy Strike put in after Holy Shield; a build takes whichever is worth more there, since
Shieldsworn and Sacred Arbiter can bring Holy Strike into an order that left it out. The saved build is measured
on its own best order of the two the same way, so a talent is credited only with what it adds. Stats, spell ranks
and enemies stay the export's at every level.

Talent effects on the simulator (rank text numbers as talent_path.per_rank reads them):
- Sheet: Deflection, Toughness, Anticipation, Divine Strength, Divine Intellect, Conviction (talent_path.sheet_char).
- Sacred Arbiter: Holy Strike damage x (1 + 20% per rank); its threat follows the damage.
- Shieldsworn: Holy Strike's cooldown shorter by the text's seconds; a landed strike deals a Holy Shield hit while
  Holy Shield is up and returns Shield Specialization's mana without a charge or the internal cooldown.
  Blocking spells for 6 s is not modeled.
- Sanctified Judgement: a landed Judgement returns the judged seal's cost x 20% per rank, with chance 33% per rank
  (Wowhead /forever spell 1311074: 33/66/100% chance, 20/40/60%).
- Improved Seals: Seal of Fury and its Judgement damage +3% per rank.
- Improved Hammer of Justice: Hammer of Justice's cooldown shorter by 5 s per rank (it is first on 1 attacker).
- Iron Creed, Benediction, Improved Judgement, Holy Conduit: threat and damage reduction, costs, cooldown.
- Vindication: a landed white swing or Holy Strike applies it with VINDICATION_CHANCE for 30 s; the enemy's raw
  swings are smaller by the text's attack power over 14 x its swing time. With spread (tab targeting) your swings
  and Holy Strike go to an engaged enemy without it while your target has it.
- Events.full_tree, the rest (rank text numbers): Vengeance (rank% damage per stack after your crits, 5 stacks,
  30 s), Eye for an Eye, Spiritual Focus, Reverence, Consecrated Ground, Healing Light, Champion of the Light,
  Purifying Power, Divine Precision, Seal of Command, Holy Shock and Repentance (order variants in orders_for), and
  the Protection talents a build leaves out.
"""
import argparse
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import fpl_common
from pipeline.generated import write_atomic
from pipeline.talent_history import RUNS, Runner, orders, per_point, report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--sv", type=Path)
    parser.add_argument("--history", type=Path, required=True, help="dungeon-history.json")
    parser.add_argument("--rotation", type=Path, required=True, help="The installed RotationData.lua")
    parser.add_argument("--runs", type=int, default=RUNS, help="Runs per pull and build")
    parser.add_argument("--beam", type=int, default=4, help="Builds extended at each level")
    parser.add_argument("--threat-weight", type=float, default=1.0,
                        help="Percent threat counted per percent survival (default 1, the gear scores' LAM)")
    parser.add_argument("--drop", metavar="TALENT", help="Also price the order with this talent's points freed")
    parser.add_argument("--per-point", action="store_true",
                        help="Also list every open talent's value per point against the saved build")
    parser.add_argument("--jobs", type=int, default=1, help="Processes to run builds in")
    parser.add_argument("--full", action="store_true",
                        help="Offer every talent Events.full_tree prices (FULL_TREE), not only talent_path's")
    parser.add_argument("--boss", action="store_true", help="Add the single boss pulls as a band (1 attacker order)")
    parser.add_argument("--spread", action="store_true",
                        help="Vindication spread: white swings and Holy Strike go to an enemy without it")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    margs = (args.inputs, args.sv, args.history, args.rotation, args.runs, args.threat_weight, args.spread, args.boss,
             args.full)
    try:
        ctx, events, scorer, level, plans = orders(margs, drop=args.drop, beam=args.beam, jobs=args.jobs)
        text = "\n".join(report(ctx, events, scorer, result, level,
                                f"Talent order without {dropped}" if dropped else None, dropped)
                         for dropped, result in plans)
        if args.per_point:
            runner = Runner(ctx, events, args.jobs, margs)
            try:
                text += "\n## Value per point against the saved build\n\n" + per_point(ctx, events, scorer, runner,
                                                                                      dict(ctx.saved))
            finally:
                runner.close()
    except (ValueError, OSError, KeyError, fpl_common.Stop) as exc:
        parser.exit(2, f"Cannot price the talents: {exc!r}\n")
    if args.report:
        write_atomic(args.report, text)
        print(f"-> {args.report}")
    else:
        print(text)


if __name__ == "__main__":
    main()
