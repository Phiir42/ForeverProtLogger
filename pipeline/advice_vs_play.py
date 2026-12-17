"""Compare the addon's advice with the casts you made, on your recorded pulls.

Each recorded pull is played twice with the same dice (common seeds): once with your recorded casts, once with the
order the addon's Auto objective would have shown (switch_thresholds.Auto at the addon's thresholds: Survival under
50% health, Threat when party threat is urgent, Sustain when it is under 80% of yours, otherwise the band's Threat
order from the installed RotationData.lua). Casts the advice does not choose (Hammer of Justice, Lay on Hands,
blessings, Righteous Fury) stay at their recorded times in both. Enemies keep their recorded swing times and
departures, so the difference shows as health, damage taken, threat, damage dealt and mana.

The report gives advice minus recorded per pull, by pack size, solo or grouped, and enemy level, and decides each
pull by the owner's objective in order: lowest health, then damage taken, then threat, then damage dealt, each
counted only past a tolerance.

Run once per export (--inputs) or set of combat logs (--template, --logs) to write rows, then once over the row
files for the report.
"""
import argparse
import json
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import switch_trials as st
from pipeline.replay_experiment import load_orders
from pipeline.advice_trials import chain, chain_lines, experiment_row, report


def main():
    from pipeline import replay_experiment as rx
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    rx.add_arguments(parser, "Trials per pull and way of playing")
    parser.add_argument("--chain", action="store_true",
                        help="With --inputs: play the run in order with mana carried between pulls instead")
    args = parser.parse_args()
    if args.inputs and args.chain:
        if not args.rotation_data or len(args.rows) != 1:
            parser.error("replaying needs --rotation-data and one --rows file")
        consts, data, db = rx.load_export(args.inputs, args.sv)
        result = chain(data, db, consts, load_orders(args.rotation_data), args.runs,
                       sessions=rx.history(args.history, consts))
        result["name"] = args.inputs.stem
        args.rows[0].write_text(json.dumps(dict(chain=result)), encoding="utf-8")
        print(f"{result['pulls']} pulls in order written to {args.rows[0]}")
        return
    if args.inputs or args.logs:
        rows = rx.replay_rows(args, parser, lambda orders: experiment_row(orders, args.runs))
        rx.write_rows(args.rows[0], args.runs, rows)
        return
    files = rx.read_files(args.rows)
    rows = st.unique([row for f in files for row in f.get("rows", ())])
    chains = [f["chain"] for f in files if "chain" in f]
    text = "\n".join(report(rows)) + "\n"
    if chains:
        text += "\n".join(chain_lines(chains)) + "\n"
    rx.emit(text, args.out)


if __name__ == "__main__":
    main()
