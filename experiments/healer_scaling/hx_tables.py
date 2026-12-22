"""Build the production gear table from each variant's stat weights: one table per seed set and one from the five
sets pooled over the extended Stamina measurement. Writes private pickles to --out/tables."""
import argparse
import json
import os
import pickle
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import yaml

import hx_common as hx

PAIRS = ("auras", "bonuses")


def _s_t(pair, s, t):
    return [pair[0] * s, pair[1] * t]


def _scaled(w, s, t):
    """Weights with every survival value times s and every threat value times t."""
    out = dict(w)
    out["survival"] = {k: v * s for k, v in w["survival"].items()}
    out["threat"] = {k: v * t for k, v in w["threat"].items()}
    if w.get("bare_hands"):
        out["bare_hands"] = _s_t(w["bare_hands"], s, t)
    for name in PAIRS:
        if w.get(name):
            out[name] = {k: _s_t(v, s, t) for k, v in w[name].items()}
    for name in ("curves", "weapon"):
        if w.get(name):
            out[name] = {k: [[p[0], p[1] * s, p[2] * t] for p in points] for k, points in w[name].items()}
    return out


def _mean(values):
    first = values[0]
    if isinstance(first, dict):
        return {k: _mean([v[k] for v in values]) for k in first if all(k in v for v in values)}
    if isinstance(first, (list, tuple)):
        return [_mean([v[i] for v in values]) for i in range(len(first))]
    return sum(values) / len(values) if isinstance(first, (int, float)) else first


def pooled(rows, stamina):
    """Mean of the seed sets' raw effects, in units of the better measured Stamina response."""
    scale = sum(w["scale"] for w in rows) / len(rows)
    raw = [_scaled(w, w["stamina_log_cost"], w["stamina_log_cost"] * w["scale"]) for w in rows]
    out = _scaled(_mean(raw), 1 / stamina, 1 / (stamina * scale))
    out["survival"]["Stamina"] = 1.
    out.update(stamina_log_cost=stamina, scale=scale)
    return out


def extended_stamina(ext, variant, step=10):
    """100 x log(cost without / cost with) per Stamina on the extended runs."""
    import math

    from hx_analysis import cost
    trial = variant[0] + str(step)
    n = len(ext)
    a = sum(cost(b["base"], False) for b in ext) / n
    b_ = sum(cost(b[trial], variant.endswith("G")) for b in ext) / n
    return 100 * math.log(a / b_) / step


def make(job):
    """One table as build_item_scores and gear_plan make it, with every set plan's mana eligibility."""
    name, args, weights, blocks = job
    from model import gear_sets
    from pipeline import candidate_items, fpl_build, gear_plan, inventory_verdicts, rotation_cumulative
    from pipeline.recordings import item_key
    from pipeline.score_tables import build
    t0 = time.time()
    data, consts, db = hx.load(args)
    sessions = rotation_cumulative.planning_sessions(args.history, consts["character"]["guid"])
    model = fpl_build.load_model()
    samples = {b: (model.block_response(**r["measured"]), len(r["measured"]["samples"]), r["pulls"])
               for b, r in blocks.items()}
    plans, rank_plans = [], gear_sets._rank_plans

    def recorded(*a, **k):
        got = rank_plans(*a, **k)
        (results, _), _ = got
        plans.append([(tuple(sorted((o["slot"], o["i"]) for o in p)),
                       {k: m.get(k) for k in ("balanced", "survival", "threat", "mana", "damage", "measured")},
                       gear_sets.meets_floor("mana", m)) for p, m in results])
        return got
    gear_sets._rank_plans = recorded
    chosen, best_plan = [], gear_sets.best_plan

    def selected(*a, **k):
        got = best_plan(*a, **k)
        chosen.append({goal: sorted(name for _, name in got["selected"].get(goal, ())) for goal in got["objectives"]})
        return got
    gear_sets.best_plan = selected
    inventory = {}
    spec = yaml.safe_load(args.candidates.read_text(encoding="utf-8")) if args.candidates else {}
    cands = candidate_items.records(spec) if spec.get("items") else []
    cache = build(data, db, consts, args.logs, False, extra_bags=cands, inventory=inventory, sessions=sessions,
                  block_samples=samples, event_weights=weights)
    verdicts = inventory_verdicts.verdicts(cache, inventory, item_key)
    rows = gear_plan.plan_rows(cache, spec, cands, None, gear_plan.worn_set_slots(data["items"]["equipped"])) \
        if cands else []
    folder = args.out / "tables"
    folder.mkdir(exist_ok=True)
    with open(folder / f"{name}.pkl", "wb") as fh:
        pickle.dump(dict(cache=cache, verdicts=verdicts, rows=rows, plans=plans, chosen=chosen, inventory=inventory), fh)
    return name, time.time() - t0, len(cache["items"]), len(verdicts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", type=Path, required=True)
    ap.add_argument("--sv", type=Path)
    ap.add_argument("--logs", nargs="+")
    ap.add_argument("--history", type=Path, required=True)
    ap.add_argument("--candidates", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--fixture", action="store_true")
    args = ap.parse_args()
    saved = json.loads((args.out / "weights.json").read_text(encoding="utf-8"))
    ext = json.loads((args.out / "extended.json").read_text(encoding="utf-8"))
    jobs = []
    for v in hx.VARIANTS:
        sets = saved["weights"][v]
        for k, w in enumerate(sets):
            jobs.append((f"{v}-{k}", args, w, saved["blocks"]))
        bands = [b for b in ext if all(b in w for w in sets)]
        jobs.append((f"{v}-pooled", args, {b: pooled([w[b] for w in sets], extended_stamina(ext[b], v))
                                           for b in bands}, saved["blocks"]))
    jobs = [j for j in jobs if not args.only or j[0] in args.only]
    jobs.sort(key=lambda j: not j[0].endswith("pooled"))
    os.environ["FPL_SIM_WORKERS"] = "1"
    with ProcessPoolExecutor(args.jobs) as pool:
        for name, seconds, items, found in pool.map(make, jobs):
            print(f"{name}: {seconds:.0f} s, {items} scored items, {found} verdicts", flush=True)


if __name__ == "__main__":
    main()
