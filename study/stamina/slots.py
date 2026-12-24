"""Best owned item for each slot and pull size under each charge, from a tables.pkl made with --inv (0 = the worn item stays).
Usage: python slots.py <tables.pkl> <inv.txt>"""
import json, pickle, statistics as st, sys, collections
RES = pickle.load(open(sys.argv[1], "rb")); loc = {}
for l in open(sys.argv[2], encoding="utf-8"):
    if l.startswith("REC "): r = json.loads(l[4:])["r"]; loc[r["name"]] = {"INVTYPE_ROBE": "INVTYPE_CHEST", "INVTYPE_WEAPONMAINHAND": "INVTYPE_WEAPON"}.get(r.get("equip_loc"), r.get("equip_loc"))
N = list(dict.fromkeys(n for n, _ in RES)); ks = sorted({k for _, k in RES}); key0 = RES[N[0], ks[0]]; miss = set()
def best(n, seeds):
    """{(slot, pull size): (item, score, margin)}, scores averaged over the seed sets given."""
    z = collections.defaultdict(lambda: ("worn", 0., 0.))
    for key, d in key0["own"].items():
        name = key0["verdicts"][key]["name"]; s = loc.get(name) or miss.add(name) or name
        for l in d:
            v = [RES[n, k]["own"][key][l] for k in seeds if l in RES[n, k]["own"].get(key, {})]; z[s, l]
            if v and st.fmean(x[0] for x in v) > z[s, l][1]: z[s, l] = name, st.fmean(x[0] for x in v), v[0][1] or 0.
    return z
now = best(N[0], ks); print(len(key0["own"]), "scored items,", len({s for s, _ in now}), "slots,", len(now), "slot and pull size pairs; slot unknown for", sorted(miss))
for i in range(len(ks)):
    for j in range(i): x, y = best(N[0], [ks[i]]), best(N[0], [ks[j]]); print("  today, seed sets", ks[j], ks[i], "differ in", sum(x[q][0] != y[q][0] for q in x))
def score(n, name, l):
    if name == "worn": return 0.
    key = next(k for k in key0["own"] if key0["verdicts"][k]["name"] == name); return st.fmean(RES[n, k]["own"][key][l][0] for k in ks)
for n in N[1:]:
    b = best(n, ks); ch = [q for q in now if b[q][0] != now[q][0]]; print(f"{n}: {len(ch)} pairs change in the mean; per seed set {[sum(best(n, [k])[q][0] != best(N[0], [k])[q][0] for q in now) for k in ks]}")
    for q in ch: o, w = now[q][0], b[q][0]; print(f"    {q[0][8:]}, {q[1][:16]}: {o} -> {w}; lead of the old one today {score(N[0], o, q[1]) - score(N[0], w, q[1]):+.1f}, lead of the new one with the charge {score(n, w, q[1]) - score(n, o, q[1]):+.1f} (margins {now[q][2]:.1f}, {b[q][2]:.1f})")
    v = [[(RES[N[0], k]["verdicts"][key]["name"], RES[N[0], k]["verdicts"][key]["verdict"], RES[n, k]["verdicts"][key]["verdict"]) for key in RES[N[0], k]["verdicts"] if RES[n, k]["verdicts"][key]["verdict"] != RES[N[0], k]["verdicts"][key]["verdict"]] for k in ks]; print("    verdict changes per seed set", v)
