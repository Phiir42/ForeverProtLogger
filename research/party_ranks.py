"""Earlier direct heals the party healer can repeat when the fitted heal costs too much."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from math import isfinite

from pipeline import combatlog_lines as log
from pipeline.healer_observations import CAST_MATCH_S
from pipeline.rotation_observations import mana_reading
from research.party_healer import cast_cost


# The fitted priests' direct spells in party_healer.recorded. A tick or a
# passive heal cannot establish the size or cast time of a cheaper rank.
_DIRECT = {"Lesser Heal", "Heal", "Greater Heal", "Flash Heal"}


@dataclass(frozen=True)
class Direct:
    """Pull seconds of success, mana points, HP before overheal and seconds to cast."""
    available: float
    cost: float
    amount: float
    cast: float


def _amount(effect):
    # Advanced heal suffix as in healer_observations._heal_fields. Overheal
    # depends on the earlier patient's health. A critical is not repeatable.
    sfx = effect.sfx
    if len(sfx) < 5 or sfx[4] not in ("nil", "0") or "AOE" in sfx[5:]:
        return None
    try:
        gross, absorbed = log.log_num(sfx[0]), log.log_num(sfx[3])
        if isfinite(gross) and 0 <= absorbed < gross:
            return gross - absorbed
    except (ValueError, TypeError, OverflowError):
        pass
    return None


def _sample(began, paid, effect, start, pool):
    if not (paid.spell_name in _DIRECT and began.spell_name == paid.spell_name == effect.spell_name
            and paid.spell_id and began.spell_id == paid.spell_id):
        return None
    if not (paid.dst and paid.dst != "0000000000000000" and paid.dst == effect.dst
            and began.dst in (None, "", "0000000000000000", paid.dst)):
        return None
    duration = round(paid.t - began.t, 6)
    if began.t < start or not 0 < duration <= CAST_MATCH_S:
        return None
    # A discount inferred from other casts could use a reading after this
    # decision. Use the listed price from this success alone.
    cost = cast_cost(paid)
    if not cost:
        return None
    mana, cap = mana_reading(paid, paid.src)
    amount = _amount(effect)
    if cap != pool or mana is None or cost > mana or amount is None:
        return None
    return Direct(round(paid.t - start, 6), cost, amount, duration)


def options(events, healer, start, pool):
    """Match one paid cast to one direct heal, in either order at the same timestamp."""
    if not healer or not pool or pool < 0 or not isfinite(pool):
        return ()
    pending = None
    attempts = []
    successes = Counter()
    effects = defaultdict(list)
    for e, _ in events:
        if e.ev == "SPELL_INTERRUPT" and e.dst == healer:
            pending = None
        if e.src != healer:
            continue
        if e.ev == "SPELL_CAST_START":
            pending = e
        elif e.ev == "SPELL_CAST_FAILED":
            pending = None
        elif e.ev == "SPELL_CAST_SUCCESS":
            successes[e.t, e.spell_id] += 1
            if pending is not None:
                attempts.append((pending, e))
            pending = None
        elif e.ev == "SPELL_HEAL":
            effects[e.t, e.spell_id].append(e)
    result = []
    for began, paid in attempts:
        key = paid.t, paid.spell_id
        if successes[key] == 1 and len(effects[key]) == 1:
            sample = _sample(began, paid, effects[key][0], start, pool)
            if sample:
                result.append(sample)
    return tuple(result)


def choose(options, t, mana):
    """Return an affordable direct heal observed strictly before this cast starts."""
    # The 16 December validation found cheaper ranks below 10% mana.
    # Judgement. Step down to the highest affordable price. Keep the latest
    # example at that price to avoid selecting the best healing roll.
    available = (spell for spell in options if spell.available < t and spell.cost <= mana)
    return max(available, key=lambda spell: (spell.cost, spell.available), default=None)
