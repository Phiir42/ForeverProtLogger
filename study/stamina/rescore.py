"""Read-only study: stat values, owned verdicts, sets and the item list when health still missing at a pull's end is charged.
Needs a checkout with end_health.patch applied, and desk.py (project files, stamina-units) beside this file. desk.py's arguments, plus:
python rescore.py rows   ... --meas k0.json --offsets 0 1 2 3    simulate once per seed set, keep each trial's row and end health
python rescore.py tables ... --meas k0.json --charge charges.json   {name: {band: healer pools per bar of worn health still missing}}
A bar is the worn sheet's maximum health. Charging is added to each trial's cost afterwards, so every charge uses the same rolls."""
import collections, json, math, pickle, statistics as st, sys, time
from dataclasses import replace
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent)); import desk
desk.ap.add_argument("--charge", type=Path); desk.ap.add_argument("--bands", nargs="+")
desk.ap.add_argument("--carry", type=Path, help="{band: bars carried into the next pull per bar still missing}: every trial starts with that much health missing")
desk.ap.add_argument("--rows", type=Path, nargs="*", default=[], help="name=rows.pkl of other rows steps, which a charge names in its rows field"); desk.ap.add_argument("--inv", type=Path, help="inv.txt of q4's inv.py: treat every item he ever owned as owned")
SHOW = ("Stamina", "Armor", "Block value", "Defense", "Dodge (1%)", "Parry (1%)", "Block (1%)", "Strength", "Agility", "Intellect", "Attack power", "Spell power", "Hit (1%)")

def measurements(a): ev = json.loads(a.meas[0].read_text(encoding="utf-8")); return ev.get("measurements", ev)

def rows(a, C):
    from pipeline import live_encounters as le, gear_trials as gt, rotation_cumulative as rc, enemy_lifetimes as el, sim_pool, pull_replay as replay
    ev = measurements(a); cum = ev["cumulative"]; carry = json.loads(a.carry.read_text(encoding="utf-8")) if a.carry else {}; ch = gt.rt.Character(C["data"], C["db"], C["consts"]); w = rc.weigh(C["sessions"], ch.char["LEVEL"]); _, bands = le.orders(ch, C["sessions"], cum); OUT = {}
    for k in a.offsets or [0]:
        desk.seeded(k); kept = []; real = sim_pool.simulate_many
        def many(trials):
            got = real(trials); kept.append(got); return got
        for b in ev["weights"]:
            if a.bands and b not in a.bands: continue
            t0 = time.time(); s, fight, base = le.finite_setup(ch, w, b); c = bands[b]["choice"]; key = tuple(c["priority"]), c["reserve"]
            cases = [(1., le.healed(el.dynamic_case(base, fight, x))) for x in s["shapes"]]; made = []; hp = base.char["HP"]
            def ends(q, raw=False):
                """(bars still missing after heals under way, bars missing, bars healed), averaged as measure() averages cost."""
                z = [[(0., 0., 0.) if r.died_at is not None else (max(0., r.healing["end_missing"] - r.healing["end_paid"]) / hp, r.healing["end_missing"] / hp, (r.healing["healer"] - r.healing["healer_over"] + r.healing["hot"] - r.healing["hot_over"]) / hp) for r in R] for R in q]
                return [st.fmean(st.fmean(x[i] for x in R) for R in z) for i in range(3)]
            def play(trials, ky=key):
                kept.clear(); sim_pool.simulate_many = many
                try:
                    row = le.measure(trials, ky, cum["mana_value"], a.runs, 0)
                    if carry.get(b):      # play again, opening as this trial's own pulls leave him: the same health, whatever his maximum
                        owe = carry[b] * ends(kept[-1])[0] * hp; row = le.measure([(x, (z, e, replace(y, health=max(1., z.char["HP"] - owe)))) for x, (z, e, y) in trials], ky, cum["mana_value"], a.runs, 0)
                except ValueError as e: made.append(e); raise
                finally: sim_pool.simulate_many = real
                net, gross, healed = ends(kept[-1]); row = dict(row, net=net, gross=gross, healed=healed); made.append(row); return row
            W = gt._weights_from(ch, s, base, key, cases, a.runs, play)
            low, keep_c = {}, carry; carry = {}
            for d in (0., .05, .1, .2):      # what a pull costs when it starts with health missing
                low[d] = play([(x, (z, e, replace(y, health=hp * (1 - d)))) for x, (z, e, y) in cases]); made.pop()
            carry = keep_c
            OUT[k, b] = dict(made=made, low=low, hp=hp, step=ch.model.stat_steps(base.char, {}, base.talents, base.values)["Stamina"]); r = made[0]
            print(f"seed set {k} {b}: {len(made)} trials {time.time() - t0:.0f} s; cost {r['survival']:.3f} pools, healer {r['healer_mana']:.3f}, ends missing {r['gross']:.1%}, after heals under way {r['net']:.1%}; pools per bar healed in the pull {r['healer_mana'] / max(1e-9, r['healed']):.3f}")
            base0 = low[0.]; print("    starting with less health:", {d: dict(cost=round((q["survival"] - base0["survival"]) / d, 3), healer=round((q["healer_mana"] - base0["healer_mana"]) / d, 3), left=round((q["net"] - base0["net"]) / d, 3)) for d, q in low.items() if d}, "per bar", flush=True)
            pickle.dump(OUT, open(a.out / "rows.pkl", "wb"))

def charged(a, C, OUT, charge):
    """{(seed set, band): weights} with each trial's cost raised by charge[band] pools per bar still missing."""
    from pipeline import live_encounters as le, gear_trials as gt, rotation_cumulative as rc, enemy_lifetimes as el
    ev = measurements(a)
    if not hasattr(charged, "ch"):
        charged.ch = ch = gt.rt.Character(C["data"], C["db"], C["consts"]); w = rc.weigh(C["sessions"], ch.char["LEVEL"]); _, charged.bands = le.orders(ch, C["sessions"], ev["cumulative"]); charged.fin = {b: le.finite_setup(ch, w, b) for b in ev["weights"]}
    ch, res = charged.ch, {}
    for (k, b), o in OUT.items():
        s, fight, base = charged.fin[b]; c = charged.bands[b]["choice"]; cases = [(1., le.healed(el.dynamic_case(base, fight, x))) for x in s["shapes"]]; it = iter(o["made"]); x = charge.get(b, 0.)
        def play(trials, ky=None):
            r = next(it)
            if isinstance(r, ValueError): raise r
            return dict(r, survival=r["survival"] + x * r[charge.get("field", "net")])
        try: res[k, b] = gt._weights_from(ch, s, base, (tuple(c["priority"]), c["reserve"]), cases, a.runs, play)
        except StopIteration: res[k, b] = None      # the recorded calculation stopped early (no gain from Stamina on these rolls)
    return res

def tables(a, C):
    from pipeline import inventory_verdicts as iv, gear_plan as gp
    from pipeline.recordings import item_key
    from model import gear_sets as gs
    MADE = {"": pickle.load(open(a.out / "rows.pkl", "rb")), **{str(x).partition("=")[0]: pickle.load(open(str(x).partition("=")[2], "rb")) for x in a.rows}}; OUT = MADE[""]; ev = measurements(a); Q = {"now": {}, **json.loads(a.charge.read_text(encoding="utf-8"))}; ks = sorted(set.intersection(*({k for k, _ in o} for o in MADE.values()))); RES = {}
    for n, c in Q.items():
        OUT = MADE[c.get("rows", "")]; W = charged(a, C, OUT, c); base = {(k, b): OUT[k, b]["made"][0] for k, b in OUT}
        print(f"\n### {n} {c}")
        for b in ev["weights"]:
            z = [W[k, b] for k in ks if W.get((k, b))]
            if not z: continue
            print(f"  {b}: Stamina's saving, % of cost per point {st.fmean(x['stamina_log_cost'] for x in z):.4f} +- {2 * st.stdev([x['stamina_log_cost'] for x in z]) / math.sqrt(len(z)) if len(z) > 1 else 0:.4f}; survival value in Stamina", {s: round(st.fmean(x["survival"].get(s, 0.) for x in z), 3) for s in SHOW[1:] if s in z[0]["survival"]})
            print("      in pools of healer mana per point x 1000", {s: round(1000 * st.fmean((OUT[k, b]["made"][0]["survival"] + c.get(b, 0.) * OUT[k, b]["made"][0]["net"]) * W[k, b]["stamina_log_cost"] / 100 * (1 if s == "Stamina" else W[k, b]["survival"][s]) for k in ks if W.get((k, b))), 3) for s in SHOW if s in z[0]["survival"]})
        for k in ks:
            e2 = dict(ev, weights={b: W[k, b] for b in ev["weights"] if W.get((k, b))}); cache, pr, PRO, inv, _ = desk.tables(C, a, e2)
            V = iv.verdicts(cache, inv, item_key); S = {}
            for p, q in zip(cache["profiles"], PRO):
                for goal in gs.GOALS:
                    z = [t for t in q.get("plans") or [] if t[1].get("measured") and gs.meets_floor(goal, t[1])]
                    if z: x = max(z, key=lambda t: gs.rank(goal, t)); S[p["label"], goal] = (tuple(sorted(f"{o['item']['name']} for {(o.get('old') or {}).get('name')}" for o in x[0])), round(x[1].get("balanced", 0.), 2))
            own = {key: {cache["profiles"][i - 1]["label"]: (round(r["delta"], 2), r.get("margin")) for i, r in (cache["items"].get(key) or {}).get("scores", {}).items() if r and r.get("delta") is not None} for key in V}
            RES[n, k] = dict(verdicts=V, own=own, sets=S, rows=[{q: r[q] for q in ("name", "place", "slot", "score", "margin", "off_type", "by_profile", "harder")} for r in pr], steps=[(r["name"], r["place"]) for r in gp.progression(pr)] if pr else [], labels=[p["label"] for p in cache["profiles"]],
                auras={b: (w.get("auras"), w.get("stamina_log_cost"), w.get("scale")) for b, w in e2["weights"].items()})
        pickle.dump(RES, open(a.out / "tables.pkl", "wb")); print("   tables built", len(ks), flush=True)
    report(a)

def owned_before(a, C):
    """Treat every item he owned in an earlier snapshot as owned now (from q4's sets.py)."""
    from pipeline import score_tables, defense_observations as dfo
    have = {str(r.get("item_id")) for w in ("equipped", "bags", "bank") for r in C["data"]["items"].get(w) or []}; lvl = C["data"]["snapshot"]["level"]; add = []
    for l in open(a.inv, encoding="utf-8"):
        if not l.startswith("REC "): continue
        r = json.loads(l[4:])["r"]; loc = r.get("equip_loc")
        if str(r.get("item_id")) in have or (r.get("req_level") or 0) > lvl or loc in ("INVTYPE_2HWEAPON", "INVTYPE_HOLDABLE", "INVTYPE_BODY", "INVTYPE_TABARD") or r.get("item_id") == 5199: continue
        if r.get("subclass") in ("Cloth", "Leather") and loc != "INVTYPE_CLOAK": continue
        r = dict(r, slot=None, usable=True, where="bags"); r.pop("worn", None); add.append(r)
    print("added from earlier snapshots", len(add), [r["name"] for r in add]); real = score_tables.saved_character
    def more(data, db, consts):
        snap, rec, tal = real(data, db, consts); x = [dict(r) for r in add]
        dfo.satchel({"bags": x}, data.get("defense_calibration", {})); dfo.item_procs({"bags": x}, data.get("defense_calibration", {}))
        return snap, dict(rec, bags=[*(rec.get("bags") or []), *x]), tal
    score_tables.saved_character = more

def report(a, C=None):
    RES = pickle.load(open(a.out / "tables.pkl", "rb")); N = list(dict.fromkeys(n for n, _ in RES)); ks = sorted({k for _, k in RES}); short = lambda d: {q[:12]: v for q, v in d.items()}
    def facts(r):
        f = {}
        for key, v in r["verdicts"].items(): f["owned verdict", v["name"]] = v["verdict"]; f["owned verdict and reason", v["name"]] = (v["verdict"], v["why"])
        for key, d in r["own"].items():
            for l, (x, m) in d.items(): f["owned item, one pull size: better, worse or within the margin", (r["verdicts"][key]["name"], l)] = 0 if abs(x) <= (m or 0) else math.copysign(1, x)
        for q, v in r["sets"].items(): f["best owned set, " + q[1], q[0]] = v[0]
        best = {}
        for x in r["rows"]:
            i = x["name"], x["place"]; f["list: better or worse", i] = x["score"] > 0; f["list: better, worse or within the margin", i] = 0 if abs(x["score"]) <= (x["margin"] or 0) else math.copysign(1, x["score"]); f["list: shown as an upgrade", i] = x["score"] > .5
            if not x["off_type"] and (x["slot"] not in best or x["score"] > best[x["slot"]]["score"]): best[x["slot"]] = x
        for s, x in best.items(): f["list: best item for a slot", s] = x["name"]
        for x in r["rows"]: f["list: on the upgrade order", (x["name"], x["place"])] = (x["name"], x["place"]) in r["steps"]
        return f
    F = {q: facts(r) for q, r in RES.items()}; groups = list(dict.fromkeys(g for g, _ in F[N[0], ks[0]])); print("\nchanged against today, per seed set (same rolls); last column: today's own changes between seed sets")
    for g in groups:
        keys = [q for q in F[N[0], ks[0]] if q[0] == g]; d = lambda x, y: sum(x.get(q) != y.get(q) for q in keys)
        print(f"  {g} (of {len(keys)}):", {n: [d(F[N[0], k], F[n, k]) for k in ks] for n in N[1:]}, "| seeds", [d(F[N[0], i], F[N[0], j]) for i in ks for j in ks if j < i])
    for n in N[1:]:
        print(f"\nchanges that appear in every seed set: {n}")
        for g in groups:
            for q in [q for q in F[N[0], ks[0]] if q[0] == g and all(F[n, k].get(q) != F[N[0], k].get(q) for k in ks)]: print("  ", g, "|", q[1], "|", F[N[0], ks[0]][q], "->", F[n, ks[0]].get(q))
    print("\nowned scores, mean over seed sets (margin)")
    key0 = RES[N[0], ks[0]]
    for key, v in key0["verdicts"].items():
        if key0["own"].get(key): print("  ", v["verdict"], v["name"], {l[:12]: " / ".join(f"{st.fmean(RES[n, k]['own'][key][l][0] for k in ks):+.1f}" for n in N) + f" ({m})" for l, (_, m) in key0["own"][key].items()})
    print("\nbest owned sets, balanced"); [print("  ", l, {n: RES[n, ks[0]]["sets"].get((l, "balanced")) for n in N}) for l in key0["labels"]]
    for n in N[1:]:
        sh = []
        for i, r in enumerate(key0["rows"]):
            z = [{(x["name"], x["place"]): x for x in RES[m, k]["rows"]}.get((r["name"], r["place"])) for m in (N[0], n) for k in ks]
            u = st.fmean(w[1] / RES[N[0], k]["auras"][b][1] * (RES[n, k]["auras"][b][2] / RES[N[0], k]["auras"][b][2]) for k in ks for b, w in RES[n, k]["auras"].items() if b in RES[N[0], k]["auras"])
            if all(z): x, y = st.fmean(q["score"] for q in z[:len(ks)]), u * st.fmean(q["score"] for q in z[len(ks):]); sh.append((y - x, r["margin"] or 0, x, y, r["name"], r["slot"], r["off_type"]))
        if not sh: continue
        q = sorted(abs(s[0]) / max(s[1], .5) for s in sh); print(f"\nitem list, {n}: {len(sh)} rows, new scores put back in today's Stamina; shift over margin median {st.median(q):.2f}, 90th {q[int(.9 * len(q))]:.2f}, above one margin {sum(x > 1 for x in q)}; sign changes in the mean {sum(s[2] * s[3] < 0 for s in sh)}; of them beyond the margin before and after {sum(s[2] * s[3] < 0 and abs(s[2]) > s[1] and abs(s[3]) > s[1] for s in sh)}")
        for s in sorted([s for s in sh if s[2] * s[3] < 0], key=lambda s: -abs(s[0]))[:25]: print(f"     {s[4]} ({s[5]}{', ' + s[6][:7] if s[6] else ''}) {s[2]:+.1f} -> {s[3]:+.1f}, margin {s[1]:.1f}")
        print("   largest shifts:", [f"{s[4]} {s[2]:+.1f} -> {s[3]:+.1f} ({s[1]:.1f})" for s in sorted(sh, key=lambda s: -abs(s[0]))[:12]])
    print("\nRetribution against Devotion per band (survival, threat; Stamina units, threat unweighted)"); [print("  ", n, {b: x[0] for b, x in RES[n, ks[0]]["auras"].items()}) for n in N]

if __name__ == "__main__":
    a = desk.ap.parse_args(); a.out.mkdir(parents=True, exist_ok=True); C = None if a.step == "report" else desk.setup(a)
    if a.inv and C: owned_before(a, C)
    globals()[a.step](a, C)
