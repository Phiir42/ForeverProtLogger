"""Whom an enemy attacks with its next swing, as chances measured on the recorded swings.

The log gives no threat. party_battle estimates it as in tools/party_threat.py: one point per damage and half a point
per HP healed, times your own multipliers.
"""
from math import exp, log
from random import Random


# Added to both sides of a threat ratio, as in the healer attack study. The client showed 3 to 19 threat for you
# where the log had none yet, and 20 to 40 fitted that study's logs best.
OFFSET = 20.0
# Log odds that the next swing goes to a given player, as a base and a slope on the logarithm of that player's
# threat over the current target's. Fitted on the 14 development logs with a party (party validation).
FROM_TANK = -2.3, 3.2           # To a teammate. 785 turns in 70,109 chances.
FROM_TEAMMATE = -3.4, 1.1       # To you or to a teammate. 614 turns in 12,018 chances.
HIT = 1.9                       # Added for you if you damaged the enemy since its last swing.
# The healer attack study's fit on later swings in all 49 logs, each run predicted without itself. On the development
# logs it scored better than a fit of its own there (log loss 462 against 466) and than a fixed threat limit.
TO_HEALER = -4.305, 1.430
# A landed Judgement of Fury works as a taunt. On the development logs the next swing was at you in 331 of 339 cases
# when the enemy had been attacking a teammate and in 1,567 of 1,575 when it had been attacking you.
JUDGED = .98


def spans(threat, current, players, tank, healer, hit, judged):
    """Divide the rolls from 0 to 1 among the living players. Return the start and end of each part.

    hit and judged say what the tank landed on this enemy since its last swing. The tank's part starts at 0,
    teammates' parts count down from 1 and the current target keeps the middle. More threat for the tank then takes
    swings from everyone without passing any between teammates.
    """
    def chance(key):
        base, slope = TO_HEALER if key == healer else FROM_TANK if current == tank else FROM_TEAMMATE
        ratio = (threat[key] + OFFSET) / (threat[current] + OFFSET)
        return 1 / (1 + exp(-(base + slope * log(ratio) + (HIT if key == tank and hit else 0))))

    low, high = 0.0, 1.0
    result = {}
    if current != tank and tank in players:
        low = JUDGED if judged else chance(tank)
        result[tank] = 0.0, low
    for key in players:
        if key not in (current, tank):
            start = max(low, high - chance(key) * (1 - JUDGED if judged else 1))
            result[key], high = (start, high), start
    result[current] = low, high
    return result


def pick(parts, value):
    return next(key for key, (low, high) in parts.items() if low <= value < high)


def narrow(parts, real, value):
    """Scale a roll into the part of the player the log shows. Another plan can then use the same luck."""
    low, high = parts[real]
    return low + value * (high - low)


def roll(seed, enemy, t):
    """One number from 0 to 1 per seed, enemy number and time, whatever else happened in the trial."""
    return Random(f"{seed}:{enemy}:{t}").random()
