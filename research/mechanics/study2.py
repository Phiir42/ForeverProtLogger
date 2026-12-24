"""Second pass: enemies above your level by exact level, Judgement's crits, Holy Shield's crits, crushing blows,
rolling hits a minute. python study2.py ROWS_DIR SHEETS.json.gz"""
import sys, os, io, contextlib
sys.argv = [sys.argv[0], *sys.argv[1:]]
here = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(here, "study1.py"), encoding="utf-8").read().split('print("LOGS"')[0]
exec(compile(src, "study1.py", "exec"))          # loads the rows: inc, mine, sheets, helpers

print("== A. Your attacks by exact enemy level minus yours, at level 48+ (outcome % of all) ==")
A = DD(C)
for t, name, e, lv, out, s, log, ev in mine:
    if s and lv and e.startswith("n") and s["level"] >= 48:
        d = lv - s["level"]
        if d >= -1:
            A[(name, d)][out] += 1
            A[(name, d)]["HIT"] += unpack(s)["HIT"]
for k in sorted(A):
    c = A[k]; h = c.pop("HIT"); n = sum(c.values())
    if n >= 25:
        print(k, n, "sheet hit", round(h / n, 1), {o: round(100 * v / n, 1) for o, v in c.most_common()})
print("npc kinds 3+ above:", C((x[1].split(":")[1], x[2] - x[6]["level"], x[9][:4], x[6]["level"]) for x in inc if x[6] and x[2] and x[2] - x[6]["level"] >= 3).most_common(12))

print("\n== B. Crushing blows by enemy kind (3+ above): n swings, crush, crit, landed base median of crush and hit ==")
B = DD(lambda: DD(list))
for x in inc:
    if x[6] and x[2] and x[2] - x[6]["level"] >= 2:
        B[(x[1].split(":")[1], x[2], x[6]["level"], unpack(x[6])["DEF"])][x[3]].append(x[10])
for k, v in sorted(B.items(), key=lambda kv: -sum(map(len, kv[1].values())))[:14]:
    n = sum(map(len, v.values()))
    if n >= 20:
        print(k, n, {o: len(q) for o, q in v.items()}, "crush %", round(100 * len(v["crush"]) / n, 1), "base", [st.median(v[o]) for o in ("hit", "crush", "block") if v[o]])

print("\n== C. Holy Shield, Retribution Aura and spike crits by day ==")
H = DD(C)
for t, name, e, lv, out, s, log, ev in mine:
    if name in ("Holy Shield", "Retribution Aura", "Mithril Shield Spike"):
        H[(name, log[:4])][out == "crit"] += 1
        H[(name, log[:4])]["ev " + ev] += out == "crit"
print({f"{k[0]} {k[1]}": (v[True], v[True] + v[False]) for k, v in sorted(H.items()) if v[True] or k[0] == "Holy Shield"})

print("\n== D. Judgement of Fury crits: what goes with them ==")
J = []
FE = DD(list)
for path in sorted(glob.glob(os.path.join(rows_dir, "*.jsonl.gz"))):
    log = os.path.basename(path).replace("Archive-", "")[13:26]
    aura, casts, foe_aura = {}, [], DD(dict)
    hits = []
    for line in gzip.open(path, "rt", encoding="utf-8"):
        r = json.loads(line); k, t = r[0], r[1]
        if k == "A":
            if r[4] == "me":
                (aura.pop(r[6], None) if r[2] == "REMOVED" else aura.__setitem__(r[6], t))
            elif r[4].startswith("n"):
                (foe_aura[r[4]].pop(r[6], None) if r[2] == "REMOVED" else foe_aura[r[4]].__setitem__(r[6], t))
        elif k == "C":
            casts = [c for c in casts if t - c[0] < 2] + [(t, r[3], r[2])]
        elif k == "O" and (r[2].startswith("SWING") or r[6] in ("Seal of Fury", "Holy Strike")) or k == "o" and r[2].startswith("SWING"):
            hits.append((t, "white" if r[2].startswith("SWING") else r[6], k == "O"))
        if k == "O" and r[6] == "Judgement of Fury":
            s = sheet_at(t)
            near = [c for c in casts if "udgement" in c[1] and t - c[0] < .6]
            J.append(dict(t=t, log=log, id=r[5], crit="c" in r[13], cast=near[-1][1:] if near else None, lag=round(t - near[-1][0], 2) if near else None,
                          s=s, lv=r[4], me=set(aura), foe=set(foe_aura[r[3]]), e=r[3], base=r[8], amt=r[7]))
    FE[log] = hits
print("by damage spell id and cast:", {str(k): (n, c, round(100 * c / n, 1)) for k in {(j["id"], str(j["cast"])) for j in J}
      for n, c in [(sum((j["id"], str(j["cast"])) == k for j in J), sum(j["crit"] for j in J if (j["id"], str(j["cast"])) == k))] if n > 20})
print("lag after cast:", {str(l): (n, c) for l in sorted({j["lag"] for j in J}, key=str) for n, c in [(sum(j["lag"] == l for j in J), sum(j["crit"] for j in J if j["lag"] == l))] if n > 25})
late = [j for j in J if j["s"] and j["s"]["level"] >= 48]
print("late", len(late), "crits", sum(j["crit"] for j in late))
for who in ("me", "foe"):
    names = C(a for j in late for a in j[who])
    res = []
    for a, n in names.items():
        if 60 <= n <= len(late) - 60:
            c1 = sum(j["crit"] for j in late if a in j[who]); m = len(late) - n; c0 = sum(j["crit"] for j in late) - c1
            p = (c1 + c0) / len(late)
            res.append(((c1 / n - c0 / m) / math.sqrt(p * (1 - p) * (1 / n + 1 / m)), a, n, round(100 * c1 / n, 1), round(100 * c0 / m, 1)))
    for x in sorted(res, key=lambda q: -abs(q[0]))[:12]:
        print("  ", who, x[1], "z", round(x[0], 1), "with n", x[2], "crit", x[3], "without", x[4])
print("crit damage multiple:", round(st.median(j["amt"] / j["base"] for j in J if j["crit"] and j["base"]), 3))
print("by sheet spell crit rounded: n, crit %, mean melee sheet")
G = DD(list)
for j in late:
    G[round(unpack(j["s"])["SCRIT"] or 0)].append(j)
for k in sorted(G):
    v = G[k]; print("  ", k, len(v), round(100 * sum(j["crit"] for j in v) / len(v), 1), round(st.mean(unpack(j["s"])["CRIT"] for j in v), 1))
print("per log:", {k: (len(v), sum(j["crit"] for j in v)) for k in sorted({j["log"] for j in J}) for v in [[j for j in J if j["log"] == k]]})

print("\n== E. Same day, same sheet: crit % of white, Seal of Fury, Holy Strike, Consecration, Judgement, Fiery Weapon, Hammer (landed) against the spell sheet ==")
E = DD(C)
for t, name, e, lv, out, s, log, ev in mine:
    if s and s["level"] >= 48 and out in ("hit", "crit", "glance") and lv and lv - s["level"] <= 0:
        E[(log, round(unpack(s)["SCRIT"] or 0))][(name, out == "crit")] += 1
for k in sorted(E):
    c = E[k]
    row = []
    for n in ("white", "Seal of Fury", "Holy Strike", "Consecration", "Fiery Weapon", "Judgement of Fury", "Holy Shield"):
        a, b = c[(n, True)], c[(n, False)]
        row.append(f"{n[:6]} {100 * a / (a + b):.0f}% of {a + b}" if a + b >= 20 else f"{n[:6]} -")
    if c[("white", False)] > 60:
        print(k, "; ".join(row))

print("\n== F. Weapon-proc rolling hits a minute while swinging, per log at 48+ ==")
for log, hits in sorted(FE.items()):
    if log[:4] < "1209" or log[:2] == "11":
        continue
    act = span = 0
    last = None
    n = C()
    for t, nm, landed in hits:
        if last is not None and t - last < 6:
            span += t - last
        last = t
        n[nm] += landed
    if span > 300:
        tot = sum(n.values())
        print(log, "melee minutes", round(span / 60, 1), "per minute", {a: round(b / span * 60, 1) for a, b in n.items()}, "all", round(tot / span * 60, 1))
