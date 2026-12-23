"""Pair Touch of the Grave damage with the caster's own healing."""
from collections import Counter, defaultdict
from math import isfinite

from pipeline import combatlog_lines as log
from research.party_threat import _effective_heal


# All 18 recorded self-hits had an equal effective self-heal after 7 to 17 ms.
# Within 25 ms, 1,379 of 1,389 healer hits on enemies had one matching heal.
# Just 27 of those matched the damage in HP (facts grave.heal).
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


def _pairs(events):
    hits = defaultdict(list)
    heals = []
    for order, (e, _) in enumerate(events):
        if e.ev not in ("SPELL_DAMAGE", "SPELL_HEAL") or e.spell_name != "Touch of the Grave":
            continue
        if not e.spell_id or not e.src.startswith("Player-"):
            continue
        when = round(e.t * 1_000_000)
        if e.ev == "SPELL_DAMAGE":
            amount = _damage(e.sfx)
            if amount and (e.src == e.dst or log.is_hostile_npc(e.dst, e.dst_flags)):
                key = e.src, e.spell_id, when // _WINDOW_US
                hits[key].append((when, order, id(e), amount if e.src == e.dst else None))
        elif e.dst == e.src:
            amount = _effective_heal(e.sfx)
            # A full overheal can restore HP in a trial with a different target.
            if amount is not None and log.log_num(e.sfx[0]) > 0:
                heals.append((when, order, e, amount))
    for when, order, e, amount in heals:
        bucket = when // _WINDOW_US
        for interval in (bucket - 1, bucket):
            for t, index, hit, self_damage in hits.get((e.src, e.spell_id, interval), ()):
                if not 0 <= when - t <= _WINDOW_US:
                    continue
                # Enemy damage and healing may arrive in either order on a tie.
                if index > order and (when != t or self_damage is not None):
                    continue
                if self_damage is None or self_damage == amount:
                    yield id(e), hit


def grave_returns(events):
    """Map native heal identity to hit identity only when both have one possible match."""
    candidates = {}
    counts = Counter()
    # An ambiguous heal rules out each candidate hit for every other heal.
    for heal, hit in _pairs(events):
        candidates[heal] = hit
        counts[heal] += 1
        counts[hit] += 1
    return {heal: hit for heal, hit in candidates.items() if counts[heal] == counts[hit] == 1}
