"""Ability damage and hit chances from game formulas, for the gear model and the rotation simulator.

The model's per-hit values (SOF_BASE, JOF_BASE, HSTRIKE_BASE, CONS_TICK, HSHIELD_DMG and the miss, dodge, parry
and glancing rates) were averages of logged hits. This module derives them instead, so that any level, gear and
enemy level has a result:

- Rank base damage. A Forever tooltip shows the rank's damage with the character's spell power already added.
  The base is the tooltip value less the spell power coefficient times the spell power it was read at.
- Spell power coefficients. The slope of each tooltip between two spell power readings at one level
  (fpl_export.py measures it; DEFAULT_COEFFICIENTS holds the 9 December values). Seal of Fury, its Judgement,
  Consecration and Holy Shield keep the full coefficient on every rank (tooltips at 99 and 147 spell power).
- Weapon damage, armor and crits stay in forever_prot_weights_model.py, which already computes them from the
  character sheet and the Classic armor formula.
- Hit table. Classic formulas on the skill difference (5 per level), with Forever's single hit stat taking off
  melee and spell misses alike. ASSUMED_RULES lists what the December logs do not settle. Above your level the
  table is unchecked.
- Three terms no tooltip shows are fitted to the logs (LOG_CALIBRATION): Holy Strike's extra spell power
  scaling, Retribution Aura's spell power scaling and Judgement's lower crit chance.
- Righteous Fury. Holy threat multiplies: 1.8 for all threat times 1.9 for Holy (measured, 1.92x physical).

Otherwise the combat logs only check these values: see scripts/rotation_theory.py --check.
"""
import re

# Spell power coefficients: tooltip slopes within levels 47 and 48 (fpl_export.py, 9 Dec 2026, +/- 0.004-0.005).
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
LEARNED_LEVELS = {"Judgement": 4, "Seal of the Crusader": 6, "Swift Judgement": 25, "Holy Shield": 30, "Shieldsworn": 40}


def learned_level(name):
    """The earliest level a character can have this ability, or 1 when unknown."""
    if name in LEARNED_LEVELS:
        return LEARNED_LEVELS[name]
    levels = RANK_LEVELS.get(name)
    return levels[0] if levels else 1


# Fitted to the logs because no formula explains them yet.
LOG_CALIBRATION = dict(
    # Holy Strike's Holy part rises 0.054 +/- 0.004 per spell power more than its tooltip slope (0.1875) shows:
    # 83 non-crit hits in the logs of 8-9 Dec (Zul'Farrak at 67 and 83 spell power, Wailing Caverns and Badlands at
    # 147; 3 outliers 34-49 below left out). A constant instead fits worse (rms 4.39 against 4.32); so do attack
    # power (normalized weapon speed) and a multiplier on the whole hit.
    C_HSTRIKE_EXTRA=0.054,
    # Judgement crits 6.6 +/- 1.4 percentage points below the sheet's crit plus the level term: Wailing Caverns
    # 26.2% (n 84, sheet 20.8 with Rallying Cry), Zul'Farrak 4.8% (n 84, sheet 10.8), Krol'dok 4.9% (n 155, sheet 11.5).
    JUDGE_CRIT_OFFSET=-6.6,
    # Retribution Aura's tooltip shows its damage without spell power (16 at 67, 83 and 147), but its hits rise
    # with it: 0.0577 +/- 0.0022 per spell power in Zul'Farrak (609 hits, 16.2 at 0) and 0.054 +/- 0.001 on 5 Dec
    # (1,515 hits). The tooltip's number is the base.
    C_RET_EXTRA=0.056,
)

ASSUMED_RULES = {
    "melee miss": "5% at equal level, 0.04% per skill point below, 0.1% per point above up to 10, then 0.4%; less hit",
    "dodge, parry": "the same base as the miss chance; hit does not reduce them",
    "glancing": "10% + 2% per skill point of the gap, so 0 on any mob below your level",
    "crit against lower mobs": "+0.04% per skill point the mob is below you (Judgement; the model keeps the sheet's "
                               "crit for the other abilities)",
    "Judgement miss": "the melee miss chance less hit (a ranged attack since 11 Nov; 0 in both 9 Dec logs, 5.2% "
                      "in the 6 Dec Krol'dok log)",
    "spell miss": "4% at equal level, 1% less per level below, 5%/6%/17% at +1/+2/+3; less hit; no 1% floor",
    "mob armor": "when only the mob level is known: 50.4 x level - 217, the line through the logs' medians "
                 "(791 at level 20, 1849 at level 41)",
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
    return max(0.0, 50.4 * mob_level - 217)


def hit_table(level, mob_level, hit, crit=None):
    """The model's miss, avoidance and glancing entries for one enemy level (percentages), and Judgement's crit
    chance when the sheet's crit is given."""
    gap = 5 * (mob_level - level)
    base = melee_base_miss(gap)
    spell = max(0.0, spell_base_miss(mob_level - level) - hit)
    glance = max(0.0, 10.0 + 2 * gap)
    out = dict(OWN_MISS=max(0.0, base - hit), MOB_DODGE=base, MOB_PARRY=base, GLANCE=glance / 100,
               JUDGE_MISS=max(0.0, base - hit), CONS_MISS=spell, HSH_MISS=spell, RET_MISS=spell)
    if crit is not None:
        out["JUDGE_CRIT"] = max(0.0, crit - 0.04 * gap + LOG_CALIBRATION["JUDGE_CRIT_OFFSET"])
    return out


def _mean(a, b):
    return (int(a) + int(b)) / 2


def parse_rank(name, tooltip):
    """Damage numbers of one rank's tooltip, as shown (spell power included)."""
    t = " ".join((tooltip or "").split())
    if name == "Seal of Fury":
        hit = re.search(r"(?:deal|inflict) an additional (\d+) Holy damage", t)
        judge = re.search(r"inflicts (\d+) to (\d+) Holy damage", t)
        return dict(per_hit=int(hit[1]), judgement=_mean(*judge.groups())) if hit and judge else None
    if name == "Holy Strike":
        m = re.search(r"causes (\d+)% weapon damage plus an additional (\d+) to (\d+)", t)
        return dict(weapon=int(m[1]) / 100, holy=_mean(m[2], m[3])) if m else None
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


def rank_bases(spells, tooltip_sp, coefficients=None):
    """Base damage of every rank at 0 spell power.

    spells: dicts with name, rank (int), tooltip, mana_cost and spell_id, one per learned rank.
    tooltip_sp: the Holy spell power the tooltips were read at.
    Returns {name: {rank: dict(...)}}; Consecration's 'tick' is the first-four tick, 'extra_tick' the tick on
    enemies beyond four (it does not scale with spell power).
    """
    c = {**DEFAULT_COEFFICIENTS, **(coefficients or {})}
    out = {}
    for s in spells:
        name, shown = s["name"], parse_rank(s["name"], s.get("tooltip"))
        if not shown:
            continue
        row = dict(rank=s["rank"], spell_id=s.get("spell_id"), mana=s.get("mana_cost"))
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


def assumptions(bases, level, mob_level, hit, coefficients=None, crit=None):
    """ASSUMPTIONS entries derived from formulas, as {key: value}.

    Rank bases come from the highest rank usable at this level. Righteous Fury multiplies.
    """
    c = {**DEFAULT_COEFFICIENTS, **(coefficients or {})}
    out = dict(c, RF="mult", **hit_table(level, mob_level, hit, crit))
    out["C_HSTRIKE"] = c["C_HSTRIKE"] + LOG_CALIBRATION["C_HSTRIKE_EXTRA"]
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
    return out, pick
