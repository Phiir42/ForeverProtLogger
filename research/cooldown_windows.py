"""What your enemies deal to the group while one of your immunities is on you, read from a combat log.

The simulator leaves that damage out, and cooldown_spends.py puts a price on it. These windows show how close the price
comes: check() prices the attacks on you in the seconds before a cast as the simulator prices those an immunity
stops."""
import bisect
import datetime
from collections import Counter, defaultdict

from pipeline import combatlog_lines as log, debuff_lines
from research import cooldown_spends as cs

ps = cs.ps
_GROUP = sum(debuff_lines.GROUP)        # you, your party and your raid


def _hit(e):
    """(damage dealt with what a shield absorbed, damage before armor or 0) of a damage or miss event."""
    if e.ev in log.DAMAGE_EVENTS:
        seen = log.damage_fields(e.sfx)
        return seen["amount"] + seen["absorbed"], seen["base"]
    seen = log.miss_fields(e.sfx)
    return seen["amount"] if seen["miss_type"] == "ABSORB" else 0, seen["base"]


def read(path, guid):
    """(the epoch second of each of your deaths, your immunities) in one log. Each immunity is a dict: at (epoch
    second), name, seconds, swings (the damage before armor of the swings at you in as many seconds before it), other
    (the other damage you took then, 0 for one that stops swings only), group (what the enemies dealt to the rest of the
    group in it less what they dealt there in as many seconds before) and deaths (other players of the group who died in
    it).

    A swing counts at its enemy's mean damage before armor in this log, because a miss gives none. Damage that an
    enemy's shield returns to its attacker does not count. An immunity with no attack on you in the seconds before it is
    left out, because nothing can turn."""
    stats = dict(events=Counter(), unexpected_layout=Counter(), bad_lines=0)
    hits, deaths, spans, on = [], [], [], {}
    sizes = defaultdict(list)
    first = None
    for e in log.iter_events(path, stats):
        first = first or e.ts.timestamp() - e.t
        if e.ev == "UNIT_DIED":
            if e.dst.startswith("Player-") and log.flag(e.dst_flags) & _GROUP:
                deaths.append((e.t, e.dst == guid))
        elif e.ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_REMOVED"):
            if e.src == e.dst == guid and e.spell_name in ps.IMMUNITY:
                if e.ev == "SPELL_AURA_APPLIED":
                    on[e.spell_name] = e.t
                elif e.spell_name in on:
                    spans.append((on.pop(e.spell_name), e.t, e.spell_name))
        elif ((e.ev in log.DAMAGE_EVENTS or e.ev in log.MISS_EVENTS) and not e.ev.startswith("DAMAGE_SHIELD")
              and log.is_hostile_npc(e.src, e.src_flags) and log.flag(e.dst_flags) & _GROUP):
            dealt, base = _hit(e)
            swing = e.ev.startswith("SWING")
            if swing and base:
                sizes[e.src].append(base)
            hits.append((e.t, e.dst == guid, e.src if swing else None, dealt))
    times = [h[0] for h in hits]

    def between(since, until):
        return hits[bisect.bisect_left(times, since):bisect.bisect_left(times, until)]

    def group(rows):
        return sum(dealt for _, me, _, dealt in rows if not me)
    out = []
    for began, ended, name in spans:
        before, under = between(2 * began - ended, began), between(began, ended)
        if not any(me for _, me, *_ in before):
            continue
        out.append(dict(
            at=first + began, name=name, seconds=ended - began,
            swings=sum(sum(sizes[enemy]) / len(sizes[enemy]) for _, me, enemy, _ in before if me and sizes.get(enemy)),
            other=0.0 if ps.IMMUNITY[name][1] else sum(dealt for _, me, enemy, dealt in before if me and enemy is None),
            group=group(under) - group(before), deaths=sum(began <= t < ended and not me for t, me in deaths)))
    return [first + t for t, me in deaths if me], out


def check(visits):
    """The logged immunities of these visits, added up: what the price charges for them and what the logs show."""
    seen = [w for v in visits for w in v.windows]
    days = sorted(datetime.datetime.fromtimestamp(w["at"]).date().isoformat() for w in seen) or [None]
    return dict(uses=len(seen), **{k: sum(w[m] for w in seen) for k, m in (
        ("seconds", "seconds"), ("logged", "group"), ("deaths", "deaths"))}, with_deaths=sum(w["deaths"] > 0 for w in seen),
        charged=sum(cs.turned_on_group(w["swings"], w["other"]) for w in seen), first=days[0], last=days[-1])
