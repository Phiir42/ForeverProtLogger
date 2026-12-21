"""The mana your own drinks gave, from the addon's records: what is observed, what is estimated, and what is unknown.

Observed directly (Recovery.lua): each drink aura's spell, start, length and end and why it ended, the times of your
power updates while a drink was on you, and the mana ladder: each time the number of your spell-rank costs you could
pay changed, which says your mana had just reached that cost.

Estimated here: a drink's mana a second from the ladder. While a drink runs the ladder is read at every power update,
so a step up to rung r at time t says your mana reached ladder[r - 1] after the previous power update and by t. Two
such crossings in one drink give the total rate between them, with bounds from those intervals; the drink's own rate
is that less regeneration (the snapshot's GetManaRegen, after the five-second rule) and the logged gains between them.
A drink with fewer than two crossings has no rate of its own. A power update is any change of your mana the client
reports, not necessarily a drink tick, so the times are kept as power updates.

Unknown: the drink's mana when the ladder didn't cross two costs during it (common near full mana, where the costs are
far apart) or when any ladder answer in the record was hidden or out of order, and everything when the auras were
hidden.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass

DRINKS = ("drink", "both")
# Seconds a record may end before the log's first reading of the next pull and still cover the gap: the addon closes
# a record when combat starts, the log's reading can come a little later. A judgement, unmeasured.
COVER_S = 3.0


def _flag(reads, *keys):
    return any(reads.get(k) not in (None, False, 0) for k in keys)


@dataclass
class Rate:
    """A drink's measured mana a second (total, then the drink's own after regeneration and logged gains)."""
    spell: int
    level: int | None
    seconds: float
    how: str
    total: float
    low: float          # the drink's own rate, bounds from the crossing intervals
    high: float | None  # None when the two crossings fell in neighbouring checks
    drink: float
    crossings: int


def crossings(gap, since, until):
    """[(time, previous check, cost)] for each step up of the ladder within (since, until]: your mana reached cost
    after the previous check (a power update or an earlier step) and by time."""
    reads = getattr(gap, "reads", None) or {}
    # A power update whose ladder answer was hidden, or a check whose answers fell out of cost order, is a reading of
    # unknown mana, and a capped list of steps or updates misses checks, so no check time can bound a crossing.
    if not gap.ladder or _flag(reads, "ladder_hidden", "ladder_bad", "steps_capped", "ticks_capped"):
        return []
    checks = sorted(set([t for t in gap.ticks] + [t for t, _ in gap.steps]))
    out, last = [], None
    for t, rung in gap.steps:
        if last is not None and rung > last and since < t <= until and 1 <= rung <= len(gap.ladder):
            before = [c for c in checks if c < t]
            out.append((t, before[-1] if before else since, gap.ladder[rung - 1]))
        last = rung
    return out


def episode_rate(gap, episode, regen=None, gains=()):
    """Rate for one of your drink episodes, or None without two crossings that rise in cost or without regen.
    regen(t0, t1) gives the regeneration in mana over that time (None: unknown); gains are (time, amount) logged
    gains."""
    found = crossings(gap, episode.start, episode.stop)
    if len(found) < 2 or regen is None:
        return None
    (t0, p0, c0), (t1, p1, c1) = found[0], found[-1]
    rise = c1 - c0
    if rise <= 0 or t1 <= t0:
        return None
    def other(a, b):
        return (regen(a, b) if regen else 0.0) + sum(n for t, n in gains if a < t <= b)

    # Mana was under c0 at p0 and under c1 at p1, and at least c0 at t0 and c1 at t1: so more than the rise came in
    # over (p0, t1] and less than it over (t0, p1], which bounds the rate whatever the crossings overshot.
    total = rise / (t1 - t0)
    low = (rise - other(p0, t1)) / (t1 - p0)
    high = max(0.0, (rise - other(t0, p1)) / (p1 - t0)) if p1 > t0 else None
    return Rate(episode.spell, getattr(gap, "level", None), episode.seconds, episode.how, total, max(0.0, low),
                high, max(0.0, (rise - other(t0, t1)) / (t1 - t0)), len(found))


def pooled(rates):
    """{(spell, level): median drink rate} over the measured rates."""
    groups: dict = {}
    for r in rates:
        groups.setdefault((r.spell, r.level), []).append(r.drink)
    return {k: statistics.median(v) for k, v in groups.items()}


def evidence(gap, until=None):
    """Whether the record can show your drinks: "hidden" when an aura read was hidden or none was plain,
    "incomplete" when it hit its episode limit or stopped more than COVER_S before until (epoch), else "readable"."""
    reads = gap.reads or {}
    plain, hidden = reads.get("aura_plain"), reads.get("aura_hidden")
    if not isinstance(plain, (int, float)) or plain <= 0 or (isinstance(hidden, (int, float)) and hidden > 0):
        return "hidden"
    ended = getattr(gap, "ended", None)
    if _flag(reads, "episodes_capped") or (until is not None and (ended is None or ended < until - COVER_S)):
        return "incomplete"
    return "readable"


def attribute(gap, since, until, regen=None, gains=(), pool=None, room=math.inf, ends=None):
    """Your drinking in (since, until] of one addon record: {evidence, seconds, mana, low, high}. evidence is
    "hidden" (auras unreadable: all None), "incomplete" (the record missed part of the gap: all None), "none"
    (readable and no drink: zeros), "measured" (every drink has its own
    rate), "pooled" (some use the median of measured drinks of that spell and level) or "unmeasured" (a drink with no
    rate: seconds only). Mana and its bounds never exceed room, the mana the gap could hold beyond logged gains."""
    # Completeness is judged at the gap's end (ends: the next pull's start), the same point the report's drink seconds
    # use, not at the later mana reading.
    seen = evidence(gap, until if ends is None else ends)
    if seen != "readable":
        return dict(evidence=seen, seconds=None, mana=None, low=None, high=None)
    mine = [e for e in gap.episodes if e.member == 0 and e.kind in DRINKS and min(e.stop, until) > max(e.start, since)]
    if not mine:
        return dict(evidence="none", seconds=0.0, mana=0.0, low=0.0, high=0.0)
    seconds = mana = low = 0.0
    high: float | None = 0.0
    kind = "measured"
    covered = since     # overlapping drinks count each second once, at the rate of the drink that began first
    for e in sorted(mine, key=lambda e: e.start):
        s = max(0.0, min(e.stop, until) - max(e.start, covered))
        covered = max(covered, min(e.stop, until))
        if s <= 0:
            continue
        seconds += s
        r = episode_rate(gap, e, regen, gains)
        if r is not None:
            mana, low = mana + r.drink * s, low + r.low * s
            high = None if high is None or r.high is None else high + r.high * s
            continue
        rate = (pool or {}).get((e.spell, getattr(gap, "level", None)))
        if rate is None:
            kind = "unmeasured"
            continue
        kind = "pooled" if kind == "measured" else kind
        mana, low = mana + rate * s, low + rate * s
        high = None if high is None else high + rate * s
    if kind == "unmeasured":
        return dict(evidence=kind, seconds=seconds, mana=None, low=None, high=None)
    room = max(0.0, room)
    return dict(evidence=kind, seconds=seconds, mana=min(mana, room), low=min(low, room),
                high=room if high is None else min(high, room))


def power_updates(gap, episode):
    """(updates within the drink, seconds from its start to the first, intervals between them)."""
    ts = [t for t in gap.ticks if episode.start <= t <= episode.stop]
    return len(ts), (ts[0] - episode.start if ts else None), [b - a for a, b in zip(ts, ts[1:])]
