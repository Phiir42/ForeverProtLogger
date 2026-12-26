"""Your mana in replayed dungeon fights and on simulated outdoor routes, measured by mana_use's rules like the logged mana.

    python -m research.mana_replay runs SOURCES.json --export EXPORT.json --sv SAVE.lua --history HISTORY.json
        --spells SPELLS.json [--only N] [--trials 20] > OUT.json
    python -m research.mana_replay routes --setups SETUPS.json --inputs EXPORT.json --sv SAVE.lua --rotation RotationData.lua
        --spells SPELLS.json [--chains 120] > OUT.json

Decision: whether the simulator's mana behaves as yours does. Nothing in the game or in the model changes.

runs replays each dungeon fight of the SOURCES.json of mana_use with your recorded casts from the logged opening mana, and splits
the error in ending mana into costs, returns and regeneration (pipeline/mana_error.py). For the same seconds it counts how long
mana withheld a ready spell, in the log and in the replay. HISTORY.json may only hold sessions that the study may open.
The replay takes the mana that comes in all the time from the other fights of the visit, and Spirit's from your logged Spirit.

routes plays the outdoor route of duo_play the way you played on 25 December 2026, as modeled and with single assumptions
changed. The enemies, the pauses and the priest come from that day's logs, so only what your mana does is a prediction.
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import datetime
import json
import multiprocessing
from pathlib import Path
from statistics import fmean
import sys

from model import pull_sim as ps
from model.pull_rules import regen
from pipeline import fpl_common, fpl_sv, mana_error, recorded_encounters, rotation_cumulative, sim_pool
from pipeline.replay_experiment import load_export, load_orders
from research import duo_play as duo
from research import mana_use as mu
from research import solo_play as solo

MOUNT = .027                # share of your maximum mana that mounting cost in a mean pause of 25 December
SHEET_REGEN = 22.5          # mana a second outside the five-second rule, on the sheets beside the priest


class Traced(ps.Pull):
    """A pull that keeps your mana over time and the spans with a seal on you."""

    def __init__(self, *args, **kwargs):
        self.line, self.sealed = [], []
        super().__init__(*args, **kwargs)

    def _advance(self, to):
        now, mana = self.now, self.mana
        seal = min(to, self.seal_end) if self.seal else now
        super()._advance(to)
        if self.now <= now:
            return
        if seal > now:
            self.sealed.append((now, min(seal, self.now)))
        self.line.append((now, mana))
        turn = self.last_spend + ps.FIVE_SECONDS         # regeneration rises here, inside one step of the clock
        if now < turn < self.now:
            self.line.append((turn, min(self.max_mana, mana + self.base_mps * (turn - now))))
        self.line.append((self.now, self.mana))


def trace_of(pull, result, start, cooldowns):
    """The mana_use.Trace of a simulated fight. A cooldown that was running at its start counts as an earlier cast."""
    line = [*pull.line, (pull.now, pull.mana)]
    casts = [(left - cooldowns[n], n, 0.) for n, left in (start.cooldowns or {}).items() if n in cooldowns and left > 0]
    casts += [(t, name, 0.) for t, name in result.casts]
    return mu.Trace(readings=[(t, mana, pull.max_mana, 1.) for t, mana in line], casts=sorted(casts), seals=mu.union(pull.sealed))


def held(trace, prices, cooldowns, start, end):
    """The parts of mana_use.measure that a fight's mana decides."""
    found = mu.measure(trace, prices, cooldowns, start, end, [])
    return dict(any=found["any"], any_but_ground=found["any_but_ground"], constrained=found["constrained"])


def began(trace):
    """The epoch second at which a recorded pull starts."""
    return datetime.fromisoformat(trace["start"]).timestamp()


def lowest(line, start, end):
    return min((m for t, m in line if start <= t <= end), default=None)


# Recorded fights


def replayed(case, at, cooldowns, trials):
    """Means over the trials of what mana withheld in the first `at` seconds of a replay, and of its lowest mana."""
    encounter = replace(case.encounter, max_seconds=at, replay_to_end=True)
    casts = ps.afford_casts([c for c in case.casts if c[0] <= at], case.setup, at)
    prices = {n: case.setup.spells[n].cost for n in cooldowns if n in case.setup.spells}
    rows, lows = [], []
    for k in range(trials):
        pull = Traced(case.setup, encounter, case.start, None, casts, case.seed + k)
        result = pull.run()
        rows.append(held(trace_of(pull, result, case.start, cooldowns), prices, cooldowns, 0., at))
        lows.append(result.mana_min)
    return dict(any=fmean(r["any"] for r in rows), any_but_ground=fmean(r["any_but_ground"] for r in rows), lowest=fmean(lows),
                constrained={n: fmean(r["constrained"][n] for r in rows) for n in prices}, prices=prices)


def compared(case, trace, cooldowns, trials, payments):
    """A mana_error.pull_row with the seconds that mana withheld a spell, or None. trace: mana_use's trace of the whole log."""
    row = mana_error.pull_row(case, trials, payments)
    if row is None:
        return None
    begin, at = began(case.trace), row["at"]
    prices = mu.usual_prices(trace, cooldowns, begin)
    near = mu.Trace(*([x for x in part if begin - 90 <= x[0] <= begin + at + 30]
                      for part in (trace.readings, trace.casts, trace.gains, trace.seals)))
    log = held(near, prices, cooldowns, begin, begin + at)
    log.update(prices=prices, lowest=lowest(mu.knots(near), begin, begin + at))
    row.update(log=log, sim=replayed(case, at, cooldowns, trials), enemies=len(case.encounter.mobs), length=case.trace["length"],
               drained=sorted({n for t, n, m in near.gains if m < 0 and begin <= t <= begin + at}))
    return row


def dungeon_rows(source, template, sessions, cooldowns, trials):
    found: list = []
    recorded_encounters.log_rows(template, Path(source["log"]), {source["zone"]}, sessions, trials, out=sys.stderr, row_for=found.append)
    cases = [c for c in found if source["since"] <= began(c.trace) <= source["until"]]
    trace = mu.gather(sorted(mu.spans_of(source["log"], source), key=lambda pair: pair[0]), "dungeon").trace
    payments = mana_error.Payments([c.trace for c in cases])
    rows = [r for c in cases if (r := compared(c, trace, cooldowns, trials, payments))]
    return dict(zone=source["zone"], since=source["since"], replayable=len(cases), pulls=rows,
                costs=mana_error.cost_check([(c, None) for c in cases], payments))


# Simulated routes


def arms(kit, plan):
    """{name: (Kit, Plan, share of maximum mana that mounting costs a pause)}."""
    standing = replace(kit, partner=replace(kit.partner, sits=0.)) if kit.partner else kit
    never = replace(plan, drink=0.)
    out = {"as modeled": (kit, plan, 0.), "you never drink": (kit, never, 0.), "nobody drinks": (standing, never, 0.)}
    out["nobody sits"] = standing, replace(never, eat=0.), 0.
    out["nobody drinks, sheet's regeneration"] = with_regen(standing, plan.blessing), never, 0.
    out["nobody drinks, sheet's regeneration, mounts paid"] = with_regen(standing, plan.blessing), never, MOUNT
    return out


def with_regen(kit, blessing):
    """The kit with the mana that the sheets beside the priest regenerate outside the five-second rule."""
    base, _ = regen(kit.blessed(blessing).setup)
    return replace(kit, setup=replace(kit.setup, spirit_mps=SHEET_REGEN - base))


def fights_of(kit, plan, mount, seed, cooldowns):
    """(solo_play.route's result, one row for each fight) of a route."""
    rows = []

    def watch(mana, pull, result):
        top, end = pull.max_mana, result.seconds
        opening = pull.line[0][1] if pull.line else pull.mana
        start = ps.Start(mana=mana, cooldowns=watch.cooldowns)
        prices = {n: pull.spells[n].cost for n in cooldowns if n in pull.spells}
        found = held(trace_of(pull, result, start, cooldowns), prices, cooldowns, 0., end)
        rows.append(dict(found, seconds=end, enemies=len(pull.mobs), arrived=mana / top, opening=opening / top,
                         ending=result.mana_end / top, lowest=result.mana_min / top, paid=result.paid,
                         gained={k: round(v, 1) for k, v in result.mana_gained.items()}, died=result.died_at is not None,
                         casts=dict(Counter(n for _, n in result.casts)), top=top))
        if mount:
            result.mana_end = max(0., result.mana_end - mount * top)
    watch.cooldowns = {}
    original, play = ps.Pull, solo.fight

    def fight(kit, played, mobs, mana, health, running, *rest):
        watch.cooldowns = running
        return play(kit, played, mobs, mana, health, running, *rest)
    ps.Pull, solo.fight = Traced, fight
    try:
        found = solo.route(kit, plan, seed, watch)
    finally:
        ps.Pull, solo.fight = original, play
    return {k: found[k] for k in ("each", "sitting", "died", "paused", "starts")}, rows


def _route_job(job):
    kit, plan, mount, seeds, cooldowns = job
    return [fights_of(kit, plan, mount, seed, cooldowns) for seed in seeds]


def route_rows(kit, plan, cooldowns, chains):
    """{arm: [(route, fights)]}, every arm with the same enemies and pauses."""
    seeds = [2_000_006 + c for c in range(chains)]
    parts = [seeds[i:i + 10] for i in range(0, chains, 10)]
    todo = arms(kit, plan)
    jobs = [(*arm, part, cooldowns) for arm in todo.values() for part in parts]
    with ProcessPoolExecutor(sim_pool.workers(), mp_context=multiprocessing.get_context("spawn")) as pool:
        played = list(pool.map(_route_job, jobs))
    return {name: [r for part in played[i * len(parts):(i + 1) * len(parts)] for r in part] for i, name in enumerate(todo)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    runs, routes = sub.add_parser("runs"), sub.add_parser("routes")
    runs.add_argument("sources", type=Path)
    for command, names in ((runs, ("export", "sv", "history", "spells")), (routes, ("setups", "inputs", "sv", "rotation", "spells"))):
        for name in names:
            command.add_argument(f"--{name}", type=Path, required=True)
    runs.add_argument("--only", type=int)
    runs.add_argument("--trials", type=int, default=20)
    routes.add_argument("--chains", type=int, default=solo.CHAINS)
    args = parser.parse_args(argv)
    cooldowns = json.loads(args.spells.read_text(encoding="utf-8"))
    if args.command == "routes":
        from model import model_modes
        kits, _ = duo.situations(model_modes.load_inputs(args.inputs), fpl_sv.load_sv(args.sv), fpl_common.load_constants(),
                                 json.loads(args.setups.read_text(encoding="utf-8")))
        kit = kits["duo quest"]
        plan = duo.plans(load_orders(args.rotation), kit.setup)["played"]
        json.dump(route_rows(kit, plan, cooldowns, args.chains), sys.stdout)
        return
    consts, data, db = load_export(args.export, args.sv)
    template = recorded_encounters.Template(data, db, consts)
    sessions = rotation_cumulative.history_sessions(args.history, consts["character"]["guid"])
    sources = [s for s in json.loads(args.sources.read_text(encoding="utf-8")) if s["setting"] == "dungeon"]
    out = []
    for source in sources if args.only is None else sources[args.only:args.only + 1]:
        out.append(dungeon_rows(source, template, sessions, cooldowns, args.trials))
        print(f"{len(out[-1]['pulls'])} of {out[-1]['replayable']} fights", file=sys.stderr, flush=True)
    json.dump(out, sys.stdout)


if __name__ == "__main__":
    main()
