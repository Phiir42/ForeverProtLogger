"""Predict whole dungeon runs from the evidence recorded before them, and measure the error against the run.

For a run of one dungeon in one combat log, everything the gear scores and ability orders are built from is cut
at the start of that run's session: the dungeon history's earlier sessions, enemy kind profiles fit on earlier
logs only, the projections of unrecorded dungeons built from those (upcoming_dungeons), and the boss spell catalog
with only the creature spell scan's earlier logs applied (boss_spell_model.before). Three predictions are
made from that evidence:

  every     the pulls the planner weighs at the run's character level, with each shape's enemies drawn from every
            weighted pull (rotation_cumulative.summarize with every_pull=True): the planner before shapes were
            limited to near levels
  level     the same weighted pulls with shapes drawn from pulls within LEVEL_GAP levels (summarize as the planner
            runs it): what the advice and gear scores assume
  dungeon   the run's own dungeon: its projection from the catalog when it had never been recorded, or its earlier
            recorded pulls when it had

Each prediction's fight shapes (rotation_cumulative.summarize, 24 per band) are played with the sheet of the run's
first pull and the installed advice (switch_thresholds.Auto over RotationData.lua), with the group healer when the
run had one. The run itself is played three ways:

  own pulls   the run's own dungeon-history pulls as fight shapes, played as the predictions are: the error of a
              prediction against this is what not having seen the run costs, with the simulator held fixed
  advice      the log's replayed pulls with the same advice (pull_sim_report replay encounters)
  recorded    the log's replayed pulls with the casts made (the simulator's own error; sim_errors.py)

and the log's values are read from the replayed pulls (replay_validation.observed). The run's own pulls are also
played with other seeds, which gives the noise floor of every comparison. Per attacker band the report
gives pull length, threat, damage dealt and damage taken per second, lowest health and mana spent per pull.

On the same shapes it also ranks candidate orders (live_encounters.variants of each band's Threat order plus its
Sustain and Survival orders) and stat steps (STAT_SCALE times stat_changes.stat_steps), so the report shows whether
the predicted run would have picked the same order and ordered the stats the same way as the run's own pulls.

Run once per combat log (--log) to write a row file, then once over the row files (--rows) for the report.
"""
import argparse
import json
from pathlib import Path
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import fpl_common
from pipeline import fpl_sv
from model import model_modes
from pipeline import enemy_observations as ep
from pipeline import upcoming_dungeons as up
from pipeline import weight_error_file
from pipeline.replay_experiment import load_orders
from pipeline.holdout_trials import report, run_rows


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--log", type=Path, help="A combat log whose dungeon runs are predicted")
    parser.add_argument("--zones", help="Comma-separated dungeons of the log (default: every one in the history)")
    parser.add_argument("--template", type=Path, help="An export whose snapshot is whole (log_sheet_replays)")
    parser.add_argument("--sv", type=Path, help="SavedVariables holding the template's snapshot")
    parser.add_argument("--rotation-data", type=Path, help="The installed RotationData.lua whose orders are played")
    parser.add_argument("--history", type=Path, default=Path(fpl_common.REPO) / "inputs/auto/dungeon-history.json")
    parser.add_argument("--scan", type=Path, default=Path(fpl_common.REPO) / "inputs/auto/enemy-scan.json")
    parser.add_argument("--boss-scan", type=Path, default=Path(fpl_common.REPO) / "inputs/auto/boss-spell-scan.json",
                        help="Creature spell scan (boss_spell_logs.scan); the projected bosses see only its logs "
                             "from before the run. Without the file they use the installed catalog")
    parser.add_argument("--runs", type=int, default=20, help="Trials per pull and way of playing")
    parser.add_argument("--jobs", type=int, default=1, help="Worker processes (POSIX only)")
    parser.add_argument("--rows", type=Path, nargs="+", required=True,
                        help="With --log, the JSON file to write. Otherwise the row files to report on")
    parser.add_argument("--out", type=Path, help="Write the report here instead of printing it")
    args = parser.parse_args()
    if args.log:
        if not (args.template and args.rotation_data) or len(args.rows) != 1:
            parser.error("--log needs --template, --rotation-data and one --rows file")
        from pipeline import recorded_encounters as lsr
        consts = fpl_common.load_constants()
        guid = consts["character"]["guid"]
        archive = json.loads(args.history.read_text(encoding="utf-8"))
        if archive.get("guid") != guid:
            parser.error("the dungeon history belongs to another character")
        sessions = archive["sessions"]
        scan = json.loads(args.scan.read_text(encoding="utf-8"))
        data = model_modes.load_inputs(args.template)
        db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
        key = ep.session_key(args.log.name)
        zones = set(args.zones.split(",")) if args.zones else {r["zone"] for r in sessions.get(key, {}).get("rows", [])
                                                                if r.get("zone")}
        held = None
        if args.boss_scan.exists():
            from pipeline import boss_spell_model
            held = boss_spell_model.before(args.boss_scan, key, archive, boss_spell_model.caster_levels(args.scan))
        else:
            print(f"No {args.boss_scan}: projected bosses use the installed catalog, which has seen this run")
        rows = run_rows(args.log, zones, sessions, scan, lsr.Template(data, db, consts),
                        load_orders(args.rotation_data),
                        args.runs, args.jobs, up.load_catalog(before=key), boss_spells=held)
        saved = dict(runs=args.runs, heals=weight_error_file.HEALS, rows=rows)
        args.rows[0].write_text(json.dumps(saved), encoding="utf-8")
        print(f"{len(rows)} runs written to {args.rows[0]}")
        return
    runs = sorted((r for path in args.rows for r in json.loads(path.read_text(encoding="utf-8"))["rows"]),
                  key=lambda r: (r["session"], r["zone"]))
    text = report(runs)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
