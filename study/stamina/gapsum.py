"""Tables from gapheal.py's output: python gapsum.py gaps.json [--since 1201]. Intervals are 2 SE over dungeon visits (bootstrap)."""
import json, random, statistics as st, sys
R = json.load(open(sys.argv[1])); since = sys.argv[sys.argv.index("--since") + 1] if "--since" in sys.argv else ""
R = [r for r in R if not since or r["log"][:4] >= since]
v = lambda r, k: r.get(k) or 0.
size = lambda r: "boss" if r["boss"] else "1" if r["foes"] == 1 else "2-4" if r["foes"] <= 4 else "5+"
net = lambda r: max(0., r["end"] - v(r, "paid0"))      # still missing once heals already paid for have landed
rnd = random.Random(3)
def boot(rows, f, n=300):
    G = {}
    for r in rows: G.setdefault((r["log"], r["visit"]), []).append(r)
    g = list(G.values()); out = []
    for _ in range(n):
        q = [r for x in rnd.choices(g, k=len(g)) for r in x]
        try: out.append(f(q))
        except ZeroDivisionError: pass
    return 2 * st.pstdev(out) if out else float("nan")
def ratio(a, b): return lambda q: sum(a(r) for r in q) / sum(b(r) for r in q)
def slope(a, b):
    def f(q):
        x, y = [b(r) for r in q], [a(r) for r in q]; mx, my = st.fmean(x), st.fmean(y); return sum((i - mx) * (j - my) for i, j in zip(x, y)) / sum((i - mx) ** 2 for i in x)
    return f
def show(name, rows, f): print(f"    {name:62s} {f(rows):7.3f} +- {boot(rows, f):.3f}")
print(len(R), "gaps,", len({(r['log'], r['visit']) for r in R}), "visits,", len({r['log'] for r in R}), "logs; gap seconds quartiles", [round(x) for x in st.quantiles([r["s"] for r in R], n=4)])
print("free below -3% of health (reading faults):", sum(r["free"] < -.03 for r in R), " above +30%:", sum(r["free"] > .3 for r in R))
for b in ("all", "1", "2-4", "5+", "boss"):
    q = [r for r in R if b == "all" or size(r) == b]
    if len(q) < 8: print(b, len(q), "too few"); continue
    M = sum(r["end"] + r["dmg"] for r in q); print(f"\n== {b}: {len(q)} gaps. Missing at the end: mean {st.fmean(r['end'] for r in q):.1%}, quartiles {[f'{x:.0%}' for x in st.quantiles([r['end'] for r in q], n=4)]}; after heals already paid {st.fmean(map(net, q)):.1%}; damage in the gap {st.fmean(r['dmg'] for r in q):.1%}; next pull starts missing {st.fmean(r['next_hp'] for r in q):.1%}")
    print("    where the missing health goes:", {k: f"{sum(v(r, k) for r in q) / M:.0%}" for k in ("paid0", "new", "mend", "self", "other", "free")}, "carried", f"{sum(r['next_hp'] for r in q) / M:.0%}")
    show("healer pools spent after the end, per bar still missing (ratio)", q, ratio(lambda r: v(r, "mana"), net)); show("the same as a slope", q, slope(lambda r: v(r, "mana"), net))
    show("bars healed by new casts per bar still missing (ratio)", q, ratio(lambda r: v(r, "new"), net)); show("the same as a slope", q, slope(lambda r: v(r, "new"), net))
    show("bars carried into the next pull per bar still missing (ratio)", q, ratio(lambda r: r["next_hp"], net)); show("the same as a slope", q, slope(lambda r: r["next_hp"], net))
    show("free bars per bar still missing (ratio)", q, ratio(lambda r: r["free"], net)); show("the same as a slope", q, slope(lambda r: r["free"], net))
    show("pools per effective bar healed inside the pull", q, ratio(lambda r: v(r, "in_mana"), lambda r: v(r, "in_eff")))
    show("pools per effective bar healed by new casts after it", q, ratio(lambda r: v(r, "mana"), lambda r: v(r, "new") + 1e-9))
print("\nby health still missing: gaps, share with a new cast, pools spent, bars healed new, free, carried, seconds")
for lo, hi in ((0, .02), (.02, .1), (.1, .2), (.2, .35), (.35, .5), (.5, 1.01)):
    q = [r for r in R if lo <= net(r) < hi]
    if q: print(f"    {lo:.0%}-{hi:.0%}: {len(q)}  {sum(v(r, 'casts') > 0 for r in q) / len(q):.0%}  {st.fmean(v(r, 'mana') for r in q):.3f}  {st.fmean(v(r, 'new') for r in q):.1%}  {st.fmean(r['free'] for r in q):.1%}  {st.fmean(r['next_hp'] for r in q):.1%}  {st.median(r['s'] for r in q):.0f}")
print("by gap length: gaps, still missing, new, free, carried")
for lo, hi in ((0, 8), (8, 15), (15, 30), (30, 60), (60, 1801)):
    q = [r for r in R if lo <= r["s"] < hi]
    if q: print(f"    {lo}-{hi} s: {len(q)}  {st.fmean(map(net, q)):.1%}  {st.fmean(v(r, 'new') for r in q):.1%}  {st.fmean(r['free'] for r in q):.1%}  {st.fmean(r['next_hp'] for r in q):.1%};  free per second {sum(r['free'] for r in q) / sum(r['s'] for r in q):.4f}")
h = [r for r in R if r.get("healer1") is not None and v(r, "mana") > 0]
if h: print("healer's mana when the next pull opens, weighted by the mana spent on you in the gap: at 95% or more", f"{sum(v(r, 'mana') for r in h if r['healer1'] >= .95) / sum(v(r, 'mana') for r in h):.0%}", " under 50%", f"{sum(v(r, 'mana') for r in h if r['healer1'] < .5) / sum(v(r, 'mana') for r in h):.0%}")
