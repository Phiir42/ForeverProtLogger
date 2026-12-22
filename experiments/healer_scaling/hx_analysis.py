"""Aggregates of the experiment for the report. --private adds item names, for use on the PC only."""
import argparse
import json
import math
import pickle
import random
from collections import Counter, defaultdict
from pathlib import Path

LOWEST_RATE, TAKEN_RATE, DEATH_COST = 1.198, 0.327, 2.0     # pipeline/survival_cost.py
V = ("S", "F", "SG", "FG")


def cost(shapes, at_base):
    g = "group_base" if at_base else "group"
    return sum(s["mana"] + LOWEST_RATE * s["low"] + TAKEN_RATE * s[g] + DEATH_COST * s["died"]
               for s in shapes) / len(shapes)


def price(blocks, trial, at_base, step, pick=None):
    def total(name, base):
        return sum(cost([b[name][i] for i in pick] if pick else b[name], base) for b in blocks)
    a, b = total("base", False), total(trial, at_base)
    return 100 * math.log(a / b) / step


def mean(x):
    return sum(x) / len(x)


def sd(x):
    m = mean(x)
    return math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1)) if len(x) > 1 else 0.


def q(x, p):
    x = sorted(x)
    return x[min(len(x) - 1, max(0, round(p * (len(x) - 1))))]


def stamina(ext, info):
    rng = random.Random(1)
    out = {}
    for band, blocks in ext.items():
        shapes = len(blocks[0]["base"])
        steps = sorted({int(k[1:]) for k in blocks[0] if k != "base"})
        res = dict(info=info[band], blocks=len(blocks))
        draws = [([rng.randrange(shapes) for _ in range(shapes)],
                  [blocks[rng.randrange(len(blocks))] for _ in blocks]) for _ in range(1000)]
        for step in steps:
            boots = {}
            for v in V:
                t, at = f"{v[0]}{step}", v.endswith("G")
                each = [price([b], t, at, step) for b in blocks]       # one block = one production-size measurement
                boots[v] = [price(bs, t, at, step, pick) for pick, bs in draws]
                res[f"{v} step {step}"] = dict(
                    price=price(blocks, t, at, step), se_trials=sd(each) / math.sqrt(len(each)), one_run_sd=sd(each),
                    one_run_min=min(each), one_run_max=max(each), one_run_nonpositive=sum(e <= 0 for e in each),
                    pulls95=[q(boots[v], .025), q(boots[v], .975)], pulls_nonpositive=mean([b <= 0 for b in boots[v]]))
            for a, b in (("S", "F"), ("S", "SG"), ("F", "FG")):
                r = [x / y for x, y in zip(boots[a], boots[b]) if y > 0]
                res[f"{a}/{b} step {step}"] = dict(
                    ratio=res[f"{a} step {step}"]["price"] / res[f"{b} step {step}"]["price"],
                    pulls95=[q(r, .025), q(r, .975)], undefined=1 - len(r) / len(boots[a]))
        parts = {}
        for t in blocks[0]:
            parts[t] = {k: mean([s[k] for b in blocks for s in b[t]]) for k in blocks[0]["base"][0]}
            parts[t]["cost"] = mean([cost(b[t], False) for b in blocks])
            parts[t]["effective"] = parts[t]["raw"] - parts[t]["over"]
        res["parts"] = parts
        # Pull by pull: does the raw healing change between base, scaled and fixed?
        out[band] = res
    return out


def slopes(paths):
    groups, pulls = [], []
    for p in paths:
        d = json.loads(p.read_text(encoding="utf-8"))
        groups += d["groups"]
        pulls += d["pulls"]
    out = {}

    def fit(rows):
        sxx = sum(r["sxx"] for r in rows)
        b = sum(r["sxy"] for r in rows) / sxx
        by = defaultdict(float)
        for r in rows:
            by[r["log"]] += r["sxy"] - b * r["sxx"]
        k = len(by)
        se = math.sqrt(sum(v * v for v in by.values()) * k / max(1, k - 1)) / sxx
        return dict(slope=b, se=se, n=sum(r["n"] for r in rows), groups=len(rows), logs=k,
                    span=mean([r["span"] for r in rows]))
    for min_span in (0., .05):
        for who in ("all", "main"):
            for era in ("all", "to 13 Dec", "after 13 Dec"):
                for kind in ("direct", "tick", "mend"):
                    by = defaultdict(list)
                    for g in groups:
                        if (g["kind"] == kind and g["span"] >= min_span and who in ("all", g["who"])
                                and era in ("all", g["era"])):
                            by[g["measure"]].append(g)
                    for m, rows in by.items():
                        out[f"span>={min_span} | {who} | {era} | {kind} | {m}"] = fit(rows)
    casts = {}
    for name in ("direct_casts", "raw", "effective"):
        # y on log max health and log damage taken, inside each log and healer
        xx, zz, xz = (sum(p[k] for p in pulls) for k in ("xx", "zz", "xz"))
        xy, zy = (sum(p[name][k] for p in pulls) for k in ("xy", "zy"))
        det = xx * zz - xz * xz
        if det <= 0:
            continue
        b, c = (zz * xy - xz * zy) / det, (xx * zy - xz * xy) / det
        by = defaultdict(float)
        for p in pulls:
            by[p["log"]] += (zz * (p[name]["xy"] - b * p["xx"] - c * p["xz"])
                             - xz * (p[name]["zy"] - b * p["xz"] - c * p["zz"])) / det
        n = sum(p["n"] for p in pulls)
        casts[name] = dict(slope=b, se=math.sqrt(sum(v * v for v in by.values())), pulls=n, logs=len(by),
                           mean=sum(p[name]["mean"] * p["n"] for p in pulls) / n)
    return dict(slopes=out, per_pull=casts)


def kendall(a, b):
    keys = [k for k in a if k in b]
    con = dis = 0
    for i, x in enumerate(keys):
        for y in keys[:i]:
            s = (a[x] - a[y]) * (b[x] - b[y])
            con += s > 0
            dis += s < 0
    return (con - dis) / max(1, con + dis), dis, con + dis


def deltas(t):
    """{(item, profile label, slot): (delta, margin)}."""
    labels = [p["label"] for p in t["cache"]["profiles"]]
    return {(k, labels[i - 1], s["slot"]): (s["delta"], s.get("margin") or 0.)
            for k, e in t["cache"]["items"].items() for i, s in e["scores"].items()}


def objectives(t):
    """{(profile, goal): the items of its best set}. Every profile searched its sets once, in order."""
    labels = [p["label"] for p in t["cache"]["profiles"]]
    assert len(labels) == len(t["chosen"]) and not t["cache"]["extra_sets"], "a profile without scores"
    return {(x, g): tuple(items) for x, c in zip(labels, t["chosen"]) for g, items in c.items()}


def compare_tables(a, b, names):
    """What changes between two tables; `names` keeps item names in the examples."""
    A, B = deltas(a), deltas(b)
    keys = [k for k in A if k in B]
    diff = [B[k][0] - A[k][0] for k in keys]
    out = dict(scores=len(keys), mean_abs=mean([abs(d) for d in diff]), max_abs=max(map(abs, diff)),
               moved_beyond_margin=sum(abs(B[k][0] - A[k][0]) > A[k][1] for k in keys),
               sign_flips=sum(A[k][0] * B[k][0] < 0 and min(abs(A[k][0]), abs(B[k][0])) >= .05 for k in keys),
               only_one_side=len(A.keys() ^ B.keys()))
    per = {}
    for label in {k[1] for k in keys}:
        x, y = ({k: t[k][0] for k in keys if k[1] == label} for t in (A, B))
        tau, dis, pairs = kendall(x, y)
        per[label] = dict(tau=tau, swapped=dis, pairs=pairs)
    out["order"] = per
    # best candidate per slot and profile
    best = {}
    for k in keys:
        for i, t in enumerate((A, B)):
            cur = best.setdefault((k[1], k[2]), [None, None])
            if t[k][0] > 0 and (cur[i] is None or t[k][0] > t[cur[i]][0]):
                cur[i] = k
    changed = {s: v for s, v in best.items() if (v[0] or [None])[0] != (v[1] or [None])[0]}
    out["best_in_slot"] = dict(slots=len(best), changed=len(changed), examples=[
        dict(profile=s[0], slot=s[1], before=[A[v[0]][0], B[v[0]][0]] if v[0] else None,
             after=[A[v[1]][0], B[v[1]][0]] if v[1] else None,
             **(dict(names=[a["cache"]["items"][x[0]]["name"] if x else None for x in v]) if names else {}))
        for s, v in changed.items()])
    va, vb = a["verdicts"], b["verdicts"]
    moves = Counter((va[k]["verdict"], vb[k]["verdict"]) for k in va if k in vb)
    out["verdicts"] = dict(items=len(va), before=Counter(v["verdict"] for v in va.values()),
                           moves={f"{x}->{y}": n for (x, y), n in moves.items() if x != y},
                           why_changed=sum(va[k]["why"] != vb[k]["why"] for k in va if k in vb),
                           examples=[dict(before=[va[k]["verdict"], va[k]["why"] if names else None],
                                          after=[vb[k]["verdict"], vb[k]["why"] if names else None],
                                          scores={s[1]: [round(A[s][0], 2), round(B[s][0], 2)]
                                                  for s in keys if s[0] == k},
                                          **(dict(name=va[k]["name"]) if names else {}))
                                     for k in va if k in vb and (va[k]["verdict"], va[k]["why"]) !=
                                     (vb[k]["verdict"], vb[k]["why"])])
    oa, ob = objectives(a), objectives(b)
    sets = {}
    for goal in sorted({g for _, g in oa}):
        labels = [x for x, g in oa if g == goal and (x, g) in ob]
        moved = [x for x in labels if oa[x, goal] != ob[x, goal]]
        sets[goal] = dict(profiles=len(labels), changed=len(moved), where=moved,
                          **(dict(items=[[oa[x, goal], ob[x, goal]] for x in moved]) if names else {}))
    out["best_sets"] = sets
    mana = []
    for x, y in zip(a["plans"], b["plans"]):
        px, py = {p: ok for p, _, ok in x}, {p: ok for p, _, ok in y}
        both = [p for p in px if p in py]
        mana.append(dict(plans=len(both), only_one=len(px.keys() ^ py.keys()), eligible=sum(px[p] for p in both),
                         eligible_after=sum(py[p] for p in both), gained=sum(py[p] and not px[p] for p in both),
                         lost=sum(px[p] and not py[p] for p in both)))
    out["mana_eligibility"] = mana
    if a["rows"]:
        ra, rb = ({r["name"]: r for r in t["rows"]} for t in (a, b))
        x, y = ({n: r["score"] for n, r in t.items()} for t in (ra, rb))
        tau, dis, pairs = kendall(x, y)
        big = sorted((n for n in x if n in y), key=lambda n: -abs(y[n] - x[n]))[:12]
        out["gear_plan"] = dict(
            candidates=len(x), tau=tau, swapped=dis, pairs=pairs, sign_flips=sum(
                x[n] * y[n] < 0 and min(abs(x[n]), abs(y[n])) >= .05 for n in x if n in y),
            listed_before=sum(v > .1 for v in x.values()), listed_after=sum(v > .1 for v in y.values()),
            set_slot=dict(n=sum(ra[n]["set_slot"] for n in ra), upgrades_before=sum(
                ra[n]["set_slot"] and x[n] > 0 for n in ra), upgrades_after=sum(
                rb[n]["set_slot"] and y[n] > 0 for n in rb)),
            largest=[dict(slot=ra[n]["slot"], set_slot=ra[n]["set_slot"], stats=ra[n]["stats"] if names else None,
                          name=n if names else None, before=x[n], after=y[n], margin=ra[n]["margin"]) for n in big])
    return out


def stats_and_break_even(tables):
    out = {}
    for v, t in tables.items():
        for p in t["cache"]["profiles"]:
            out.setdefault(p["label"], {})[v] = {k: round(x, 4) for k, x in p["weights"].items() if x}
    return out


def talents(path):
    rows = json.loads(path.read_text(encoding="utf-8"))
    by = {(r["seed"], r["variant"]): r for r in rows}
    seeds = sorted({r["seed"] for r in rows})
    out = {}
    for v in V:
        same = [[(s["name"], s["rank"]) for s in by[k, v]["steps"]] == [(s["name"], s["rank"])
                for s in by[k, "S"]["steps"]] for k in seeds]
        final = [sorted(s["name"] for s in by[k, v]["steps"]) == sorted(s["name"] for s in by[k, "S"]["steps"])
                 for k in seeds]
        names = by[seeds[0], v]["singles"]
        single = {n: [by[k, v]["singles"][n]["value"] for k in seeds] for n in names}
        tops = [max((n for n in names if names[n]["legal"]), key=lambda n: by[k, v]["singles"][n]["value"],
                    default=None) for k in seeds]
        out[v] = dict(same_order_as_S=same, same_talents_as_S=final, best_single=tops,
                      s1={b: [round(by[k, v]["s1"][b], 4) for k in seeds] for b in by[seeds[0], v]["s1"]},
                      singles={n: dict(mean=mean(x), sd=sd(x)) for n, x in single.items()},
                      orders=[[f"{s['level']}:{s['name']} {s['rank']} ({s['value']:+.1f})" for s in by[k, v]["steps"]]
                              for k in seeds])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=Path, required=True)
    ap.add_argument("--slopes", type=Path, nargs="*", default=[])
    ap.add_argument("--private", action="store_true")
    a = ap.parse_args()
    out = {}
    if a.slopes:
        out["slopes"] = slopes(a.slopes)
    if (a.dir / "extended.json").exists():
        saved = json.loads((a.dir / "weights.json").read_text(encoding="utf-8"))
        ext = json.loads((a.dir / "extended.json").read_text(encoding="utf-8"))
        out["controls"], out["notes"] = saved["controls"], saved["notes"]
        out["stamina"] = stamina(ext, saved["info"])
        w = saved["weights"]
        out["seed_sets"] = {b: {v: dict(s1=[x[b]["stamina_log_cost"] if b in x else None for x in w[v]],
                                        stacking=[(x[b].get("bonuses") or {}).get("Stacking Stamina") if b in x
                                                  else None for x in w[v]]) for v in V} for b in ext}
        import hx_tables
        out["break_even"] = {}
        for b in ext:
            for v in V:
                rows = [x[b] for x in w[v] if b in x]
                if len(rows) < len(w[v]):
                    continue
                p = hx_tables.pooled(rows, hx_tables.extended_stamina(ext[b], v))

                def total(pair):        # ASSUMPTIONS LAM is 1
                    return pair[0] + pair[1]
                unit = total((p["survival"]["Stamina"], p["threat"]["Stamina"]))
                bonus = (p.get("bonuses") or {}).get("Stacking Stamina")
                each = [total(r["bonuses"]["Stacking Stamina"]) for r in rows if r.get("bonuses")]
                out["break_even"][f"{b} {v}"] = dict(
                    stamina_total=unit, five_piece_score=total(bonus) if bonus else None,
                    five_piece_by_seed=each, worth_steady_stamina=total(bonus) / unit if bonus else None)
    folder = a.dir / "tables"
    tables = {p.stem: pickle.loads(p.read_bytes()) for p in sorted(folder.glob("*.pkl"))} if folder.exists() else {}
    if tables:
        out["weights"] = stats_and_break_even({v: tables[f"{v}-pooled"] for v in V if f"{v}-pooled" in tables})
        cmp = out["tables"] = {}
        sets = sorted({n.split("-")[1] for n in tables})
        for x, y in (("S", "F"), ("S", "SG"), ("F", "FG"), ("S", "FG")):
            for k in sets:
                if f"{x}-{k}" in tables and f"{y}-{k}" in tables:
                    cmp[f"{x}->{y} {k}"] = compare_tables(tables[f"{x}-{k}"], tables[f"{y}-{k}"], a.private)
        # the current model against itself on other seeds: the noise a variant's change has to beat
        for k in sets:
            if k != "pooled" and "S-pooled" in tables:
                cmp[f"noise S-pooled->S-{k}"] = compare_tables(tables["S-pooled"], tables[f"S-{k}"], a.private)
    for p in sorted(a.dir.glob("talents*.json")):
        out[p.stem] = talents(p)
    name = "summary-private.json" if a.private else "summary.json"
    (a.dir / name).write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    print(a.dir / name)


if __name__ == "__main__":
    main()
