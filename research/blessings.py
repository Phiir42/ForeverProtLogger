"""What each blessing is worth on you, and what a teammate's extra damage is worth to the group.

    python -m research.blessings --inputs C:\\CharacterExport\\inputs\\auto --out blessings.md --json blessings.json
        [--sample N] [--runs-of "Zul'Farrak,Maraudon" --trials 10]

Decision: which of Kings, Might and Wisdom you should cast on yourself and on each party member. Three questions:

1. The planned character on the recorded pulls of each size, with Kings, Might, Wisdom or no blessing of yours. The
   same pulls and random rolls for each (flip_trials.measured), judged by the build's own rule (live_encounters.select).
2. The same pulls with the rest of the group doing 5% and 10% more damage. The slope turns a teammate's extra damage
   from Might or Kings into the healer's mana, your threat and seconds, so the blessings of one member compare in one unit.
3. Whole recorded runs with the mana carried from pull to pull (run_mana.Chain) and the installed advice playing them
   (--runs-of), because Wisdom also works between pulls, which one pull at a time leaves out.

The inputs folder is only read. The report holds means without player, enemy or log names.
"""
from __future__ import annotations

import argparse
from dataclasses import replace
import json
import math
from pathlib import Path

from model import encounter_scores, model_modes
from pipeline import carried_runs as cr
from pipeline import fpl_common, fpl_sv, gear_trials, item_events, score_tables
from pipeline import live_encounters as le
from pipeline import mana_strategies as ms
from pipeline import play_disagreements as pd
from pipeline import run_mana as rm
from pipeline import run_predictions as rp
from pipeline.generated import write_atomic
from pipeline.replay_experiment import load_orders
from pipeline.survival_cost import TAKEN_RATE
from research import flip_trials

KINGS, OFF = "Blessing of Kings", "off"
# The group's extra damage tried in question 2. A judgement: one member's blessing adds less than 5% to the group's
# damage, and 10% checks that the effect is close to a straight line.
MORE = (.05, .10)
SELF_SEED, PARTY_SEED = 9000, 9500


def character(files):
    """The planned character of the export, as flip_trials.load makes it."""
    consts = fpl_common.load_constants()
    with flip_trials._beside(files.history.parent):
        return le.rt.Character(model_modes.load_inputs(files.export), fpl_sv.load_sv(files.saved), consts)


def own_changes(ch):
    """{blessing: item points it adds to the planned character, which wears Kings}."""
    kings = ch.char.get("KINGS") or ch.data["ASSUMPTIONS"].get("KINGS")
    kings = kings["value"] if isinstance(kings, dict) else kings
    return {name: encounter_scores._as_points(delta, kings or 1.)
            for name, (_, delta) in score_tables.blessing_swaps(ch.snap, ch.data).items()}


def with_points(ch, sheet, points):
    """The sheet with these item points on it."""
    if not any(points.values()):
        return sheet
    steps = ch.model.stat_steps(sheet.char, {}, sheet.talents, sheet.values)
    return gear_trials.changed(sheet, item_events.sheet_delta(steps, points), 1)


def blessed(ch, cases, points):
    """The cases with these points on your sheet. A pull opens with the same share of the changed mana pool."""
    out = []
    for w, (sheet, enc, start) in cases:
        new = with_points(ch, sheet, points)
        mana = start.mana * new.char["MANA"] / sheet.char["MANA"]
        out.append((w, (new, enc, replace(start, mana=mana))))
    return out


def stronger(cases, more):
    """The cases with every teammate's recorded damage larger by the share `more`, as it falls on each enemy."""
    out = []
    for w, (sheet, enc, start) in cases:
        mobs = tuple(m if m.party is None else replace(m, party=replace(
            m.party, totals=tuple(x * (1 + more) for x in m.party.totals), tail_dps=m.party.tail_dps * (1 + more)))
            for m in enc.mobs)
        out.append((w, (sheet, replace(enc, mobs=mobs), start)))
    return out


def _no_effects(rows):
    for row in rows:
        row["effect_se"] = 0.


def played(world, band, arms, seed):
    """[row] per arm of cases, with cost: its survival cost with the group's damage counted against the first arm's
    maximum health. The rule divides that damage by your health, which would credit Stamina with your teammates' hits."""
    found = flip_trials.measured(le.select, [(cases, band.key) for cases in arms], band.stride * seed, world.mana_value,
                                 _no_effects)
    hp = arms[0][0][1][0].char["HP"]
    out = []
    for i, (row, cases) in enumerate(zip(found.rows, arms, strict=True)):
        own = cases[0][1][0].char["HP"]
        cost = row["survival"] + TAKEN_RATE * row["group_taken"] * (1 / hp - 1 / own)
        out.append({k: row[k] for k in ("survival", "healer_mana", "lowest", "taken", "group_taken", "seconds", "threat",
                                        "value", "dps", "spend", "died")}
                   | dict(cost=cost, cost_se=found.cost_se[i][0], value_se=found.value_se[i][0], hp=own,
                          picked=i == found.decided, runs=found.runs))
    return out


def one_pull(ch, world):
    """Questions 1 and 2 for every pull size."""
    own = own_changes(ch)
    names = [KINGS, *(n for n in own if n not in (KINGS, OFF)), OFF]
    out = {}
    for name, band in world.bands.items():
        mine = played(world, band, [blessed(ch, band.cases, own[n]) for n in names], SELF_SEED)
        group = played(world, band, [stronger(band.cases, x) for x in (0., *MORE)], PARTY_SEED)
        dealt = [math.fsum(w * m.party.totals[-1] for w, (_, enc, _) in band.cases for m in enc.mobs
                           if m.party and m.party.totals) / math.fsum(w for w, _ in band.cases)]
        out[name] = dict(pulls=len(band.cases), own=dict(zip(names, mine, strict=True)),
                         group=dict(zip(("0", *map(str, MORE)), group, strict=True)), party_damage=dealt[0])
        print(name, "done", flush=True)
    return out


class Blessed(rm.Chain):
    """A run under another blessing. Each later pull opens at its recorded mana plus what this run carries more than
    the reference run, each with its own regeneration in the gap."""

    def __init__(self, base, cases):
        links = [replace(link, setup=case.setup) for link, case in zip(base.links, cases, strict=True)]
        super().__init__(cases, links, outside=base.outside)
        self.base = base

    def opening(self, i, carry, ref, drink):
        case, before = self.cases[i], self.base.cases[i]
        top = case.setup.char["MANA"]
        if carry is None or i in self.first:
            return case.start.mana * top / before.setup.char["MANA"], 0.
        return min(top, max(0., case.start.mana + self.gap(i, carry) - self.base.gap(i, ref))), 0.


def run_arms(ch, cases, changes, orders):
    """{blessing: per-trial totals} over one run, the installed advice playing it, against Kings."""
    own = own_changes(ch)
    base = rm.Chain(cases, rm.links(cases, changes))
    reaction = pd.run_reaction(cases)
    engaged = [i for i, c in enumerate(cases) if pd.engaged(c)]

    def policies(of):
        return {i: ms.strategy_policy("advice", None, orders, of[i], reaction) for i in engaged}
    reference = base.play()
    out = {KINGS: rm.totals(base.play(policies=policies(cases), anchor=reference), cases)}
    for name, points in own.items():
        if name == KINGS:
            continue
        changed = [replace(c, setup=with_points(ch, c.setup, points)) for c in cases]
        chain = Blessed(base, changed)
        out[name] = rm.totals(chain.play(policies=policies(changed), anchor=reference), changed)
    return out


RUN_MEASURES = ("survival", "lowest", "taken", "threat", "dealt", "time", "low", "empty", "deaths")


def over_runs(ch, zones, trials, work, since, before):
    """Question 3: for each recorded run, each blessing's change against Kings with two standard errors."""
    consts = fpl_common.load_constants()
    db = fpl_sv.load_sv(consts["paths"]["saved_variables"])
    template, _ = rp.template(consts, db, work)
    sessions = json.loads((work / "dungeon-history.json").read_text(encoding="utf-8"))["sessions"]
    orders = load_orders(work / "RotationData.lua")
    out = []
    for run in sorted(rp.finished_runs(sessions, math.inf), key=lambda r: r["end"]):
        if run["zone"] not in zones or not since <= run["session"][:10] < before:
            continue
        log = rp.log_for(consts, run["session"])
        cases = [c for c, _ in pd.collect_cases(template, log, run["zone"], sessions, trials)] if log else []
        if len(cases) < 2:
            continue
        arms = run_arms(ch, cases, cr.own_mana(log, consts["character"]["guid"]), orders)
        if arms[KINGS][0]["survival"] is None:      # a run without a group healer has no survival cost
            continue
        out.append(dict(zone=run["zone"], date=run["session"][:10], pulls=len(cases), arms={
            name: dict(mean={k: rm.mean_of(t, k) for k in RUN_MEASURES},
                       change={k: rm.paired(t, arms[KINGS], k) for k in RUN_MEASURES}) for name, t in arms.items()}))
        print(run["zone"], run["session"][:10], len(cases), "pulls", flush=True)
    return out


def _percent(a, b):
    return f"{100 * (a / b - 1):+.1f}%" if b else "-"


def _mean(values, weights):
    return math.fsum(v * w for v, w in zip(values, weights, strict=True)) / math.fsum(weights)


def report(pulls, runs):
    lines = ["# Blessings", ""]
    if pulls:
        lines += ["## On you, one pull at a time", "", "Survival cost against Kings (lower is better, ± two standard "
                  "errors of the rolls), in shares of Kings' cost. The group's damage counts against the same health "
                  "for every blessing.", "",
                  "| Pulls | Blessing | Health | Survival cost | Healer mana | Lowest health | Net threat | Damage | Seconds "
                  "| Rule's pick |", "|---|---|---:|---:|---:|---:|---:|---:|---:|---|"]
        for band, r in pulls.items():
            base = r["own"][KINGS]
            for name, x in r["own"].items():
                lines.append(f"| {band} ({r['pulls']}) | {name.removeprefix('Blessing of ')} | {x['hp']:,.0f} | "
                             f"{_percent(x['cost'], base['cost'])} ± {200 * x['cost_se'] / base['cost']:.1f} | "
                             f"{x['healer_mana']:.3f} | {100 * x['lowest']:.1f}% | {_percent(x['value'], base['value'])} | "
                             f"{_percent(x['dps'], base['dps'])} | {x['seconds']:.1f} | {'yes' if x['picked'] else ''} |")
        lines += ["", "## The rest of the group deals more damage", "",
                  "| Pulls | More | Survival cost | Healer mana | Damage you take | Group's hits | Net threat | Seconds |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|"]
        for band, r in pulls.items():
            base = r["group"]["0"]
            for more, x in r["group"].items():
                lines.append(f"| {band} | {float(more):.0%} | {x['cost']:.4f} ({_percent(x['cost'], base['cost'])} ± "
                             f"{200 * x['cost_se'] / base['cost']:.1f}) | {x['healer_mana']:.4f} | "
                             f"{_percent(x['taken'], base['taken'])} | {_percent(x['group_taken'], base['group_taken'])} | "
                             f"{_percent(x['value'], base['value'])} | {x['seconds']:.2f} |")
    if runs:
        lines += ["", "## On you, whole runs with the mana carried", "",
                  "| Run | Blessing | Survival cost | Lowest health | Threat | Damage | Time (s) | Openings under 30% |",
                  "|---|---|---:|---:|---:|---:|---:|---:|"]
        for r in runs:
            base = r["arms"][KINGS]["mean"]
            for name, x in r["arms"].items():
                d = x["change"]
                lines.append(f"| {r['zone']} {r['date']} ({r['pulls']}) | {name.removeprefix('Blessing of ')} | "
                             f"{x['mean']['survival']:.2f} ({d['survival'][0]:+.2f} ± {d['survival'][1]:.2f}) | "
                             f"{100 * d['lowest'][0]:+.2f} pts | {100 * d['threat'][0] / base['threat']:+.1f}% | "
                             f"{100 * d['dealt'][0] / base['dealt']:+.1f}% | {d['time'][0]:+.1f} | {d['low'][0]:+.1f} |")
        lines += ["", "Mean over runs, each weighted by its pulls:", ""]
        pulls_of = [r["pulls"] for r in runs]
        for name in runs[0]["arms"]:
            cost = [r["arms"][name]["change"]["survival"][0] / r["arms"][KINGS]["mean"]["survival"] for r in runs]
            threat = [r["arms"][name]["change"]["threat"][0] / r["arms"][KINGS]["mean"]["threat"] for r in runs]
            lines.append(f"- {name.removeprefix('Blessing of ')}: survival cost {100 * _mean(cost, pulls_of):+.1f}%, threat "
                         f"{100 * _mean(threat, pulls_of):+.1f}%, lower cost than Kings in {sum(c < 0 for c in cost)} of "
                         f"{len(runs)} runs")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inputs", type=Path, required=True, help="the folder flip_maps reads; only read")
    ap.add_argument("--sample", type=int, help="at most this many pulls of each size")
    ap.add_argument("--runs-of", help="comma-separated dungeons whose recorded runs play question 3")
    ap.add_argument("--since", default="", help="first date (YYYY-MM-DD) of question 3's runs")
    ap.add_argument("--before", default="9999", help="question 3 stops before this date (YYYY-MM-DD)")
    ap.add_argument("--trials", type=int, default=6, help="trials a pull in question 3")
    ap.add_argument("--no-pulls", action="store_true", help="leave out questions 1 and 2")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--json", type=Path, required=True)
    args = ap.parse_args(argv)
    for path in (args.out, args.json):
        if path.resolve().is_relative_to(args.inputs.resolve()):
            ap.error("write the report outside the inputs folder")
    files = flip_trials.find(args.inputs)
    ch = character(files)
    pulls = {} if args.no_pulls else one_pull(ch, flip_trials.load(files, sample=args.sample, gear=False))
    runs = (over_runs(ch, set(args.runs_of.split(",")), args.trials, args.inputs, args.since, args.before)
            if args.runs_of else [])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(args.json, json.dumps(dict(pulls=pulls, runs=runs), indent=1))
    write_atomic(args.out, report(pulls, runs))


if __name__ == "__main__":
    main()
