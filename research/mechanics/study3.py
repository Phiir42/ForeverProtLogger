"""Third pass: fits for the hit table, Judgement's crit law, Shieldsworn's hit, glancing, Mark of the Chosen, Reckoning,
enemy armor. python study3.py ROWS_DIR SHEETS.json.gz"""
import sys, os
here = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(here, "study1.py"), encoding="utf-8").read().split('print("LOGS"')[0]
exec(compile(src, "study1.py", "exec"))


def rating_hit(s):
    r = (s["stats"].get("ratings") or [])
    r = r.values() if isinstance(r, dict) else r
    return sum(num(q.get("bonus")) or 0 for q in r if isinstance(q, dict) and q.get("name") == "CR_HIT_MELEE")


print("sheet hit: GetHitModifier, rating bonus -> sheets", C((unpack(s)["HIT"], round(rating_hit(s), 2)) for s in sheets).most_common(8))
print("expertise", C(str(s["stats"].get("GetExpertise")) for s in sheets).most_common(3))

print("\n== A. White swings and Holy Strikes, your level 40+, by exact level gap ==")
A = DD(C)
for t, name, e, lv, out, s, log, ev in mine:
    if s and lv and e.startswith("n") and name in ("white", "Holy Strike") and out not in ("immune", "evade", "deflect"):
        A[(name, max(-15, lv - s["level"]))][out] += 1
for nm in ("white", "Holy Strike"):
    for d in sorted({k[1] for k in A if k[0] == nm}):
        c = A[(nm, d)]; print(nm, d, sum(c.values()), {o: c[o] for o in ("miss", "dodge", "parry", "glance", "crit") if c[o]})


def ll(rows, f):
    return sum(math.log(max(1e-6, min(1 - 1e-6, f(d) / 100 if h else 1 - f(d) / 100))) * n for d, h, n in rows)


for what in ("dodge", "parry"):
    rows = []
    for (nm, d), c in A.items():
        if d <= -15:
            continue
        n = sum(c.values()); rows += [(d, 1, c[what]), (d, 0, n - c[what])]
    sc = dict(dodge=.51, parry=.64)[what]
    def base(d):
        g = 5 * d
        return max(0, 5 + .04 * g) if g <= 0 else 5 + .1 * g if g <= 10 else 6 + .4 * (g - 10)
    laws = {"today": lambda d: sc * base(d), "5+0.1gap": lambda d: max(.05, 5 + .5 * d),
            "5+0.1gap, 0.6 past 10": lambda d: max(.05, 5 + .5 * d if d <= 2 else 5 + 3 * d)}
    print(what, "log likelihoods", {k: round(ll(rows, f), 1) for k, f in laws.items()})
    best = max(((ll([r for r in rows if r[0] <= 2], lambda d: max(.05, a + b * d)), a, b) for a in [x / 10 for x in range(25, 75, 2)] for b in [x / 100 for x in range(0, 101, 5)]))
    print("   best line at gaps up to +2: value at equal level, per level", best)
    near = [(l, a, b) for a in [x / 10 for x in range(25, 80, 2)] for b in [x / 100 for x in range(0, 121, 5)] for l in [ll([r for r in rows if r[0] <= 2], lambda d: max(.05, a + b * d))] if best[0] - l < 1.92]
    print("   95% range equal level", min(x[1] for x in near), max(x[1] for x in near), "per level", min(x[2] for x in near), max(x[2] for x in near))
    for lo, hi in ((-14, -8), (-7, -5), (-4, -3), (-2, -1), (0, 0), (1, 2), (3, 4), (5, 9)):
        n = sum(r[2] for r in rows if lo <= r[0] <= hi); k = sum(r[2] for r in rows if lo <= r[0] <= hi and r[1])
        if n:
            print("  ", (lo, hi), n, f"{100 * k / n:.2f}% se {se(k / n, n):.2f}", {q: round(sum(f(r[0]) * r[2] for r in rows if lo <= r[0] <= hi) / n, 2) for q, f in laws.items()})

print("\n== B. Rows: Shieldsworn hit, glancing, armor, Mark, Reckoning, Judgement ==")
sw = DD(C); swamt = DD(list); gl = DD(list); arm = DD(list)
mark = [0, 0, 0]; reck = DD(C); jrows = []
fr = DD(lambda: [0, 0])
for path in sorted(glob.glob(os.path.join(rows_dir, "*.jsonl.gz"))):
    log = os.path.basename(path).replace("Archive-", "")[13:26]
    aura, ready, equipped = {}, -1e9, False
    pend = []
    lines = [json.loads(x) for x in gzip.open(path, "rt", encoding="utf-8")]
    rk = sorted(r[1] for r in lines if r[0] == "A" and r[4] == "me" and r[6] == "Reckoning" and r[2] in ("APPLIED", "APPLIED_DOSE", "REFRESH"))
    last_r = -9
    strikes = [r[1] for r in lines if r[0] == "O" and r[6] == "Holy Strike"]
    has_mark = [r[1] for r in lines if r[0] == "A" and r[5] == 21970 and r[2] == "APPLIED" and r[4] == "me"]
    for r in lines:
        k, t = r[0], r[1]
        if k == "A" and r[4] == "me":
            (aura.pop(r[6], None) if r[2] == "REMOVED" else aura.__setitem__(r[6], t))
            if r[5] == 21970 and r[2] == "APPLIED":
                ready = t + 120
        s = sheet_at(t) if k in "IiOo" else None
        if k == "O":
            if r[6] == "Holy Shield":
                sw[(r[5], log[:4])]["crit" if "c" in r[13] else "hit"] += 1
                if "c" in r[13] and r[8]:
                    swamt[r[5]].append(r[7] / r[8])
                i = bisect.bisect_left(strikes, t - .12)
                near = i < len(strikes) and strikes[i] <= t + .12
                fr[(r[5], "beside a Holy Strike" if near else "alone")]["c" in r[13]] += 1
            if r[2].startswith("SWING") and r[8] and r[4] and s:
                d = r[4] - s["level"]
                share = (r[7] + r[11] + r[12]) / r[8]
                if "g" in r[13]:
                    gl[max(-3, min(d, 5))].append((r[3], share))
                elif "c" not in r[13]:
                    arm[(r[3], r[4], d)].append(share)
            if r[6] == "Judgement of Fury" and s and s["level"] >= 48:
                u = unpack(s); jrows.append((u["SCRIT"] or 0, u["CRIT"] - .2 * (r[4] - u["LEVEL"]) if r[4] else u["CRIT"], "c" in r[13], log))
        if k in "Ii" and r[2].startswith("SWING") and r[3].startswith("n"):
            out = r[7][0] if k == "i" else "HIT"
            blocked = k == "i" and out == "BLOCK" or k == "I" and r[11] > 0
            crit = k == "I" and "c" in r[13]
            struck = out in ("HIT", "BLOCK", "ABSORB")
            if s and any(str(v.get("item_id")) == "17774" for v in s["gear"].values()):
                if t > ready + 1 and struck:
                    mark[0] += 1
                    if any(0 <= m - t < .06 for m in has_mark):
                        mark[1] += 1
                mark[2] += 1
            if s and s["level"] >= 50 and (blocked or crit or struck):
                j = bisect.bisect_left(rk, t - .02)
                got = j < len(rk) and rk[j] - t < .08
                if t - last_r > 1.6:
                    reck["block" if blocked else "crit" if crit else out.lower()][got] += 1
                if got:
                    last_r = t
print("Holy Shield by spell id and day (crit, hit):", {f"{k[0]} {k[1]}": (c["crit"], c["hit"]) for k, c in sorted(sw.items()) if k[1] >= "1209" and k[1] < "1231"})
print("Holy Shield hits beside a Holy Strike or alone [non-crit, crit]:", {str(k): v for k, v in fr.items()}, "crit multiple", {k: round(st.median(v), 3) for k, v in swamt.items()})
kinds = {}
for (e, lv, d), v in arm.items():
    if len(v) >= 3:
        kinds[e] = st.median(v)
print("glancing damage against the same enemy's ordinary hit, by gap:", {d: (len(q), round(st.mean(q), 3)) for d, v in sorted(gl.items()) for q in [[x / kinds[e] for e, x in v if e in kinds]] if q})
# enemy armor from white hits: share kept = K/(armor+K), K by YOUR level
AR = DD(list)
for (e, lv, d), v in arm.items():
    if len(v) >= 3:
        x = st.median(v); K = 400 + 85 * (lv - d)
        AR[lv].append(K / x - K)
print("enemy armor by enemy level: n enemies, median, quartiles, today's line")
for lv in sorted(AR):
    v = sorted(AR[lv])
    if len(v) >= 5:
        print("  ", lv, len(v), round(st.median(v)), round(v[len(v) // 4]), round(v[3 * len(v) // 4]), round(50.4 * lv - 217))
print("Mark of the Chosen worn: strikes off cooldown", mark[0], "procs", mark[1], pct(mark[1], mark[0]), "all swings", mark[2])
print("Reckoning gained within 80 ms, 1.6 s or more after the last gain, level 50+:", {k: (c[True], c[True] + c[False], pct(c[True], c[True] + c[False])) for k, c in reck.items()})
laws = {"today: melee+level-6.6": lambda a, b: max(.1, b - 6.6)}
for f in (.5, .55, .6, .65):
    laws[f"spell x {f}"] = lambda a, b, f=f: a * f
for o in (6.6, 8, 9):
    laws[f"spell - {o}"] = lambda a, b, o=o: max(.1, a - o)
laws["spell sheet"] = lambda a, b: a
print("Judgement crit laws, log likelihood on", len(jrows), {k: round(sum(math.log(f(a, b) / 100 if c else 1 - f(a, b) / 100) for a, b, c, _ in jrows), 1) for k, f in laws.items()})
G = DD(lambda: [0, 0, 0.0])
for a, b, c, log in jrows:
    q = G[log]; q[0] += 1; q[1] += c; q[2] += a
print("  by log: n, crits, expected at 0.57 x the spell sheet:", {k: (v[0], v[1], round(.0057 * v[2], 1)) for k, v in sorted(G.items())})
