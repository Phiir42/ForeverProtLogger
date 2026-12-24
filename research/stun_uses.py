"""What one Hammer of Justice stops in recorded dungeon fights: routine use against waiting for a cast.

    python -m research.stun_uses [--low 2026-12-05] [--cut 2026-12-22T12] [--workers 4] --out OUT.json LOG...
    python -m research.stun_uses --report OUT.json

Each log is read once. A creature's cast is one SPELL_CAST_START and what followed: it landed, or something ended it. A
landed cast is worth the damage and healing that the log shows for it. Then one stun with its cooldown is laid over the
recorded fights in several ways (WAYS), and what the stunned enemy did in those seconds counts as prevented: its swings
and spells, and a cast that the stun ended.

This is bookkeeping on what happened, with no simulated fight. A stunned enemy acts again after the stun, and the fight
is as long as it was, so damage is delayed past its death or not at all: an upper limit that is the same for every way.
Casts that party members stopped did not land, so they are never credited. Only names of creatures and spells are written.
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import multiprocessing
import random
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from pipeline import combatlog_lines as cl

STUN = "Hammer of Justice"
SECONDS, COOLDOWN, RANGE = 5.0, 60.0, 10.0
REACTION = 0.7       # seconds from a cast's start to his stun landing: his median 0.3 s wait, and a target change
GAP = 6.0            # seconds without a blow that end a fight
MINE, GROUP = 0x1, 0x7    # affiliation bits: his own, his own or his party's or raid's
STUNS = frozenset((STUN, "Kidney Shot", "Cheap Shot", "Charge Stun", "Charge", "Intercept Stun", "Intercept", "Bash", "Pounce",
                   "War Stomp", "Concussion Blow", "Mace Stun Effect", "Impact", "Blackout", "Improved Concussive Shot",
                   "Intimidation", "Gouge", "Seal of Justice", "Stun", "Revenge Stun", "Starfire Stun", "Reckless Charge"))
CONTROL = ("fear", "sleep", "polymorph", "stun", "silence", "charm", "hex", "banish", "scream", "howl", "horror", "stomp",
           "knock", "slumber", "web", "root", "net", "mind control", "domination", "petrify", "paraly", "sonic", "gouge",
           "seduc", "trample", "shackle", "disarm", "entangl", "cripple", "daze", "blind", "terrify", "panic", "possess")
DAMAGE = cl.DAMAGE_EVENTS - {"DAMAGE_SHIELD", "SPELL_BUILDING_DAMAGE"}


class Creature:
    def __init__(self, name, npc):
        self.name, self.npc = name, npc
        self.blows = []          # (time, amount, at him)
        self.casts = []          # [start, spell, end, outcome, damage, healing]
        self.places = []         # (time, x, y)
        self.first, self.last, self.died = math.inf, 0.0, None
        self.mana = False        # the log gave it a mana bar, which the addon can read in a dungeon too


def near(rows, when, slack=8.0):
    """The recorded place closest in time, or None past `slack` seconds."""
    i = bisect.bisect(rows, (when,))
    best = min(rows[max(0, i - 1):i + 1], key=lambda r: abs(r[0] - when), default=None)
    return best[1:] if best and abs(best[0] - when) <= slack else None


def read(path):
    """{creatures, his places, health, targets, fights, debuffs, stuns} of the dungeon part of one log."""
    stats = dict(events=Counter(), bad_lines=0, unexpected_layout=Counter())
    found: dict = {}
    me = dict(places=[], health=[], targets=[], blows=[], casts=[])
    debuffs, open_debuffs = defaultdict(list), {}
    stuns, lengths, zones = defaultdict(Counter), defaultdict(list), []
    dungeon, stamp, stun_marks = False, None, defaultdict(list)
    for e in cl.iter_events(path, stats):
        stamp = stamp or e.ts
        if e.ev == "ZONE_CHANGE":
            dungeon = len(e.row) > 3 and e.row[3] not in ("0", "")
            zones.append((e.t, e.row[2] if dungeon else ""))
            continue
        if not dungeon or not e.src and not e.dst:
            continue
        ours, theirs = cl.flag(e.src_flags), cl.flag(e.dst_flags)
        by_him = e.src.startswith("Player-") and ours & MINE
        at_him = e.dst.startswith("Player-") and theirs & MINE
        enemy = e.src if cl.is_hostile_npc(e.src, e.src_flags) and not ours & GROUP else None
        victim = e.dst if cl.is_hostile_npc(e.dst, e.dst_flags) and not theirs & GROUP else None
        for guid, name in ((enemy, e.src_name), (victim, e.dst_name)):
            if guid:
                c = found.get(guid) or found.setdefault(guid, Creature(name, cl.npc_id(guid)))
                if e.ev in cl.DAMAGE_EVENTS or e.ev == "SPELL_CAST_START":
                    c.first, c.last = min(c.first, e.t), max(c.last, e.t)
        if e.adv:
            guid = e.adv[cl.A_GUID]
            place = (e.t, float(e.adv[cl.A_X]), float(e.adv[cl.A_Y]))
            if guid in found:
                found[guid].places.append(place)
                if e.adv[cl.A_PTYPE] == "0" and (cl.log_num(e.adv[cl.A_POWMAX]) or 0) > 0:
                    found[guid].mana = True
            elif guid == e.src and by_him or guid == e.dst and at_him:
                me["places"].append(place)
                most = cl.log_num(e.adv[cl.A_HPMAX])
                if most:
                    me["health"].append((e.t, cl.log_num(e.adv[cl.A_HP]) / most))
        if e.ev == "UNIT_DIED" and e.dst in found:
            found[e.dst].died = e.t
        elif by_him and e.ev == "SPELL_CAST_SUCCESS" and e.spell_name == STUN:
            me["casts"].append((e.t, e.dst))
        if by_him and victim and e.ev in DAMAGE and e.ev != "SPELL_PERIODIC_DAMAGE" and e.spell_name in (
                None, "Holy Strike", "Judgement of Fury", "Exorcism", "Hammer of Wrath"):
            me["targets"].append((e.t, victim))
        if victim and e.spell_name in STUNS and ours & GROUP:
            boss = found[victim].name
            if e.ev == "SPELL_MISSED":
                stuns[boss]["immune" if e.sfx and e.sfx[0] == "IMMUNE" else "missed"] += 1
            elif e.ev == "SPELL_AURA_APPLIED":
                stuns[boss]["landed"] += 1
                open_debuffs[victim, e.spell_name] = e.t
            elif e.ev == "SPELL_AURA_REMOVED" and (victim, e.spell_name) in open_debuffs:
                start = open_debuffs.pop((victim, e.spell_name))
                if e.spell_name == STUN:
                    earlier = sum(start - 18 <= at < start - .05 for at, _ in stun_marks[victim])
                    lengths[str(earlier)].append(round(e.t - start, 2))
                stun_marks[victim].append((e.t, e.spell_name))
        if not enemy:
            continue
        c = found[enemy]
        if e.ev == "SPELL_CAST_START":
            if not c.casts or c.casts[-1][1] != e.spell_name or e.t - c.casts[-1][0] > .1:       # the log repeats some lines
                if c.casts and c.casts[-1][2] is None:
                    c.casts[-1][2:4] = e.t, "stopped"
                c.casts.append([e.t, e.spell_name, None, None, 0.0, 0.0])
        elif e.ev == "SPELL_CAST_SUCCESS" and c.casts and c.casts[-1][2] is None and c.casts[-1][1] == e.spell_name:
            c.casts[-1][2:4] = e.t, "landed"
        elif e.ev in DAMAGE and e.dst.startswith("Player-") and theirs & GROUP:
            field = cl.damage_fields(e.sfx)
            amount = field["amount"] + field["absorbed"]
            periodic = e.ev == "SPELL_PERIODIC_DAMAGE"
            me["blows"].append((e.t, amount, bool(at_him), enemy))
            # A damage over time effect goes on through a stun, so it counts only for the cast that put it there.
            if not periodic:
                c.blows.append((e.t, amount, bool(at_him)))
            cast = next((x for x in reversed(c.casts) if x[1] == e.spell_name and x[3] == "landed"), None)
            if cast and e.spell_name and e.t - cast[2] <= (30 if periodic else 3):
                cast[4] += amount
        elif e.ev in ("SPELL_HEAL", "SPELL_PERIODIC_HEAL") and victim and len(e.sfx) > 2:
            amount = max(0, cl.log_num(e.sfx[0]) - cl.log_num(e.sfx[2]))
            cast = next((x for x in reversed(c.casts) if x[1] == e.spell_name and x[3] == "landed"), None)
            if cast:
                cast[5] += amount
            debuffs["heals"].append((e.spell_name, amount, cast is not None))
        elif e.ev == "SPELL_AURA_APPLIED" and e.dst.startswith("Player-") and theirs & GROUP and "DEBUFF" in e.sfx:
            open_debuffs[e.dst, e.spell_name] = e.t
            cast = any(x[1] == e.spell_name and x[3] == "landed" and e.t - x[2] <= 3 for x in c.casts[-3:])
            debuffs[c.name, e.spell_name, bool(at_him), cast].append(None)
        elif e.ev == "SPELL_AURA_REMOVED" and (e.dst, e.spell_name) in open_debuffs:
            rows = [k for k in debuffs if k != "heals" and k[1] == e.spell_name and k[2] == bool(at_him) and None in debuffs[k]]
            start = open_debuffs.pop((e.dst, e.spell_name))
            if rows:
                debuffs[rows[-1]][debuffs[rows[-1]].index(None)] = e.t - start
    for c in found.values():
        if c.casts and c.casts[-1][2] is None:
            c.casts[-1][2:4] = c.died or c.casts[-1][0], "stopped"
    return dict(creatures=found, me=me, debuffs=debuffs, stuns=stuns, lengths=lengths, zones=zones, stamp=stamp)


def fights(blows):
    """[(start, end)] of the stretches in which enemies hit the group."""
    out: list = []
    for when, *_ in blows:
        if out and when - out[-1][1] <= GAP:
            out[-1][1] = when
        else:
            out.append([when, when])
    return [(a, b) for a, b in out if b - a >= 3]


def prevented(c, when, seconds=SECONDS):
    """(damage at him, at others, healing, a cast stopped) that a stun at a time takes from this enemy."""
    him = sum(a for t, a, mine in c.blows if mine and when <= t < when + seconds)
    others = sum(a for t, a, mine in c.blows if not mine and when <= t < when + seconds)
    heal, stopped = 0.0, 0
    for start, _, end, outcome, damage, healing in c.casts:
        if outcome == "landed" and start < when + seconds and end > when:
            stopped += start <= when
            heal += healing
            # Its first hit may lie in the window already. Later hits of the same cast are added.
            inside = sum(a for t, a, _ in c.blows if end <= t < min(end + 3, when + seconds))
            others += max(0.0, damage - inside)
    return him, others, heal, stopped


def close(data, c, when, reach):
    him, it = near(data["me"]["places"], when), near(c.places, when)
    return him is not None and it is not None and math.dist(him, it) <= reach


def alive(creatures, when):
    return [c for c in creatures if c.first <= when <= (c.died or c.last)]


def lay(data, way, worth, reach, mana=False):
    """One way of using the stun over all fights of a log: [(seconds into the fight, *prevented)]. `mana`: only casts of
    enemies with a mana bar."""
    me, creatures = data["me"], list(data["creatures"].values())
    targets, uses, ready = me["targets"], [], -math.inf
    for start, end in fights(me["blows"]):
        mine = [c for c in creatures if c.first <= end and (c.died or c.last) >= start and c.name not in data["immune"]]
        casts = [(x[0] + REACTION, c) for c in mine for x in c.casts
                 if (c.mana or not mana) and start <= x[0] <= end and x[1] in worth and data["length"].get(x[1], 0) >= REACTION + .1]
        options = []
        if way in ("cast", "cast, else his target after 10 s", "cast by his target"):
            options += [(t, c) for t, c in casts if close(data, c, t, reach)]
        if way == "cast by his target":
            options = [(t, c) for t, c in options if target_at(targets, data, t) is c]
        ready_at = max(start, ready)
        if way in ("his target when ready", "hardest hitter when ready", "his target, 2 or more", "his target, 5 or more"):
            when = ready_at + REACTION
            while when < end:
                c = target_at(targets, data, when) if way.startswith("his") else hardest(mine, when)
                least = 5 if way.endswith("5 or more") else 2 if way.endswith("2 or more") else 1
                if c in mine and len(alive(mine, when)) >= least and close(data, c, when, reach):
                    uses.append((when - start, len(alive(mine, when)), *prevented(c, when)))
                    ready = when + COOLDOWN
                    when = ready
                when += 1.0
            continue
        fallback = way == "cast, else his target after 10 s"
        while True:
            following = next(((t, c) for t, c in sorted(options, key=lambda o: o[0]) if t >= ready), None)
            spare = max(start + 10, ready) if fallback else math.inf
            if fallback and spare < end and (following is None or spare < following[0]):
                c = target_at(targets, data, spare)
                if c not in mine or not close(data, c, spare, reach):
                    start += 1.0
                    continue
                following = spare, c
            if following is None:
                break
            when, c = following
            uses.append((when - start, len(alive(mine, when)), *prevented(c, when)))
            ready = when + COOLDOWN
    return uses


def target_at(targets, data, when):
    i = bisect.bisect(targets, (when, "~")) - 1
    return data["creatures"].get(targets[i][1]) if i >= 0 and when - targets[i][0] <= 5 else None


def hardest(creatures, when):
    """The living enemy that dealt the most damage a second so far."""
    def rate(c):
        return sum(a for t, a, _ in c.blows if t < when) / max(3.0, when - c.first)
    return max(alive(creatures, when), key=rate, default=None)


WAYS = ("his target when ready", "his target, 2 or more", "his target, 5 or more", "hardest hitter when ready", "cast",
        "cast by his target", "cast, else his target after 10 s")


def low_moments(data, share):
    """At each time his health falls under `share` in a fight: the damage at him in the next 5 s, and how much of it came
    from his target and from the enemy that hits hardest."""
    out, last = [], -math.inf
    for when, health in data["me"]["health"]:
        if health >= share or when - last < 20:
            continue
        last = when
        after = [(a, guid) for t, a, mine, guid in data["me"]["blows"] if mine and when + REACTION <= t < when + REACTION + SECONDS]
        total = sum(a for a, _ in after)
        by = Counter()
        for a, guid in after:
            by[guid] += a
        goal = target_at(data["me"]["targets"], data, when)
        his = next((amount for guid, amount in by.items() if data["creatures"].get(guid) is goal), 0.0)
        top = hardest(list(data["creatures"].values()), when)
        worst = next((amount for guid, amount in by.items() if data["creatures"].get(guid) is top), 0.0)
        out.append((total, his, worst, len(alive(data["creatures"].values(), when))))
    return out


def job(args):
    path, low, cut = args
    with open(path, encoding="utf-8", errors="replace") as fh:
        start = cl.parse_time(fh.readline().partition("  ")[0])
    if not low <= start < cut:
        return None
    data = read(path)
    if not data["me"]["blows"]:
        return None
    creatures = data["creatures"].values()
    seconds = sum(b - a for a, b in fights(data["me"]["blows"]))
    length = defaultdict(list)
    for c in creatures:
        for start, spell, end, outcome, *_ in c.casts:
            if outcome == "landed":
                length[spell].append(end - start)
    data["length"] = {spell: statistics.median(rows) for spell, rows in length.items()}
    # An enemy kind that was only ever immune takes no stun. Kinds without any stun in the log count as stunnable.
    data["immune"] = {name for name, n in data["stuns"].items() if n["immune"] and not n["landed"]}
    casts = [dict(name=c.name, npc=c.npc, mana=c.mana, spell=x[1], took=x[2] - x[0], outcome=x[3], damage=x[4], healing=x[5],
                  near={str(reach): close(data, c, x[0], reach) for reach in (10, 20)},
                  known=near(c.places, x[0]) is not None,
                  his=target_at(data["me"]["targets"], data, x[0]) is c)
             for c in creatures for x in c.casts]
    every = {c["spell"] for c in casts}
    control = {spell for spell in every if any(word in spell.lower() for word in CONTROL)}
    healing = {c["spell"] for c in casts if c["healing"]}
    zones = [z for _, z in data["zones"] if z]
    laid = {}
    for reach in (10, 20):
        for label, worth in (("any", every), ("healing or control", healing | control), ("any of a mana user", every)):
            for way in WAYS:
                if label == "any" or way.startswith("cast"):
                    laid[f"{way}; {label}; {reach} yd"] = lay(data, way, worth, reach, label.endswith("mana user"))
    hits = Counter()
    for c in creatures:
        hits[c.name] += sum(a for _, a, _ in c.blows)
    stood = Counter()
    for c in creatures:
        if c.blows or c.casts:
            stood[c.name] += max(1.0, (c.died or c.last) - c.first)
    return dict(log=str(data["stamp"])[:16], zones=sorted(set(zones)), seconds=seconds,
                taken=sum(a for _, a, mine, _ in data["me"]["blows"] if mine),
                group=sum(a for _, a, mine, _ in data["me"]["blows"] if not mine), fights=len(fights(data["me"]["blows"])),
                casts=casts, laid=laid, stuns={k: dict(v) for k, v in data["stuns"].items()}, lengths=dict(data["lengths"]),
                own=len(data["me"]["casts"]), low={str(s): low_moments(data, s) for s in (.35, .5)},
                rates={k: (hits[k], stood[k]) for k in stood},
                heals=data["debuffs"].pop("heals", []),
                debuffs=[[*k, len(v), statistics.mean([x for x in v if x is not None] or [0.0])]
                         for k, v in data["debuffs"].items()])


def mean_error(pairs, draws=400):
    """Sum of tops over sum of bottoms, and two standard errors from drawing the logs again."""
    pairs = [p for p in pairs if p[1]]
    if not pairs:
        return 0.0, 0.0
    rng = random.Random(1)
    again = []
    for _ in range(draws):
        rows = rng.choices(pairs, k=len(pairs))
        again.append(sum(a for a, _ in rows) / sum(b for _, b in rows))
    return sum(a for a, _ in pairs) / sum(b for _, b in pairs), 2 * statistics.pstdev(again)


def report(rows):
    rows = sorted(rows, key=lambda r: r["log"])
    hours = sum(r["seconds"] for r in rows) / 3600
    lines = [f"{len(rows)} logs, {sum(r['fights'] for r in rows)} fights, {hours:.2f} h of fighting, damage at him "
             f"{sum(r['taken'] for r in rows):,.0f}, at the others {sum(r['group'] for r in rows):,.0f}, his stuns "
             f"{sum(r['own'] for r in rows)}", ""]
    lines += [f"- {r['log']} {', '.join(r['zones'])}: {r['seconds'] / 60:.0f} min" for r in rows]
    lines += ["", "## Casts with a cast time", "", "| Creature | Spell | Started | Landed | Seconds | Damage | Healing | In 10 yd | "
              "In 20 yd | His target |", "|---|---|" + "---:|" * 8]
    groups = defaultdict(list)
    for r in rows:
        for c in r["casts"]:
            groups[c["name"], c["spell"]].append(c)
    for (name, spell), casts in sorted(groups.items(), key=lambda g: -sum(c["damage"] + c["healing"] for c in g[1])):
        landed = [c for c in casts if c["outcome"] == "landed"]
        if len(casts) < 3:
            continue
        known = [c for c in casts if c["known"]] or casts
        lines.append(f"| {name} | {spell} | {len(casts)} | {len(landed)} | "
                     f"{statistics.median([c['took'] for c in landed] or [0]):.1f} | "
                     f"{statistics.mean([c['damage'] for c in landed] or [0]):.0f} | "
                     f"{statistics.mean([c['healing'] for c in landed] or [0]):.0f} | "
                     f"{statistics.mean(c['near']['10'] for c in known):.0%} | {statistics.mean(c['near']['20'] for c in known):.0%} | "
                     f"{statistics.mean(c['his'] for c in casts):.0%} |")
    lines += ["", "## Debuffs on the group that hold a player", "",
              "| Creature | Spell | On him | From a cast | Times | Mean seconds |", "|---|---|---|---|---:|---:|"]
    held = defaultdict(list)
    for r in rows:
        for name, spell, him, cast, n, seconds in r["debuffs"]:
            if any(word in spell.lower() for word in CONTROL):
                held[name, spell, him, cast].append((n, seconds))
    for (name, spell, him, cast), found in sorted(held.items(), key=lambda g: -sum(n * s for n, s in g[1])):
        n = sum(k for k, _ in found)
        lines.append(f"| {name} | {spell} | {'yes' if him else 'no'} | {'yes' if cast else 'no'} | {n} | "
                     f"{sum(k * s for k, s in found) / n:.1f} |")
    lines += ["", "Casts by what the creature has:", "", "| Mana bar | Cast time | Started | Landed | Damage | Healing | "
              "Control debuffs |", "|---|---|" + "---:|" * 5]
    every = [c for r in rows for c in r["casts"]]
    length = {spell: statistics.median([c["took"] for c in every if c["spell"] == spell and c["outcome"] == "landed"] or [0])
              for spell in {c["spell"] for c in every}}
    for mana in (True, False):
        for label, low, high in (("under 1 s", 0, 1), ("1 s or more", 1, 99)):
            part = [c for c in every if c["mana"] == mana and low <= length[c["spell"]] < high]
            lines.append(f"| {'yes' if mana else 'no'} | {label} | {len(part)} | {sum(c['outcome'] == 'landed' for c in part)} | "
                         f"{sum(c['damage'] for c in part):,.0f} | {sum(c['healing'] for c in part):,.0f} | "
                         f"{sum(c['outcome'] == 'landed' and any(w in c['spell'].lower() for w in CONTROL) for c in part)} |")
    no_bar = Counter(f"{c['name']}: {c['spell']}" for c in every if not c["mana"] and length[c["spell"]] >= 1)
    lines += ["", "Casts of 1 s or more without a mana bar: " + ", ".join(f"{k} {n}" for k, n in no_bar.most_common(40))]
    healed: Counter = Counter()
    for r in rows:
        for spell, amount, cast in r["heals"]:
            healed[spell, cast] += amount
    lines += ["", "Healing between enemies: " + ", ".join(f"{spell} {amount:,.0f}{'' if cast else ' (no cast bar)'}"
                                                          for (spell, cast), amount in healed.most_common(20)), ""]
    lines += ["## One stun laid over the fights", "", "Per use, and per hour of fighting. Two standard errors over logs.", "",
              "| Way | Uses an hour | Damage at him a use | At others a use | Healing a use | A cast stopped | "
              "Damage at him prevented | All damage prevented |", "|---|" + "---:|" * 7]
    for way in rows[0]["laid"]:
        uses = [r["laid"][way] for r in rows]
        n = sum(map(len, uses))
        if not n:
            continue
        cells = [mean_error([(sum(u[i] for u in log), len(log)) for log in uses]) for i in (2, 3, 4, 5)]
        cut = mean_error([(sum(u[2] for u in log), r["taken"]) for log, r in zip(uses, rows, strict=True)])
        both = mean_error([(sum(u[2] + u[3] for u in log), r["taken"] + r["group"]) for log, r in zip(uses, rows, strict=True)])
        lines.append(f"| {way} | {n / hours:.1f} | " + " | ".join(f"{a:.0f} ± {b:.0f}" for a, b in cells[:3])
                     + f" | {cells[3][0]:.0%} ± {cells[3][1]:.0%} | {cut[0]:.2%} ± {cut[1]:.2%} | {both[0]:.2%} ± {both[1]:.2%} |")
    lines += ["", "By number of enemies alive (10 yd, any cast): damage at him / at others a use, uses", ""]
    for way in rows[0]["laid"]:
        if "any; 10" not in way:
            continue
        cells = []
        for label, low, high in (("1", 1, 1), ("2-4", 2, 4), ("5+", 5, 999)):
            uses = [u for r in rows for u in r["laid"][way] if low <= u[1] <= high]
            if uses:
                cells.append(f"{label}: {statistics.mean(u[2] for u in uses):.0f} / {statistics.mean(u[3] for u in uses):.0f}, "
                             f"{len(uses)}")
        lines.append(f"- {way}: " + "; ".join(cells))
    for share in ("0.35", "0.5"):
        rows_low = [x for r in rows for x in r["low"][share]]
        if rows_low:
            total = sum(x[0] for x in rows_low)
            lines += ["", f"His health under {float(share):.0%}: {len(rows_low)} times ({len(rows_low) / hours:.1f} an hour), "
                      f"{total / len(rows_low):.0f} damage in the next 5 s, {sum(x[1] for x in rows_low) / max(1, total):.0%} from "
                      f"his target, {sum(x[2] for x in rows_low) / max(1, total):.0%} from the hardest hitter, "
                      f"{statistics.median(x[3] for x in rows_low):.0f} enemies (median)"]
    lines += ["", "## Stuns by the group", "", "| Creature | Landed | Missed | Immune |", "|---|---:|---:|---:|"]
    stuns: dict = defaultdict(Counter)
    for r in rows:
        for name, n in r["stuns"].items():
            stuns[name].update(n)
    for name, n in sorted(stuns.items(), key=lambda s: (-s[1]["immune"], -s[1]["landed"])):
        lines.append(f"| {name} | {n['landed']} | {n['missed']} | {n['immune']} |")
    lengths = defaultdict(list)
    for r in rows:
        for earlier, seconds in r["lengths"].items():
            lengths[earlier] += seconds
    lines += ["", "Length of his stuns by the number of stuns on the same enemy in the 18 s before: " + "; ".join(
        f"{k}: {len(v)}, median {statistics.median(v):.1f} s, about half {sum(2.2 < x < 2.8 for x in v)}, full "
        f"{sum(x > 4.7 for x in v)}" for k, v in sorted(lengths.items()))]
    rates: dict = defaultdict(lambda: [0.0, 0.0])
    for r in rows:
        for name, (hit, stood) in r["rates"].items():
            rates[name][0] += hit
            rates[name][1] += stood
    lines += ["", "Hardest hitters, damage a second alive: " + ", ".join(
        f"{name} {hit / stood:.0f}" for name, (hit, stood) in sorted(rates.items(), key=lambda x: -x[1][0] / x[1][1])
        if stood > 60)[:3000]]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--low", default="2026-12-05")
    parser.add_argument("--cut", default="2026-12-22T12:00")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("logs", nargs="*", type=Path)
    args = parser.parse_args()
    if args.report:
        print(report(json.loads(args.report.read_text(encoding="utf-8"))))
        return
    jobs = [(path, *map(datetime.fromisoformat, (args.low, args.cut))) for path in args.logs]
    if args.workers == 1:
        rows = [job(x) for x in jobs]
    else:
        with multiprocessing.Pool(min(args.workers, len(jobs))) as pool:
            rows = pool.map(job, jobs, chunksize=1)
    rows = [r for r in rows if r]
    args.out.write_text(json.dumps(rows), encoding="utf-8")
    print(report(rows))


if __name__ == "__main__":
    main()
