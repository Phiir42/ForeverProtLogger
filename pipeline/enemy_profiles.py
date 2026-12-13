"""What the recorded swings say about each kind of enemy (by creature id), for the simulator's enemies.

Dual wielding: an enemy with a weapon in each hand misses 19 points more often (Classic's rule). In the logs
of 7 November to 13 December 2026, 6 of the 146 creature kinds with 100 or more swings at the character
missed 23.5% to 30.6% of them (Lord Pythas, Druid of the Fang, Gelihast, Scarlet Myrmidon, Edwin VanCleef,
Scarlet Monk; 3,630 swings) and one 17.8% of 101. The other 139 missed 14% or less, 119 of them 4% to 9%.
The six also show two hit sizes (spread 0.33 to 0.49 of the mean against 0.08 to 0.12) and swing gaps under
a second. Measurements are in docs/parser-validation.md.
"""
import math
from datetime import datetime

import _paths  # noqa: F401
import pull_sim as ps

# A kind is called dual wielding, or not, when its misses are this many times likelier under one rate
# than the other. A judgement: at the rates measured it takes about 30 swings, and it leaves a kind with
# fewer swings unclassified, which the simulator treats as one weapon.
LIKELIHOOD_RATIO = 100.0


def session_key(log_name):
    """The dungeon history's session key for a combat log file name, or None."""
    import fpl_export as fe
    match = fe.LOG_NAME.fullmatch(log_name or "")
    return datetime.strptime("".join(match.groups()), "%m%d%y%H%M%S").isoformat() if match else None


def tallies(sessions, skip=()):
    """{creature id: [swings that rolled on the hit table, misses, name]} over the history's sessions, leaving
    out the session keys in `skip` (a validation must not classify an enemy from the pulls it checks)."""
    out = {}
    for key, session in (sessions or {}).items():
        if key in skip:
            continue
        for row in session["rows"]:
            for enemy in row["enemies"]:
                if enemy.get("rolls") is None:
                    continue
                kind = out.setdefault(enemy["id"], [0, 0, enemy["name"]])
                kind[0] += enemy["rolls"]
                kind[1] += enemy["misses"]
    return out


def dual_wield(rolls, misses, base):
    """True or False when the misses decide it by LIKELIHOOD_RATIO, None when they do not. `base` is the miss
    rate of an enemy with one weapon."""
    low = min(max(base, 1e-6), 1 - ps.DUAL_WIELD_MISS - 1e-6)
    high = low + ps.DUAL_WIELD_MISS
    log_ratio = misses * math.log(high / low) + (rolls - misses) * math.log((1 - high) / (1 - low))
    limit = math.log(LIKELIHOOD_RATIO)
    return True if log_ratio > limit else False if log_ratio < -limit else None


def dual_wielders(sessions, skip=()):
    """The creature ids the recorded misses call dual wielding. The one-weapon rate is the rate over every
    swing in the sample; the dual wielders in it raise it by about a point, which decides nothing."""
    counted = tallies(sessions, skip)
    rolls, misses = (sum(kind[k] for kind in counted.values()) for k in (0, 1))
    if not rolls:
        return frozenset()
    return frozenset(npc for npc, kind in counted.items() if dual_wield(kind[0], kind[1], misses / rolls))


def mark(sessions, skip=()):
    """Set dual_wield on every enemy row of the sessions, from the sessions outside `skip`. Returns the ids."""
    ids = dual_wielders(sessions, skip)
    for session in (sessions or {}).values():
        for row in session["rows"]:
            for enemy in row["enemies"]:
                enemy["dual_wield"] = enemy["id"] in ids
    return ids
