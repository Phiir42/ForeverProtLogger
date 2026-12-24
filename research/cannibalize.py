"""How often you cast Cannibalize between pulls, what each cast returned, and which chances passed unused.

    python -m research.cannibalize --before 2026-12-22T12:00 LOG...

Prints aggregates without player names. A chance is a gap between two pulls of one dungeon visit in which the spell was
off cooldown for CHANNEL_S seconds, your mana was short, and an enemy that can be eaten had died in the last pulls near
you. The log shows neither creature types nor whether you could see a corpse, so the enemies of the dungeons in
question are classed by name in EDIBLE and OTHER, and every enemy in neither table is listed for a look.
"""
import argparse
import datetime as dt
import math
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from pipeline import combatlog_lines as cl
from pipeline import fpl_common, recovery
from research import run_planner

NAME = "Cannibalize"
COOLDOWN_S = 120.0      # the shortest time between two casts in the logs (parser validation, 21 December 2026)
CHANNEL_S = 10.0
NEAR = 10.0             # yards from you to an enemy's last logged place that still counts as a corpse to walk to


def scan(path, guid):
    """Your Cannibalize casts with their ticks and failures, and every enemy's death, of one log."""
    casts, failed, deaths, stops = [], Counter(), [], []
    ticks, heals, place, mine = [], [], {}, []
    for e in cl.iter_events(path, dict(events=Counter(), bad_lines=0, unexpected_layout=Counter())):
        t = e.ts.timestamp()
        if e.adv is not None:
            who = e.adv[cl.A_GUID]
            try:
                spot = float(e.adv[cl.A_X]), float(e.adv[cl.A_Y])
            except (TypeError, ValueError):
                spot = None
            if spot and who == guid:
                mine.append((t, *spot))
            elif spot and who.startswith("Creature-"):
                place[who] = spot
        if e.src == guid and e.ev == "SPELL_CAST_SUCCESS":
            (casts if e.spell_name == NAME else stops).append(t)
        elif e.src == guid and e.ev == "SPELL_CAST_FAILED" and e.spell_name == NAME:
            failed[e.sfx[0] if e.sfx else "?"] += 1
        elif e.dst == guid and e.spell_name == NAME and "ENERGIZE" in e.ev and e.sfx:
            ticks.append((t, cl.log_num(e.sfx[0]), cl.int_or_none(e.adv[cl.A_POWMAX]) if e.adv else None))
        elif e.dst == guid and e.spell_name == NAME and "HEAL" in e.ev and e.sfx:
            heals.append((t, cl.log_num(e.sfx[0]), cl.log_num(e.sfx[2]) if len(e.sfx) > 2 else 0))
        elif e.ev in ("UNIT_DIED", "PARTY_KILL") and cl.npc_id(e.dst) is not None:
            deaths.append((t, e.dst, cl.npc_id(e.dst), e.dst_name, place.get(e.dst)))
    return dict(casts=casts, failed=failed, deaths=deaths, ticks=ticks, heals=heals, mine=mine, stops=stops)


def at(track, t):
    """Your last logged place at or before t."""
    before = [m for m in track if m[0] <= t]
    return before[-1][1:] if before else None


def quart(values):
    v = sorted(values)
    if not v:
        return "none"
    pick = lambda q: v[min(len(v) - 1, int(q * len(v)))]
    return f"n {len(v)}, quartiles {pick(.25):.1f} / {pick(.5):.1f} / {pick(.75):.1f}, mean {statistics.fmean(v):.1f}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("logs", nargs="+", type=Path)
    ap.add_argument("--before", type=dt.datetime.fromisoformat, required=True)
    ap.add_argument("--edible", type=Path, help="a file of NPC IDs that count as Humanoid or Undead, one a line")
    args = ap.parse_args()
    guid = fpl_common.load_constants()["character"]["guid"]
    edible = {int(x.split()[0]) for x in args.edible.read_text().splitlines() if x.strip()} if args.edible else None
    visits, gaps, names = defaultdict(list), [], Counter()
    all_casts, failed = [], Counter()
    for path in args.logs:
        with open(path, encoding="utf-8", errors="replace") as fh:
            first = cl.parse_time(next(line for line in fh if "  " in line).partition("  ")[0])
        if first.replace(tzinfo=None) >= args.before:
            continue
        day = first.date().isoformat()
        found = [g for g in recovery.scan(path, guid) if g.instance]
        log = scan(path, guid)
        failed += log["failed"]
        fought = run_planner.fights(path, 0.0, math.inf) if found else []
        every = sorted(log["casts"])
        for t in every:
            later = [x for x in log["ticks"] if t <= x[0] <= t + 12.5]
            healed = [x for x in log["heals"] if t <= x[0] <= t + 12.5]
            inside = [g for g in found if g.end - 3 < t < g.start + 1]
            all_casts.append(dict(day=day, dungeon=bool(inside), t=t, n=len(later),
                                  mana=sum(x[1] for x in later), cap=max([x[2] or 0 for x in later], default=0),
                                  first=min([x[0] - t for x in later], default=None),
                                  last=max([x[0] - t for x in later], default=0.0),
                                  heal=sum(x[1] for x in healed), over=sum(x[2] for x in healed),
                                  after=min([t - g.end for g in inside], default=None),
                                  left=min([g.start - t for g in inside], default=None)))
        for g in found:
            near = [c for c in every if g.end - 3 < c < g.start]
            ready = max([c + COOLDOWN_S for c in every if c <= g.end - 3], default=-math.inf)
            here = at(log["mine"], g.start) or at(log["mine"], g.end)
            base = at(log["mine"], g.end)
            dead = []
            for t, who, npc, name, spot in log["deaths"]:
                if g.end - g.pull_before - 5 <= t <= g.start:
                    far = math.dist(spot, base) if spot and base else None
                    dead.append((npc, name, far))
            for npc, name, _ in dead:
                names[npc, name] += 1
            corpses = sum(1 for npc, _, far in dead if (edible is None or npc in edible)
                          and far is not None and far <= NEAR)
            a, b = recovery.edges(g.you, g.end, g.start)
            stops = run_planner._stops(g, fought, g.end, g.start) or []
            gaps.append(dict(zone=g.zone, day=day, s=g.seconds, used=bool(near), wait=max(0.0, ready - g.end),
                             a=a.mana / a.mana_max if a else None, b=b.before_cast / b.mana_max if b else None,
                             hp=a.hp / a.hp_max if a and a.hp_max else None, corpses=corpses, dead=len(dead),
                             still=max([y - x for x, y in stops], default=0.0), all_still=sum(y - x for x, y in stops)))
            visits[day, g.zone].append(gaps[-1] | dict(end=g.end, start=g.start, before=g.pull_before))
    print("casts", len(all_casts), "in dungeon gaps", sum(c["dungeon"] for c in all_casts), "failed", dict(failed))
    full = [c for c in all_casts if c["n"]]
    print("ticks a cast", sorted(Counter(c["n"] for c in all_casts).items()))
    print("mana a cast", quart([c["mana"] for c in full]), "| share of maximum",
          quart([100 * c["mana"] / c["cap"] for c in full if c["cap"]]))
    print("first tick s", quart([c["first"] for c in full]), "| last tick s", quart([c["last"] for c in full]))
    print("health a cast", quart([c["heal"] for c in full]), "| overheal", quart([c["over"] for c in full]))
    print("s from pull end to cast", quart([c["after"] for c in all_casts if c["after"] is not None]))
    print("s from cast to next pull", quart([c["left"] for c in all_casts if c["left"] is not None]))
    times = sorted(c["t"] for c in all_casts)
    print("shortest spacings", [round(x, 1) for x in sorted(b - a for a, b in zip(times, times[1:]))[:6]])
    print("\nvisit | gaps | minutes | casts | gaps ready | ready with a corpse | and under 70% and >=12 s"
          " | and still >= 10 s")
    for (day, zone), rows in sorted(visits.items()):
        minutes = (max(r["start"] for r in rows) - min(r["end"] - r["before"] for r in rows)) / 60
        used = sum(1 for r in rows if r["used"])
        ready = [r for r in rows if not r["used"] and r["wait"] <= 0]
        food = [r for r in ready if r["corpses"]]
        chance = [r for r in food if r["a"] is not None and r["a"] < .7 and r["s"] >= 12]
        sat = [r for r in chance if r["still"] >= 10]
        print(f"{day} {zone} | {len(rows)} | {minutes:.0f} | {used} | {len(ready)} | {len(food)} | {len(chance)} | {len(sat)}")
    print("\nunused chances: ready, corpse, by gap length and mana at the end of the pull")
    ready = [r for r in gaps if not r["used"] and r["wait"] <= 0 and r["corpses"] and r["a"] is not None]
    for lo, hi in ((0, 8), (8, 12), (12, 20), (20, 40), (40, 1800)):
        part = [r for r in ready if lo <= r["s"] < hi]
        print(f"{lo}-{hi} s: {len(part)}, by mana <20/20-40/40-60/60-80/80+ "
              + "/".join(str(sum(1 for r in part if x <= r["a"] < x + .2 + (x == .8))) for x in (0, .2, .4, .6, .8))
              + f", next pull opens {quart([100 * r['b'] for r in part if r['b'] is not None])}"
              + f", longest stop {quart([r['still'] for r in part])}")
    if edible is None:
        print("\nenemies that died")
        for (npc, name), n in names.most_common():
            print(npc, name, n)


if __name__ == "__main__":
    main()
