"""How mana limited what you pressed in logged fights, how you rationed it, and what the pauses gave back.

    python -m research.mana_use SOURCES.json SHEETS.json --spells SPELLS.json > OUT.json

Decision: whether the simulator values mana income as your own play does. Everything here is counted in combat logs. The
same functions take a simulated fight (Trace), so log and simulator are measured alike.

SOURCES.json lists what to read: [{"log": PATH, "setting": "duo", "solo" or "dungeon", "since": S, "until": S, "zone": NAME}].
since, until (epoch seconds) and zone are optional. "duo" and "solo" read the two continents only, "dungeon" the named zone.
SHEETS.json holds the character sheets: [{"at": S, "level": N, "regen": MANA A SECOND, "casting": MANA A SECOND}], the two
numbers of GetManaRegen. SPELLS.json holds {name: cooldown in seconds} of the spells to test. The output has no names of
players or logs.

Definitions
- Fight: contact between you (and your partner) and hostile creatures without a gap over GAP seconds, LEAST seconds or longer,
  in which you or your partner dealt damage.
- Real cost: the drop of your mana from the reading at a cast to the next one within 0.1 s with nothing between. The log's own
  cost field is the price before talents. A spell without such a drop pays its listed cost times the log's usual ratio.
- Constrained: seconds of the fight in which a spell was off cooldown and your mana was below its real cost. Judgement and Swift
  Judgement also need a seal on you. A seal is ready while none is up. The global cooldown, range and stuns are left out, so
  this is the most that mana can have withheld.
- Chance: the moment a spell is off cooldown and affordable in a fight. Taken when you cast it within WITHIN seconds.
"""
import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import json
from pathlib import Path
from statistics import median
import sys
from types import SimpleNamespace

from pipeline import carried_runs as cr
from pipeline import combatlog_lines as cl
from pipeline.cooldown_runs import CONTINENTS

GAP, LEAST = 5., 3.
WITHIN = 3.
AT_ONCE = 0.1            # seconds from a cast to the reading that shows its cost
SEAL_S = 30.             # a seal lasts this long (tooltip)
FURY, JUDGEMENTS = "Seal of Fury", ("Judgement", "Swift Judgement")
DRAINED = "Lay on Hands takes all mana"
SHADOW = ("Mind Flay", "Shadow Word: Pain")


@dataclass
class Trace:
    """Your mana in one stretch of time. readings: (seconds, mana, maximum, health share), a cast's own reading being the one
    before its payment. casts: (seconds, name, paid). gains: (seconds, name, mana), below zero for a drain. seals: (from, to) with a seal on you."""
    readings: list = field(default_factory=list)
    casts: list = field(default_factory=list)
    gains: list = field(default_factory=list)
    seals: list = field(default_factory=list)


# Mana over time


def knots(trace):
    """[(seconds, mana)] with each payment as a step. Between two readings mana moves in a straight line."""
    paid = defaultdict(float)
    for t, _, cost in trace.casts:
        paid[t] += cost
    out: list = []
    last = {r[0]: i for i, r in enumerate(trace.readings)}
    for i, (t, mana, *_) in enumerate(trace.readings):
        out.append((t, mana))
        if paid.get(t) and last[t] == i:
            # Several readings can share the cast's time stamp. The payment follows the last of them.
            before = max(m for u, m, *_ in trace.readings[max(0, i - 8):i + 1] if u == t)
            out.append((t, min(mana, max(0., before - paid[t]))))
    return out


def level_at(line, t):
    """Mana at t from knots, or None outside them. At a payment, the mana after it."""
    i = bisect_right(line, (t, float("inf")))
    if not i or i == len(line) and line[-1][0] < t:
        return None
    if i == len(line):
        return line[-1][1]
    (a, x), (b, y) = line[i - 1], line[i]
    return x if b <= a else x + (y - x) * (t - a) / (b - a)


def below(line, price, start, end):
    """The spans of [start, end] in which the mana of knots is below price."""
    out = []
    first = max(0, bisect_right(line, (start, float("inf"))) - 1)
    for (a, x), (b, y) in zip(line[first:], line[first + 1:]):
        if a >= end:
            break
        if b <= a:
            continue
        lo, hi = max(a, start), min(b, end)
        if x < price <= y:
            hi = min(hi, a + (b - a) * (price - x) / (y - x))
        elif y < price <= x:
            lo = max(lo, a + (b - a) * (x - price) / (x - y))
        elif x >= price:
            continue
        if hi > lo:
            out.append((lo, hi))
    return union(out)


# Spans of time


def union(spans):
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1] + 1e-9:
            out[-1] = out[-1][0], max(b, out[-1][1])
        elif b > a:
            out.append((a, b))
    return out


def meet(one, two):
    return union((max(a, c), min(b, d)) for a, b in one for c, d in two if min(b, d) > max(a, c))


def without(start, end, spans):
    """[start, end] less the spans."""
    out, at = [], start
    for a, b in union(spans):
        if a > at:
            out.append((at, min(a, end)))
        at = max(at, b)
        if at >= end:
            break
    if at < end:
        out.append((at, end))
    return [(a, b) for a, b in out if b > a]


def seconds(spans):
    return sum(b - a for a, b in spans)


# What mana withheld


def ready(trace, name, cooldown, start, end):
    """The spans of a fight in which the spell was off cooldown, by the definitions above."""
    if name.startswith("Seal of "):
        return without(start, end, trace.seals)
    free = without(start, end, [(t, t + cooldown) for t, n, _ in trace.casts if n == name])
    return meet(free, trace.seals) if name in JUDGEMENTS else free


def constrained(trace, spells, start, end):
    """{name: spans in which mana withheld it} for spells {name: (cost, cooldown)}."""
    line = knots(trace)
    return {name: meet(ready(trace, name, cooldown, start, end), below(line, cost, start, end)) if cost else []
            for name, (cost, cooldown) in spells.items()}


def chances(trace, name, cost, cooldown, start, end, alive, within=WITHIN):
    """[(seconds, share of maximum mana, enemies, whether you cast it)] for each time the spell came off cooldown and
    was or became affordable. alive: [(first, last)] of the enemies. One that the fight ended too soon to answer is left out."""
    line, out = knots(trace), []
    casts = [t for t, n, _ in trace.casts if n == name]
    for a, b in ready(trace, name, cooldown, start, end):
        poor = below(line, cost, a, b)
        at = poor[0][1] if poor and poor[0][0] <= a + 1e-9 else a
        if at >= b - 1e-9:
            if b not in casts:       # it stopped being ready before you could pay for it
                continue
            at = b
        mana = level_at(line, at)
        soon = any(at - 1e-6 <= t <= at + within for t in casts)
        if mana is None or at >= end or not soon and at + within > end:
            continue
        i = bisect_right([r[0] for r in trace.readings], at) - 1
        top = trace.readings[max(0, i)][2]
        out.append((at, max(mana, cost if soon else 0) / top, sum(x <= at + .5 and y >= at for x, y in alive), soon))
    return out


# Mana between two fights


def opened(sheet, top, mana, since, spent, trace, until):
    """What the mana at since becomes at until, from the sheet, your logged costs and your logged gains."""
    setup = SimpleNamespace(char=dict(MANA=top, MP5=5 * sheet["casting"]), values=dict(MANA_SPRING=0.),
                            spirit_mps=max(0., sheet["regen"] - sheet["casting"]))
    changes = [(t, -paid) for t, _, paid in trace.casts if since < t < until and paid]
    changes += [(t, mana) for t, _, mana in trace.gains if since < t <= until]
    return cr.gap_mana(setup, mana, since, spent, changes, until)


def steady(trace, sheet_at):
    """Mana a second between neighbouring readings with no payment or gain between them and below the maximum, as
    {"outside" or "inside" the five seconds after a payment: [seconds, mana, mana the sheet gives]}."""
    out = {"outside": [0., 0., 0.], "inside": [0., 0., 0.]}
    paid = [t for t, _, cost in trace.casts if cost]
    marks = sorted(paid + [t for t, *_ in trace.gains])
    for (a, x, top, _), (b, y, other, _) in zip(trace.readings, trace.readings[1:]):
        if not 0 < b - a <= 30 or top != other or y >= top - 1 or bisect_right(marks, b) != bisect_left(marks, a):
            continue
        i = bisect_right(paid, a)
        since = a - paid[i - 1] if i else 60.
        which = "outside" if since >= 5 else "inside" if since + b - a <= 4.5 else None
        if which:
            sheet = sheet_at(a)
            row = out[which]
            row[0] += b - a
            row[1] += y - x
            row[2] += (b - a) * (sheet["regen"] if which == "outside" else sheet["casting"])
    return out


def wanted(spans, held, full):
    """(seconds of the spans, those after which mana ran short before it was next full). Mana gained in the second kind
    would have paid for something. Mana gained at another time would only have filled the bar sooner."""
    marks = sorted([(b, True) for _, b in held] + [(t, False) for t in full])
    times, total, good = [t for t, _ in marks], 0., 0.
    for a, b in union(spans):
        cuts = [a, *(t for t in times if a < t < b), b]
        for x, y in zip(cuts, cuts[1:]):
            total += y - x
            i = bisect_left(times, y)
            good += (y - x) * (i < len(marks) and marks[i][1])
    return total, good


# Reading a log


@dataclass
class Seen:
    """What a stretch of a log shows. contacts: (seconds, enemy, who of "me", "mate", whether that one dealt damage)."""
    trace: Trace = field(default_factory=Trace)
    contacts: list = field(default_factory=list)
    strangers: list = field(default_factory=list)       # (seconds, enemy) damaged, or (seconds, "") healed you
    enemies: dict = field(default_factory=dict)         # {guid: {"level", "hp", "died"}}
    mate: list = field(default_factory=list)            # (seconds, mana, maximum)
    lost: list = field(default_factory=list)            # seconds of your deaths
    asked: dict = field(default_factory=dict)           # {(name, spell ID, listed cost): [drops]}


def spans_of(path, source):
    """The log's events inside the source's zones and times, each with its epoch second."""
    stats = {"events": Counter(), "unexpected_layout": Counter(), "bad_lines": 0}
    inside = False
    for e in cl.iter_events(path, stats):
        if e.ev == "COMBAT_LOG_VERSION":
            inside = False                 # The log starts again: the zone is unknown until the next zone line.
        elif e.ev == "ZONE_CHANGE":
            outdoors = int(e.row[1]) in CONTINENTS
            # The entrance of a dungeon can have its name on a map of the continent.
            inside = not outdoors and e.row[2] == source["zone"] if source["setting"] == "dungeon" else outdoors
        if not inside:
            continue
        t = e.ts.timestamp()
        if source.get("since", 0) <= t <= source.get("until", 1e18):
            yield t, e


def owner(events):
    """Your GUID: the unit flagged as yours most often."""
    mine = Counter(g for _, e in events for g, f in ((e.src, e.src_flags), (e.dst, e.dst_flags))
                   if g.startswith("Player-") and cl.flag(f) & 1)
    return mine.most_common(1)[0][0] if mine else None


def partner(events, me, setting):
    """The GUID of the priest beside you outdoors, or of the group's healer: who healed you most in a dungeon."""
    if setting == "duo":
        found = Counter(e.src for _, e in events if e.src != me and e.spell_name in SHADOW and cl.flag(e.src_flags) & 2)
    elif setting == "dungeon":
        found = Counter()
        for _, e in events:
            if e.ev in ("SPELL_HEAL", "SPELL_PERIODIC_HEAL") and e.dst == me and e.src != me and cl.flag(e.src_flags) & 6:
                found[e.src] += cl.log_num(e.sfx[0])
    else:
        return None
    return found.most_common(1)[0][0] if found else None


def gather(events, setting):
    """A Seen of time-sorted (seconds, event) pairs, or None when you are not in them."""
    me = owner(events)
    if me is None:
        return None
    mate = partner(events, me, setting)
    seen, seal, pets = Seen(), None, {}
    trace = seen.trace
    listed = []                            # (index of the reading, seconds, name, spell ID, listed cost)
    who = {me: "me", mate: "mate"}
    noted = []                             # seconds of gains, which hide a payment's drop
    for t, e in events:
        if e.ev == "SPELL_SUMMON":
            pets[e.dst] = e.src
        adv = e.adv
        if adv:
            guid = adv[cl.A_GUID]
            if adv[cl.A_OWNER].startswith("Player-"):
                pets[guid] = adv[cl.A_OWNER]
            if guid in who and adv[cl.A_PTYPE] == "0" and cl.log_num(adv[cl.A_POWMAX]):
                mana, top = cl.log_num(adv[cl.A_POW]), cl.log_num(adv[cl.A_POWMAX])
                if guid == me:
                    health = cl.log_num(adv[cl.A_HP]) / max(1, cl.log_num(adv[cl.A_HPMAX]))
                    trace.readings.append((t, min(mana, top), top, health))
                else:
                    seen.mate.append((t, min(mana, top), top))
            elif cl.npc_id(guid) is not None:
                known = seen.enemies.setdefault(guid, {})
                known["level"] = cl.log_num(adv[cl.A_LEVEL]) or known.get("level")
                known["hp"] = cl.log_num(adv[cl.A_HPMAX]) or known.get("hp")
        if e.ev == "SPELL_CAST_SUCCESS" and e.src == me:
            own = adv and adv[cl.A_GUID] == me
            listed.append((len(trace.readings) - 1 if own else None, t, e.spell_name, e.spell_id,
                           cl.log_num(adv[cl.A_COST]) if own else 0))
        elif e.ev in ("SPELL_ENERGIZE", "SPELL_PERIODIC_ENERGIZE") and e.dst == me and e.sfx[2:3] == ["0"]:
            net = cl.log_num(e.sfx[0])
            trace.gains.append((t, e.spell_name, net))
            noted.append(t)
        elif e.ev in ("SPELL_DRAIN", "SPELL_PERIODIC_DRAIN") and e.dst == me and e.sfx[2:3] == ["0"]:
            trace.gains.append((t, e.spell_name, -cl.log_num(e.sfx[0])))       # an enemy's Mana Burn
            noted.append(t)
        elif e.ev == "SPELL_HEAL" and e.src == me and e.spell_name == "Lay on Hands" and len(trace.readings) > 1:
            trace.gains.append((t, DRAINED, trace.readings[-1][1] - trace.readings[-2][1]))
            noted.append(t)
        elif e.ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH", "SPELL_AURA_REMOVED") and e.dst == me and e.src == me:
            if str(e.spell_name).startswith("Seal of ") and e.spell_name != "Seal of Protection":
                if e.ev == "SPELL_AURA_REMOVED":
                    if seal and seal[1] == e.spell_name:
                        trace.seals.append((seal[0], min(t, seal[2] + SEAL_S)))
                        seal = None
                else:
                    if seal and seal[1] != e.spell_name:
                        trace.seals.append((seal[0], t))
                        seal = None
                    seal = seal[0] if seal else t, e.spell_name, t
        elif e.ev == "UNIT_DIED":
            if e.dst == me:
                seen.lost.append(t)
            else:
                seen.enemies.setdefault(e.dst, {})["died"] = t
        damage, missed = e.ev in cl.DAMAGE_EVENTS, e.ev in cl.MISS_EVENTS
        if e.ev == "SPELL_CAST_SUCCESS" and e.src in who and cl.is_hostile_npc(e.dst, e.dst_flags) and e.dst not in pets:
            seen.contacts.append((t, e.dst, who[e.src], False))
        elif damage or missed:
            source = pets.get(e.src, e.src)
            if source in who and e.dst not in pets and cl.is_hostile_npc(e.dst, e.dst_flags):
                seen.contacts.append((t, e.dst, who[source], damage))
            elif e.dst in who and e.src not in pets and cl.is_hostile_npc(e.src, e.src_flags):
                seen.contacts.append((t, e.src, who[e.dst], False))
            elif damage and source.startswith("Player-") and cl.is_hostile_npc(e.dst, e.dst_flags):
                seen.strangers.append((t, e.dst))
        elif e.ev in ("SPELL_HEAL", "SPELL_PERIODIC_HEAL") and e.dst == me and e.src not in who and e.src.startswith("Player-"):
            seen.strangers.append((t, ""))
    if seal:
        trace.seals.append((seal[0], seal[2] + SEAL_S))
    trace.seals = union(trace.seals)
    trace.casts = payments(seen, listed, noted)
    return seen


def payments(seen, listed, noted):
    """[(seconds, name, mana paid)] of your casts, by the definition of the real cost above."""
    readings, drops, ratios = seen.trace.readings, seen.asked, []
    times = sorted([t for _, t, *_ in listed] + noted)
    for i, t, name, spell_id, cost in listed:
        if i is None or not cost or i + 1 >= len(readings):
            continue
        (_, before, top, _), (after_at, after, other, _) = readings[i], readings[i + 1]
        crowded = bisect_right(times, after_at) - bisect_left(times, t) > 1
        if after_at - t <= AT_ONCE and top == other and not crowded and 0 < before - after <= cost:
            drops.setdefault((name, spell_id, cost), []).append(before - after)
            ratios.append((before - after) / cost)
    usual = median(ratios) if ratios else 1.
    by_name = {}
    for (name, _, cost), found in drops.items():
        by_name.setdefault(name, []).extend(x / cost for x in found)
    out = []
    for _, t, name, spell_id, cost in listed:
        found = drops.get((name, spell_id, cost))
        out.append((t, name, float(median(found)) if found and len(found) > 1 else
                    cost * (median(by_name[name]) if name in by_name else usual)))
    return out


def fights(seen):
    """[{start, end, enemies: {guid: (first, last)}, kind}] by the definition above. kind is "duo" when you and your partner
    both took part, "solo" when you did, "partner" when you did not, and "more" when a stranger helped."""
    out = []
    for t, guid, who, dealt in seen.contacts:
        if not out or t - out[-1]["end"] > GAP:
            out.append(dict(start=t, end=t, enemies={}, who=set(), dealt=False))
        fight = out[-1]
        fight["end"] = t
        first, _ = fight["enemies"].get(guid, (t, t))
        fight["enemies"][guid] = first, t
        fight["who"].add(who)
        fight["dealt"] |= dealt
    out = [f for f in out if f["dealt"] and f["end"] - f["start"] >= LEAST]
    for f in out:
        for guid, (first, last) in f["enemies"].items():
            died = seen.enemies.get(guid, {}).get("died")
            if died and first <= died <= last + 6:
                f["enemies"][guid] = first, min(last, died)
        helped = any(f["start"] <= t <= f["end"] and (not guid or guid in f["enemies"]) for t, guid in seen.strangers)
        who = f.pop("who")
        f["kind"] = "more" if helped else "duo" if len(who) > 1 else "solo" if "me" in who else "partner"
    return out


# Rows


def usual_prices(trace, names, near):
    """{name: cost of the most expensive rank you cast nearest to a time}: the last one at or before near, else the next."""
    out = {}
    for name in names:
        rows = [(t, paid) for t, n, paid in trace.casts if n == name]
        if rows:
            top = max(paid for _, paid in rows)
            same = [r for r in rows if r[1] >= .9 * top] or rows
            before = [paid for t, paid in same if t <= near]
            out[name] = before[-1] if before else same[0][1]
    return out


def reading(rows, start, end, first):
    """The first or last of time-sorted rows from start to end, or None."""
    i, j = bisect_left(rows, (start,)), bisect_right(rows, (end, float("inf")))
    return (rows[i] if first else rows[j - 1]) if i < j else None


def measure(trace, prices, cooldowns, start, end, alive):
    """What the definitions above give for one fight, log or simulator alike."""
    spells = {n: (prices[n], cooldowns[n]) for n in prices if n in cooldowns}
    held = constrained(trace, spells, start, end)
    spent, gained = Counter(), Counter()
    for t, name, paid in trace.casts:
        if start - 1e-6 <= t <= end + .3 and paid:
            spent[name] += paid
    for t, name, mana in trace.gains:
        if start - 1e-6 <= t <= end + .3:
            gained[name] += mana
    out = dict(constrained={n: round(seconds(s), 2) for n, s in held.items()},
               ready={n: round(seconds(ready(trace, n, c, start, end)), 2) for n, (_, c) in spells.items()},
               any=round(seconds(union(s for spans in held.values() for s in spans)), 2),
               any_but_ground=round(seconds(union(s for n, spans in held.items() if n != "Consecration" for s in spans)), 2),
               prices={n: round(p, 1) for n, (p, _) in spells.items()},
               spent={n: round(v, 1) for n, v in spent.items()}, gained=dict(gained),
               casts=Counter(n for t, n, _ in trace.casts if start - 1e-6 <= t <= end + .3))
    out["held"] = union(s for spans in held.values() for s in spans)
    out["held_but_ground"] = union(s for n, spans in held.items() if n != "Consecration" for s in spans)
    out["full"] = [t for t, mana, top, _ in trace.readings if start <= t <= end and mana >= .999 * top]
    out["chances"] = {n: [(round(t - start, 2), round(share, 3), many, taken) for t, share, many, taken in chances(
        trace, n, p, c, start, end, alive)] for n, (p, c) in spells.items()}
    out["chances_6s"] = {n: [(round(t - start, 2), round(share, 3), many, taken) for t, share, many, taken in chances(
        trace, n, p, c, start, end, alive, 6.)] for n, (p, c) in spells.items()}
    return out


def nearest(sheets, t, top=None):
    """The last sheet at or before t (else the first), and among those of the same day one with the same maximum mana."""
    before = [s for s in sheets if s["at"] <= t] or sheets[:1]
    day = [s for s in sheets if abs(s["at"] - t) < 6 * 3600 and top and s.get("mana") == top]
    return min(day, key=lambda s: abs(s["at"] - t)) if day else before[-1]


def rows(seen, sheets, cooldowns, setting):
    """(one row a fight, one row a pause between two neighbouring fights)."""
    trace, found, out, pauses = seen.trace, fights(seen), [], []
    times = [r[0] for r in trace.readings]
    for f in found:
        a, b = f["start"], f["end"]
        i, j = bisect_right(times, a) - 1, bisect_right(times, b + .3) - 1
        inside = trace.readings[max(0, i):j + 1]
        if i < 0 or a - times[i] > 2 or not inside:
            i = bisect_left(times, a)
            inside = trace.readings[i:j + 1]
        late = inside and inside[0][0] - a
        if not inside or late > 8 or late > 0 and any(p and a <= t < inside[0][0] for t, _, p in trace.casts):
            f["row"] = None
            continue
        line = knots(trace)
        opening, closing = inside[0], inside[-1]
        low = min(m for t, m in line if opening[0] <= t <= closing[0])
        end_mana = level_at(line, closing[0])
        levels = [seen.enemies.get(g, {}).get("level") or 0 for g in f["enemies"]]
        alive = list(f["enemies"].values())
        most = max(sum(x <= t <= y for x, y in alive) for t, _ in alive)
        sheet = nearest(sheets, a, opening[2])
        row = dict(setting=setting, kind=f["kind"], at=a, day=int((a - 5 * 3600) // 86400), seconds=round(b - a, 2),
                   level=sheet["level"], enemy_level=max(levels), enemies=len(alive), most=most, top=opening[2],
                   opening=opening[1], opening_at=opening[0], ending=end_mana, ending_at=closing[0], lowest=low,
                   health=closing[3], died=any(a <= t <= b + 3 for t in seen.lost),
                   passive=None, **measure(trace, usual_prices(trace, cooldowns, a), cooldowns, a, b, alive))
        spent = sum(p for t, _, p in trace.casts if opening[0] <= t <= closing[0])
        gained = sum(m for t, _, m in trace.gains if opening[0] < t <= closing[0])
        row["passive"] = round(end_mana - opening[1] + spent - gained, 1)
        mate = reading(seen.mate, a - 5, b + .3, False)
        row["mate"] = mate and mate[1] / mate[2]
        f["row"] = row
        out.append(row)
    for f, g in zip(found, found[1:]):
        x, y = f["row"], g["row"]
        if not x or not y or g["start"] - f["end"] > 1800:
            continue
        pause = dict(setting=setting, kinds=(f["kind"], g["kind"]), at=f["end"], day=x["day"], before=x["at"],
                     seconds=round(g["start"] - f["end"], 2), ending=x["ending"] / x["top"], opening=y["opening"] / y["top"],
                     health=x["health"], mate=x["mate"], enemies=x["enemies"], most=x["most"], top=x["top"], changed=x["top"] != y["top"],
                     died=x["died"] or any(f["end"] <= t <= g["start"] for t in seen.lost))
        paid = [t for t, _, p in trace.casts if p and t <= x["ending_at"]]
        sheet = nearest(sheets, f["end"], x["top"])
        args = sheet, y["top"], x["ending"], x["ending_at"], paid[-1] if paid else -1e18
        pause["predicted"] = opened(*args, trace, y["opening_at"]) / y["top"]
        between = Counter()
        for t, name, p in trace.casts:
            if x["ending_at"] < t < y["opening_at"]:
                between[name] -= p
        for t, name, m in trace.gains:
            if x["ending_at"] < t <= y["opening_at"]:
                between[name] += m
        pause["changes"] = {k: round(v, 1) for k, v in between.items()}
        pause["until"] = g["start"]
        pause["full"] = [t for t, m, top, _ in trace.readings if f["end"] < t < g["start"] and m >= .999 * top]
        pause["regen"], pause["casting"] = sheet["regen"], sheet["casting"]
        pauses.append(pause)
    return out, pauses


def study(sources, sheets, cooldowns, note=lambda text: None):
    """{"fights", "pauses", "steady", "costs"} over the sources."""
    out = dict(fights=[], pauses=[], steady=[], costs={})
    for n, source in enumerate(sources):
        events = sorted(spans_of(source["log"], source), key=lambda pair: pair[0])
        seen = gather(events, source["setting"]) if events else None
        del events
        if seen is None:
            note(f"source {n} ({source['setting']}): nothing")
            continue
        found, pauses = rows(seen, sheets, cooldowns, source["setting"])
        for row in (*found, *pauses):
            row["source"] = n
        out["fights"] += found
        out["pauses"] += pauses
        out["steady"].append(dict(source=n, setting=source["setting"],
                                  **steady(seen.trace, lambda t: nearest(sheets, t))))
        for (name, _, cost), drops in seen.asked.items():
            if name in cooldowns:
                key = f"{name} listed {cost:g}"
                out["costs"].setdefault(key, []).append((n, len(drops), median(drops)))
        gaps = {name: sorted(b - a for a, b in zip(ts, ts[1:]))[:3] for name in cooldowns
                if len(ts := [t for t, x, _ in seen.trace.casts if x == name]) > 5}
        out.setdefault("shortest", []).append(dict(source=n, **{k: [round(x, 2) for x in v] for k, v in gaps.items()}))
        note(f"source {n} ({source['setting']}): {len(found)} fights, {Counter(r['kind'] for r in found)}")
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sources", type=Path)
    parser.add_argument("sheets", type=Path)
    parser.add_argument("--spells", type=Path, required=True)
    args = parser.parse_args(argv)
    sources, sheets, spells = (json.loads(p.read_text(encoding="utf-8")) for p in (args.sources, args.sheets, args.spells))
    found = study(sources, sorted(sheets, key=lambda s: s["at"]), spells, lambda text: print(text, file=sys.stderr, flush=True))
    json.dump(found, sys.stdout)


if __name__ == "__main__":
    main()
