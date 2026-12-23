"""Whom an enemy attacks with its next swing, as chances measured on the recorded swings.

The log gives no threat. party_battle estimates it as in research/party_threat.py: one point per damage and half a point
per HP healed, times your own multipliers.
"""
from math import exp, log, nextafter
from random import Random


# Added to both sides of a threat ratio, as in the healer attack study. The client showed 3 to 19 threat for you
# where the log had none yet, and 20 to 40 fitted that study's logs best.
OFFSET = 20.0
# Log odds that the next swing goes to a given player, as a base and a slope on the logarithm of that player's
# threat over the current target's. Fitted on the 14 development logs with a party (parser validation, "Party replay
# rules against the log"). A chance is one swing and one player it could turn to.
FROM_TANK = -2.3, 3.2           # To a teammate. 785 turns in 70,109 chances.
FROM_TEAMMATE = -3.4, 1.1       # To you or to a teammate. 614 turns in 12,018 chances.
HIT = 1.9                       # Added for you if you damaged the enemy since its last swing.
# The fit of research/healer_attacks.py on later swings in all 49 logs, each run predicted without itself (parser
# validation, "Threat and attacks on the healer"). On the development logs it scored better than a fit of its own there
# (log loss 462 against 466) and than a fixed threat limit.
TO_HEALER = -4.305, 1.430
# A landed Judgement of Fury works as a taunt. On the development logs the next swing was at you in 331 of 339 cases
# when the enemy had been attacking a teammate and in 1,567 of 1,575 when it had been attacking you.
JUDGED = .98


def spans(threat, current, players, tank, healer, hit, judged):
    """Divide the rolls from 0 to 1 among the living players. Return the start and end of each part.

    One choice among all players. The current target has odds of 1. hit and judged say what the tank landed on this
    enemy since its last swing. The tank's part starts at 0 and the current target's follows, so more threat for the
    tank wins more rolls and loses none. Every part has a width, because the log can show a choice of any chance.
    """
    odds = {current: 1.0}
    for key in players:
        if key != current:
            base, slope = TO_HEALER if key == healer else FROM_TANK if current == tank else FROM_TEAMMATE
            ratio = (threat[key] + OFFSET) / (threat[current] + OFFSET)
            odds[key] = exp(base + slope * log(ratio) + (HIT if key == tank and hit else 0))
    result, low = {}, 0.0
    if tank in odds:
        low = max(odds[tank] / sum(odds.values()), JUDGED if judged else 0)
        result[tank] = 0.0, low
    others = {key: value for key, value in odds.items() if key != tank}
    room = (1 - low) / (sum(others.values()) or 1)
    for key, value in others.items():
        result[key] = low, low + value * room
        low += value * room
    key = next(reversed(result))
    result[key] = result[key][0], 1.0
    return result


def pick(parts, value):
    return next(key for key, (low, high) in parts.items() if low <= value < high)


def narrow(parts, real, value):
    """Scale a roll into the part of the player the log shows. Another plan can then use the same luck."""
    low, high = parts[real]
    return min(low + value * (high - low), nextafter(high, 0))


def roll(seed, enemy, t, place=0):
    """One number from 0 to 1 per seed, enemy number, time and place among that enemy's swings at that time.

    Nothing else that happened in the trial changes it.
    """
    source = Random(f"{seed}:{enemy}:{t}")
    return [source.random() for _ in range(place + 1)][place]
