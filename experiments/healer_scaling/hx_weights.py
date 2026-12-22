"""Paired stat weights of the four variants on five seed sets, an extended Stamina measurement and the
unchanged-health and rotation controls. Writes private JSON to --out."""
import argparse
import json
import math
import time
from dataclasses import replace
from pathlib import Path

import hx_common as hx
from hx_common import le, sc
from pipeline import carried_runs, gear_trials, rotation_cumulative, sim_pool

SEED_STEP = 5_000_000


def shape_parts(results, enc, hp, base_hp):
    """Per-run means of one shape's survival cost parts and the healer's work."""
    n = len(results)

    def mean(f):
        return sum(map(f, results)) / n
    per_s = sc.group_swing_rate(enc)

    def heal(*keys):
        return mean(lambda r: sum(r.healing.get(k, 0.) for k in keys))
    return dict(mana=heal("healer_mana"), low=mean(lambda r: 1 - sc.lowest_share(r, hp)),
                group=mean(lambda r: r.at_risk * per_s / hp), group_base=mean(lambda r: r.at_risk * per_s / base_hp),
                died=mean(lambda r: r.died_at is not None), casts=heal("healer_casts"),
                raw=heal("healer", "hot"), over=heal("healer_over", "hot_over"),
                taken=mean(lambda r: r.taken["melee"] + r.taken["other"]))


def extended(cases, base, ch, order, blocks, runs, steps, seed0):
    """[block][trial] -> per-shape parts. Trials: base, and each Stamina step with scaled and with fixed heals."""
    delta, _ = ch.model.stat_steps(base.char, {}, base.talents, base.values)["Stamina"]
    base_hp = base.char["HP"]
    policy = le.replay.policy_for(*order, cases[0][1][0].spells)
    trials = {"base": [c for _, c in cases]}
    for step in steps:
        up = [(gear_trials.changed(s, delta, step), e, st) for _, (s, e, st) in cases]
        trials[f"S{step}"] = up
        trials[f"F{step}"] = [hx.fixed_case(c, base_hp) for c in up]
    out = []
    for b in range(blocks):
        seed = seed0 + b * len(cases) * runs
        calls = [(*c, policy, (), runs, seed + i * runs) for t in trials.values() for i, c in enumerate(t)]
        got = iter(sim_pool.simulate_many(calls))
        out.append({name: [shape_parts(next(got), c[1], c[0].char["HP"], base_hp) for c in t]
                    for name, t in trials.items()})
    return out


def unchanged_control(cases, base, order, ch, runs=20):
    """Count runs whose whole Result differs when heals are pinned to an unchanged maximum health."""
    policy = le.replay.policy_for(*order, cases[0][1][0].spells)
    steps = ch.model.stat_steps(base.char, {}, base.talents, base.values)
    checked = differ = 0
    for name in (None, *[n for n in steps if n != "Stamina"]):
        t = [c if name is None else (gear_trials.changed(c[0], *steps[name]), c[1], c[2]) for _, c in cases]
        assert all(c[0].char["HP"] == base.char["HP"] for c in t), name
        calls = [(*c, policy, (), runs, 77_000_000 + i * runs) for i, c in enumerate(t)]
        pinned = [(*hx.fixed_case(c, base.char["HP"]), policy, (), runs, 77_000_000 + i * runs)
                  for i, c in enumerate(t)]
        for a, b in zip(sim_pool.simulate_many(calls), sim_pool.simulate_many(pinned), strict=True):
            checked += len(a)
            differ += sum(vars(x) != vars(y) for x, y in zip(a, b, strict=True))
    return dict(runs=checked, differ=differ)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", type=Path, required=True)
    ap.add_argument("--sv", type=Path)
    ap.add_argument("--history", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--runs", type=int, default=gear_trials.EVENT_RUNS)
    ap.add_argument("--blocks", type=int, default=25)
    ap.add_argument("--fixture", action="store_true")
    ap.add_argument("--skip-rotation", action="store_true")
    args = ap.parse_args()
    t0 = time.time()

    def log(*x):
        print(f"[{time.time() - t0:6.0f}s]", *x, flush=True)
    if args.fixture:        # a smoke test of the code path, not a measurement
        le.TRIALS = le.CONFIRM_RUNS = le.HAMMER_RUNS = le.AURA_RUNS = gear_trials.BLOCK_RUNS = 1
    data, consts, db = hx.load(args)
    sessions = rotation_cumulative.planning_sessions(args.history, consts["character"]["guid"])
    rotation = carried_runs.rotation_input(args.history.parent)
    installed = le.installed_orders(rotation) if rotation else {}
    held = carried_runs.whole_run_picks(rotation, installed) if rotation else {}
    ch = gear_trials.rt.Character(data, db, consts)
    cumulative = le.rotation_orders(ch, sessions, installed, held)
    log("rotation orders, current model; bands", list(cumulative["bands"]))
    args.out.mkdir(parents=True, exist_ok=True)

    def save(name, value):
        (args.out / name).write_text(json.dumps(value, default=str), encoding="utf-8")
    controls = {}
    if not args.skip_rotation:
        healed = le.healed

        def pinned(case):
            s, e, st = healed(case)
            return hx.fixed_case((s, e, st), s.char["HP"])
        le.healed = pinned
        try:
            other = le.rotation_orders(ch, sessions, installed, held)
        finally:
            le.healed = healed
        a, b = (json.dumps(x, default=str, sort_keys=True) for x in (cumulative, other))
        controls["rotation"] = dict(identical=a == b, characters=len(a), choices_identical=all(
            le.choice(cumulative["bands"][n]) == le.choice(other["bands"][n]) for n in cumulative["bands"]))
        log("rotation with pinned heals", controls["rotation"])
    summaries, bands = le.orders(ch, sessions, cumulative)
    blocks = gear_trials.pack_blocks(ch, sessions, (summaries, bands))
    weighted = gear_trials.history.weigh(sessions, ch.char["LEVEL"])
    weights = {v: [dict() for _ in range(args.seeds)] for v in hx.VARIANTS}
    notes, ext, info = [], {}, {}
    for band, row in bands.items():
        finite = le.finite_setup(ch, weighted, band)
        if not finite or row["faults"]:
            notes.append(dict(band=band, skipped="no finite setup" if not finite else "faults"))
            continue
        summary, fight, base = finite
        order = tuple(row["choice"]["priority"]), row["choice"]["reserve"]
        cases = [(1., le.healed(gear_trials.enemy_lifetimes.dynamic_case(base, fight, s))) for s in summary["shapes"]]
        base_hp = base.char["HP"]
        info[band] = dict(hp=base_hp, pulls=summary["pulls"], sessions=summary.get("sessions"),
                          weight=summary.get("weight"), shapes=len(cases), ogre="Stacking" if any(
                              s.get("ogre") for s in summary["shapes"]) else None,
                          hp_per_sta=base.values["HP_PER_STA"] * base.values["KINGS"], seconds=[
                              s.get("seconds") for s in summary["shapes"]])
        controls[band] = unchanged_control(cases, base, order, ch)
        log(band, "unchanged health", controls[band])
        for k in range(args.seeds):
            rig = hx.Rig(base_hp)
            gear_trials.live_encounters.measure = rig
            try:
                for v in hx.VARIANTS:
                    rig.begin(v)
                    try:
                        got = gear_trials.stat_weights(ch, summary, fight, base, row["choice"],
                                                       cumulative["mana_value"], runs=args.runs, seed=k * SEED_STEP)
                    except ValueError as exc:
                        if not str(exc).startswith("Unfinished encounter at "):
                            raise
                        got, why = None, "unfinished"
                    else:
                        why = "no usable denominator"
                    if got:
                        weights[v][k][band] = got
                    else:
                        notes.append(dict(band=band, seed=k, variant=v, fallback=why))
            finally:
                gear_trials.live_encounters.measure = hx.ORIG_MEASURE
            log(band, "seed set", k, "trials", len(rig.rows), "changed health", rig.hp_trials,
                {v: round(weights[v][k].get(band, {}).get("stamina_log_cost", math.nan), 4) for v in hx.VARIANTS})
            if k == 0 and band == next(iter(info)):
                plain = gear_trials.stat_weights(ch, summary, fight, base, row["choice"], cumulative["mana_value"],
                                                 runs=args.runs, seed=0)
                controls["rig_matches_production"] = (json.dumps(plain, sort_keys=True)
                                                      == json.dumps(weights["S"][0].get(band), sort_keys=True))
                log("rig S equals unpatched stat_weights:", controls["rig_matches_production"])
        ext[band] = extended(cases, base, ch, order, args.blocks, args.runs, (10, 30), 900_000_000)
        log(band, "extended Stamina done")
        save("weights.json", dict(weights=weights, blocks=blocks, notes=notes, info=info, controls=controls))
        save("extended.json", ext)
    save("weights.json", dict(weights=weights, blocks=blocks, notes=notes, info=info, controls=controls))
    log("done")


if __name__ == "__main__":
    main()
