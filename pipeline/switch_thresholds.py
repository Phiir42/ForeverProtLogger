"""Measure the thresholds at which the addon's Auto objective changes the order it shows.

RotationAdvice.lua (advise, R.pressure) switches from the Threat order to Survival when your health falls below a
share of maximum, to Sustain when the highest party threat projected three seconds ahead is under a share of yours,
to Threat ("Build threat") when it is at or above 95% of yours, and to Speed when you are solo and the enemy is a
number of levels below you. This script replays recorded pulls with policies that make the same switches at
different thresholds and reports what each threshold does to the owner's objective: lowest health (the group's
healer modeled where a party member healed you), then damage taken, then threat, then damage.

Every policy plays a pull with the same dice (common seeds), so the differences between thresholds are paired.
The orders are the installed RotationData.lua's: the profile's priority is Threat, plans[band] holds Speed,
Sustain and Survival. Hammer of Wrath is appended where the spellbook has it, as Rotation.lua does.

Recorded pulls keep each enemy's recorded departure, so a faster order shows as more damage, not a shorter pull.
The solo Speed comparison instead gives each enemy its recorded maximum health and lets it die from your damage.

Run once per export (--inputs) or per set of combat logs (--template, --logs) to write rows, then once over the
row files for the report.
"""
import argparse
import json
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline.switch_trials import experiment_row, report, unique, wisdom_rows


def main():
    from pipeline import replay_experiment as rx
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    rx.add_arguments(parser, "Trials per pull and policy")
    parser.add_argument("--wisdom", action="store_true",
                        help="With --inputs: print the Seal of Wisdom against Fury table at low mana and stop")
    args = parser.parse_args()
    if args.wisdom:
        consts, data, db = rx.load_export(args.inputs, args.sv)
        rows = wisdom_rows(data, db, consts)
        args.rows[0].write_text(json.dumps(rows), encoding="utf-8")
        for r in rows:
            print(r)
        return
    if args.inputs or args.logs:
        rows = rx.replay_rows(args, parser, lambda orders: experiment_row(orders, args.runs))
        rx.write_rows(args.rows[0], args.runs, rows)
        return
    rows = unique([row for f in rx.read_files(args.rows) for row in f["rows"]])
    rx.emit("\n".join(report(rows)) + "\n", args.out)


if __name__ == "__main__":
    main()
