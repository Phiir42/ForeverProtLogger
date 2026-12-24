"""Read-only study: what happens to the health you are missing when a pull ends. Prints aggregates only, no names.

Run from a checkout root: python gapheal.py OUT.json LOG...   (GUID from the config, or --guid)
A pull is recovery.py's combat window (your hostile exchanges, joined over 5 s, at least 3 s long). For each gap to the next
pull in the same dungeon visit, your missing health at the end goes to:
  paid0   heals whose cast began before the pull ended (a cast in flight, Renew ticks still to come): the pull's bill has them
  new     heals from party casts that began after the end; their mana is counted, on you, as a share of the caster's pool
  mend    Prayer of Mending and other party heals that match no cast on you (their mana can't be told apart)
  self    your own heals
  free    what no log line explains: regeneration and food
  carried still missing when the next pull starts
damage taken in the gap is added to the debt. All in shares of your maximum health at the end."""
import argparse, collections, json, sys
from pathlib import Path
sys.path[:0] = [str(Path.cwd()), str(Path.cwd() / "pipeline")]
from pipeline import combatlog_lines as cl
HOLD = "2026-12-22T12:00"; JOIN, MIN, BREAK = 5.0, 3.0, 1800.0
num = cl.log_num

def scan(path, me):
    st = dict(events=collections.Counter(), bad_lines=0, unexpected_layout=collections.Counter())
    W, cur, zone, inst, visit = [], None, "", False, 0
    hp, heals, hits, casts, starts, team, mana, boss, dead = [], [], [], [], collections.defaultdict(list), collections.defaultdict(set), collections.defaultdict(list), [], []
    for e in cl.iter_events(path, st):
        if e.ts.isoformat() >= HOLD: break
        t = e.t
        if e.ev == "ZONE_CHANGE" and len(e.row) >= 4: zone, inst, visit, cur = e.row[2], (cl.int_or_none(e.row[3]) or 0) > 0, visit + 1, None; continue
        if e.ev == "ENCOUNTER_START": boss.append(t); continue
        if not e.src and not e.dst: continue
        if e.adv is not None:
            g, a = e.adv[cl.A_GUID], e.adv
            if g == me: hp.append((t, num(a[cl.A_HP]), num(a[cl.A_HPMAX]), len(hits), len(heals)))
            elif g.startswith("Player-") and a[cl.A_PTYPE] == "0": mana[g].append((t, num(a[cl.A_POW]), num(a[cl.A_POWMAX]), num(a[cl.A_COST]) if e.ev == "SPELL_CAST_SUCCESS" and g == e.src else 0))
        party = e.src.startswith("Player-") and e.src != me and cl.flag(e.src_flags) & 7
        if party: team[visit].add(e.src)
        if e.ev == "SPELL_CAST_START" and party: starts[e.src].append((t, e.spell_name))
        if e.ev == "SPELL_CAST_SUCCESS" and party and e.adv and e.adv[cl.A_GUID] == e.src and e.adv[cl.A_PTYPE] == "0":
            casts.append((t, e.src, e.spell_name, num(e.adv[cl.A_COST]), num(e.adv[cl.A_POWMAX]) or 1, e.dst == me))
        if e.ev in ("SPELL_HEAL", "SPELL_PERIODIC_HEAL") and e.dst == me:
            am, ov, ab = num(e.sfx[0]), num(e.sfx[2]) if len(e.sfx) > 2 else 0, num(e.sfx[3]) if len(e.sfx) > 3 else 0
            heals.append((t, e.src, e.spell_name, e.ev == "SPELL_PERIODIC_HEAL", max(0, am - ov - ab), am, e.src == me, bool(party)))
            # a reading in the heal's own line is taken after the heal
            if e.adv and e.adv[cl.A_GUID] == me and hp: hp[-1] = (*hp[-1][:4], len(heals))
        if (e.ev in cl.DAMAGE_EVENTS or e.ev == "ENVIRONMENTAL_DAMAGE") and e.dst == me:
            hits.append((t, cl.damage_fields(e.sfx)["amount"]))
            if e.adv and e.adv[cl.A_GUID] == me and hp: hp[-1] = (*hp[-1][:3], len(hits), hp[-1][4])
        if e.ev == "UNIT_DIED" and e.dst == me: dead.append(t)
        if e.ev in cl.DAMAGE_EVENTS or e.ev in cl.MISS_EVENTS:
            foe = e.dst if e.src == me and cl.is_hostile_npc(e.dst, e.dst_flags) else e.src if e.dst == me and cl.is_hostile_npc(e.src, e.src_flags) else None
            if foe:
                if cur and t - cur["t1"] <= JOIN: cur["t1"] = t
                else: cur = dict(t0=t, t1=t, zone=zone, inst=inst, visit=visit, foes=set()); W.append(cur)
                cur["foes"].add(foe)
    P = [w for w in W if w["t1"] - w["t0"] >= MIN]; out = []
    def health(at, after=False, wide=6.0):
        """Your health and maximum at `at`: the nearest reading before (or after) it, moved by the hits and heals between."""
        if after: r = next((x for x in hp if x[0] >= at), None)
        else: r = next((x for x in reversed(hp) if x[0] <= at + .05), None)
        if not r or abs(r[0] - at) > wide or r[2] <= 0: return None
        i = sum(1 for h in hits if h[0] <= at) if not after else sum(1 for h in hits if h[0] < at); j = sum(1 for h in heals if h[0] <= at)
        d = lambda a, b, L, k: sum(x[k] for x in L[a:b]) if b >= a else -sum(x[k] for x in L[b:a])
        return max(0, min(r[2], r[1] - d(r[3], i, hits, 1) + d(r[4], j, heals, 4))), r[2]
    for a, b in zip(P, P[1:]):
        if not a["inst"] or a["visit"] != b["visit"] or b["t0"] - a["t1"] > BREAK or len(team[a["visit"]]) < 3: continue
        lo, hi = a["t1"], b["t0"]
        if any(a["t0"] <= d <= hi for d in dead): continue
        x, y = health(lo), health(hi, True)
        if not x or not y: continue
        H = x[1]; g = dict(log=Path(path).name[13:26], visit=a["visit"], zone=a["zone"], s=round(hi - lo, 1), len=round(lo - a["t0"], 1), foes=len(a["foes"]), boss=any(a["t0"] - 5 <= q <= lo for q in boss), hp=H, hp2=y[1], end=1 - x[0] / H, next=1 - y[0] / y[1], next_hp=(y[1] - y[0]) / H, dmg=sum(h[1] for h in hits if lo < h[0] < hi) / H)
        k = collections.Counter(); price = collections.Counter()
        for t, src, sp, per, eff, gross, own, pty in heals:
            if not lo < t < hi: continue
            if own: k["self"] += eff / H; continue
            if not pty: k["other"] += eff / H; continue
            if per:
                c = [q for q in casts if q[1] == src and q[2] == sp and q[5] and t - 16 <= q[0] <= t]; born = c[-1][0] if c else None
            else:
                c = [q for q in casts if q[1] == src and q[2] == sp and q[5] and t - 1.5 <= q[0] <= t + .3]
                s0 = [q for q in starts[src] if q[1] == sp and c and c[-1][0] - 4 <= q[0] <= c[-1][0] + .05]; born = (s0[-1][0] if s0 else c[-1][0]) if c else None
            kind = "mend" if born is None else "paid0" if born <= lo else "new"; k[kind] += eff / H; k[kind + "_gross"] += gross / H
        mine = collections.defaultdict(float); pool = {}
        healing = {h[2] for h in heals if h[7]}
        for t, src, sp, cost, top, on in casts:
            if lo < t < hi and on and sp in healing and "Mending" not in (sp or ""):
                s0 = [q for q in starts[src] if q[1] == sp and t - 4 <= q[0] <= t + .05]
                if (s0[-1][0] if s0 else t) > lo: k["mana"] += cost / top; k["casts"] += 1
            if lo < t < hi and "Mending" in (sp or ""): k["mending_mana"] += cost / top
        who = collections.Counter(h[1] for h in heals if h[7] and a["t0"] - 600 < h[0] < hi)
        if who:
            q = who.most_common(1)[0][0]; r0 = [m for m in mana[q] if lo - 25 <= m[0] <= lo + 1]; r1 = [m for m in mana[q] if hi - 1 <= m[0] <= hi + 6]
            g["healer0"] = r0[-1][1] / max(1, r0[-1][2]) if r0 else None; g["healer1"] = min(1, (r1[0][1] + r1[0][3]) / max(1, r1[0][2])) if r1 else None
        # the same bill inside the pull, for the price of a health bar there
        k["in_mana"] = sum(c / top for t, src, sp, c, top, on in casts if a["t0"] <= t <= lo and on and sp in healing and "Mending" not in (sp or ""))
        k["in_eff"] = sum(h[4] for h in heals if a["t0"] <= h[0] <= lo and h[7] and "Mending" not in (h[2] or "")) / H
        k["in_taken"] = sum(h[1] for h in hits if a["t0"] <= h[0] <= lo) / H
        g.update({q: round(v, 5) for q, v in k.items()}); g["free"] = g["end"] + g["dmg"] - g["next_hp"] - sum(k[q] for q in ("paid0", "new", "mend", "self", "other")); out.append(g)
    return out

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("out"); ap.add_argument("logs", nargs="+"); ap.add_argument("--guid"); a = ap.parse_args()
    if not a.guid:
        from pipeline import fpl_common
        a.guid = fpl_common.load_constants()["character"]["guid"]
    R = []
    for p in a.logs:
        try: r = scan(p, a.guid); R += r; print(Path(p).name, len(r), "gaps", flush=True)
        except Exception as x: print("failed", Path(p).name, repr(x))
    json.dump(R, open(a.out, "w")); print(len(R), "gaps written")
