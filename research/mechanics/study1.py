"""Overnight mechanics study, first pass. python study1.py ROWS_DIR SHEETS.json.gz [MIN_DATE] > report. Pure standard library."""
import sys, os, gzip, json, glob, math, bisect, collections, statistics as st, datetime as dt
C = collections.Counter
DD = collections.defaultdict
rows_dir, sheets_path = sys.argv[1:3]
OFF = 5 * 3600
sheets = json.load(gzip.open(sheets_path))
sheets = sorted((s for s in sheets if s.get("stats") and s.get("level")), key=lambda s: s["time"])
for s in sheets:
    s["t"] = s["time"] - OFF
stimes = [s["t"] for s in sheets]


def num(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def arr(x, i):
    if isinstance(x, dict):
        x = x.get(str(i + 1), x.get(i + 1))
        return num(x)
    return num(x[i]) if isinstance(x, list) and len(x) > i else num(x) if i == 0 else None


def sheet_at(t):
    k = bisect.bisect_right(stimes, t) - 1
    if k >= 0 and t - stimes[k] < 4 * 3600:
        return sheets[k]
    if k + 1 < len(sheets) and stimes[k + 1] - t < 1800:
        return sheets[k + 1]
    return None


def unpack(s):
    if "u" in s:
        return s["u"]
    q = s["stats"]
    d = q.get("UnitDefenseSkill")
    s["u"] = dict(DEF=(arr(d, 0) or 0) + (arr(d, 1) or 0), DODGE=num(q.get("GetDodgeChance")), PARRY=num(q.get("GetParryChance")),
                  BLOCK=num(q.get("GetBlockChance")), CRIT=num(q.get("GetCritChance")), SCRIT=arr(q.get("GetSpellCritChance"), 1),
                  HIT=num(q.get("GetHitModifier")) or 0.0, SPEED=arr(q.get("UnitAttackSpeed"), 0), SP=arr(q.get("GetSpellBonusDamage"), 1),
                  LEVEL=s["level"], CREED=creed(s))
    return s["u"]


def creed(s):
    for n in ((s.get("talents") or {}).get("nodes") or []) if isinstance(s.get("talents"), dict) else []:
        if isinstance(n, dict) and "Iron Creed" in json.dumps(n.get("name") or n.get("desc") or "") or (isinstance(n, dict) and n.get("name") == "Iron Creed"):
            return n.get("rank", n.get("ranks", n.get("current_rank")))
    return None


def pct(a, n):
    return "-" if not n else f"{100 * a / n:.2f}%"


def se(p, n):
    return 100 * math.sqrt(max(p * (1 - p), 1e-9) / n) if n else 0


def dr(armor, level):
    return min(.75, armor / (armor + 400 + 85 * level))


inc = []          # incoming swings
gaps_mob, gaps_me = [], []
mine = []
cons = DD(list)   # spell id -> ticks
buffs = DD(list)
energ = DD(list)
bases = DD(list)
creedrows = []
days = C()
for path in sorted(glob.glob(os.path.join(rows_dir, "*.jsonl.gz"))):
    log = os.path.basename(path).replace("Archive-", "")[13:26]
    aura = {}
    last_strike = -99
    mob_sw = DD(list)       # enemy -> [(t)]
    mob_parried = DD(list)
    my_sw, my_parry = [], []
    tick, tick_t = [], -1
    swing_rows = DD(list)
    for line in gzip.open(path, "rt", encoding="utf-8"):
        r = json.loads(line)
        k, t = r[0], r[1]
        if k == "A" and r[4] == "me":
            nm = r[6]
            if r[2] == "REMOVED":
                aura[nm] = -t
            else:
                aura[nm] = t
                if r[3] == "me" and r[2] == "APPLIED":
                    buffs[(r[5], nm)].append(t)
        elif k == "M":
            if r[2] in ("me",) and r[6]:
                mx = r[6][6]
                energ[(r[3], r[4])].append((t, float(r[5][0]) if r[5] else 0, mx))
        elif k in "Ii":
            sw = r[2].startswith("SWING")
            if not sw or not r[3].startswith("n"):
                continue
            s = sheet_at(t)
            if k == "I":
                amt, base, sch, res, blk, ab, fl, ang, age, dist, me = r[7:18]
                out = "crit" if "c" in fl else "crush" if "u" in fl else "block" if blk else "hit"
                off = False
            else:
                sfx, ang, age, dist, me = r[7:12]
                out = sfx[0].lower()
                off = len(sfx) > 1 and sfx[1] == "1"
                amt = base = blk = ab = 0
                if out in ("absorb", "block") and len(sfx) > 3 and sfx[3].replace(".", "").isdigit():
                    base = float(sfx[3])
            inc.append((t, r[3], r[4], out, ang, age, s, aura.get("Holy Shield", -1) > 0, aura.get("Redoubt", -1) > 0, log, base))
            if not off:
                mob_sw[r[3]].append(t)
            if out == "parry":
                my_parry.append(t)
            if k == "I" and out == "hit" and base and me and r[4] and sch == 1:
                creedrows.append((t, r[4], (amt + ab) / base / (1 - dr(me[4], r[4])), aura.get("Iron Creed", -1) > 0, s["level"] if s else None,
                                  unpack(s)["CREED"] if s else None, base, aura.get("Righteous Fury", 1) > 0))
        elif k in "Oo":
            sw = r[2].startswith("SWING")
            name = "white" if sw else r[6]
            if k == "O":
                amt, base, sch, res, blk, ab, fl, ang, age, dist, me = r[7:18]
                out = "crit" if "c" in fl else "glance" if "g" in fl else "hit"
            else:
                sfx, ang, age, dist, me = r[7:12]
                out, base, amt, res = sfx[0].lower(), 0, 0, 0
            s = sheet_at(t)
            mine.append((t, name, r[3], r[4], out, s, log, r[2]))
            if name == "Holy Strike" and k == "O":
                last_strike = t
            if out == "parry" and name in ("white", "Holy Strike"):
                mob_parried[r[3]].append(t)
            if sw:
                my_sw.append(t)
            if k == "O" and out == "hit" and me and name != "white":
                bases[(name, r[5])].append((me[3], base, s["level"] if s else None, r[3]))
            if name == "Consecration" and k == "O":
                if t - tick_t > .15:
                    if tick:
                        cons[tick[0][0]].append(tick)
                    tick = []
                tick_t = t
                tick.append((r[5], base, me[3] if me else None, out))
    if tick:
        cons[tick[0][0]].append(tick)
    # swing gaps of enemies
    for e, ts in mob_sw.items():
        g = [b - a for a, b in zip(ts, ts[1:]) if .3 < b - a < 5]
        if len(g) < 8:
            continue
        T = st.median(g)
        clean = [x for x in g if abs(x / T - 1) < .06]
        if len(clean) < .6 * len(g):
            continue
        T = st.median(clean)
        ps = mob_parried.get(e, [])
        for a, b in zip(ts, ts[1:]):
            if not .1 < (b - a) / T < 1.6:
                continue
            inside = [p for p in ps if a + .02 < p < b - .02]
            gaps_mob.append(((b - a) / T, [(p - a) / T for p in inside]))
    s2 = [t for i, t in enumerate(my_sw) if i == 0 or t - my_sw[i - 1] > .08]
    for a, b in zip(s2, s2[1:]):
        s = sheet_at(a)
        if not s or not unpack(s)["SPEED"]:
            continue
        T = unpack(s)["SPEED"]
        if not .1 < (b - a) / T < 1.6:
            continue
        gaps_me.append(((b - a) / T, [(p - a) / T for p in my_parry if a + .02 < p < b - .02], log))
    days[log] += 1

print("LOGS", len(days))
print("SHEETS", len(sheets), "levels", sorted(C(s["level"] for s in sheets).items()))
print("\n== 1. Enemy swings at you, with a sheet (from 40), enemy level minus yours ==")
by_npc = DD(C)
for x in inc:
    by_npc[x[1].split(":")[1]][x[3] == "miss"] += 1
dual = {k for k, c in by_npc.items() if sum(c.values()) >= 40 and c[True] / sum(c.values()) > .16}
print("dual wield kinds left out", len(dual))
TAB = DD(lambda: DD(float))
FINE = DD(lambda: [0, 0, 0.0, 0.0, 0])
for t, e, lv, out, ang, age, s, hs, rd, log, base in inc:
    if not s or not lv or s["level"] < 40 or e.split(":")[1] in dual or out in ("immune", "evade", "deflect"):
        continue
    u = unpack(s)
    if not u["DODGE"]:
        continue
    d = lv - u["LEVEL"]
    side = "front" if ang is not None and age < 3 and ang <= 80 else "behind" if ang is not None and age < 3 and ang > 100 else None
    if side is None:
        continue
    key = (side, max(-8, min(4, d)))
    q = TAB[key]
    q["n"] += 1
    q[out] += 1
    gap = u["DEF"] - 5 * lv
    q["Emiss"] += max(0, 5 + .04 * gap)
    q["Ecrit"] += max(0, 5 - .04 * gap)
    q["Edodge"] += u["DODGE"] - .2 * d
    q["Eparry"] += u["PARRY"] - .2 * d
    if side == "front":
        blk = (max(0, u["BLOCK"] - .2 * d)) + 30 * hs + 30 * rd
        z = TAB[("block", f"HS{int(hs)} Red{int(rd)}")]
        z["n"] += 1; z[out] += 1; z["Eblock"] += blk
    z = FINE[(int(gap // 10) * 10)]
    z[0] += 1; z[1] += out == "crit"; z[2] += max(0, 5 - .04 * gap); z[3] += max(0, 5 + .04 * gap); z[4] += out == "miss"
for key in sorted(TAB, key=str):
    q = TAB[key]; n = q["n"]
    if n < 60:
        continue
    if key[0] == "block":
        print(key, int(n), "block", pct(q["block"], n), "absorbed whole", pct(q["absorb"], n), "expected", f"{q['Eblock'] / n:.2f}")
    else:
        print(key, int(n), *(f"{o} {pct(q[o], n)} (exp {q['E' + o] / n:.2f}, se {se(q[o] / n, n):.2f})" for o in ("miss", "dodge", "parry", "crit")),
              "crush", pct(q["crush"], n), "block", pct(q["block"], n))
print("by defense minus 5 x enemy level: gap n crit% exp miss% exp")
for g in sorted(FINE):
    z = FINE[g]
    if z[0] >= 200:
        print(g, z[0], f"crit {100 * z[1] / z[0]:.2f} exp {z[2] / z[0]:.2f} se {se(z[1] / z[0], z[0]):.2f} | miss {100 * z[4] / z[0]:.2f} exp {z[3] / z[0]:.2f}")

print("\n== 2. Parry haste ==")


def parry_table(gaps, title):
    clean = [g for g, ins, *_ in gaps if not ins and .8 < g < 1.2]
    print(title, "gaps without a parry", len(clean), "mean", round(st.mean(clean), 3) if clean else None)
    B = DD(list)
    for g, ins, *_ in gaps:
        if len(ins) == 1:
            f = ins[0]
            if f < 1:
                B[int(f * 5) / 5].append((g, f))
    for b in sorted(B):
        v = B[b]
        pred = [f + max(min(1 - f, .2), 1 - f - .4) for g, f in v]
        print(f"  parry at {b:.1f}-{b + .2:.1f} of the swing: n {len(v)} next swing at mean {st.mean(g for g, f in v):.3f} median {st.median(g for g, f in v):.3f}; "
              f"rule 40%/20%: {st.mean(pred):.3f}; share within .05 of the rule {sum(abs(g - p) < .05 for (g, f), p in zip(v, pred)) / len(v):.2f}, within .05 of no haste {sum(abs(g - 1) < .05 for g, f in v) / len(v):.2f}")


parry_table(gaps_mob, "enemy parries your attack:")
parry_table(gaps_me, "you parry an enemy:")

print("\n== 3. Your attacks by ability and enemy level minus yours (sheet needed) ==")
M = DD(lambda: DD(float))
J = DD(lambda: DD(float))
for t, name, e, lv, out, s, log, ev in mine:
    if not s or not lv or not e.startswith("n"):
        continue
    u = unpack(s)
    if u["CRIT"] is None or out in ("immune", "evade"):
        continue
    d = lv - u["LEVEL"]
    spell = name not in ("white", "Holy Strike", "Seal of Fury")
    band = "<=-10" if d <= -10 else "-9..-6" if d <= -6 else "-5..-3" if d <= -3 else "-2..0" if d <= 0 else "+1..+2" if d <= 2 else "+3.."
    for q in (M[(name, band)], M[(name, "all")]):
        q["n"] += 1; q[out] += 1
        q["Ecrit"] += u["CRIT"] - .2 * d; q["Escrit"] += u["SCRIT"] or 0; q["hit%"] += u["HIT"]
    if name.startswith("Judgement") or name in ("Exorcism", "Hammer of Wrath", "Consecration"):
        q = J[(name, log[:4], u["LEVEL"])]
        q["n"] += 1; q[out] += 1; q["Ecrit"] += u["CRIT"] - .2 * d; q["Escrit"] += u["SCRIT"] or 0
for key in sorted(M):
    q = M[key]; n = q["n"]
    if n < 40:
        continue
    land = q["hit"] + q["crit"] + q["glance"]
    others = {k: round(100 * v / n, 2) for k, v in q.items() if k not in ("n", "hit", "crit", "Ecrit", "Escrit", "hit%")}
    print(key, int(n), "crit of landed", pct(q["crit"], land), "of all", pct(q["crit"], n), f"sheet melee+level {q['Ecrit'] / n:.2f} spell {q['Escrit'] / n:.2f} hit {q['hit%'] / n:.1f} se {se(q['crit'] / n, n):.2f}", others)
print("Judgements etc. by day and level: n crit% exp melee+level, spell; miss")
for key in sorted(J):
    q = J[key]; n = q["n"]
    if n >= 15 and key[0] != "Consecration":
        print(key, int(n), pct(q["crit"], n), f"{q['Ecrit'] / n:.1f} {q['Escrit'] / n:.1f}", "miss", int(q["miss"] + q["resist"]), "dodge/parry/block", int(q["dodge"]), int(q["parry"]), int(q["block"]))

print("\n== 4. Consecration ticks by rank: base damage by position among enemies hit in one tick ==")
for sid, ticks in sorted(cons.items()):
    print("spell", sid, "ticks", len(ticks), "targets", sorted(C(len(x) for x in ticks).items())[:20])
    H = DD(C)
    for x in ticks:
        v = sorted((q[1] for q in x), reverse=True)
        if len(v) >= 5 and x[0][2] is not None:
            top = v[0]
            H[x[0][2]][(sum(b > top * .6 for b in v), )] += 1
    print("   number of enemies on the high value in ticks of 5+:", {sp: dict(c) for sp, c in sorted(H.items())[:6]})
    B = DD(C)
    for x in ticks:
        for q in x:
            if q[2] is not None and q[3] == "hit":
                B[q[2]][q[1]] += 1
    for sp in sorted(B, key=lambda z: -sum(B[z].values()))[:6]:
        print("   SP", sp, B[sp].most_common(6))

print("\n== 5. Base damage by spell power (non-crit): spell, id, SP, median, 10%, 90%, n ==")
for key in sorted(bases, key=str):
    if key[0] in ("Seal of Fury", "Judgement of Fury", "Holy Shield", "Holy Strike", "Hammer of Wrath", "Exorcism", "Retribution Aura", "Holy Wrath") and len(bases[key]) > 30:
        G = DD(list)
        for sp, b, lv, e in bases[key]:
            G[sp].append(b)
        for sp in sorted(G, key=lambda z: -len(G[z]))[:7]:
            v = sorted(G[sp])
            print(key, "SP", sp, "median", st.median(v), "mean", round(st.mean(v), 1), v[len(v) // 10], v[-1 - len(v) // 10], "n", len(v))

print("\n== 6. Physical swings: share kept after the armor formula (1 = armor only) ==")
G = DD(list)
for t, lv, ratio, creedup, mylv, rank, base, rf in creedrows:
    if base >= 60 and mylv:
        G[(mylv, "rank " + str(rank), "strike<6s" if creedup else "none")].append(ratio)
        G[("enemy level", lv // 3 * 3, "strike<6s" if creedup else "none")].append(ratio)
for key in sorted(G, key=str):
    v = sorted(G[key])
    if len(v) >= 60:
        print(key, "n", len(v), "median", round(st.median(v), 4), "mean", round(st.mean(v), 4), "quartiles", round(v[len(v) // 4], 3), round(v[3 * len(v) // 4], 3))

print("\n== 7. Buffs you gain from yourself: count, shortest gap ==")
for key, ts in sorted(buffs.items(), key=lambda kv: -len(kv[1])):
    if len(ts) >= 5:
        g = [b - a for a, b in zip(ts, ts[1:])]
        print(key, len(ts), "shortest gaps", [round(x, 1) for x in sorted(g)[:3]])
print("\n== 8. Mana gains ==")
for key, v in sorted(energ.items(), key=lambda kv: -len(kv[1]))[:14]:
    g = [b[0] - a[0] for a, b in zip(v, v[1:])]
    late = v[-300:]
    print(key, len(v), "median amount", st.median(x[1] for x in late), "share of max", round(st.median(x[1] / x[2] for x in late if x[2]), 4), "gaps", [round(x, 2) for x in sorted(g)[:4]])
