"""Damage a point of each defensive stat would have saved in the recorded pulls, by arithmetic on the logged swings. No simulator."""
import json, sys, collections
import numpy as np
from pathlib import Path
hist, exp = sys.argv[1:3]
c = json.load(open(exp)); s = json.dumps(c)
from model import model_modes
sheet = model_modes.planned_char(c)
A, BV = sheet["ARMOR"], c["checks"]["block_value"]["GetShieldBlock"]
A = A.get("value") if isinstance(A, dict) else A
print("armor", A, "block value", BV)
h = json.load(open(hist))
RF = .88
rows = collections.defaultdict(list)
for key, ses in h["sessions"].items():
    if not "2026-12-09" <= key < "2026-12-22T12:00": continue
    for r in ses["rows"]:
        if not r.get("arcs") or not r.get("raw") or r.get("boss_exclusion"): continue
        L = float(r["level"] or 52) if float(r["level"] or 0) > 0 else 52
        if L < 46: continue
        K = 400 + 85 * L
        f, b = (collections.Counter(r["arcs"].get(x) or {}) for x in ("front", "behind"))
        t = f + b
        hit = r["raw"] * K / (A + K) * RF
        blocks = f["block_partial"] + f["block_absorbed"] + f["crit_blocked"]
        full = f["block_full"]
        plain = t["hit"] + t["absorb_full"]
        N, Nf = sum(t.values()), sum(f.values())
        phys = hit * (plain + 2 * t["crit"] + blocks + full)
        taken = phys - BV * blocks - hit * full
        save = {"Block value": blocks, "Dodge (1%)": .01 * Nf * hit, "Parry (1%)": .01 * Nf * hit,
                "Defense": .0004 * (N * hit + Nf * (2 * hit + min(BV, hit)) + N * hit),
                "Armor": phys / (A + K)}
        rows[r["profile"]].append((key, taken, r["damage"], N, blocks + full, Nf, f["dodge"], f["parry"], blocks, full, *save.values()))
names = list(save)
rng = np.random.default_rng(0)
for band, x in rows.items():
    ses = np.array([a[0] for a in x]); v = np.array([a[1:] for a in x], float)
    def out(m):
        t = v[m].sum(0); return 100 * t[9:] / t[0]
    e = out(np.arange(len(v)))
    u = np.unique(ses)
    boots = [out(np.concatenate([np.flatnonzero(ses == q) for q in rng.choice(u, len(u))])) for _ in range(500)]
    t = v.sum(0)
    print(f"\n{band}: {len(v)} pulls, {len(u)} runs, {t[2]:.0f} swings, blocked {t[3] / t[4]:.1%} of swings in front, dodged {t[5]/t[4]:.1%}, parried {t[6]/t[4]:.1%}; blocked in full {t[8] / (t[7] + t[8]):.1%} of blocks; computed swing damage {t[0]:.0f}, logged {t[1]:.0f} with spells")
    r = np.array([b / b[1] for b in boots]).std(0)
    for n, a, sd, q, w in zip(names, e, np.std(boots, 0), e / e[1], r):
        print(f"  {n:12s} {a:.4f} ± {sd:.4f} % less swing damage a point; {q:.4f} ± {w:.4f} of 1% dodge")

print("\nfull blocks by run (5+ and 2-4):")
for q in sorted({a[0] for b in ("2-4", "5+") for a in rows.get(b, [])}):
    z = np.array([a[1:] for b in ("2-4", "5+") for a in rows.get(b, []) if a[0] == q], float).sum(0)
    print(" ", q, f"{z[8]:.0f} of {z[7] + z[8]:.0f}")
