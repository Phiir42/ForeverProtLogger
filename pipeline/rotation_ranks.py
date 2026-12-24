"""Compare spellbook ranks with level requirements and calibrate Consecration from saved tooltips."""
from collections import defaultdict
from dataclasses import replace
import re

from model import ability_formulas as af
from pipeline import fpl_items
from pipeline import fpl_sv
from model.cast_replay import GROUND

# The level of each rank a Paladin trainer teaches, for the reminder to visit one: the spells the model ranks, then the
# others you cast in a group. From the client's spell levels (wowsims/forever, sim/core/spelldata, 24 December 2026),
# which agree with Wowhead's Forever tooltips on the six checked. Left out: Turn Undead and Seal of Righteousness,
# which you don't use, and the last ranks of Holy Light, Blessing of Might and Blessing of Wisdom (level 60), which
# only a book teaches.
TRAINER_LEVELS = {
    **af.RANK_LEVELS,
    "Blessing of Might": (4, 12, 22, 32, 42, 52),
    "Blessing of Protection": (10, 24, 38),
    "Blessing of Sacrifice": (46, 54),
    "Blessing of Wisdom": (14, 24, 34, 44, 54),
    "Devotion Aura": (1, 10, 20, 30, 40, 50, 60),
    "Divine Shield": (34, 50),
    "Exorcism": (20, 28, 36, 44, 52, 60),
    "Fire Resistance Aura": (36, 48, 60),
    "Flash of Light": (20, 26, 34, 42, 50, 58),
    "Frost Resistance Aura": (32, 44, 56),
    "Hammer of Justice": (8, 24, 40, 54),
    "Hammer of Wrath": (44, 52, 60),
    "Holy Light": (1, 6, 14, 22, 30, 38, 46, 54),
    "Holy Wrath": (50, 60),
    "Lay on Hands": (10, 30, 50),
    "Seal of Light": (30, 40, 50, 60),
    "Seal of the Crusader": (6, 12, 22, 32, 42, 52),
    "Seal of Wisdom": (38, 48, 58),
    "Shadow Resistance Aura": (28, 40, 52),
}


def missing_ranks(bases, level):
    """Higher ranks to check at a trainer, using only spells with a known rank."""
    out = []
    for name, levels in TRAINER_LEVELS.items():
        saved = max((bases.get(name) or {}), default=0)
        learned = sum(1 for lv in levels if lv <= level)
        if saved and learned > saved:
            out.append(f"{name} rank {learned}")
    return sorted(out)


def trainer_check(snap, level):
    """A missing or unreadable tooltip does not establish that a rank is missing."""
    known: dict[str, set[int]] = {}
    for spell in fpl_sv.as_list((snap.get("spellbook") or {}).get("spells")):
        if isinstance(spell, dict) and spell.get("name") in TRAINER_LEVELS:
            rank = fpl_items.rank_no(spell.get("rank"))
            if rank:
                known.setdefault(spell["name"], set()).add(rank)
    return missing_ranks(known, level)


def learned_ranks(snapshot):
    """A rank's displayed damage is split into first-four and beyond-four totals."""
    rows = {}
    for spell in fpl_sv.as_list((snapshot.get("spellbook") or {}).get("spells")):
        if not isinstance(spell, dict) or spell.get("name") != GROUND:
            continue
        rank = fpl_items.rank_no(spell.get("rank"))
        mana = fpl_sv.saved_num(fpl_items.mana_cost(spell))
        text = fpl_items.spell_text(spell)
        beyond = re.search(r"doing (\d+) Holy damage over (\d+) sec", text)
        first = re.search(r"first 4 enemies.*?additional (\d+) damage over (\d+) sec", text)
        timing = [fpl_sv.saved_num(x) for x in fpl_sv.as_list(spell.get("base_cd"))]
        if rank and mana and beyond and first and beyond[2] == first[2] and len(timing) == 2:
            cooldown, gcd = timing
            if cooldown is not None and gcd is not None:
                extra = int(beyond[1])
                rows[rank] = dict(rank=rank, spell_id=spell.get("spell_id"), mana=mana, cooldown=cooldown / 1000,
                                  gcd=gcd / 1000, seconds=int(first[2]), primary=extra + int(first[1]), extra=extra)
    return rows


def _coefficient(reference, spell_power, level, samples, ticks):
    """Choose the closest within-level and within-build slope consistent with the reference tooltip."""
    candidates = []
    for (sample_level, _), by_sp in samples.items():
        rows = [(sp, next(iter(values))) for sp, values in sorted(by_sp.items()) if len(values) == 1]
        if len(rows) < 2:
            continue
        (sp0, damage0), (sp1, damage1) = rows[0], rows[-1]
        scale = (sp1 - sp0) * ticks
        slope = (damage1 - damage0) / scale
        projected = damage0 + (spell_power - sp0) * ticks * slope
        if slope >= 0 and abs(projected - reference) <= 1:
            bracket = max(0, slope - 1 / scale), slope + 1 / scale
            candidates.append((abs(level - sample_level), sp0 > spell_power or spell_power > sp1, sp0 - sp1,
                               dict(level=sample_level, spell_power=[sp0, sp1], primary_totals=[damage0, damage1],
                                    per_tick=slope, rounding_range=list(bracket))))
    return min(candidates, key=lambda row: row[:3])[-1] if candidates else None


def consecration_ranks(snapshot, rules, *, history=(), spell_power=None, coefficient_scale=1.0):
    """Return lower-rank Actions and saved-tooltip evidence for each compared rank.

    Transfer each rank's primary and extra damage ratios onto the encounter's
    calibrated maximum rank. Use within-level and within-build observations for
    each rank's first-four coefficient. An older level's slope can transfer only
    if it reproduces the reference tooltip at the current character's spell power.
    The reference remains the current tooltip even when scaling its coefficient.
    """
    learned = learned_ranks(snapshot)
    base = rules.actions.get(GROUND)
    saved_sp, level = fpl_sv.holy_sp(snapshot), fpl_sv.level_of(snapshot)
    if (not learned or base is None or saved_sp is None or level is None
        or rules.consecration_primary_threat_per_tick is None):
        return {}, {}
    sp = saved_sp if spell_power is None else spell_power
    ticks = rules.consecration_ticks
    maximum = max(learned)
    points = _rank_points(history, learned)

    evidence: dict[str, dict] = {}
    estimates = {}
    for rank, row in sorted(learned.items(), reverse=True):
        name = GROUND if rank == maximum else f"{GROUND} (Rank {rank})"
        coeff = _coefficient(row["primary"], saved_sp, level, points[rank], ticks)
        evidence[name] = dict(row, tooltip_level=level, tooltip_spell_power=saved_sp, coefficient=coeff,
                              damage_source="saved tooltip ratio to calibrated highest rank")
    # A rank without its own slope (a new level or a rank just trained) borrows the slope of the nearest rank
    # that has one, or keeps its tooltip damage when no rank has one, so its casts still replay.
    fitted = {n: row["coefficient"]["per_tick"] for n, row in evidence.items() if row["coefficient"]}
    for name, row in evidence.items():
        slope = fitted.get(name)
        if slope is None and sp != saved_sp:
            donor = min(fitted, key=lambda n: abs(evidence[n]["rank"] - row["rank"]), default=None)
            slope = fitted[donor] if donor else 0
            row["damage_source"] += (f"; spell power slope borrowed from {donor}" if donor
                                     else "; no spell power slope, tooltip damage at the saved spell power")
        estimates[name] = row["primary"] + (slope or 0) * coefficient_scale * (sp - saved_sp) * ticks

    actions = {}
    for name, row in evidence.items():
        if name != GROUND:
            action = _lower_rank(rules, base, row, evidence[GROUND], (estimates.get(GROUND), estimates.get(name)),
                                 coefficient_scale)
            if action is not None:
                actions[name] = action
    return actions, evidence


def _rank_points(history, learned):
    """{rank: {(level, talent key): {spell power: primary tooltip damages}}} from the snapshots in history whose rank
    has the same spell ID and duration as the learned one."""
    points: defaultdict[int, defaultdict[tuple, defaultdict[float, set[float]]]]
    points = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))
    for sample in history:
        observed_sp, observed_level = fpl_sv.holy_sp(sample), fpl_sv.level_of(sample)
        if observed_sp is None or observed_level is None:
            continue
        key = observed_level, fpl_sv.talent_key(sample)
        for rank, row in learned_ranks(sample).items():
            expected = learned.get(rank)
            if expected and row["spell_id"] == expected["spell_id"] and row["seconds"] == expected["seconds"]:
                points[rank][key][observed_sp].add(row["primary"])
    return points


def _lower_rank(rules, base, row, top, totals, coefficient_scale):
    """The Action of a lower Consecration rank, its threat scaled from the highest rank's by the damage ratios, or
    None (with row["reason"]) when its damage, cooldown, global cooldown or duration isn't comparable."""
    top_total, current_total = totals
    ticks = rules.consecration_ticks
    if (top_total is None or top_total <= 0 or current_total is None or current_total <= 0
            or row["cooldown"] != base.cooldown or row["gcd"] != base.gcd_seconds(rules.gcd)
            or row["seconds"] != ticks * rules.consecration_tick_interval):
        row["reason"] = "No comparable damage, cooldown, global cooldown or duration for this rank"
        return None
    row["primary_ratio"] = current_total / top_total
    row["extra_ratio"] = row["extra"] / top["extra"] if top["extra"] else 0
    top_coeff = (top["coefficient"] or {}).get("per_tick")
    coeff = (row["coefficient"] or {}).get("per_tick")
    row["crusader_ratio"] = coeff / top_coeff * coefficient_scale if coeff is not None and top_coeff else 0
    if coeff is None:
        row["crusader_note"] = "No independent rank coefficient fit. Crusader bonus omitted."
    return replace(base, cost=row["mana"], gcd=row["gcd"], family=GROUND,
                   ground_primary_threat_per_tick=rules.consecration_primary_threat_per_tick * row["primary_ratio"],
                   ground_extra_threat_per_tick=rules.consecration_extra_threat_per_tick * row["extra_ratio"],
                   ground_crusader_threat_per_tick=rules.consecration_crusader_threat_per_tick
                   * row["crusader_ratio"])
