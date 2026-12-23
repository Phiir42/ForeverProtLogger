"""Pair Touch of the Grave damage to a player with that player's own healing."""
from collections import Counter, defaultdict
from math import isfinite

from pipeline import combatlog_lines as log
from tools.party_threat import _effective_heal


# All 18 recorded self-hits had an equal effective self-heal within 25 ms.
# Compare integer microseconds to include the endpoint on party_battle's clock.
_WINDOW_US = 25_000


def _damage(fields):
    if len(fields) < 3:
        return None
    overkill = log.int_or_none(fields[2])
    try:
        amount = log.log_num(fields[0])
        if overkill is not None and isfinite(amount):
            return max(0, amount - max(0, overkill))
    except (ValueError, TypeError, OverflowError):
        pass
    return None


def self_returns(events):
    """Map native heal identity to hit identity only when both have one possible match."""
    hits = defaultdict(list)
    candidates = {}
    counts = Counter()
    for e, _ in events:
        if e.ev not in ("SPELL_DAMAGE", "SPELL_HEAL") or e.spell_name != "Touch of the Grave":
            continue
        if e.dst != e.src or not e.src.startswith("Player-"):
            continue
        when = round(e.t * 1_000_000)
        bucket = when // _WINDOW_US
        if e.ev == "SPELL_DAMAGE":
            amount = _damage(e.sfx)
            if amount:
                hits[e.src, amount, bucket].append((when, id(e)))
            continue
        amount = _effective_heal(e.sfx)
        if not amount:
            continue
        # Only hits earlier in log order can return health. An ambiguous
        # heal rules out each of its candidate hits for every other heal.
        for interval in (bucket - 1, bucket):
            for t, hit in hits.get((e.src, amount, interval), ()):
                if 0 <= when - t <= _WINDOW_US:
                    candidates[id(e)] = hit
                    counts[id(e)] += 1
                    counts[hit] += 1
    return {heal: hit for heal, hit in candidates.items() if counts[heal] == counts[hit] == 1}
