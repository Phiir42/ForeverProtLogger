"""Your mana carried through every recorded dungeon run (run_mana.py): how far the carried opening mana misses the
log's, and your casts against the installed advice over each whole run, without and with drinking.

For each finished run in the dungeon history whose combat log is on this PC, the run's replayable pulls are played in
order three ways: your casts carried absolutely (the replay's own mana, against the log's opening readings), your
casts anchored to the log, and the advice after your reaction and from your first action anchored the same way
(run_mana.whole_run). Writes inputs/auto/whole-run-mana.md (aggregate figures, no names) and a JSON row file beside
it.

  python pipeline/whole_run_mana.py [--runs 10] [--zones "Maraudon,..."] [--out FILE]
"""
import argparse
import json
import time
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import carried_runs as cr
from pipeline import fpl_common, fpl_sv
from pipeline import play_disagreements as pd
from pipeline import run_mana as rm
from pipeline import run_predictions as rp
from pipeline.replay_experiment import load_orders

WORK = rp.WORK
RUNS = 10


def run_row(cases, orders, changes):
    """The carry check and the whole-run ways of one run's [(ReplayCase, band)]."""
    plain = [c for c, _ in cases]
    reaction = pd.run_reaction(plain)
    chain = rm.Chain(plain, rm.links(plain, changes))
    base = chain.play()
    whole = rm.whole_run(chain, lambda way: pd.way_policies(plain, orders, reaction, way), base)
    seconds = sum(c.trace["length"] for c in plain)
    return dict(pulls=len(plain), seconds=round(seconds), check=rm.check(chain.play(absolute=True), chain),
                whole_run=rm.whole_run_summary(whole))


def rows(consts, sessions, runs=RUNS, zones=None, work=WORK):
    db = fpl_sv.load_sv(consts["paths"]["saved_variables"])
    template, _ = rp.template(consts, db, work)
    orders = load_orders(work / "RotationData.lua")
    out = []
    for run in sorted(rp.finished_runs(sessions, time.time()), key=lambda r: r["end"]):
        if zones and run["zone"] not in zones:
            continue
        log = rp.log_for(consts, run["session"])
        if log is None:
            continue
        cases = pd.collect_cases(template, log, run["zone"], sessions, runs)
        if len(cases) < 2:
            continue
        row = run_row(cases, orders, cr.own_mana(log, consts["character"]["guid"]))
        out.append(dict(row, zone=run["zone"], session=run["session"][:10]))
        print(f"{run['zone']} {run['session'][:10]}: {row['pulls']} pulls", flush=True)
    return out


def _cell(pair, base, pct=False, scale=1.0, fmt="+.0f"):
    if not pair or pair[0] is None:
        return "-"
    value, se = pair
    if pct:
        if not base:
            return "-"
        return f"{100 * value / base:+.1f}%" + ("" if se is None else f" ± {100 * se / base:.1f}")
    return format(scale * value, fmt) + ("" if se is None else f" ± {format(scale * se, fmt.lstrip('+'))}")


def report(found):
    lines = ["# Mana carried through whole runs", "",
             "Carry: your casts replayed pull by pull with the replay's own mana carried, against the log's opening "
             "mana on the pulls after each run's first (mean error and mean absolute error). Gap: the gap model alone "
             "from the log's ending mana of the pull before. The advice columns are the advice after your reaction "
             "less your casts over the whole run, anchored to the log's openings, ± two standard errors over paired "
             f"trials. With drinking, an opening under {rm.RESERVE:.0%} of maximum waits to drink up to it at "
             f"{rm.DRINK:.0%} of maximum a second (an assumption).", "",
             "| Run | Pulls | Maximum mana | Carry error | Gap error | Threat, no drinking | Damage taken | Survival "
             "(healer pools) | Lowest health | Threat, drinking | Drinking (s) |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    way = rm.WAYS[1]
    for r in found:
        c = r["check"]
        dry, wet = r["whole_run"]["no drinking"], r["whole_run"]["drinking"]
        v, w = dry[way]["vs_yours"], wet[way]["vs_yours"]
        carry = "-" if c["carry"][0] is None else f"{c['carry'][0]:+.0f} ({c['carry'][1]:.0f})"
        gap = "-" if c["gap"][0] is None else f"{c['gap'][0]:+.0f} ({c['gap'][1]:.0f})"
        lines.append(f"| {r['zone']} {r['session']} | {r['pulls']} | {c['top']} | {carry} | {gap} "
                     f"| {_cell(v['threat'], dry['yours']['threat'], pct=True)} "
                     f"| {_cell(v['taken'], dry['yours']['taken'], pct=True)} | {_cell(v['survival'], 0, fmt='+.2f')} "
                     f"| {_cell(v['lowest'], 0, scale=100, fmt='+.1f')} pts "
                     f"| {_cell(w['threat'], wet['yours']['threat'], pct=True)} | {_cell(w['wait'], 0)} |")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", type=int, default=RUNS, help="trials per pull")
    ap.add_argument("--zones", help="comma-separated dungeons (default: every one)")
    ap.add_argument("--out", type=Path, default=WORK / "whole-run-mana.md")
    args = ap.parse_args()
    consts = fpl_common.load_constants()
    sessions = json.loads((WORK / "dungeon-history.json").read_text(encoding="utf-8"))["sessions"]
    found = rows(consts, sessions, args.runs, set(args.zones.split(",")) if args.zones else None)
    args.out.write_text(report(found), encoding="utf-8")
    args.out.with_suffix(".json").write_text(json.dumps(found, default=str), encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
