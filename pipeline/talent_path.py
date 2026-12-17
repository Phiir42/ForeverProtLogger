"""Order for the talent points from the saved build to level 60, using described event encounters.

The snapshot's talent tree gives every talent's tab, row, rank and rank text. A talent in row r, the top row being 0,
needs 5 x r points in its tab (the saved tree's rows imply it). The arrows between talents aren't saved; the ones
talent_tree.PREREQUISITES lists are checked. Each build is run in each fight with paired event trials:
threat and damage taken per second. A build's value is its change against the saved build, in Stamina equivalents (the
unit of the item scores): percent reduction in survival cost plus percent threat, over the same for one point of
Stamina, averaged
over the fights. Stats, spell ranks and enemies stay the export's at every level; only the talents change.

The search goes one point per level. Each level's best builds (--beam) are extended by every open point. They also
start the runs of points that pay late: every rank left of one talent, and the points that open a closed row plus
the first rank of a talent in it. The order chosen is the one whose builds are worth most summed over the levels
they are played at, with the last build counted --end-weight times (default: once per point spent, so the build
kept at the end weighs as much as all the levels before it).

Per-rank numbers come from the saved rank text where a rank is taken (or rank 1's text at rank 0), taken as the
same for every rank:
- Iron Creed raises Holy Strike threat by 10% and cuts damage taken for six seconds by 2% per rank.
  The level 52 snapshot has rank 3 and the Alcaz physical hits verify its reduction.
- Toughness: armor from items +2%, on the armor of the equipped items, enchants and active set bonuses when the
  export's item records give it, else on all armor (slightly high).
- Anticipation: Defense +4, so dodge, parry, block and being missed +0.16% each, being crit -0.16%.
- Shieldsworn reduces Holy Strike cooldown by four seconds and triggers Holy Shield and Shield Specialization.
- Deflection: parry +1%.
- Sanctified Judgement: Judgement returns rank/3 chance x 20% per rank of Seal of Fury's cost. Swift Judgement
  is taken not to.
- Sacred Arbiter: Holy Strike damage +20%. Refreshing Judgement effects adds nothing here: the simulator's white
  swings already keep Judgement of the Crusader up.
- Divine Strength: Strength +2%; Divine Intellect: Intellect +2%.
- Improved Seals: seal and Judgement damage +3%.
- Holy Conduit discounts Consecration, Exorcism, Holy Wrath and Hammer of Wrath by 20% per rank.
- Benediction, Improved Judgement and Conviction use the saved cost, cooldown and critical chance text.
- Vindication uses the event proc assumption in talent_effects.py.
Every other talent has no value here and is never picked; the report lists them.

--nearby N compares builds instead of ordering points: every legal build within N moved points of the saved one
(talent_tree.VARIED's six talents), for the saved point budget and for each budget Legacy's Talented ranks would
add (--legacy-points), valued in the same fights.
"""
import argparse
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import fpl_common
from pipeline.generated import write_atomic
from pipeline.talent_planning import MOBS, MAX_LEVEL, STEP, nearby, orders, report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--sv", type=Path)
    parser.add_argument("--mobs", type=int, nargs="+", default=list(MOBS))
    parser.add_argument("--length", type=float)
    parser.add_argument("--start-mana", type=float)
    parser.add_argument("--step", type=float, default=STEP, help=argparse.SUPPRESS)
    parser.add_argument("--beam", type=int, default=6, help="Builds extended at each level")
    parser.add_argument("--end-weight", type=float, metavar="LEVELS",
                        help="Levels the last build counts for when choosing the order (default: one per level "
                             "before it)")
    parser.add_argument("--priorities", type=int, default=12,
                        help="Priorities kept from each probe build for the search (0: run every priority)")
    parser.add_argument("--to-level", type=int, default=MAX_LEVEL)
    parser.add_argument("--drop", metavar="TALENT",
                        help="Also price the order with this talent's points freed, such as \"Pursuit of Justice\"")
    parser.add_argument("--iron-creed-reduction", type=float, metavar="PERCENT",
                        help="Iron Creed's damage reduction per rank (default: the rank text's)")
    parser.add_argument("--threat-weight", type=float, default=1.0,
                        help="Percent threat counted per percent reduction in survival cost (default 1)")
    parser.add_argument("--shared-cooldown", action="store_true",
                        help="Low case: Shieldsworn's Shield Specialization proc shares the blocks' 3 s cooldown")
    parser.add_argument("--jobs", type=int, default=1, help="Processes to run builds in")
    parser.add_argument("--nearby", type=int, metavar="MOVES", choices=range(6),
                        help="Compare the builds within this many moved points of the saved one instead of "
                             "ordering the points to --to-level")
    parser.add_argument("--legacy-points", type=int, choices=range(17), default=16,
                        help="With --nearby: Legacy points assumed for the larger point budgets (0: saved budget only)")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    context_args = (args.inputs, args.sv, args.mobs, args.length, args.start_mana, args.step, args.shared_cooldown,
                    args.iron_creed_reduction, args.threat_weight)
    try:
        if args.nearby is not None:
            text = nearby(context_args, args.nearby, args.legacy_points, args.priorities, args.jobs)
        else:
            ctx, level, results = orders(context_args, args.to_level, args.drop, args.priorities, args.beam,
                                         args.end_weight, args.jobs)
            text = "\n".join(report(ctx, result, level, dropped,
                                    f"Talent order without {dropped}" if dropped else None)
                             for dropped, result in results)
    except (ValueError, OSError, KeyError, fpl_common.Stop) as exc:
        parser.exit(2, f"Cannot price the talents: {exc!r}\n")
    if args.report:
        write_atomic(args.report, text)
        print(f"-> {args.report}")
    else:
        print(text)


if __name__ == "__main__":
    main()
