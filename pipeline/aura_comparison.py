"""Paladin auras compared on the same recorded pulls and the same random rolls, with what each does for the group
(live_encounters.aura_check, boss_auras).

The simulator plays only you, and holds the abilities enemies hit you with at their recorded size. Three effects on
the others are added from measurements, and one on you:
  Devotion's armor on the others  each grouped pull credits Devotion with the damage its armor would have kept off
                                  them (ON_OTHERS, ARMOR), at the healer's price for your own damage (TAKEN_RATE)
  Retribution's answers for them  the log credits them to the member who was hit, so the recorded party damage holds
                                  them: an aura other than Retribution plays that damage without them (ANSWERED)
  loose enemies                   while a member out-threatens you the simulator still lets the enemy hit you, and the
                                  survival cost also charges its hits on the group. The aura comparison charges only
                                  what the member takes beyond what you would have taken (MOVED)
  physical abilities on you       Devotion's armor is credited with its share of a measured amount a pull (ON_YOU). The
                                  recorded hits can't be scaled one by one: the history adds up what lands at the same
                                  moment, and armor stops neither bleeds nor magic
Deaths of other members, and any other aura's effect on them, are not modeled.
"""
import math
import re
from dataclasses import replace
from pathlib import Path
from statistics import fmean

from model.ability_formulas import physical_share, usable_rank
from pipeline import lua_data
from pipeline import rotation_cumulative as history
from pipeline.survival_cost import TAKEN_RATE, group_scale, roll_se, survival

# Paired trials per pull in one block, and the most a comparison near its boundary reaches: build time judgements.
# Each round doubles the trials, so a comparison looks at its error at most five times.
BLOCK_RUNS = 4
MAX_RUNS = 64
# A comparison stops once the difference is this many paired standard errors from the boundary, the tie rule's own
# number (safe_rows).
CLEAR = 2
# Fewest degrees of freedom (pulls x (runs - 1)) behind an error that may stop the comparison. A judgement: at 30 the
# 95% point of Student's t is 2.04, so CLEAR errors mean what they do in a large sample. One pull at 4 runs has 3
# degrees and needs 3.18 errors.
MIN_FREEDOM = 30

# LOG: 356 grouped pulls in 7 dungeon runs, 5 to 19 December 2026 (docs/parser-validation.md, "What an aura does for
# the rest of the group"; facts aura.on_others, aura.on_you, aura.answered and loose.moved). The values are those of the pulls
# since 14 December, the nearest to the current level, where the others take fewer hits than in the runs before.
#
# Physical damage the others take in a grouped pull before their armor, in melee hits of the pull's mean enemy:
# (players, pets, standard error of Devotion's saving as a share of it). The error is the larger of the spread between
# runs and the distance to the mean of all 356 pulls.
ON_OTHERS = {"1": (.45, .21, .25), "2-4": (2.87, .72, .15), "5+": (8.58, 1.85, .57), "boss": (3.42, .95, .32)}
# Their median armor without Devotion Aura (players, pets).
ARMOR = (1444, 4451)
# Your part of the same measurement, spell by spell from the log's school: direct physical abilities before armor, in
# melee hits of the pull's mean enemy, and the standard error of Devotion's saving as a share of it. These halved
# or more since 14 December, so the errors are large.
ON_YOU = {"1": (.03, 2.9), "2-4": (1.32, 1.1), "5+": (3.13, 1.4), "boss": (1.10, .55)}
# Retribution Aura's damage credited to the others as a share of their remaining damage.
ANSWERED = {"1": .0011, "2-4": .0022, "5+": .0050, "boss": .0040}
# A swing at another member takes PER_SWING of the enemy's hit before armor from them, misses and avoided swings
# included; MOVED is what a swing at you takes, as a share of that.
PER_SWING = .58
MOVED = .36


RETRIBUTION, DEVOTION = "Retribution Aura", "Devotion Aura"


def devotion_armor(ch):
    """Devotion Aura's armor from the learned rank's tooltip, or None."""
    match = re.search(r"Gives (\d+) additional armor", ((ch.spells or {}).get(DEVOTION) or {}).get("tooltip") or "")
    return int(match[1]) if match else None


def worn_devotion(ch, base):
    """Armor to remove before comparing auras, or None if the comparison lacks evidence."""
    if base.values.get("RET"):
        return 0
    if not usable_rank(RETRIBUTION, ch.bases.get(RETRIBUTION, {}), ch.char["LEVEL"]):
        return None
    # The export keeps our aura on the sheet. Its rank may be lower than the spellbook's.
    for buff in (ch.data.get("buffs") or {}).get("kept") or ():
        if buff.get("mine") and buff.get("name") == DEVOTION:
            amount = (buff.get("effects") or {}).get("armor")
            if amount and 0 < amount <= base.char["ARMOR"]:
                return amount
    return None


def pull_kind(enc):
    """The row of ON_OTHERS and ANSWERED for a pull."""
    if any(m.boss for m in enc.mobs):
        return "boss"
    return "1" if len(enc.mobs) == 1 else "2-4" if len(enc.mobs) <= 4 else "5+"


def grouped(enc):
    """Whether anyone else damaged an enemy in the recorded pull."""
    return any(m.party and m.party.totals and m.party.totals[-1] > 0 for m in enc.mobs)


def saved_on_others(enc, armor):
    """Damage that `armor` more on every other member would have kept off them in this pull."""
    if not armor or not grouped(enc):
        return 0.
    level = fmean(m.level for m in enc.mobs)
    hits = ON_OTHERS[pull_kind(enc)]
    return fmean(m.swing for m in enc.mobs) * sum(
        n * (physical_share(own, level) - physical_share(own + armor, level)) for n, own in zip(hits, ARMOR))


def saved_on_you(enc, own, armor):
    """Damage that `armor` more than `own` would have kept off you from physical abilities in this pull."""
    if not armor:
        return 0.
    level = fmean(m.level for m in enc.mobs)
    return (fmean(m.swing for m in enc.mobs) * ON_YOU[pull_kind(enc)][0]
            * (physical_share(own, level) - physical_share(own + armor, level)))


def _party(curve, factor):
    return curve and replace(curve, totals=tuple(x * factor for x in curve.totals), tail_dps=curve.tail_dps * factor)


def lived(enc, own, armor, ret):
    """The pull as the group lives it under one aura: `armor` is what the aura adds to everyone, ret whether it is
    Retribution and `own` your armor without an aura."""
    factor = 1. if ret else 1 / (1 + ANSWERED[pull_kind(enc)])
    return replace(enc, mobs=tuple(replace(m, party=_party(m.party, factor)) for m in enc.mobs), loose_net=1 - MOVED,
                   aura_saved=saved_on_others(enc, armor) + saved_on_you(enc, own, armor))


def arm(cases, worn, armor, ret, swap=None):
    """The cases with a worn Devotion Aura's armor (worn) taken off and one aura on: `armor` added, Retribution on or
    off. swap = (armor, ret) opens the pull on that aura instead and changes to this one at the first global cooldown
    (Setup.aura_swap). The effects outside the simulator are then this aura's from the start of the pull."""
    first, on = swap or (armor, ret)
    change = dict(aura_swap=(0.0, ret, armor - first)) if swap else {}
    out = []
    for w, (sheet, enc, start) in cases:
        own = sheet.char["ARMOR"] - worn
        out.append((w, (replace(sheet, values=dict(sheet.values, RET=on), char=dict(sheet.char, ARMOR=own + first),
                                **change), lived(enc, own, armor, ret), start)))
    return out


def uncertainty(cases, armor, ret, row, reference):
    """The standard error of an arm's lead over the Retribution arm from the measured effects on the group, which more
    trials cannot reduce. Its parts, taken as independent:
      the spread of ON_OTHERS and of ON_YOU between dungeon runs
      ANSWERED, uncertain by all of itself because the logs do not always say which aura was up. Losing that share of
        the group's damage lengthens a pull by at most the same share, and its cost with it
      loose enemies, half the way from the charge scaled to the logs (GROUP_SCALE) to the full PER_SWING"""
    if ret or row.get("survival") is None:
        return 0.
    total = math.fsum(w for w, _ in cases)

    def mean(f):
        return math.fsum(w * f(sheet, enc) for w, (sheet, enc, _) in cases) / total
    hp = cases[0][1][0].char["HP"]
    others = mean(lambda s, e: saved_on_others(e, armor) * ON_OTHERS[pull_kind(e)][2]) * TAKEN_RATE / hp
    yours = mean(lambda s, e: saved_on_you(e, s.char["ARMOR"] - armor, armor) * ON_YOU[pull_kind(e)][1]
                 ) * TAKEN_RATE / hp
    answered = mean(lambda s, e: ANSWERED[pull_kind(e)] * grouped(e)) * row["survival"]
    full = mean(lambda s, e: PER_SWING / group_scale(e))
    loose = (abs(row["group_taken"] - reference["group_taken"]) * abs(full - 1) / 2 * (1 - MOVED) * TAKEN_RATE / hp)
    return math.hypot(others, yours, answered, loose)


def settled(rows):
    """Whether more trials are unlikely to change which rows tie for the best survival: every other row's survival
    cost is CLEAR paired standard errors away from the tie boundary (safe_rows). The boundary is TAKEN_TOLERANCE of
    the best cost or two standard errors of the measured effects, whichever is larger; rolls only blur it."""
    if any(r.get("survival") is None or not r.get("paired_costs") for r in rows):
        return True
    if sum(len(costs) - 1 for _, costs in rows[0]["paired_costs"]) < MIN_FREEDOM:
        return False
    best = min(rows, key=survival)
    for r in rows:
        if r is best:
            continue
        effects = math.hypot(r.get("effect_se", 0.), best.get("effect_se", 0.))
        boundary = max(history.TAKEN_TOLERANCE * best["survival"], 2 * effects)
        if abs(r["survival"] - best["survival"] - boundary) <= CLEAR * roll_se(r, best):
            return False
    return True


def play(arms, measure, pool, finish):
    """(rows, blocks): each arm's cases played in blocks of BLOCK_RUNS by measure(cases, block index) until settled or
    MAX_RUNS, the same rolls for every arm. pool joins an arm's blocks and finish adds effect_se to the joined rows.
    The number of trials follows from the inputs alone, so two PCs make the same ones."""
    blocks: list[list[dict]] = []
    while True:
        for k in range(len(blocks), max(1, 2 * len(blocks))):
            blocks.append([measure(cases, k) for cases in arms])
        rows = [pool([b[i] for b in blocks]) for i in range(len(arms))]
        finish(rows)
        if len(blocks) * BLOCK_RUNS >= MAX_RUNS or settled(rows):
            return rows, blocks


def compared(arms, effects, seed, pool, measure):
    """play for arms on the same pulls, whose blocks take successive random streams from seed. effects holds each
    arm's (armor, ret); one of them is Retribution. measure(cases, runs, seed) returns a row with paired costs."""
    stride = len(arms[0]) * BLOCK_RUNS
    base = next(i for i, (_, ret) in enumerate(effects) if ret)

    def finish(rows):
        for cases, (armor, ret), row in zip(arms, effects, rows, strict=True):
            row["effect_se"] = uncertainty(cases, armor, ret, row, rows[base])
    return play(arms, lambda cases, k: measure(cases, BLOCK_RUNS, seed + k * stride), pool, finish)


def margin(devotion, armor, rows):
    """How sure Devotion's lead is, or {} without survival costs. lead is its survival cost below Retribution's as a
    share of it, lead_se and lead_effect_se the standard errors from the rolls and from the measured effects on the
    group, lead_alone the lead without its armor on the others, and saved the damage that armor keeps off them."""
    ret, dev = rows
    cost = ret.get("survival")
    if not cost or dev.get("survival") is None:
        return {}
    saved = sum(w * saved_on_others(enc, armor) for w, (_, enc, _) in devotion) / sum(w for w, _ in devotion)
    credit = TAKEN_RATE * saved / devotion[0][1][0].char["HP"]
    return dict(lead=1 - dev["survival"] / cost, lead_se=roll_se(ret, dev) / cost,
                lead_effect_se=dev["effect_se"] / cost, lead_alone=1 - (dev["survival"] + credit) / cost, saved=saved)


def keep_installed(cumulative, path):
    """Change a band's pick back to the aura of the RotationData.lua the game has (path) unless the comparison is sure
    of the change: the other aura wins past the tie rules, and the trials put it clearly on that side of them. Every
    save rebuilds the table, and near a boundary new pulls alone would otherwise swap the advice back and forth. Each
    pull size keeps its own aura."""
    try:
        profiles = lua_data.read_table(Path(path), "FPLRotationData").get("profiles")
    except (AttributeError, OSError, ValueError):
        return
    shown = {p.get("label"): p.get("aura") for p in profiles or () if isinstance(p, dict)}
    for band, row in cumulative["bands"].items():
        check = (row.get("event") or {}).get("aura")
        if check and shown.get(band) in (RETRIBUTION, DEVOTION) and shown[band] != check["pick"] and not check["sure"]:
            # The change in combat was measured for the other pick, and a tie never pays for a global cooldown.
            check.update(pick=shown[band], kept=True, swapped=None, swap_seconds=None)
