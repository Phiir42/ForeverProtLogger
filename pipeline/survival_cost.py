"""Survival as one cost in the group healer's mana, and the rows tied for the best of it (live_encounters)."""

import math

from model import pull_sim as ps
from pipeline import rotation_cumulative as history

# Survival as one cost in the group healer's mana (shares of its pool per pull), the owner's objective of
# 15 December 2026: your safety, the healer's work and the damage the rest of the group takes come first, then
# threat, then damage, each weighted by what it costs the healer.
#   survival = healer mana spent + LOWEST_RATE x share of your maximum health missing at your lowest point
#              + TAKEN_RATE x the group's damage while another member out-threatens you, as a share of your health
# Both rates come from the pack bands (2-4 and 5+ attackers, 187 pulls, level 51 sheet, snapshot 206, installed
# orders, 10 runs a pull; seal_comparison.py --rates): the healer spends 0.327 of its pool per maximum health of
# damage you take (0.315 and 0.333 by band), and starting each heal at LOWEST_SHIFT of its measured threshold buys
# a maximum health at your lowest point for 1.198 of its pool (1.106 and 1.263). On single enemies the healer casts
# too little for its own slope (1.88 and 0.16 from 18 pulls), so the pack rates apply everywhere. A group member's
# damage on an enemy is its threat (a judgement: the logs carry no threat), and the top member does
# TOP_THREAT_SHARE of the group's damage on an enemy (1,381 enemies in the 19 logs: 0.635 weighted by
# damage; 1.000 with one other dealer, 0.526 with four or more). Enemy-seconds above 110% of your threat
# (pull_sim's at_risk) times the enemy's swing per second before armor give the group's damage.
# That group damage is scaled to the logs by pack size (GROUP_SCALE): enemy melee on other party members in your
# grouped pulls of the 19 logs came to 197, 245 and 769 a pull with 1, 2-4 and 5+ enemies (37, 96 and
# 121 pulls; seal_comparison.py --logs), against 263, 1,150 and 2,942 modeled for the installed orders on the
# level 51 bands (18, 96 and 91 pulls). The model switches an enemy the moment a member passes 110% of your threat
# and counts its swing before armor, block and the member's avoidance; the scale takes up that difference.
TOP_THREAT_SHARE = 0.635
GROUP_SCALE = ((1, 197 / 263), (4, 245 / 1150), (math.inf, 769 / 2942))
LOWEST_RATE, TAKEN_RATE = 1.198, 0.327
LOWEST_SHIFT = 0.7
# A run in which you die stops there, so the healer's mana and the group's damage after it are never counted, and its
# cost could fall below a run that survives a long pull (on Lethtendris a resistance aura that kept you alive scored
# worse). Survival comes first, so a death also costs DEATH_COST healer pools: a judgement set so that every run that
# died costs more than the costliest run that survived. On 800 runs of 21 projected bosses at level 52 (snapshot 268)
# runs that died cost 1.5 to 2.8 without it and surviving runs at most 3.3 (archive validation/2026-12-16.md,
# "Boss-specific auras and stuns").
DEATH_COST = 2.0


def group_swing_rate(enc):
    """The group's damage per second at risk (an enemy's swing per second before armor, scaled to the logs by
    GROUP_SCALE), which times Result.at_risk gives the damage the rest of the group takes."""
    return sum(m.swing / m.speed * m.swing_uptime for m in enc.mobs) / len(enc.mobs) * group_scale(enc)


def group_scale(enc):
    return next(scale for most, scale in GROUP_SCALE if len(enc.mobs) <= most)


def lowest_share(result, hp):
    """Your lowest health as a share of your maximum at that moment: the simulator's own share when it has one (a
    recorded pull's maximum changes with buffs, hp_changes), else the lowest health over `hp`."""
    share = getattr(result, "lowest_share", None)
    if share is not None:
        return share
    return max(0.0, result.health_min) / hp


def survival_costs(results, enc, hp):
    """Each run's survival cost in the healer's mana pool (the formula above, plus DEATH_COST for a run in which you
    died), or None without the healer or a tracked health. The aura comparison counts a loose enemy's damage net of
    what you would have taken and takes off what the aura saves outside the simulator (Encounter.loose_net, aura_saved)."""
    if enc.healer is None or not results or results[0].health_min is None:
        return None
    per_s = group_swing_rate(enc)
    return [r.healing.get("healer_mana", 0.0) + LOWEST_RATE * (1 - lowest_share(r, hp))
            + TAKEN_RATE * r.at_risk * per_s * enc.loose_net / hp - TAKEN_RATE * enc.aura_saved / hp
            + DEATH_COST * (r.died_at is not None) for r in results]


def survival(r):
    """A row's survival cost, or its damage taken for a row without the healer."""
    return r["survival"] if r.get("survival") is not None else r["taken"]


def survival_difference_se(row, best):
    """The same random streams remove shared variation in a paired comparison, pull by pull. effect_se is the error
    of measured effects that more runs cannot reduce (aura_comparison.uncertainty)."""
    effects = math.hypot(row.get("effect_se", 0.), best.get("effect_se", 0.))
    return math.hypot(roll_se(row, best), effects)


def roll_se(row, best):
    """The part of survival_difference_se that comes from the simulator's random rolls."""
    if not row.get("paired_costs") or not best.get("paired_costs"):
        return math.hypot(row["survival_se"], best["survival_se"])
    variance = weight = 0.
    for (w, values), (_, baseline) in zip(row["paired_costs"], best["paired_costs"], strict=True):
        delta = [a - b for a, b in zip(values, baseline, strict=True)]
        variance += (w * ps.run_stats(delta)["se"]) ** 2
        weight += w
    return math.sqrt(variance) / weight


def safe_rows(rows):
    """Rows tied for the best survival: within two standard errors or TAKEN_TOLERANCE of the least survival cost.
    Rows without the healer keep the earlier rule (lowest health within two standard errors, then damage taken
    within TAKEN_TOLERANCE). The input order is kept."""
    if all(r.get("survival") is not None for r in rows):
        best = min(rows, key=survival)
        return [r for r in rows
                if r["survival"] <= best["survival"] + max(
                    2 * survival_difference_se(r, best),
                    history.TAKEN_TOLERANCE * best["survival"])]
    kept = survivors(rows)
    least = min(r["taken"] for r in kept)
    return [r for r in kept if r["taken"] <= least * (1 + history.TAKEN_TOLERANCE)]


def survivors(rows):
    """The rows whose mean lowest health is within two standard errors of the best row's: survival first, the
    owner's choice of 14 December 2026 (lowest health with the healer modeled, then damage taken). The input
    order is kept. Rows without a lowest health all stay."""
    if not all(r.get("lowest") is not None for r in rows):
        return rows
    best = max(rows, key=lambda r: r["lowest"])
    return [r for r in rows
            if r["lowest"] >= best["lowest"] - 2 * (r["lowest_se"] ** 2 + best["lowest_se"] ** 2) ** 0.5]
