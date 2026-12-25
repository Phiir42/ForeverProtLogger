"""Magic damage of ordinary dungeon enemies (not bosses) in the pulls projected for the classic level 55 to 60 dungeons
(upcoming_dungeons.py).

A projected enemy used to keep the spells of the recorded enemy it replaces, from dungeons of level 40 to 50. Public
Warcraft Logs reports show 1.7 to 3 times as much direct magic. The dungeon's own rate is used here, given to the
creatures that the classic data says have a mana bar and to the others in the proportion the same reports show.
Evidence: docs/parser-validation.md, "Magic damage of trash in projected dungeons".
"""
import random

# By dungeon: magic damage a second that a creature deals to the tank while it lives and fights the tank, direct and
# periodic, after resistance, melee swings left out, for (creatures with a mana bar, the others); and the median direct hit
# of 100 or more. 219 public dungeon runs, counted on 25 December 2026. Blackmaw Hold isn't here: its creatures have no
# classic data, and the recorded spells give nearly the damage its reports show.
RATES = {"Blackrock Depths": (21.8, 1.9, 407), "Blackrock Spire": (39.2, 0.0, 422), "Dire Maul": (49.2, 8.6, 502),
         "Scholomance": (38.2, 12.7, 519), "Stratholme": (41.1, 5.9, 550)}
# The share of creatures that land any direct hit on the tank, with a mana bar and without, over all five dungeons.
CASTERS = (0.64, 0.12)
# The share of a recorded enemy's "other" damage that is periodic magic, LOG, 199 pulls the projections are built from:
# 0.45, or 0.50 of the part that could be placed. RATES counts that damage already.
PERIODIC_SHARE = 0.5


def rule(dungeon, mana):
    """(damage a second, share of creatures that cast, damage of one hit) of the dungeon's creatures with a mana bar or
    without, or None for a dungeon that RATES doesn't have."""
    if dungeon not in RATES:
        return None
    *rates, size = RATES[dungeon]
    return rates[not mana], CASTERS[not mana], size


def hits(creature_rule, seconds, first, rng: random.Random):
    """A creature's magic hits on you over `seconds` from `first`, as (second, damage) pairs. The share of creatures
    that cast do so at uneven intervals of 0.5 to 1.5 times the mean one, which gives the rate over all of them. The
    periodic damage, 4 to 15% of the total, is played as direct hits."""
    rate, casters, size = creature_rule
    if not rate or rng.random() >= casters:
        return []
    gap = size * casters / rate     # seconds
    out, t = [], rng.random() * gap
    while t < seconds:
        out.append((round(first + t, 3), float(size)))
        t += gap * (0.5 + rng.random())
    return out
