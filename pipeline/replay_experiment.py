"""Command line shared by the scripts that replay recorded pulls with policies and report on the rows.

switch_thresholds.py, defensive_thresholds.py and advice_vs_play.py each run in two steps: once per export
(--inputs) or per set of combat logs (--template, --logs) to write a row file, then once over the row files for the
report. This module defines those flags, loads the export or the logs, plays every pull with the script's row_for
function (sim_errors.pull_rows or log_sheet_replays.log_rows) and writes the report.
"""
import json
from pathlib import Path

from model import model_modes
from pipeline import locations
from pipeline import fpl_common
from pipeline import fpl_sv
# The pull-size bands of RotationData.lua's profiles, by the number of enemies attacking you.
BANDS = ("1 attacker", "2-4 attackers", "5+ attackers")
DUO_BAND, GROUND = BANDS[1], "Consecration"


def load_orders(path):
    """{band: {objective: (order, keep Holy Shield's mana before Consecration)}} from an installed RotationData.lua."""
    from pipeline import lua_data
    data = lua_data.read_table(Path(path), "FPLRotationData")
    out = {}
    for profile in data["profiles"]:
        label = profile.get("label")
        if label not in BANDS:
            continue
        plans = data["plans"][label]
        # The band's own order keeps Holy Shield's mana before Consecration when its profile says reserve_shield
        # (RotationAdvice.groundReserve's "always"). Rotation.lua sets reserve_shield on the Survival variant only.
        out[label] = dict(threat=(tuple(profile["priority"]), bool(profile.get("reserve_shield"))),
                          **{k: (tuple(plans[k]["priority"]), k == "survival")
                             for k in ("speed", "sustain", "survival") if k in plans})
    return out


def orders_shown(path, run, sessions):
    """load_orders as the panel showed them in one recorded run ({session, zone}). In a dungeon beside one priest it adds
    Consecration last to every order for 2-4 enemies (RotationSolo.lua S.buildDuo)."""
    orders = load_orders(path)
    rows = [r for r in (sessions.get(run["session"]) or {}).get("rows", ()) if r.get("zone") == run["zone"]]
    beside = sum(1 for r in rows if r.get("partner") == "PRIEST")
    if beside * 2 > len(rows):
        orders[DUO_BAND] = {goal: (order if GROUND in order else (*order, GROUND), reserve)
                            for goal, (order, reserve) in orders[DUO_BAND].items()}
    return orders


def add_arguments(parser, runs_help):
    """The flags every replay experiment takes. runs_help says what one trial is in that script."""
    parser.add_argument("--rotation-data", type=Path, help="The installed RotationData.lua whose orders are played")
    parser.add_argument("--inputs", type=Path, help="A recorded export to replay")
    parser.add_argument("--sv", type=Path, help="Intact SavedVariables matching the export or the template")
    parser.add_argument("--template", type=Path, help="With --logs: an export whose snapshot is whole")
    parser.add_argument("--logs", type=Path, nargs="+", help="Combat logs to replay with their COMBATANT_INFO sheets")
    parser.add_argument("--runs", type=int, default=20, help=runs_help)
    parser.add_argument("--history", type=Path, default=locations.WORK / "dungeon-history.json",
                        help="The dungeon history the replays read enemy profiles from")
    parser.add_argument("--rows", type=Path, nargs="+", required=True,
                        help="With --inputs or --logs, the JSON file to write. Otherwise the row files to report on")
    parser.add_argument("--out", type=Path, help="Write the report here instead of printing it")


def load_export(path, sv=None):
    """(constants, export data, SavedVariables) for an export file. sv overrides the export's SavedVariables."""
    consts = fpl_common.load_constants()
    data = model_modes.load_inputs(path)
    db = fpl_sv.load_sv(sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
    return consts, data, db


def history(path, consts):
    """The recorded sessions of this character in the dungeon history at path."""
    from pipeline import rotation_cumulative
    return rotation_cumulative.history_sessions(path, consts["character"]["guid"])


def replay_rows(args, parser, row_for_orders):
    """Rows for every pull of --inputs, or of every log in --logs against --template. row_for_orders(orders) gives
    the script's row_for function for the orders in --rotation-data."""
    if not args.rotation_data or len(args.rows) != 1:
        parser.error("replaying needs --rotation-data and one --rows file")
    if not args.inputs and not args.template:
        parser.error("--logs needs --template")
    consts, data, db = load_export(args.inputs or args.template, args.sv)
    sessions = history(args.history, consts)
    row_for = row_for_orders(load_orders(args.rotation_data))
    if args.inputs:
        from pipeline import simulation_residuals
        return simulation_residuals.pull_rows(data, db, consts, runs=args.runs, sessions=sessions, row_for=row_for)
    from pipeline import recorded_encounters as lsr
    zones = {r["zone"] for s in sessions.values() for r in s["rows"]}
    template = lsr.Template(data, db, consts)
    rows = []
    for path in args.logs:
        rows += lsr.log_rows(template, path, zones, sessions, args.runs, row_for=row_for)
    return rows


def write_rows(path, runs, rows):
    path.write_text(json.dumps(dict(runs=runs, rows=rows)), encoding="utf-8")
    print(f"{len(rows)} pulls written to {path}")


def read_files(paths):
    """The parsed row files."""
    return [json.loads(path.read_text(encoding="utf-8")) for path in paths]


def emit(text, out):
    """Write the report to out, or print it when out is None."""
    if out:
        out.write_text(text, encoding="utf-8")
    else:
        print(text)
