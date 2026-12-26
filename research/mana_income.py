"""What mana income is worth over a whole dungeon run, against what a replay of one pull at a time counts.

    python -m research.mana_income [--last 8] [--trials 20] [--sit FILE]

The gear scores play every pull from the same opening mana whatever you wear, so Spirit and mana per 5 s earn nothing
between pulls unless the opening is moved (gear_trials.rested). This plays the last recorded runs with the installed
advice four ways for each change: every pull from its recorded opening ("one"), from the opening that gear_trials.rested
gives ("rested", the scores' way), from one that counts regeneration in the pause only until the bar is full
("filled"), and with the mana carried from pull to pull ("carried"). The last column adds --price threat for each mana left at the end of the pulls to the first three, as the scores do, to compare them with the
threat of the carried run, where the next pull has spent it. --sit names a file of "epoch seconds, mana" lines: extra mana
that a rest between two pulls would have restored (research/cannibalize.py writes one). Prints Markdown.
"""
import argparse
import json
import math
import multiprocessing
import statistics
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

from model import pull_rules
from pipeline import carried_runs as cr
from pipeline import fpl_common, gear_trials, sim_pool
from pipeline import mana_strategies as ms
from pipeline import play_disagreements as pd
from pipeline import run_mana as rm
from pipeline import run_predictions as rp
from research import run_planner

# Steps large enough to stand out of the dice; the mana step is the one the gear scores price (gear_trials.MANA_STEP).
STEPS = (("Spirit", 40), ("MP5", 20), ("Intellect", 40), ("mana at each opening", 200))
KEYS = ("survival", "threat", "dealt", "taken")


def stepped(setup, name, amount):
    """The setup with `amount` more of a stat. Recorded pulls carry a measured Spirit regeneration, which a change of
    Spirit has to move by hand."""
    a = setup.values
    kings = a["KINGS"]
    delta = dict(Spirit=dict(SPI=kings), MP5=dict(MP5=1), Intellect=dict(INT=kings, MANA=a["MANA_PER_INT"] * kings))
    new = gear_trials.changed(setup, delta[name], amount)
    if name == "Spirit" and setup.spirit_mps is not None:
        new = replace(new, spirit_mps=setup.spirit_mps + a["SPI_REGEN"] * kings * amount)
    return new


def filled(start, before, after, rest, left):
    """gear_trials.rested, but regeneration stops at a full bar. left: the share of maximum mana when the last pull ended.
    Each sheet fills its own bar from there, so a long pause gives faster regeneration less and a larger bar more."""
    most, more = before.char["MANA"], after.char["MANA"]
    if start.mana >= most or not rest or left is None:
        return gear_trials.rested(start, before, after, rest)
    outside = max(0.0, rest - (pull_rules.FIVE_SECONDS - pull_rules.SPIRIT_LEAD))
    then, now = (min(top, left * most + always * rest + spirit * outside)
                 for top, (always, spirit) in ((most, pull_rules.regen(before)), (more, pull_rules.regen(after))))
    return replace(start, item_mana=start.item_mana + now - then)


class Income(rm.Chain):
    """A chain with other setups or with extra mana between pulls, anchored to the chain of the recorded ones."""

    def __init__(self, plain, setups=None, extra=0.0, rests=(), rested=None):
        super().__init__(plain.cases, plain.links, plain.outside)
        self.plain, self.extra = plain, extra
        self.rests, self.rested = rests, rested
        if setups:
            self.cases = [replace(c, setup=s) for c, s in zip(self.cases, setups)]

    def opening(self, i, carry, ref, drink):
        case, top = self.cases[i], self.cases[i].setup.char["MANA"]
        mana = case.start.mana
        if ref is not None and carry is not ref and carry is not None and i not in self.first:
            link, before = self.links[i], self.links[i - 1]
            rests = tuple((t, m) for t, m in self.rests if before.at + before.seconds - 3 <= t < link.at)
            now = cr.gap_mana(case.setup, carry.mana, min(carry.ended, link.at), carry.spent,
                              tuple(link.between) + tuple((max(t, carry.ended), m) for t, m in rests), link.at,
                              self.outside)
            mana += now - self.plain.gap(i, ref)
        elif self.rested:
            before = None if i in self.first else self.links[i - 1]
            rest = max(0.0, self.links[i].at - before.at - before.seconds) if before else None
            setup = self.plain.cases[i].setup
            known = before and before.mana_end is not None and self.rested == "filled"
            left = min(1.0, before.mana_end / setup.char["MANA"]) if known else None
            mana += filled(case.start, setup, case.setup, rest, left).item_mana
        return min(top, max(0.0, mana + self.extra)), 0.0


def play(chain, policies, anchor):
    return chain.play(policies=policies, anchor=anchor)


def study(job):
    found, work, save, trials, rests = job
    run = run_planner.load(found, work, save, trials)
    if isinstance(run, str):
        return dict(zone=found["zone"], day=found["session"][:10], reason=run)
    orders = run_planner._inputs(work, save)[2]
    plain = rm.Chain(run.cases, run.links)
    yours = plain.play()
    engaged = [i for i, c in enumerate(run.cases) if pd.engaged(c)]

    def results(chain):
        policies = {i: ms.strategy_policy("advice", None, orders, chain.cases[i], run.reaction) for i in engaged}
        out = {}
        for mode, anchor in (("one", None), ("rested", None), ("filled", None), ("carried", yours)):
            chain.rested = mode if mode in ("rested", "filled") else None
            played = play(chain, policies, anchor)
            totals = rm.totals(played, chain.cases)
            for t, row in zip(totals, played):
                t["left"] = sum(o.measures["mana_end"] for o in row)
                t["open"] = statistics.fmean(o.open / c.setup.char["MANA"] for o, c in zip(row, chain.cases))
            out[mode] = totals
        return out
    arms = {"base": results(Income(plain))}
    for name, amount in STEPS:
        if name == "mana at each opening":
            arms[name] = results(Income(plain, extra=amount))
        else:
            arms[name] = results(Income(plain, [stepped(c.setup, name, amount) for c in run.cases]))
    if rests:
        arms["rests"] = results(Income(plain, rests=rests))
    keep = (*KEYS, "left", "open", "low", "deaths", "time")
    mps = [sum(pull_rules.regen(c.setup)) for c in run.cases]
    return dict(zone=found["zone"], day=found["session"][:10], pulls=len(run.cases), gaps=ms.gap_seconds(plain),
                mps=statistics.fmean(mps), seconds=sum(c.trace["length"] for c in run.cases),
                rests=sum(1 for t, _ in rests if run.links[0].at < t < run.links[-1].at),
                arms={a: {m: [{k: t[k] for k in keep} for t in ts] for m, ts in by.items()} for a, by in arms.items()})


def pair(rows, arm, mode, key):
    """The summed change over the runs with two standard errors over the dice, and as a share of the base."""
    total, var, base = 0.0, 0.0, 0.0
    for r in rows:
        a, b = r["arms"][arm][mode], r["arms"]["base"][mode]
        d = [x[key] - y[key] for x, y in zip(a, b) if x[key] is not None and y[key] is not None]
        if not d:
            continue
        total += statistics.fmean(d)
        var += statistics.variance(d) / len(d) if len(d) > 1 else 0.0
        base += statistics.fmean(y[key] for y in b)
    return total, 2 * math.sqrt(var), base


def report(rows, price):
    done = [r for r in rows if "arms" in r]
    out = [f"{len(done)} runs, {sum(r['pulls'] for r in done)} pulls, "
           f"mean gap {statistics.fmean(g for r in done for g in r['gaps']):.1f} s, "
           f"regeneration outside the five-second rule {statistics.fmean(r['mps'] for r in done):.1f} mana/s", "",
           "| Change | Played | Survival cost | Threat | Damage | Mana left, sum | Opening, points | Under 30% | Value |",
           "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for arm in done[0]["arms"]:
        for mode in ("one", "rested", "filled", "carried"):
            cells = []
            for key in ("survival", "threat", "dealt"):
                d, e, b = pair(done, arm, mode, key)
                cells.append(f"{b:.2f} in all" if arm == "base" and key == "survival" else
                             f"{b:,.0f} in all" if arm == "base" else
                             f"{100 * d / b:+.2f} ± {100 * e / b:.2f}% ({d:+,.2f})")
            left, _, _ = pair(done, arm, mode, "left")
            opened = statistics.fmean(t["open"] for r in done for t in r["arms"][arm][mode])
            low = sum(statistics.fmean(t["low"] for t in r["arms"][arm][mode]) for r in done)
            value = pair(done, arm, mode, "threat")[0] + (price * left if mode != "carried" else 0.0)
            out.append(f"| {arm} | {mode} | {' | '.join(cells)} | {left:+,.0f} | {100 * opened:.1f} | {low:.1f} | "
                       f"{value:+,.0f} |")
    out += ["", "Per run, carried: survival cost and threat against the base", ""]
    for r in done:
        cells = []
        for arm in list(r["arms"])[1:]:
            s, _, b = pair([r], arm, "carried", "survival")
            t, _, c = pair([r], arm, "carried", "threat")
            cells.append(f"{arm} {100 * s / b if b else math.nan:+.1f}% / {100 * t / c:+.1f}%")
        out.append(f"- {r['zone']} {r['day']} ({r['pulls']} pulls, {r['rests']} rests): " + "; ".join(cells))
    out += [f"- left out: {r['zone']} {r['day']}: {r['reason']}" for r in rows if "arms" not in r]
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--last", type=int, default=8)
    ap.add_argument("--zones", help="only these dungeons, separated by commas")
    ap.add_argument("--trials", type=int, default=20)
    ap.add_argument("--before", default="2026-12-22T12:00", help="leave out runs that start then or later")
    ap.add_argument("--sit", type=Path)
    ap.add_argument("--price", type=float, default=2.25, help="threat a mana left is worth (the build's mana_value)")
    ap.add_argument("--work", type=Path, default=rp.WORK)
    ap.add_argument("--print-rows", action="store_true")
    args = ap.parse_args()
    consts = fpl_common.load_constants()
    save = run_planner.save_in(args.work, consts["paths"]["saved_variables"])
    sessions = json.loads((args.work / "dungeon-history.json").read_text(encoding="utf-8"))["sessions"]
    runs = [r for r in run_planner.chosen_runs(sessions, set(args.zones.split(",")) if args.zones else None)
            if r["session"] < args.before][-args.last:]
    rests = tuple(tuple(map(float, x.split(",")[:2])) for x in args.sit.read_text().splitlines()
                  if x.strip()) if args.sit else ()
    jobs = [(r, args.work, save, args.trials, rests) for r in runs]
    with ProcessPoolExecutor(sim_pool.workers(), mp_context=multiprocessing.get_context("spawn")) as pool:
        rows = list(pool.map(study, jobs))
    print(report(rows, args.price))
    if args.print_rows:
        print("ROWS " + json.dumps(rows))


if __name__ == "__main__":
    main()
