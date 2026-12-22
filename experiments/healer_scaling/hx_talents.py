"""Talent order and single-point values under the four variants on several seed sets. No talent changes maximum
health, so each build is simulated once and only the Stamina reference differs between variants."""
import argparse
import json
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

import hx_common as hx
from hx_common import le, sc
from pipeline import talent_history as th
from pipeline import talent_planning as tp

_EV = None


def _run(events, ranks, seed, stamina=0., variant="S"):
    out = {}
    for band, b in events.bands.items():
        cases = [(w, events.build_case(s, e, ranks, stamina), st, s.char["HP"]) for w, (s, e, st) in b["cases"]]
        out[band] = [_order(events, b, order, cases, seed, variant)
                     for order in events.orders_for(b, cases[0][1][0].spells)]
    return out


def _order(events, b, order, cases, seed, variant):
    """Events.run_order with a seed offset and the variant's heals and party-damage term."""
    rows, ps = [], th.ps
    for i, (w, (sheet, enc), start, base_hp) in enumerate(cases):
        policy = th.replay.policy_for(order, b["reserve"] and ps.GROUND in order and ps.SHIELD in order, sheet.spells)
        if variant[0] == "F":
            enc = replace(enc, healer=replace(enc.healer, reference_hp=base_hp))
        results = ps.simulate(sheet, enc, start, policy, runs=events.runs, seed=seed + i * events.runs)
        hp = sheet.char["HP"]
        costs = (hx.group_costs(base_hp) if variant.endswith("G") else sc.survival_costs)(results, enc, hp)
        raw = sum(m.swing / m.speed * m.swing_uptime + m.other_dps for m in enc.mobs)
        rows.append(dict(weight=w, cost=costs, threat=[r.threat for r in results],
                         spend=[start.mana - r.mana_end for r in results],
                         seconds=[th.death_duration(r, enc) for r in results],
                         dealt=[sum(r.damage_by_source.values()) for r in results],
                         taken=[r.taken["melee"] + r.taken["other"] for r in results], raw=raw, hp=hp, order=order))
    return rows


def _init(args):
    global _EV
    _EV = th.make_events(*args)[1]


def _work(job):
    return _run(_EV, *job)


class Runner:
    def __init__(self, ctx, pool, seed):
        self.ctx, self.pool, self.seed, self.cache = ctx, pool, seed, {}

    def run(self, builds, full=False):
        todo = {self.ctx.key(r): r for r in builds if self.ctx.key(r) not in self.cache}
        self.cache.update(zip(todo, self.pool.map(_work, [(r, self.seed) for r in todo.values()])))
        return [self.cache[self.ctx.key(r)] for r in builds]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", type=Path, required=True)
    ap.add_argument("--sv", type=Path, required=True)
    ap.add_argument("--history", type=Path, required=True)
    ap.add_argument("--rotation", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--runs", type=int, default=1)      # advice_data.EVENT_RUNS
    ap.add_argument("--beam", type=int, default=1)      # advice_data.EVENT_BEAM
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--name", default="talents")
    a = ap.parse_args()
    make = (a.inputs, str(a.sv), a.history, a.rotation, a.runs, 1.0)
    ctx, events = th.make_events(*make)
    level = int(ctx.base.char["LEVEL"])
    unspent = int((ctx.base.snap.get("talents") or {}).get("unspent") or 0)
    points = max(0, tp.MAX_LEVEL - level) + unspent
    out, t0 = [], time.time()
    if points < 1:
        print("no points left to place")
    with ProcessPoolExecutor(a.jobs, initializer=_init, initargs=(make,)) as pool:
        for k in range(a.seeds):
            seed = k * 5_000_000
            runner = Runner(ctx, pool, seed)
            base = runner.run([ctx.saved])[0]
            stamina = dict(zip(hx.VARIANTS, pool.map(
                _work, [(dict(ctx.saved), seed, events.stamina_hp, v) for v in hx.VARIANTS])))
            for v in hx.VARIANTS:
                scorer = ctx.scorer = th.Scorer(events, stamina[v], ctx.lam)
                plan = tp.plan(ctx, runner, dict(ctx.saved), level, points, a.beam, None, max(level, tp.MAX_LEVEL))
                per = scorer.bands(base, base)
                singles = {}
                for name in ctx.modeled:
                    if ctx.saved[name] < ctx.nodes[name]["max"]:
                        m = runner.run([{**ctx.saved, name: ctx.nodes[name]["max"]}])[0]
                        left = ctx.nodes[name]["max"] - ctx.saved[name]
                        singles[name] = dict(value=scorer(m, base) / left, legal=bool(tp.legal(ctx, ctx.saved, name)))
                out.append(dict(seed=k, variant=v, s1={b: r["s1"] for b, r in per.items()},
                                weight={b: r["weight"] for b, r in per.items()}, singles=singles,
                                steps=[dict(level=s["level"], name=s["name"], rank=s["rank"], value=s["value"],
                                            others=s["others"][:3]) for s in plan["steps"]]))
            hps = {r["hp"] for m in runner.cache.values() for rows in m.values() for r in rows[0]}
            print(f"seed {k}: {time.time() - t0:.0f} s, {len(runner.cache)} builds, max healths seen {len(hps)}",
                  flush=True)
            (a.out / f"{a.name}.json").write_text(json.dumps(out), encoding="utf-8")


if __name__ == "__main__":
    main()
