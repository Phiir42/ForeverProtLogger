"""Ability damage and hit chances from game formulas, for the gear model and the rotation simulator.

The model's per-hit values (SOF_BASE, JOF_BASE, HSTRIKE_BASE, CONS_TICK, HSHIELD_DMG and the miss, dodge, parry
and glancing rates) were averages of logged hits. This module derives them instead, so that any level, gear and
enemy level has a result:

- Rank base damage. A Forever tooltip shows the rank's damage with the character's spell power already added.
  The base is the tooltip value less the spell power coefficient times the spell power it was read at.
- Spell power coefficients. The slope of each tooltip between two spell power readings at one level
  (fpl_export.py measures it; DEFAULT_COEFFICIENTS holds the 9 December values). Seal of Fury, its Judgement,
  Consecration and Holy Shield keep the full coefficient on every rank (tooltips at 99 and 147 spell power).
- Armor (physical_share, armor_constant) and enemy crits on you (enemy_crit) are here, shared by the rate model
  and the event simulator. Weapon damage stays in forever_prot_weights_model.py, which computes it from the
  character sheet. Holy Strike's weapon part takes attack power at a 2.4 s swing
  there (HSTRIKE_NORM_SPEED), so its Holy part is the tooltip's.
- Hit table. The Classic formulas on the skill difference (5 per level), with Forever's single hit stat taking off
  melee and spell misses alike. Enemy dodge, parry and glancing are lines fitted to the logs (DODGE, PARRY, GLANCE).
  ASSUMED_RULES lists the rest.
- Two terms no tooltip shows are fitted to the logs (LOG_CALIBRATION): Retribution Aura's spell power scaling
  and Judgement's lower crit chance.
- Righteous Fury. Holy threat multiplies: 1.8 for all threat times 1.9 for Holy (measured, 1.92x physical).

Otherwise the combat logs only check these values: see pipeline/rotation_theory.py --check.
"""
import bisect
import re

# Spell power coefficients: tooltip slopes within levels 47 and 48 (fpl_export.py, 9 Dec 2026, +/- 0.004-0.005).
# Holy Strike's fits the logs once its weapon part is normalized: 0.198 +/- 0.006 on 668 rank 6 hits at 67 to 147
# spell power (5-9 Dec), the excess within what a base that rises between levels 44 and 47 would add.
DEFAULT_COEFFICIENTS = dict(C_SOF=0.0862, C_JOF=0.3513, C_HSTRIKE=0.1875, C_CONS=0.0406, C_HSHIELD=0.0625, C_RET=0.0)

# Level at which each rank is learned (wowforever.one, cross-checked with theforeverera.com). Used to pick the
# highest rank a character of another level would have. Holy Shield rank 1 comes with the talent.
RANK_LEVELS = {
    "Seal of Fury": (10, 18, 26, 34, 42, 50, 58),
    "Holy Strike": (6, 12, 20, 28, 36, 44, 52, 60),
    "Consecration": (20, 30, 40, 50, 60),
    "Holy Shield": (1, 40, 50, 60),
    # Leveling guides (method.gg, timesaver.gg), not yet checked on wowforever.one.
    "Retribution Aura": (16, 26, 36, 46, 56),
}

# Earliest level for abilities without ranks above, and for talents: a talent in row r needs 5 x (r - 1) points in
# its tree (as the saved tree's rows imply), and points start at level 10. Holy Shield is in row 5, Swift Judgement
# in row 4, Shieldsworn in row 7. Judgement and Seal of the Crusader: leveling guides.
LEARNED_LEVELS = {"Judgement": 4, "Seal of the Crusader": 6, "Swift Judgement": 25, "Holy Shield": 30,
                  "Shieldsworn": 40}


def learned_level(name):
    """The earliest level a character can have this ability, or 1 when unknown."""
    if name in LEARNED_LEVELS:
        return LEARNED_LEVELS[name]
    levels = RANK_LEVELS.get(name)
    return levels[0] if levels else 1


# Fitted to the logs because no formula explains them yet.
LOG_CALIBRATION = dict(
    # Judgement crits 6.6 +/- 1.4 percentage points below the sheet's crit plus the level term: Wailing Caverns
    # 26.2% (n 84, sheet 20.8 with Rallying Cry), Zul'Farrak 4.8% (n 84, sheet 10.8), Krol'dok 4.9% (n 155, sheet 11.5).
    JUDGE_CRIT_OFFSET=-6.6,
    # Retribution Aura's tooltip shows its damage without spell power (16 at 67, 83 and 147), but its hits rise
    # with it: 0.0577 +/- 0.0022 per spell power in Zul'Farrak (609 hits, 16.2 at 0) and 0.054 +/- 0.001 on 5 Dec
    # (1,515 hits). The tooltip's number is the base.
    C_RET_EXTRA=0.056,
)

# Enemy dodge, parry and glancing against your white swings, by enemy level less yours. 9,400 swings and 1,520 Holy
# Strikes at levels 48 to 54 (9 to 22 December 2026, your level from the saved snapshots; docs/parser-validation.md,
# "Your attacks by enemy level"). Up to 2 levels above you, maximum likelihood lines give a dodge chance of 4.9% at
# equal level (95%: 4.5 to 5.7) and 0.5 a level (0.4 to 0.65), and a parry chance of 4.1% (3.7 to 4.7) and 0.4 a level
# (0.3 to 0.5). From 3 levels above, parries follow Classic's 5% + 0.6% per skill point: 12.4% logged at 3 and 4 levels
# (n 275), 31.0% at 5 to 9 (n 239). Every enemy 3 or more levels above was met outdoors; no dungeon boss is among them.
DODGE = (5.0, 0.5)              # % at equal level, % per level
PARRY = (4.1, 0.4)
PARRY_HIGH = (5.0, 3.0)         # from 3 levels above you
# Glancing blows took 12.5, 23.5, 35.2, 48.5 and 53.4% of the swings at 0 to 4 levels above, and dealt 0.96, 0.92, 0.73,
# 0.59 and 0.37 of an ordinary hit on the same enemy (194 blows, 15 and 20 of them at 3 and 4 levels). At 7 to 9 levels
# every swing that landed was one (92 of 92), so nothing caps the chance but the rest of the roll.
GLANCE = (12.0, 11.5)
GLANCE_SHARE = (1.10, -0.18, 0.35, 0.95)    # at equal level, per level, least and greatest; the least is a judgement

# Enemy armor by level. The log gives each enemy's armor, and most creatures of a level share one value: 105 of 166 at
# level 55, 49 of 62 at 60. Straight lines between these levels are within 1.3% of it at every level from 15 to 60.
ARMOR_LEVELS = (20, 35, 40, 45, 60)
ARMOR_COMMON = (861, 1387, 1980, 2742, 3566)
# A second group, about a third of the creatures, has 0.81 of the common value, and a few much less or more. The mean over
# creatures is 0.92 of it at levels 40 to 47 (123 creatures), 0.95 at 55 (156) and 0.96 to 0.98 below 40.
ARMOR_MIX = 0.94


ASSUMED_RULES = {
    "melee miss": "5% at equal level, 0.04% per skill point below, 0.1% per point above up to 10, then 0.4%; less hit",
    "dodge, parry": "5% and 4.1% at equal level, 0.5% and 0.4% per level, parry 5% + 3% per level from 3 levels "
                    "above (measured outdoors only); hit does not reduce them",
    "glancing": "12% at equal level and 11.5% per level above, on whatever landed; each deals 0.95 of a hit at equal "
                "level, 0.74 at 2 levels above and 0.38 at 4",
    "crit against lower mobs": "+0.04% per skill point the mob is below you (Judgement; the model keeps the sheet's "
                               "crit for the other abilities)",
    "Judgement miss": "the spell miss chance (11 of 64 missed at 3 and 4 levels above)",
    "spell miss": "4% at equal level, 1% less per level below, 5%/6%/17% at +1/+2/+3; less hit; no 1% floor",
    "mob armor": "when only the mob level is known: 0.94 of the value most creatures of that level show in the logs "
                 "(861 at level 20, 1980 at 40, 3018 at 50, 3566 at 60)",
}


def melee_base_miss(gap):
    """Miss chance in % before hit, for a skill gap = mob defense - your weapon skill."""
    if gap <= 0:
        return max(0.0, 5 + 0.04 * gap)
    if gap <= 10:
        return 5 + 0.1 * gap
    return 6 + 0.4 * (gap - 10)


def spell_base_miss(level_diff):
    """Spell miss chance in % before hit; level_diff = mob level - your level."""
    if level_diff <= 2:
        return max(0.0, 4.0 + level_diff)
    return 17.0 + 11 * (level_diff - 3)


def mob_armor(mob_level):
    """Expected armor of an enemy when only its level is known: the logs' common value for the level (ARMOR_LEVELS,
    straight lines between them and past the ends) times ARMOR_MIX, never below 0."""
    k = min(max(bisect.bisect_right(ARMOR_LEVELS, mob_level) - 1, 0), len(ARMOR_LEVELS) - 2)
    a, b = ARMOR_LEVELS[k:k + 2]
    x, y = ARMOR_COMMON[k:k + 2]
    return max(0.0, ARMOR_MIX * (x + (y - x) * (mob_level - a) / (b - a)))


def enemy_dodge(level_diff):
    """Chance in % that an enemy dodges your melee attack, before expertise; level_diff = mob level - your level."""
    return max(0.0, DODGE[0] + DODGE[1] * level_diff)


def enemy_parry(level_diff):
    """Chance in % that an enemy parries your melee attack from the front, before expertise."""
    low = PARRY[0] + PARRY[1] * min(level_diff, 2)
    if level_diff <= 2:
        return max(0.0, low)
    # An averaged enemy can lie between 2 levels above you, where the first line ends, and 3, where the second starts.
    return low + (PARRY_HIGH[0] + PARRY_HIGH[1] * max(level_diff, 3) - low) * min(level_diff - 2, 1)


def glance_share(level_diff):
    """The share of an ordinary hit that a glancing blow deals."""
    base, slope, least, greatest = GLANCE_SHARE
    return min(max(base + slope * level_diff, least), greatest)


def hit_table(level, mob_level, hit, crit=None, expertise=0.0):
    """The model's miss, avoidance and glancing entries for one enemy level (percentages; GLANCE and GLANCE_DMG are
    shares), and Judgement's crit chance when the sheet's crit is given."""
    diff = mob_level - level
    gap = 5 * diff
    base = min(melee_base_miss(gap), 100.0)
    spell = spell_base_miss(diff)
    dodge, parry = enemy_dodge(diff), enemy_parry(diff)
    if dodge + parry > 100:     # far above your level
        dodge, parry = 100 * dodge / (dodge + parry), 100 * parry / (dodge + parry)
    # Expertise on the sheet takes off dodge and parry, and hit off the misses. Like the misses, dodge and parry
    # can go below zero, by the expertise above the cap: the model takes max(0, chance - change), so a swap on a
    # capped character counts only what it takes below the cap. Each effective probability stays within 0-100%.
    dodge, parry = dodge - expertise, parry - expertise
    avoided = max(0.0, dodge) + max(0.0, parry)
    miss = min(base - hit, 100.0 - avoided)
    out = dict(OWN_MISS=miss, MOB_DODGE=dodge, MOB_PARRY=parry,
               GLANCE=min(max(0.0, GLANCE[0] + GLANCE[1] * diff), max(0.0, 100.0 - max(0.0, miss) - avoided)) / 100,
               GLANCE_DMG=glance_share(diff),
               JUDGE_MISS=min(spell - hit, 100.0), CONS_MISS=min(spell - hit, 100.0),
               HSH_MISS=min(max(0.0, spell - hit), 100.0), RET_MISS=min(max(0.0, spell - hit), 100.0))
    if crit is not None:
        # may be below 0: the gear model adds a crit change first and clamps after
        out["JUDGE_CRIT"] = crit - 0.04 * gap + LOG_CALIBRATION["JUDGE_CRIT_OFFSET"]
    return out


def _mean(a, b):
    return (int(a) + int(b)) / 2


def weapon_share(tooltip):
    """The share of weapon damage in a Holy Strike tooltip, or None. Sacred Arbiter makes it a decimal ("55.2%")."""
    m = re.search(r"(\d+(?:\.\d+)?)% weapon damage", tooltip or "")
    return float(m[1]) / 100 if m else None


def parse_rank(name, tooltip):
    """Damage numbers of one rank's tooltip, as shown (spell power included)."""
    t = " ".join((tooltip or "").split())
    if name == "Seal of Fury":
        hit = re.search(r"(?:deal|inflict) an additional (\d+) Holy damage", t)
        judge = re.search(r"inflicts (\d+) to (\d+) Holy damage", t)
        return dict(per_hit=int(hit[1]), judgement=_mean(*judge.groups())) if hit and judge else None
    if name == "Holy Strike":
        m = re.search(r"% weapon damage plus an additional (\d+) to (\d+)", t)
        share = weapon_share(t)
        return dict(weapon=share, holy=_mean(*m.groups())) if m and share is not None else None
    if name == "Consecration":
        every = re.search(r"doing (\d+) Holy damage over (\d+) sec", t)
        first = re.search(r"first 4 enemies.*?additional (\d+) damage over (\d+) sec", t)
        if every and first and every[2] == first[2]:
            return dict(every=int(every[1]), first_four=int(first[1]), seconds=int(every[2]))
        return None
    if name == "Holy Shield":
        m = re.search(r"deals (\d+) Holy damage for each attack blocked", t)
        return dict(per_block=int(m[1])) if m else None
    if name == "Retribution Aura":
        m = re.search(r"Causes (\d+) Holy damage", t)
        return dict(per_hit=int(m[1])) if m else None
    return None


def rank_bases(spells, sp_now, coefficients=None):
    """Base damage of every rank at 0 spell power.

    spells: dicts with name, rank (int), tooltip, mana_cost and spell_id, one per learned rank, and tooltip_sp
    where a tooltip was read at another spell power than the rest (fpl_sv.fill_for_replay).
    sp_now: the Holy spell power the tooltips were read at.
    Returns {name: {rank: dict(...)}}; Consecration's 'tick' is the first-four tick, 'extra_tick' the tick on
    enemies beyond four (it does not scale with spell power).
    """
    c = {**DEFAULT_COEFFICIENTS, **(coefficients or {})}
    out: dict[str, dict[int, dict[str, float | None]]] = {}
    for s in spells:
        name, shown = s["name"], parse_rank(s["name"], s.get("tooltip"))
        if not shown:
            continue
        row = dict(rank=s["rank"], spell_id=s.get("spell_id"), mana=s.get("mana_cost"))
        tooltip_sp = s.get("tooltip_sp", sp_now)
        if name == "Seal of Fury":
            row.update(per_hit=shown["per_hit"] - c["C_SOF"] * tooltip_sp,
                       judgement=shown["judgement"] - c["C_JOF"] * tooltip_sp)
        elif name == "Holy Strike":
            row.update(weapon=shown["weapon"], holy=shown["holy"] - c["C_HSTRIKE"] * tooltip_sp)
        elif name == "Consecration":
            ticks = shown["seconds"]
            row.update(ticks=ticks, extra_tick=shown["every"] / ticks,
                       tick=(shown["every"] + shown["first_four"]) / ticks - c["C_CONS"] * tooltip_sp)
        elif name == "Holy Shield":
            row.update(per_block=shown["per_block"] - c["C_HSHIELD"] * tooltip_sp)
        elif name == "Retribution Aura":
            row.update(per_hit=shown["per_hit"] - c["C_RET"] * tooltip_sp)
        out.setdefault(name, {})[s["rank"]] = row
    return out


def usable_rank(name, ranks, level):
    """Highest saved rank a character of this level has learned."""
    levels = RANK_LEVELS.get(name, ())
    known = [r for r in ranks if r - 1 >= len(levels) or levels[r - 1] <= level]
    return max(known) if known else None


def assumptions(bases, level, mob_level, hit, coefficients=None, crit=None, expertise=0.0):
    """ASSUMPTIONS entries derived from formulas, as {key: value}.

    Rank bases come from the highest rank usable at this level. Righteous Fury multiplies.
    """
    c = {**DEFAULT_COEFFICIENTS, **(coefficients or {})}
    out = dict(c, RF="mult", **hit_table(level, mob_level, hit, crit, expertise))
    out["C_RET"] = c["C_RET"] + LOG_CALIBRATION["C_RET_EXTRA"]
    pick = {name: usable_rank(name, rows, level) for name, rows in bases.items()}
    if pick.get("Seal of Fury"):
        row = bases["Seal of Fury"][pick["Seal of Fury"]]
        out.update(SOF_BASE=row["per_hit"], JOF_BASE=row["judgement"])
    if pick.get("Holy Strike"):
        row = bases["Holy Strike"][pick["Holy Strike"]]
        out.update(HSTRIKE_BASE=row["holy"], HSTRIKE_WPN=row["weapon"])
    if pick.get("Consecration"):
        row = bases["Consecration"][pick["Consecration"]]
        out.update(CONS_TICK=row["tick"], CONS_EXTRA_TARGET_TICK=row["extra_tick"])
    if pick.get("Holy Shield"):
        out["HSHIELD_DMG"] = bases["Holy Shield"][pick["Holy Shield"]]["per_block"]
    if pick.get("Retribution Aura"):
        out["RET_BASE"] = bases["Retribution Aura"][pick["Retribution Aura"]]["per_hit"]
    elif "Retribution Aura" in bases or level < learned_level("Retribution Aura"):
        out["RET"] = False      # not learned at this level
    return out, pick


# An item effect that takes a fixed amount off each hit counts before your armor and takes at most this share of the hit
# (config/facts.yaml, item.flat_reduction).
FLAT_REDUCTION_CAP = 0.5


def physical_share(armor, attacker_level):
    """Fraction passing armor. 145 unblocked normal hits on Ghamoo-ra across three logs confirm the 75% cap."""
    return 1 - min(0.75, armor / (armor + armor_constant(attacker_level)))


# Enemies almost never crit a player of any level before the maintenance of 1 December 2026 (config/facts.yaml,
# crit.enemy_below_40): 26 crits in 36,460 swings (0.07%) in Chris's logs of 7 to 29 November. He was below level 40
# in every pull before that day and above it in every later one, so his level stands in for the date here.
ENEMY_CRIT_LEVEL = 40
LOW_LEVEL_ENEMY_CRIT = 26 / 36460 * 100     # percent


def enemy_crit(defense, enemy_level, level):
    """Percent chance that an enemy's swing crits you: Classic's 5 less 0.04 per point of your defense above the
    enemy's weapon skill (5 x its level), and LOW_LEVEL_ENEMY_CRIT below
    ENEMY_CRIT_LEVEL, which means a pull before 1 December."""
    if level < ENEMY_CRIT_LEVEL:
        return LOW_LEVEL_ENEMY_CRIT
    return max(0.0, 5 - 0.04 * (defense - 5 * enemy_level))


def armor_constant(attacker_level):
    """K in armor / (armor + K): 400 + 85 x the attacker's level (5,500 at 60, 5,755 at 63).

    LOG: swings taken from attackers of levels 15 to 47 and white swings dealt at levels 39 to 48 fit it within
    1%. Above 48 nothing is logged yet; the in-game talent planner's figure against a level 63 attacker (6,294
    armor for 52.24%) gives K = 5,754, which this formula also gives (5,755)."""
    return 400 + 85 * attacker_level


def resist_mean(r, attacker_level):
    """Average share of a spell's damage resisted: 0.75 x R / (5 x attacker level), at most 75%. Classic's formula
    (register resist.mean, confidence D); level differences and binary spells (whole resists) keep the same average."""
    return min(0.75, 0.75 * max(0.0, r) / (5 * max(1, attacker_level)))
