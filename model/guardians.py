"""Creatures that a worn item's proc summons to fight beside you, and what one summon is worth.

The one creature here is the Emerald Dragon Whelp (npc 8776) that Dragon's Call (item 10847) calls with spell 13049.
Every value below is Forever evidence unless its comment says otherwise. The source for the creature is
wowsims/forever (MIT licence), docs/evidence/EV-0021-dragons-call-tablet-and-shield-hits-level-57.md at commit
289d6db, read 19 December 2026: a level 57 Protection warrior's combat log of 12 November 2026 (41 procs, 40
summons) and the count of 80 Warcraft Logs reports of 21 to 26 November 2026 (3,464 summons) behind their pull
requests 958 and 1250. The spell rows are the Forever client's (their sim/core/spelldata/spells_auto_gen.go).

The pull simulator plays a summon event by event (model/pull_guardian.py); the gear model's channel
"Guardian damage per s" uses summon_damage and summons_per_pull for the same creature.
"""
from dataclasses import dataclass

from model.ability_formulas import physical_share

# Glancing blow share of a hit by target level, the 5th to 95th percentile of each level's glances in EV-0021's
# count of 21 to 26 November (wowsims' sim range); 56 and below share one range (32 to 410 glances a level).
WHELP_GLANCE_SHARE = {56: (0.60, 0.98), 57: (0.57, 0.92), 58: (0.34, 0.75), 59: (0.08, 0.59), 60: (0.02, 0.45),
                      61: (0.01, 0.29), 62: (0.01, 0.18)}


@dataclass(frozen=True)
class Guardian:
    """A summoned creature: its level, how long it stays, its spell (a hardcast that holds its swing) and its swing.

    A summon takes spell slots: the first starts first_spit seconds after it arrives, each next one spit_wait after the
    last slot's cast time ends. A slot holds a cast with chance spit_share (the rest is idle time in which it swings);
    a cast that the summon's end cuts off deals nothing. The swing timer starts again at a cast's end,
    and a swing never lands inside a cast. Spit damage is uniform in spit_mean +/- spit_spread of it (Nature: no
    armor); a swing is uniform in swing, through the target's armor at the creature's level, and glances by the
    target's level (glance_chance, glance_share). It never crits. Its threat is its own, not yours."""
    name: str
    level: int
    lasts: float
    health: float
    armor: float
    spit_mean: float
    spit_spread: float
    spit_cast: float
    first_spit: tuple[float, float]
    spit_wait: tuple[float, float]
    spit_share: float
    swing: tuple[float, float]
    swing_speed: float
    glance_shares: tuple = ()
    # Means over full summons that EV-0021 logged, for the gear model's channel (summon_damage).
    spits_per_summon: float = 0.0
    swings_per_summon: float = 0.0

    def glance_chance(self, target_level):
        """2% a point of the target's defense (5 a level) over 250: EV-0021 fits it within 8 points from 51 to 60
        (9.3% logged at 51, 51.2% at 55, 78.2% at 57, 99.4% at 60; the rule reads 10, 50, 70 and 100)."""
        return min(1.0, max(0.0, 0.02 * (5 * target_level - 250)))

    def glance_share(self, target_level):
        """(low, high) share of a hit a glancing blow deals against an enemy of target_level."""
        table = dict(self.glance_shares)
        level = int(round(target_level))
        return table[min(max(level, min(table)), max(table))]

    def swing_factor(self, target_level, target_armor):
        """A landed swing's mean share of its unmitigated damage: armor at the creature's level and glancing blows."""
        low, high = self.glance_share(target_level)
        glance = self.glance_chance(target_level)
        return physical_share(max(0.0, target_armor), self.level) * (1 - glance + glance * (low + high) / 2)


# Emerald Dragon Whelp, npc 8776, summoned by spell 13049 (duration 15,000 ms, one creature, 45 s category cooldown
# that starts at the proc). EV-0021: level 57 at every owner level from 55 to 60 (melee and Acid Spit read the same
# at each). An owner of 52 to 54, who can wear Dragon's Call, is untested and taken to get the same whelp. Health
# 5,082 (1.3 times the level 57 creature health) and armor 1,735 (0.51 of the creature armor at 57) over 40
# summons; 1 crit in 96 landed swings and none in 82 spits.
# Acid Spit, spell 9591: Nature, 3,000 ms cast, 438.5% of the level 57 creature dps with variance 0.2933 (so +/-14.7%);
# logged mean 249.7 over 354 normal hits at owner level 57 (248.6 to 250.2 at owner levels 55 to 60, 5,646 hits).
# Spit timing from the level 57 log, fitted by wowsims: first spit uniform 0 to 1.8 s after the summon (logged
# median 0.89 s over 41 summons), a wait uniform 0.2 to 3.5 s from a cast's end to the next start (mean 1.85; logged
# mean 1.86 s over 69 waits).
# spit_share 0.81: a judgement fitted to the log, not measured as such. On those timings a summon that lasts its
# 15 s finishes 2.84 casts (this module's timing, 200,000 trials), but the log's 16 full summons with no target dying
# averaged 2.31 spits and 2.94 swings. Taking 2.31 / 2.84 = 0.81 of the slots as casts and the rest as idle time
# with the swing timer restarting at each cast's end gives 2.31 spits and 3.17 swings. What the whelp does in the
# idle slots is not in the log (the Matron's Call whelp idles in a third of its summons, EV-0307, cause open).
# Swing: 2.0 s, 71 to 94 before armor at every owner level (2nd percentile to highest of 2,024 normal hits).
EMERALD_DRAGON_WHELP = Guardian(
    name="Emerald Dragon Whelp", level=57, lasts=15.0, health=5082.0, armor=1735.0,
    spit_mean=249.7, spit_spread=0.1467, spit_cast=3.0, first_spit=(0.0, 1.8), spit_wait=(0.2, 3.5),
    spit_share=0.81, swing=(71.0, 94.0), swing_speed=2.0, glance_shares=tuple(sorted(WHELP_GLANCE_SHARE.items())),
    spits_per_summon=2.31, swings_per_summon=2.94)

# Summoned creatures by the name an item's line calls them, for model/item_effects.py.
GUARDIANS = {"Emerald Dragon Whelp": EMERALD_DRAGON_WHELP}


def summon_damage(guardian, target_level, target_armor):
    """Mean damage of one summon that lasts its full time against an enemy of target_level and target_armor: the
    logged spits and swings per full summon (EV-0021) at this enemy's armor and glancing blows."""
    swing = sum(guardian.swing) / 2 * guardian.swing_factor(target_level, target_armor)
    return guardian.spits_per_summon * guardian.spit_mean + guardian.swings_per_summon * swing


def summons_per_pull(guardian, procs_per_s, cooldown, pull_s):
    """Summons a pull of pull_s seconds gets, each counted at the share of its time that falls inside the pull, when
    the cooldown is ready as the pull opens and a proc comes procs_per_s after the cooldown ends (mean times, no
    spread). Ready at the start: the default gap between pulls (PULL_INTERVAL 92 s less T_PULL 37 s, item_effects.rates)
    is longer than Dragon's Call's 45 s cooldown; whole runs carry the real gaps (pipeline/carried_runs.py)."""
    if procs_per_s <= 0 or pull_s <= 0:
        return 0.0
    wait = 1 / procs_per_s
    total, at = 0.0, wait
    while at < pull_s:
        total += min(guardian.lasts, pull_s - at) / guardian.lasts
        at += max(cooldown, guardian.lasts) + wait
    return total
