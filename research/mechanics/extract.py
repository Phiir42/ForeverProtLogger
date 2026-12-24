"""Compact, name-free rows of the character's own combat from the logs, for the overnight mechanics study.

Run from a checkout of the repository:  python extract.py OUTDIR LOG [LOG ...]
Reads logs only; writes OUTDIR/<log stem>.jsonl.gz. Events from 12:00 on 22 December 2026 are left out (reserved).
Player names and GUIDs are never written: a unit is "me", "p" (another player or pet) or n<index>:<npc id>.
Row: [kind, t, ...]; t is naive local seconds (epoch of the local clock read as UTC).
"""
import sys, os, gzip, json, math, collections, datetime as dt
from multiprocessing import Pool
sys.path.insert(0, os.getcwd())
from pipeline import combatlog_lines as cl

CUT = dt.datetime(2026, 12, 22, 12, 0)
E0 = dt.datetime(1970, 1, 1)


def one(job):
    path, out, me = job
    stats = collections.defaultdict(collections.Counter)
    stats["bad_lines"] = 0
    stem = os.path.splitext(os.path.basename(path))[0]
    ids, level, pos = {}, {}, {}
    my = None      # (t, x, y, facing, hp, hpmax, ap, sp, armor, mana, manamax)
    n = 0
    with gzip.open(os.path.join(out, stem + ".jsonl.gz"), "wt", encoding="utf-8", compresslevel=6) as fh:
        def w(*row):
            nonlocal n
            n += 1
            fh.write(json.dumps(row, separators=(",", ":")) + "\n")

        def unit(g):
            if g == me:
                return "me"
            if g.startswith(("Creature-", "Vehicle-")):
                if g not in ids:
                    ids[g] = f"n{len(ids)}:{cl.npc_id(g)}"
                return ids[g]
            return "p"

        def angle(g, t):
            """Degrees between the character's facing and the enemy, and the older position's age."""
            q = pos.get(g)
            if not q or not my:
                return None, None, None
            d = math.atan2(q[2] - my[2], q[1] - my[1]) - my[3]
            d = abs((math.degrees(d) + 180) % 360 - 180)
            return round(d), round(max(t - q[0], t - my[0]), 2), round(math.hypot(q[2] - my[2], q[1] - my[1]), 1)

        try:
            for e in cl.iter_events(path, stats):
                if e.ts >= CUT:
                    break
                t = round((e.ts - E0).total_seconds(), 3)
                ev = e.ev
                if ev == "ZONE_CHANGE":
                    w("Z", t, e.row[1:4]); continue
                if ev in ("ENCOUNTER_START", "ENCOUNTER_END"):
                    w(ev[10], t, e.row[1:6]); continue
                if ev == "COMBATANT_INFO" or not e.src and not e.dst:
                    continue
                if e.adv:
                    a = e.adv; g = a[cl.A_GUID]
                    try:
                        q = (t, float(a[cl.A_X]), float(a[cl.A_Y]), float(a[cl.A_FACING]))
                        if g == me:
                            my = q + tuple(int(float(a[i])) for i in (cl.A_HP, cl.A_HPMAX, cl.A_AP, cl.A_SP, cl.A_ARMOR,
                                                                    cl.A_POW, cl.A_POWMAX))
                        elif g.startswith(("Creature-", "Vehicle-")):
                            pos[g] = q
                            level[g] = int(a[cl.A_LEVEL])
                    except ValueError:
                        pass
                S, D = e.src == me, e.dst == me
                if ev == "SWING_DAMAGE_LANDED":
                    continue
                if ev in ("UNIT_DIED", "PARTY_KILL", "UNIT_DESTROYED"):
                    if ev == "UNIT_DIED" and (D or e.dst.startswith(("Creature-", "Vehicle-"))):
                        w("X", t, unit(e.dst))
                    continue
                if ev in cl.DAMAGE_EVENTS or ev == "ENVIRONMENTAL_DAMAGE":
                    npc = e.src.startswith(("Creature-", "Vehicle-"))
                    if not (S or D):
                        continue
                    f = cl.damage_fields(e.sfx)
                    fl = ("c" if f["crit"] else "") + ("g" if f["glancing"] else "") + ("u" if f["crushing"] else "")
                    foe = e.src if D and not S else e.dst
                    w("O" if S else "I", t, ev, unit(foe), level.get(foe), e.spell_id, e.spell_name, f["amount"], f["base"],
                      f["school"], f["resisted"], f["blocked"], f["absorbed"], fl, *angle(foe, t),
                      my[4:] if my else None, e.sfx[10:])
                elif ev in cl.MISS_EVENTS:
                    if not (S or D):
                        continue
                    foe = e.src if D and not S else e.dst
                    w("o" if S else "i", t, ev, unit(foe), level.get(foe), e.spell_id, e.spell_name, e.sfx, *angle(foe, t),
                      my[4:] if my else None)
                elif ev in ("SPELL_CAST_SUCCESS", "SPELL_CAST_START"):
                    if S:
                        w("C" if ev.endswith("SS") else "c", t, e.spell_id, e.spell_name, unit(e.dst) if e.dst else "",
                          my[4:] if my else None, e.adv[cl.A_COST] if e.adv else None)
                    elif ev.endswith("SS") and e.src.startswith(("Creature-", "Vehicle-")):
                        w("N", t, unit(e.src), e.spell_id, e.spell_name, unit(e.dst) if e.dst else "")
                elif ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_REMOVED", "SPELL_AURA_REFRESH", "SPELL_AURA_APPLIED_DOSE",
                            "SPELL_AURA_REMOVED_DOSE"):
                    if D or S or e.dst.startswith(("Creature-", "Vehicle-")):
                        w("A", t, ev[11:], unit(e.src) if e.src else "", unit(e.dst), e.spell_id, e.spell_name, e.sfx)
                elif ev in ("SPELL_HEAL", "SPELL_PERIODIC_HEAL"):
                    if D or S:
                        w("H", t, unit(e.src), unit(e.dst), e.spell_id, e.spell_name, e.sfx, my[4:] if my else None)
                elif ev in ("SPELL_ENERGIZE", "SPELL_PERIODIC_ENERGIZE"):
                    if D:
                        w("M", t, unit(e.src), e.spell_id, e.spell_name, e.sfx, my[4:] if my else None)
                elif ev == "SPELL_ABSORBED":
                    if D:
                        w("B", t, unit(e.src), [x for x in e.row[9:] if not x.startswith("Player-")
                                                and not ("-" in x and x[:1].isalpha())])
                elif ev in ("SPELL_EXTRA_ATTACKS", "SPELL_SUMMON", "SPELL_INTERRUPT"):
                    if S or D:
                        w("Y", t, ev, e.spell_id, e.spell_name, e.sfx)
        except Exception as err:  # keep what was read and say so
            return stem, n, "FAILED " + repr(err)
    return stem, n, "ok"


if __name__ == "__main__":
    out, logs = sys.argv[1], sys.argv[2:]
    os.makedirs(out, exist_ok=True)
    me = os.environ.get("ME") or cl.read_constants()["character"]["guid"]
    with Pool(int(os.environ.get("FPL_SIM_WORKERS", "4"))) as pool:
        for r in pool.imap_unordered(one, [(p, out, me) for p in logs], chunksize=1):
            print(*r, flush=True)
