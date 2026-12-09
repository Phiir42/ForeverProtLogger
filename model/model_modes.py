"""Command-line modes of forever_prot_weights_model.py. They run only when the model gets arguments; with none it
prints its usual table from its own CHAR, FIGHT, TALENTS and ASSUMPTIONS.

    python model/forever_prot_weights_model.py --inputs inputs/fpl_inputs_2026-12-09.json
    python model/forever_prot_weights_model.py --inputs <json> --per-pull
    python model/forever_prot_weights_model.py --inputs <json> --char buff-independent --per-pull
    python model/forever_prot_weights_model.py --inputs <json> --gear

--inputs <json>  CHAR, FIGHT, TALENTS and ASSUMPTIONS from fpl_export.py's file. Values the file doesn't fill keep
                 the model's numbers; both lists are printed first.
--char           recorded (default: the buffs you had in the pulls) or buff-independent (only your own buffs; also
                 no Mana Spring and no group damage procs).
--per-pull       run the model once per recorded pull (its start mana and length) and average the weights, as the
                 stat-weight doc's method describes.
--gear           score every item you can use in your bags and bank against what you wear, with the general-purpose
                 weights (buff-independent, averaged over the pulls, mean of the multi-mob pull and single target),
                 and print the upgrades.
"""
import argparse
import json
import sys

SECTIONS = ("CHAR", "FIGHT", "TALENTS", "ASSUMPTIONS")
SINGLE = dict(N_MOBS=1, CONS_UPTIME=0.0)
WEAPON_LOCS = ("INVTYPE_WEAPON", "INVTYPE_WEAPONMAINHAND")
SLOT_NAMES = {1: "head", 2: "neck", 3: "shoulder", 5: "chest", 6: "waist", 7: "legs", 8: "feet", 9: "wrist",
              10: "hands", 11: "finger", 12: "finger", 13: "trinket", 14: "trinket", 15: "back", 16: "main hand",
              17: "off hand", 18: "relic"}


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------
def load_inputs(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    missing = [s for s in SECTIONS if s not in data]
    if missing:
        raise SystemExit(f"{path}: not an fpl_export.py file (no {', '.join(missing)})")
    return data


def merged(m, data, which):
    """The model's CHAR, FIGHT, TALENTS and ASSUMPTIONS with the file's values on top.
    Returns (dicts, kept: model values the file doesn't fill, extra: file values the model has no key for)."""
    dicts, kept, extra = {}, [], []
    for sec in SECTIONS:
        base = dict(getattr(m, sec))
        src = data[sec][which] if sec == "CHAR" else data[sec]
        if sec == "ASSUMPTIONS" and which == "buff_independent":
            src = {**src, **(data.get("buff_independent_overrides") or {})}
        got = set()
        for k, ent in src.items():
            v = ent.get("value") if isinstance(ent, dict) else ent
            if v is None:
                continue
            if k not in base:
                extra.append(f"{sec}.{k}")
            base[k] = v
            got.add(k)
        kept += [f"{sec}.{k}" for k in getattr(m, sec) if k not in got]
        dicts[sec] = base
    return dicts, kept, extra


def pull_list(data):
    """(start mana, length) of every recorded pull that has both."""
    return [(p["start_mana"], p["length"]) for p in data.get("per_pull") or []
            if p.get("start_mana") is not None and p.get("length")]


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------
def run(m, d, pulls=None, **kw):
    """One model run, or one per pull (start mana and length) with the results' weights averaged.
    Returns (weights, w_surv, w_thr, runs)."""
    if not pulls:
        r = m.model(c=d["CHAR"], f=d["FIGHT"], t=d["TALENTS"], a=d["ASSUMPTIONS"], **kw)
        return r["weights"], r["w_surv"], r["w_thr"], [r]
    runs = []
    for start, length in pulls:
        a = {**d["ASSUMPTIONS"], "START_MANA": start, "T_PULL": length}
        runs.append(m.model(c=d["CHAR"], f=d["FIGHT"], t=d["TALENTS"], a=a, **kw))
    avg = lambda key: {k: sum(r[key][k] for r in runs) / len(runs) for k in runs[0][key]}
    return avg("weights"), avg("w_surv"), avg("w_thr"), runs


def scenarios(d):
    n = d["FIGHT"]["N_MOBS"]
    return [(f"{n:g}-mob pull", {}), ("single target", dict(SINGLE)),
            ("survival only", dict(LAM=0.0)), ("threat double", dict(LAM=2.0))]


def print_weights(m, d, pulls, out):
    for label, kw in scenarios(d):
        w, _, _, runs = run(m, d, pulls, **kw)
        if pulls:
            label += f" (averaged over {len(runs)} pulls)"
        print(label, {k: round(float(v), 2) for k, v in w.items()}, file=out)
        print('   ', {k: round(float(v), 1) for k, v in m.score(w).items()}, file=out)


# ---------------------------------------------------------------------------
# Gear
# ---------------------------------------------------------------------------
def general_weights(m, d, pulls):
    """The doc's general-purpose weights: mean of the multi-mob pull and single target, each averaged over the pulls."""
    w_pull, *_ = run(m, d, pulls)
    w_one, *_ = run(m, d, pulls, **SINGLE)
    return {k: (w_pull[k] + w_one[k]) / 2 for k in w_pull}, w_pull, w_one


def item_score(weights, stats):
    return sum(weights.get(k, 0.0) * v for k, v in (stats or {}).items())


def weapon_swap(m, d, pulls, cur, new):
    """Stamina-equivalent value of swapping the main hand's damage and speed (its other stats are scored apart):
    the model rerun with the new weapon, by the doc's general weighting (pull and single target, over the pulls)."""
    c0 = d["CHAR"]
    f = new["speed"] / cur["speed"]
    c1 = dict(c0, W_MIN=new["min"] + (c0["W_MIN"] - cur["min"]) * f, W_MAX=new["max"] + (c0["W_MAX"] - cur["max"]) * f,
              SPEED=c0["SPEED"] * f)
    vals = []
    for kw in ({}, dict(SINGLE)):
        for start, length in (pulls or [(None, None)]):
            a = dict(d["ASSUMPTIONS"])
            if start is not None:
                a.update(START_MANA=start, T_PULL=length)
            r0 = m.model(c=c0, f=d["FIGHT"], t=d["TALENTS"], a=a, **kw)
            r1 = m.model(c=c1, f=d["FIGHT"], t=d["TALENTS"], a=a, **kw)
            lam = kw.get("LAM", a["LAM"])
            sv = r0["eff"]["Stamina"][0]
            vals.append(((r1["ln_ttd"] - r0["ln_ttd"]) + lam * 100 * (r1["threat"] / r0["threat"] - 1)) / sv)
    return sum(vals) / len(vals)


def gear(m, data, d, pulls, out):
    items = data.get("items") or {}
    slots = items.get("slots") or {}
    if not slots:
        raise SystemExit("the inputs file has no item slot map; rerun fpl_export.py")
    W, w_pull, w_one = general_weights(m, d, pulls)
    how = f"averaged over {len(pulls)} pulls" if pulls else "one run at the file's START_MANA and T_PULL"
    print(f"General-purpose weights (buff-independent; mean of the {d['FIGHT']['N_MOBS']:g}-mob pull and single "
          f"target, {how}):", file=out)
    print("   ", {k: round(float(v), 2) for k, v in W.items()}, file=out)
    equipped = {r["slot"]: r for r in items.get("equipped") or []}
    sets = {s["set_id"]: s for s in items.get("sets") or []}
    cands = [(r, "bags") for r in items.get("bags") or []] + [(r, "bank") for r in items.get("bank") or []]
    rows, unusable, no_slot = [], [], []
    for r, where in cands:
        ss = slots.get(r.get("equip_loc") or "")
        if not ss:
            no_slot.append(r)
            continue
        if not r.get("usable"):
            unusable.append(r)
            continue
        cur = [(s, equipped.get(s)) for s in ss]
        empty = [s for s, e in cur if e is None]
        if empty:
            slot, old = empty[0], None
        else:
            slot, old = min(cur, key=lambda x: item_score(W, x[1]["stats"]))
        delta = item_score(W, r["stats"]) - (item_score(W, old["stats"]) if old else 0.0)
        notes = []
        wpn = None
        if r.get("equip_loc") in WEAPON_LOCS and r.get("weapon") and old and old.get("weapon"):
            wpn = weapon_swap(m, d, pulls, old["weapon"], r["weapon"])
            delta += wpn
            notes.append(f"weapon damage and speed {wpn:+.1f} ({r['weapon']['min']}-{r['weapon']['max']} at "
                         f"{r['weapon']['speed']} vs {old['weapon']['min']}-{old['weapon']['max']} at {old['weapon']['speed']})")
        worst = None
        if old and old.get("set_id") and old["set_id"] != r.get("set_id"):
            s = sets.get(old["set_id"])
            if s and s.get("active"):
                lost = item_score(W, s.get("stats"))
                worst = delta - lost
                extra = f"; also unscored: {'; '.join(s['unscored'])}" if s.get("unscored") else ""
                notes.append(f"may break {s.get('name')} ({s['pieces']} worn): its scored bonuses are worth {lost:.1f}"
                             f"{extra}")
        if old and old.get("enchant"):
            notes.append(f"your {', '.join(f'+{v} {k}' for k, v in old['enchant'].items())} enchant "
                         f"({item_score(W, old['enchant']):.1f}) stays on the old item")
        if r.get("unscored"):
            notes.append("not scored: " + "; ".join(r["unscored"]))
        rows.append(dict(item=r, where=where, slot=slot, old=old, delta=delta, worst=worst, notes=notes, weapon=wpn))
    rows.sort(key=lambda x: -x["delta"])
    up = [x for x in rows if x["delta"] > 0]
    print(f"\nUpgrades ({len(up)} of {len(rows)} usable items in your {'bags and bank' if items.get('bank') else 'bags'}):",
          file=out)
    for x in up:
        r, old = x["item"], x["old"]
        tag = f"+{x['delta']:.1f}" + (f" (worst case {x['worst']:+.1f})" if x["worst"] is not None else "")
        over = f"over {old['name']}" if old else "into an empty slot"
        print(f"  {tag:>22}  {r['name']} ({x['where']}) {over} [{SLOT_NAMES.get(x['slot'], x['slot'])}]", file=out)
        for n in x["notes"]:
            print(f"  {'':>22}    {n}", file=out)
    if not up:
        print("  none", file=out)
    rest = [x for x in rows if x["delta"] <= 0]
    if rest:
        print("\nNot upgrades: " + "; ".join(f"{x['item']['name']} {x['delta']:+.1f}" for x in rest), file=out)
    if unusable:
        print("Can't use: " + "; ".join(f"{r['name']} ({r.get('why_not')})" for r in unusable), file=out)
    if not items.get("bank"):
        print("Bank: not scanned yet (open your bank with the addon loaded, then export again).", file=out)
    return rows


# ---------------------------------------------------------------------------
def main(argv, m, out=None):
    out = out or sys.stdout
    ap = argparse.ArgumentParser(prog="forever_prot_weights_model.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inputs", help="fpl_export.py JSON file")
    ap.add_argument("--char", choices=("recorded", "buff-independent"), default="recorded")
    ap.add_argument("--per-pull", action="store_true", help="run once per recorded pull and average the weights")
    ap.add_argument("--gear", action="store_true", help="score the items in your bags and bank")
    args = ap.parse_args(argv)
    if not args.inputs:
        ap.error("--char, --per-pull and --gear need --inputs")
    data = load_inputs(args.inputs)
    which = args.char.replace("-", "_")
    d, kept, extra = merged(m, data, which)
    pulls = pull_list(data) if args.per_pull else None
    if args.per_pull and not pulls:
        raise SystemExit("--per-pull: the inputs file has no pulls with a start mana and length")
    snap = data.get("snapshot") or {}
    print(f"inputs: {args.inputs} (snapshot #{snap.get('id')}, level {snap.get('level')}, "
          f"{len(data.get('per_pull') or [])} pulls); CHAR {args.char}", file=out)
    if kept:
        print("kept from the model (not in the inputs): " + ", ".join(kept), file=out)
    if extra:
        print("in the inputs, not used by the model: " + ", ".join(extra), file=out)
    if args.gear:
        bi, _, _ = merged(m, data, "buff_independent")
        gear(m, data, bi, pull_list(data), out)
        return 0
    print_weights(m, d, pulls, out)
    return 0
