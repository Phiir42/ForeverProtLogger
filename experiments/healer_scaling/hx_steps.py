"""The Stamina response by step size with heals held at worn health (the corrected code): noise of one production
measurement and bias against the 10-point step. Paired by seed. Needs HX_REPO at the corrected branch. Writes
private JSON to --out and prints aggregates."""
import argparse
import json
import math
import statistics as st
import time
from pathlib import Path

import hx_common as hx
from hx_common import le
from pipeline import carried_runs, gear_trials, rotation_cumulative

STEPS = (10, 20, 30, 40)
SEED_STEP = 5_000_000       # hx_weights' seed sets are the first five blocks
KEYS = ("survival", "value", "threat", "dps", "taken", "seconds", "spend")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", type=Path, required=True)
    ap.add_argument("--sv", type=Path)
    ap.add_argument("--history", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--blocks", type=int, default=60)
    ap.add_argument("--bands", nargs="*")
    ap.add_argument("--fixture", action="store_true")
    args = ap.parse_args()
    t0 = time.time()
    if args.fixture:
        le.TRIALS = le.CONFIRM_RUNS = le.HAMMER_RUNS = le.AURA_RUNS = gear_trials.BLOCK_RUNS = 1
    data, consts, db = hx.load(args)
    sessions = rotation_cumulative.planning_sessions(args.history, consts["character"]["guid"])
    rotation = carried_runs.rotation_input(args.history.parent)
    installed = le.installed_orders(rotation) if rotation else {}
    held = carried_runs.whole_run_picks(rotation, installed) if rotation else {}
    ch = gear_trials.rt.Character(data, db, consts)
    cumulative = le.rotation_orders(ch, sessions, installed, held)
    _, bands = le.orders(ch, sessions, cumulative)
    weighted = gear_trials.history.weigh(sessions, ch.char["LEVEL"])
    args.out.mkdir(parents=True, exist_ok=True)
    out = {}
    for band, row in bands.items():
        finite = le.finite_setup(ch, weighted, band)
        if not finite or row["faults"] or (args.bands and band not in args.bands):
            continue
        summary, fight, base = finite
        key = tuple(row["choice"]["priority"]), row["choice"]["reserve"]
        cases = [(1., le.healed(gear_trials.enemy_lifetimes.dynamic_case(base, fight, s))) for s in summary["shapes"]]
        assert all(c[1].healer.reference_hp == base.char["HP"] for _, c in cases), "not the corrected branch"
        delta, _ = ch.model.stat_steps(base.char, {}, base.talents, base.values)["Stamina"]
        blocks = []
        for k in range(args.blocks):
            got = {}
            for step in (0, *STEPS):
                trials = [(w, (gear_trials.changed(s, delta, step), e, t)) for w, (s, e, t) in cases]
                r = le.measure(trials, key, cumulative["mana_value"], gear_trials.EVENT_RUNS, k * SEED_STEP)
                got[step] = {x: r[x] for x in KEYS}
            blocks.append(got)
        out[band] = blocks
        ref = [100 * math.log(b[0]["survival"] / b[10]["survival"]) / 10 for b in blocks]
        print(f"{band}: {summary['pulls']} pulls, {len(cases)} shapes, {len(blocks)} blocks, {time.time() - t0:.0f} s")
        for step in STEPS:
            v = [100 * math.log(b[0]["survival"] / b[step]["survival"]) / step for b in blocks]
            d = [x - r for x, r in zip(v, ref)]
            se = st.stdev(d) / len(d) ** .5
            print(f"  step {step}: mean {st.fmean(v):.4f}, SD of one measurement {st.stdev(v) / st.fmean(v):.1%}, "
                  f"min {min(v):.3f}, against step 10 {st.fmean(d) / st.fmean(ref):+.1%} +/- {2 * se / st.fmean(ref):.1%}",
                  flush=True)
        (args.out / "steps.json").write_text(json.dumps(out), encoding="utf-8")


if __name__ == "__main__":
    main()
