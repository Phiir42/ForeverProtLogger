"""Best Protection Paladin priority for a made-up fight, with every ability's threat from game formulas.

rotation_report.py replays recorded pulls. This script needs no recording: it takes the character, spellbook and
talents from an fpl_export.py file, sets the enemies (level, count, armor, swing size and speed) and the pull
length, and searches the same priorities and timed sequences with rotation_search.py. Per-cast threat comes from
model/ability_formulas.py (rank tooltips, spell power coefficients, weapon damage, hit table, armor, crits and a
multiplying Righteous Fury), not from the logs' averages.

  rotation_theory.py --inputs EXPORT [--mob-level 20] [--mobs 1 2 3 5] [--length 30] [--report FILE]
  rotation_theory.py --check EXPORT [EXPORT ...]   compare the formula values with each export's log values
"""
import argparse
import re
from collections import Counter
from copy import copy
from itertools import permutations, product
from dataclasses import replace
from math import prod
from pathlib import Path
from types import SimpleNamespace

import _paths  # noqa: F401  (model/ on the import path)
import fpl_build
import fpl_common
import fpl_items
import fpl_sv
import model_modes
import procs
from generated import write_atomic
import recordings
import rotation_observations as observations
from rotation_calibration import calibrate, crusader_bonus
from pull_rules import CRUSADER, FURY, GROUND, HAMMER, JUDGE, SHIELD, STRIKE, SWIFT
from rotation_search import Action, DEFAULT_GCD, RotationRules, optimize, run_priority

import ability_formulas as af
from rotation_ranks import missing_ranks as missing_ranks, trainer_check
import wisdom_calibration
from rotation_search import WISDOM

FORMULA_KEYS = ("SOF_BASE", "JOF_BASE", "HSTRIKE_BASE", "CONS_TICK", "HSHIELD_DMG", "OWN_MISS", "MOB_DODGE",
                "MOB_PARRY", "GLANCE", "JUDGE_MISS", "JUDGE_CRIT", "CONS_MISS", "HSH_MISS")
PER_HIT = dict(SOF_BASE="C_SOF", JOF_BASE="C_JOF", HSTRIKE_BASE="C_HSTRIKE", CONS_TICK="C_CONS",
               HSHIELD_DMG="C_HSHIELD")
HIT_NAMES = dict(SOF_BASE="Seal of Fury hit", JOF_BASE="Judgement of Fury", HSTRIKE_BASE="Holy Strike's Holy part",
                 CONS_TICK="Consecration tick", HSHIELD_DMG="Holy Shield block")
FIGHT_KEYS = ("MOB_LVL", "N_MOBS", "MOB_ARMOR", "MOB_SPEED", "MOB_RAW_HIT", "PHYS_SHARE")


def all_ranks(snap):
    """Every learned rank of the modeled spells, as ability_formulas.rank_bases expects them."""
    out = []
    for s in fpl_sv.as_list((snap.get("spellbook") or {}).get("spells")):
        if isinstance(s, dict) and s.get("name") in (*af.RANK_LEVELS, "Retribution Aura"):
            out.append(dict(name=s["name"], rank=fpl_items.rank_no(s.get("rank")) or 1, spell_id=s.get("spell_id"),
                            mana_cost=fpl_items.mana_cost(s), tooltip=fpl_items.spell_text(s),
                            **({"tooltip_sp": s["tooltip_sp"]} if s.get("tooltip_sp") is not None else {})))
    return out


def coefficients(data):
    """The export's tooltip slopes where it has them, else ability_formulas' defaults."""
    out = {}
    for key in af.DEFAULT_COEFFICIENTS:
        entry = data["ASSUMPTIONS"].get(key) or {}
        if entry.get("source") == "tooltip" and entry.get("value") is not None:
            out[key] = entry["value"]
    return out


def with_formulas(data, snap, char, mob_level):
    """The export with its ability values (ASSUMPTIONS) taken from ability_formulas for this enemy level."""
    coeffs = coefficients(data)
    bases = af.rank_bases(all_ranks(snap), fpl_sv.holy_sp(snap), coeffs)
    values, _ = af.assumptions(bases, char["LEVEL"], mob_level, char["HIT"], coeffs, char["CRIT"], char.get("EXP") or 0.0)
    formula = {k: dict(value=v, source="formula") for k, v in values.items()}
    return {**data, "ASSUMPTIONS": {**data["ASSUMPTIONS"], **formula}}


def sheet_haste(data, which):
    """Attack speed multiplier already included in the selected sheet's UnitAttackSpeed."""
    buffs = data.get("buffs") or {}
    groups = ("kept", "removed") if which == "recorded" else ("kept",)
    return prod(1 + (b.get("effects") or {}).get("haste_pct", 0) / 100
                for group in groups for b in buffs.get(group) or [])


def typical_haste(data):
    """Use the most frequent known pull-start multiplier for both columns of --check."""
    counts = Counter(p["haste"] for p in data.get("per_pull") or [] if not p.get("skip") and p.get("haste"))
    return counts.most_common(1)[0][0] if counts else 1


class Character:
    """The export's character and spellbook, ready for formula-based calibration."""

    def __init__(self, data, db, consts, which="buff_independent", overrides=None):
        self.data, self.which = data, which
        self.snap, self.records, _ = recordings.saved_character(data, db, consts)
        self.spells = observations.spell_rules(self.snap)
        # config const_dps marks the racial's damage as the character's own.
        self.grave = (consts.get("const_dps") or {}).get("Touch of the Grave") == "self"
        self.proc_rows = wisdom_calibration.load(consts["character"]["guid"]).get("history", [])
        self.weapon = next((r for r in data.get("items", {}).get("equipped", []) if r["slot"] == 16), {})
        self.model = fpl_build.load_model()
        self.coefficients = coefficients(data)
        self.bases = af.rank_bases(all_ranks(self.snap), fpl_sv.holy_sp(self.snap), self.coefficients)
        state = model_modes.merged(self.model, data, which)[0]
        self.export_level = state["CHAR"]["LEVEL"]
        overrides = dict(overrides or {})
        self.fight = dict(state["FIGHT"], **{k: overrides.pop(k) for k in FIGHT_KEYS if k in overrides})
        char = dict(state["CHAR"])
        if "AP" in overrides and not {"W_MIN", "W_MAX"} & overrides.keys():
            # The model adds attack power to the weapon's damage only as a change from the sheet's (14 AP per
            # point of DPS), so a different AP moves the weapon damage here.
            speed = ((self.weapon.get("weapon") or {}).get("speed") or char.get("W_SPEED")
                     or char["SPEED"] * sheet_haste(data, which))
            shift = (overrides["AP"] - char["AP"]) / 14 * speed
            char.update(W_MIN=char["W_MIN"] + shift, W_MAX=char["W_MAX"] + shift)
        self.char = {**char, **overrides}

    def formula_data(self, fight):
        """A copy of the export whose ability values come from ability_formulas, for this enemy level."""
        chars = dict(self.data["CHAR"])
        chars["buff_independent"] = {k: dict(value=v, source="formula") for k, v in self.char.items()}
        return with_formulas({**self.data, "CHAR": chars}, self.snap, self.char, fight["MOB_LVL"])

    def log_data(self):
        """The export's own log values, with the same multiplying Righteous Fury, for comparison."""
        chars = dict(self.data["CHAR"])
        chars["buff_independent"] = {k: dict(value=v, source="log") for k, v in self.char.items()}
        assumptions = dict(self.data["ASSUMPTIONS"], RF=dict(value="mult", source="formula"))
        return {**self.data, "CHAR": chars, "ASSUMPTIONS": assumptions}


def rules_for(ch, data, fight, *, haste=None):
    """Use sheet timing unless a pull-start multiplier replaces the sheet's haste."""
    spells = ch.spells
    current = sheet_haste(data, getattr(ch, "which", "buff_independent"))
    if haste is None:
        haste = current
    relative = haste / current
    if relative != 1:
        # The export measures melee uptime against hasted swing intervals. Scale regular
        # swings before calibration so Reckoning and weapon damage per hit stay independent.
        active = fight.get("MELEE_ACTIVE")
        if active is None:
            active = model_modes.merged(ch.model, data, "buff_independent")[0]["ASSUMPTIONS"]["MELEE_ACTIVE"]
        fight = dict(fight, MELEE_ACTIVE=active * relative)
    fields, direct, evidence = calibrate(ch.model, data, fight, spells)
    shield = spells.get(SHIELD) or {}
    fields.update(shield_duration=shield.get("duration") or 10, shield_charges=shield.get("charges") or 4,
                  crusader_debuff_duration=(spells.get(CRUSADER) or {}).get("judgement_duration") or 40,
                  shield_mana_per_second=evidence["extra_refund_per_active_second"],
                  locked_melee_threat_per_second=evidence["white_threat_per_second"])
    single = fight["N_MOBS"] == 1
    rules = ranked_rules(ch, data, single and evidence["crusader_power"], direct, fields, relative)
    if single and WISDOM in spells and ch.char["LEVEL"] >= getattr(ch, "export_level", ch.char["LEVEL"]):
        if current != 1 and not (ch.weapon.get("weapon") or {}).get("speed"):
            # Reverse the recorded sheet multiplier before estimating procs per swing.
            ch = copy(ch)
            ch.weapon = dict(ch.weapon, weapon={"speed": ch.char["SPEED"] * current})
        rules = with_wisdom(ch, rules, evidence)
    if haste != 1:
        rules = replace(rules, actions=pull_actions(rules.actions, haste))
    return rules, evidence


def ranked_rules(ch, data, crusader, direct, fields, relative):
    """Rank costs and base cooldowns are common to the rate and event models."""
    actions = {}
    for name in (JUDGE, SWIFT, FURY, STRIKE, SHIELD, GROUND, CRUSADER):
        rule = ch.spells.get(name)
        if not rule or name == CRUSADER and not crusader:
            continue
        threat, bonus = direct.get(name, (0, 0))
        cost, cooldown, gcd = rule.get("mana_cost"), rule.get("cooldown"), rule.get("gcd")
        if cooldown is None and gcd is None:
            # A slimmed spellbook entry keeps no cooldowns, and its cost reads as 0: the model's values instead.
            cost = cost or fallback(name, data, 0)     # 0 stays 0 for Swift Judgement
            cooldown = fallback(name, data, 1)
        elif cost is None or cooldown is None:
            cost = fallback(name, data, 0) if cost is None else cost
            cooldown = fallback(name, data, 1) if cooldown is None else cooldown
        if gcd is None or gcd is True:
            # Haste applies to eligible spells with a base GCD of 1.5 seconds.
            gcd = 0 if name in (JUDGE, SWIFT) else 1.5
        actions[name] = Action(cost=cost, cooldown=cooldown,
                               gcd=gcd or False, threat=threat, crusader_threat=bonus,
                               requires_target=name in (JUDGE, SWIFT, STRIKE),
                               seal=name if name.startswith("Seal of ") else None)
    rules = RotationRules(actions=actions, melee_swing_seconds=ch.char["SPEED"] / relative, **fields)
    return add_ground_ranks(ch, at_level(ch, rules), data)


def event_actions(ch, data, fight):
    """The event simulator rolls its own hits, blocks and Wisdom returns."""
    power = crusader_bonus(ch.spells)
    single = fight["N_MOBS"] == 1
    fields = dict(max_mana=ch.char["MANA"], consecration_primary_threat_per_tick=0)
    actions = ranked_rules(ch, data, single and power, {}, fields, 1).actions
    if single and WISDOM in ch.spells and ch.char["LEVEL"] >= getattr(ch, "export_level", ch.char["LEVEL"]):
        action = wisdom_action(ch.spells[WISDOM])
        if action:
            actions[WISDOM] = action
    haste = sheet_haste(data, getattr(ch, "which", "buff_independent"))
    return (pull_actions(actions, haste) if haste != 1 else actions), power


# Where the export's (or the model's) ASSUMPTIONS hold an ability's cost and cooldown, for a spellbook entry without
# them. Holy Shield's 10 s cooldown is the tooltip's on every rank; seals have none.
FALLBACK_KEYS = {JUDGE: ("COST_J", "JUDGE_CD_TRUE"), SWIFT: (0, "SWIFT_CD"),    # Swift Judgement is free
                 STRIKE: ("COST_HSTRIKE", "HSTRIKE_CD_TRUE"), SHIELD: ("COST_HSHIELD", 10),
                 GROUND: ("COST_CONS", "CONS_CD"), FURY: ("COST_SEAL", 0), CRUSADER: ("COST_SEAL", 0)}


def fallback(name, data, which):
    """An ability's mana cost (which=0) or cooldown (which=1) from the export's ASSUMPTIONS, else the model's, for a
    spellbook entry that has none."""
    keys = FALLBACK_KEYS.get(name)
    if keys is None:
        raise ValueError(f"{name} has no {('mana cost', 'cooldown')[which]} in the spellbook and no fallback")
    key = keys[which]
    if not isinstance(key, str):
        return key
    entry = data["ASSUMPTIONS"].get(key)
    value = entry.get("value") if isinstance(entry, dict) else entry
    return value if value is not None else fpl_build.load_model().ASSUMPTIONS[key]


def at_level(ch, rules):
    """The rules with what a character of ch's level has: abilities it can't have yet removed, and each ranked
    ability's cost from the highest rank it has learned (its damage comes from that rank in ability_formulas)."""
    level = ch.char["LEVEL"]
    actions = {}
    for name, a in rules.actions.items():
        if level < af.learned_level(name):
            continue
        if name == CRUSADER and level < getattr(ch, "export_level", level):
            continue  # its ranks aren't parsed: the export's rank would overstate a lower-level character's
        ranks = ch.bases.get(name)
        if ranks and name != GROUND:  # add_ground_ranks prices Consecration's ranks
            rank = af.usable_rank(name, ranks, level)
            if rank is None:
                continue
            if ranks[rank].get("mana"):
                a = replace(a, cost=ranks[rank]["mana"])
        actions[name] = a
    return replace(rules, actions=actions)


def add_ground_ranks(ch, rules, data):
    """Lower Consecration ranks, each with its own base and the full spell power coefficient (no downrank penalty)."""
    ranks = ch.bases.get(GROUND) or {}
    top = af.usable_rank(GROUND, ranks, ch.char["LEVEL"])
    base = rules.actions.get(GROUND)
    if not top or base is None:
        return rules
    sp = ch.char["SP"]
    coeff = (data["ASSUMPTIONS"].get("C_CONS") or {}).get("value", af.DEFAULT_COEFFICIENTS["C_CONS"])
    top_row = ranks[top]
    actions = dict(rules.actions, **{GROUND: replace(base, cost=top_row["mana"] or base.cost)})
    for rank, row in sorted(ranks.items()):
        if rank >= top or row["ticks"] != rules.consecration_ticks or not row["mana"]:
            continue    # no cost read (a slimmed spellbook): the rank can't be priced
        primary = (row["tick"] + coeff * sp) / (top_row["tick"] + coeff * sp)
        extra = row["extra_tick"] / top_row["extra_tick"] if top_row["extra_tick"] else 0
        actions[f"{GROUND} (Rank {rank})"] = replace(
            base, cost=row["mana"], family=GROUND,
            ground_primary_threat_per_tick=rules.consecration_primary_threat_per_tick * primary,
            ground_extra_threat_per_tick=rules.consecration_extra_threat_per_tick * extra,
            ground_crusader_threat_per_tick=rules.consecration_crusader_threat_per_tick)
    return replace(rules, actions=actions)


def per_cast(rules, mobs=1):
    """Expected threat and mana cost of one use of each ability, as the simulator scores it."""
    r = rules
    ticks = r.consecration_ticks
    def ground(primary, extra):
        return ticks * (min(mobs, 4) * primary + max(0, mobs - 4) * extra)
    rows = {"White swings + Seal of Fury, per second": (r.base_threat_per_second + r.fury_threat_per_second, None)}
    for label, name, threat in (("Judgement of Fury", JUDGE, None), ("Holy Strike", STRIKE, None),
                                ("Holy Shield, all 4 blocks", SHIELD, 4 * r.shield_threat_per_proc)):
        if name in r.actions:
            rows[label] = (r.actions[name].threat if threat is None else threat, r.actions[name].cost)
    for name, a in sorted(r.actions.items()):
        if a.family == GROUND or name == GROUND:
            primary = r.consecration_primary_threat_per_tick if name == GROUND else a.ground_primary_threat_per_tick
            extra = r.consecration_extra_threat_per_tick if name == GROUND else a.ground_extra_threat_per_tick
            rows[f"{name}, all 8 ticks"] = (ground(primary, extra), a.cost)
    return rows


def per_cast_table(rules, mobs, other=None):
    """Markdown rows of threat per use, mana and threat per mana for each ability on a pull of mobs enemies, with
    the log-fitted rules' threat beside them when other is given."""
    head = "| Ability | Threat per use | Mana | Threat per mana |"
    rows = per_cast(rules, mobs)
    lines = [head + (" Log threat |" if other else ""), "|---|---:|---:|---:|" + ("---:|" if other else "")]
    theirs = per_cast(other, mobs) if other else {}
    for k, (threat, cost) in rows.items():
        mana, ratio = (f"{cost:g}", f"{threat / cost:.2f}") if cost else ("", "")
        line = f"| {k} | {threat:.0f} | {mana} | {ratio} |"
        if other:
            line += f" {theirs[k][0]:.0f} |" if k in theirs else " |"
        lines.append(line)
    return lines


def search(rules, length, mana, mobs, step=0.5, width=64, floor=0.0):
    """Every shared priority, best threat first, the one chosen under the prevention floor, and the timed beam
    search's result under the same floor."""
    fight = dict(target_counts=[(0, mobs)])
    if rules.melee_swing_seconds:   # landed white swings keep Judgement of the Crusader up (rotation doc)
        n = int(length / rules.melee_swing_seconds)
        fight["crusader_refresh_times"] = [k * rules.melee_swing_seconds for k in range(1, n + 1)]
    tried = []
    for names, reserve in rank_choices(rules):
        keep = {}
        if reserve and SHIELD in rules.actions:
            keep = {n: rules.actions[SHIELD].cost for n, a in rules.actions.items() if (a.family or n) == GROUND}
        result = run_priority(rules, length, mana, [n for n in names if n in rules.actions], step=step,
                              mana_reserve=keep, **fight)
        if not result.issues:
            tried.append((result.threat, names, reserve, result))
    tried.sort(key=lambda row: -row[0])
    if not tried:
        return tried, None, None
    most = max(r.prevented for *_, r in tried)
    best = next(t for t in tried if t[3].prevented + 1e-6 >= floor * most)
    # The beam ranks partial sequences by threat so far; the chosen priority is its incumbent.
    timed = optimize(rules, length, mana, beam_width=width, step=step, incumbent=best[3],
                     minimum_prevention=floor * most, **fight)
    return tried, best, timed


SHIELDSWORN_CD = 4  # seconds off Holy Strike's cooldown


def with_shieldsworn(rules, evidence, data, model, shared_cooldown=False):
    """The rules with Shieldsworn: Holy Strike's cooldown 4 s shorter; a landed strike also deals one Holy Shield
    hit while Holy Shield is up and procs Shield Specialization, "without consuming their charges or triggering their
    cooldowns" (the saved talent text): the full refund per landed strike. shared_cooldown=True is the low case, where
    the strike's proc waits on and starts the blocks' 3 s cooldown."""
    strike = rules.actions.get(STRIKE)
    level = (data["CHAR"]["buff_independent"].get("LEVEL") or {}).get("value")
    if strike is None or SHIELD not in rules.actions or (level or 0) < af.learned_level("Shieldsworn"):
        return None
    a = {**model.ASSUMPTIONS, **{k: (v.get("value") if isinstance(v, dict) else v)
                                 for k, v in data["ASSUMPTIONS"].items()}}
    lands = 1 - (max(0.0, a["OWN_MISS"]) + max(0.0, a["MOB_DODGE"]) + max(0.0, a["MOB_PARRY"])) / 100
    cooldown = max(strike.cooldown - SHIELDSWORN_CD, strike.gcd_seconds(rules.gcd))
    if shared_cooldown:  # the extra return at Holy Shield's block rate, after the blocks' internal cooldown
        blocks = evidence["blocks_per_second"][1]
        rate = lands / cooldown     # landed strikes per second at one cast per cooldown
        mana = (evidence["refund"](blocks + rate) - evidence["refund"](blocks)) * cooldown   # per cast
    else:
        mana = lands * evidence["refund_fraction"] * rules.max_mana
    echo = lands * evidence["shield_damage_threat_per_proc"]
    # Judgement of the Crusader's bonus on the echo, as on Holy Shield's own hits
    echo_crusader = lands * rules.shield_crusader_threat_per_proc
    actions = dict(rules.actions, **{STRIKE: replace(strike, cooldown=cooldown, shield_echo_threat=echo,
                                                    shield_echo_crusader_threat=echo_crusader,
                                                    mana_gain=strike.mana_gain + mana)})
    return replace(rules, actions=actions)


def shieldsworn_lines(rules, evidence, data, model, best, length, start, mobs, step, width, floor):
    """Report lines comparing the best order with and without Shieldsworn, everything else equal."""
    sw = with_shieldsworn(rules, evidence, data, model)
    if sw is None:
        return ["Shieldsworn needs Holy Strike, Holy Shield and level 40.", ""]
    _, other, _ = search(sw, length, sw.max_mana * start, mobs, step, width, floor)
    if other is None:
        return ["With Shieldsworn no priority ran without problems.", ""]
    strike = sw.actions[STRIKE]
    return [f"With Shieldsworn (Holy Strike every {strike.cooldown:g} s, a Holy Shield hit of "
            f"{strike.shield_echo_threat:.0f} threat and {strike.mana_gain:.0f} mana from Shield Specialization per "
            f"strike): **{order_text(other[1], sw)}**, {other[0] / length:.1f} threat per second "
            f"({other[0] / best[0] - 1:+.1%}), {taken(other[3], length):.1f} damage taken per second "
            f"(without: {taken(best[3], length):.1f}). Casts: {casts(other[3])}.", ""]


def rank_choices(rules):
    """rotation_report's priorities, plus each one with a lower Consecration rank in place of the highest."""
    lower = [n for n, a in rules.actions.items() if a.family == GROUND and n != GROUND]
    seen = set()
    for names, reserve in priorities([SimpleNamespace(rules=rules)]):
        variants = [names]
        if GROUND in names:
            top_only = [n for n in names if n not in lower]
            variants += [[rank if n == GROUND else n for n in top_only] for rank in lower]
        for v in variants:
            key = (tuple(v), reserve)
            if key not in seen:
                seen.add(key)
                yield v, reserve
                if rules.wisdom and CRUSADER not in v:
                    yield [WISDOM, *v], reserve


def taken(result, length):
    """Damage taken per second of a replay result over a pull of length seconds."""
    return result.damage_taken / length


def order_text(names, rules):
    """A priority as 'A > B > C', without Judgement and Swift Judgement, which are cast off the global cooldown."""
    shown = [n for n in names if n in rules.actions and n not in (JUDGE, SWIFT)]
    return " > ".join(shown)


def casts(result):
    """Cast counts of a replay result as 'Name n' text, sorted by name."""
    counts = {}
    for _, name in result.casts:
        counts[name] = counts.get(name, 0) + 1
    return ", ".join(f"{n} {k}" for n, k in sorted(counts.items()))


def theory(ch, mob_level, mobs_list, length, start, armor=None, step=0.5, width=64, floor=0.0, shieldsworn=False):
    """The report. floor: the share of the most damage any priority prevents that the chosen one must prevent."""
    lines = []
    fight0 = {k: ch.fight[k] for k in FIGHT_KEYS}
    if mob_level is not None and mob_level != fight0["MOB_LVL"]:
        fight0["MOB_LVL"] = mob_level
        fight0["MOB_ARMOR"] = af.mob_armor(mob_level)
    if armor is not None:
        fight0["MOB_ARMOR"] = armor
    c = ch.char
    lines += [f"# Theoretical rotation, level {c['LEVEL']:g} against level {fight0['MOB_LVL']:g} enemies", "",
              f"Character: snapshot #{ch.data['snapshot']['id']} ({ch.which.replace('_', '-')} sheet), spell power "
              f"{c['SP']:g}, attack power {c['AP']:g}, weapon {c['W_MIN']:g}-{c['W_MAX']:g} at {c['SPEED']:g} s, "
              f"hit {c['HIT']:g}%, crit {c['CRIT']:g}%, mana {c['MANA']:g}.",
              f"Enemies: armor {fight0['MOB_ARMOR']:.0f}, swings of {fight0['MOB_RAW_HIT']:g} every "
              f"{fight0['MOB_SPEED']:g} s each. Pull length {length:g} s, starting mana {start:.0%}.", ""]
    haste = sheet_haste(ch.data, ch.which)
    if haste != 1:
        lines += [f"The sheet's weapon interval includes an attack speed multiplier of {haste:g}. "
                  f"Seal of Fury starts a {observations.effective_gcd(FURY, 1.5, haste):.3f} s global cooldown. "
                  "Holy Strike keeps its 1.5 s global cooldown.", ""]
    if c["LEVEL"] != ch.export_level:
        lines += [f"The export's character is level {ch.export_level:g}. At level {c['LEVEL']:g} the ranks, their mana "
                  "costs and the abilities learned follow the level (Seal of the Crusader is left out below it); every stat not "
                  "given with --set is the export's, and so are the passive talents (Reckoning, Iron Creed, Shield "
                  "Specialization, Improved Righteous Fury) and the enemies' swings unless set.", ""]
    missing = trainer_check(ch.snap, c["LEVEL"])
    if missing:
        lines += ["Check with a trainer for " + ", ".join(missing) + ". The saved spellbook has lower ranks.", ""]
    for mobs in mobs_list:
        fight = dict(fight0, N_MOBS=mobs)
        data = ch.formula_data(fight)
        rules, evidence = rules_for(ch, data, fight)
        tried, best, timed = search(rules, length, rules.max_mana * start, mobs, step, width, floor)
        if not tried:
            lines += [f"## {mobs} enemies", "", "No priority ran without problems.", ""]
            continue
        top = tried[0]
        safest = max(tried, key=lambda t: (round(t[3].prevented, 6), t[0]))
        lines += [f"## {mobs} {'enemy' if mobs == 1 else 'enemies'}", "",
                  f"Best priority: **{order_text(best[1], rules)}**"
                  + (", keeping mana for Holy Shield before Consecration." if best[2] else "."),
                  "Judgement and Swift Judgement go between global cooldowns whenever they are ready.", "",
                  f"Modeled threat {best[0]:.0f} over {length:g} s ({best[0] / length:.1f} per second), "
                  f"{best[3].mana_remaining:.0f} mana left, {taken(best[3], length):.1f} damage taken per second. "
                  f"Casts: {casts(best[3])}.",
                  *([f"It prevents at least {floor:.0%} of the most any priority prevents; the highest-threat order "
                     f"overall makes {top[0] / best[0] - 1:+.1%} threat and takes {taken(top[3], length):.1f} damage "
                     "per second."] if best is not top else []),
                  (f"Least damage taken: {order_text(safest[1], rules)}, {taken(safest[3], length):.1f} per second, "
                   f"for {safest[0] / best[0] - 1:+.1%} threat." if safest[3].prevented > best[3].prevented + 1e-6
                   else "No other priority takes less damage."),
                  (f"A timed search (beam {width}, {step:g} s steps) that may break the priority found "
                   f"{timed.threat / length:.1f} per second ({timed.threat / best[0] - 1:+.1%})."
                   if timed.threat > best[0] + 1e-6 else
                   f"A timed search (beam {width}, {step:g} s steps) that may break the priority found nothing better."),
                  ""]
        lines += ["| Next best priorities | Threat per second | Change | Damage taken per second |",
                  "|---|---:|---:|---:|"]
        for threat, names, reserve, r in [t for t in tried if t is not best][:4]:
            lines.append(f"| {order_text(names, rules)}{' (Holy Shield mana kept)' if reserve else ''} | "
                         f"{threat / length:.1f} | {threat / best[0] - 1:+.1%} | {taken(r, length):.1f} |")
        worst = tried[-1]
        lines.append(f"| Worst of {len(tried)}: {order_text(worst[1], rules)} | {worst[0] / length:.1f} | "
                     f"{worst[0] / best[0] - 1:+.1%} | {taken(worst[3], length):.1f} |")
        lines += ["", f"Per use against {mobs} {'enemy' if mobs == 1 else 'enemies'}:", ""]
        lines += per_cast_table(rules, mobs) + [""]
        if shieldsworn:
            lines += shieldsworn_lines(rules, evidence, data, ch.model, best, length, start, mobs, step, width, floor)
    lines += ["## How the values are made", "",
              "Each ability's base damage is its rank's tooltip less the spell power coefficient times the spell "
              "power the tooltip was read at. The model adds the coefficient times the character's spell power, "
              "the weapon share for Holy Strike, the hit table and crits, armor for white swings, and Righteous Fury "
              "(x1.8 on all threat, x1.9 more on Holy). Assumed rules:", ""]
    lines += [f"- {k}: {v}." for k, v in af.ASSUMED_RULES.items()]
    lines += ["", "Every enemy stands in Consecration for the whole pull. Swing size and speed, Holy Shield's and "
              "Redoubt's block rates, the Seal of Fury absorb share, Judgement's crit chance and the crit multipliers "
              "stay at the export's measured values. Damage taken counts the enemies' swings after armor, avoidance, "
              "block (with Holy Shield's extra block) and Seal of Fury's absorbs; group healing is outside it. "
              "Above your level the hit table is unchecked."]
    return "\n".join(lines) + "\n"


def check(paths, db_path=None):
    """Formula values against each export's log values, and the simulator's best order with each."""
    consts = fpl_common.load_constants()
    lines = ["# Formula values against the logs", ""]
    for path in paths:
        data = model_modes.load_inputs(path)
        db = fpl_sv.load_sv(db_path or data.get("saved_variables") or consts["paths"]["saved_variables"])
        level = data["selection"]["pull_levels"][0]
        recorded = {k: v["value"] for k, v in data["CHAR"]["recorded"].items()}
        ch = Character(data, db, consts, overrides=dict(LEVEL=level))
        fight = {k: ch.fight[k] for k in FIGHT_KEYS}
        values, picked = af.assumptions(ch.bases, level, fight["MOB_LVL"], recorded["HIT"], ch.coefficients,
                                        pull_crit(data), recorded.get("EXP") or 0.0)
        a = data["ASSUMPTIONS"]
        lines += [f"## {data['selection'].get('instance') or path.name}: level {level} against level "
                  f"{fight['MOB_LVL']:g}, {data['log_summary']['pulls']} pulls", "",
                  "| Value | Formula | Log | Difference |", "|---|---:|---:|---:|"]
        for key in FORMULA_KEYS:
            log = (a.get(key) or {}).get("value")
            if log is None or key not in values:
                continue
            if key in PER_HIT:
                # Compare whole hits at the spell power the log's hits had, so a different slope shows up.
                coeff = PER_HIT[key]
                sp = re.search(r"at spell power (\d+)", (a.get(key) or {}).get("note") or "")
                if not sp or (a.get(coeff) or {}).get("value") is None:
                    continue
                sp = int(sp[1])
                mine, log = values[key] + values[coeff] * sp, log + a[coeff]["value"] * sp
                diff = mine - log
                lines.append(f"| {HIT_NAMES[key]} at {sp} spell power | {mine:.1f} | {log:.1f} | "
                             f"{diff:+.2f} ({diff / log:+.1%}) |")
                continue
            # below 0: spare hit or expertise, or a Judgement crit chance that a gear change would add to
            mine = max(0.0, values[key]) if key.endswith("_MISS") or key in ("JUDGE_CRIT", "MOB_DODGE", "MOB_PARRY")                 else values[key]
            diff = mine - log
            lines.append(f"| {key} | {mine:.4g} | {log:.4g} | {diff:+.3g} |")
        lines.append("")
        mobs = round(ch.fight["N_MOBS"])
        length = data["log_summary"]["pull_s_median"]
        start = data["log_summary"]["start_mana_median_pct"] / 100
        haste = typical_haste(data)
        out = {}
        for label, d in (("formula", ch.formula_data(fight)), ("log", ch.log_data())):
            rules, _ = rules_for(ch, d, fight, haste=haste)
            tried, _, _ = search(rules, length, rules.max_mana * start, mobs, width=16)
            out[label] = (rules, tried)
        lines += [f"Typical pull with {mobs} enemies, {length:g} s and {start:.0%} mana. Both columns use "
                  f"multiplying Righteous Fury and an attack speed multiplier of {haste:g}. "
                  "The multiplier is the most common known pull-start value, or 1 if none were recorded.", ""]
        lines += per_cast_table(out["formula"][0], mobs, out["log"][0])
        for label in ("formula", "log"):
            rules, tried = out[label]
            lines.append(f"\nBest priority with {label} values: {order_text(tried[0][1], rules)}, "
                         f"{tried[0][0] / length:.1f} threat per second.")
        lines.append("")
    return "\n".join(lines)


def pull_crit(data):
    """The sheet's crit as the pulls had it: the recorded sheet less Rallying Cry's 10% when no pull had it."""
    crit = data["CHAR"]["recorded"]["CRIT"]["value"]
    missing = {b["name"] for b in (data["checks"].get("char_vs_pulls") or {}).get("snapshot_only") or [] if not b["pulls"]}
    return crit - 10 if "Rallying Cry of the Dragonslayer" in missing else crit


def parse_overrides(pairs):
    """--set KEY=VALUE pairs as {KEY: float}, keys upper-cased."""
    out = {}
    for pair in pairs or ():
        key, _, value = pair.partition("=")
        out[key.strip().upper()] = float(value)
    return out


def pull_actions(actions, haste, default_gcd=DEFAULT_GCD):
    """Rank matching uses base cooldowns. Apply pull haste only after all ranks have been matched."""
    result = {}
    for name, action in actions.items():
        base = action.gcd_seconds(default_gcd)
        gcd = observations.effective_gcd(action.family or name, base, haste)
        result[name] = replace(action, gcd=gcd) if gcd != base else action
    return result


def priorities(pulls):
    """Compare shared orders with each Consecration rank as the highest allowed rank."""
    # Each candidate is the same reactive policy across all pulls within this profile.
    # Off-GCD Judgements can be used at the same decision time as a primary spell.
    has_crusader = any(CRUSADER in p.rules.actions for p in pulls)
    has_execute = any(HAMMER in p.rules.actions for p in pulls)
    lower = {n: int(match[1]) for p in pulls for n, act in p.rules.actions.items()
             if act.family == GROUND and act.searchable and GROUND in p.rules.actions
             and act.cost < p.rules.actions[GROUND].cost
             and (match := re.fullmatch(r"Consecration \(Rank (\d+)\)", n))}
    ranks = [GROUND, *sorted(lower, key=lower.get, reverse=True)]
    for order, crusader, reserve, early_execute in product(permutations((FURY, STRIKE, SHIELD, GROUND)),
            (False, True) if has_crusader else (False,), (False, True), (False, True) if has_execute else (False,)):
        names = ([CRUSADER] if crusader else []) + [JUDGE, SWIFT, *([HAMMER] if early_execute else []),
                                                   *order, *([] if early_execute else [HAMMER])]
        index = names.index(GROUND)
        for start in range(len(ranks)):
            yield names[:index] + ranks[start:] + names[index + 1:], reserve


def wisdom_action(spell):
    if not spell.get("melee_mana") or not spell.get("judgement_mana") or spell.get("mana_cost") is None:
        return None
    return Action(spell["mana_cost"], gcd=spell.get("gcd") or 1.5, seal=WISDOM)


def with_wisdom(ch, rules, evidence, flat=False):
    """rules with the Seal of Wisdom action and the Wisdom proc model fitted to your logs (procs.fit per trigger), or
    rules unchanged when the spellbook has no usable Wisdom. flat=True fits one rate per trigger without the weapon
    speed."""
    spell = ch.spells[WISDOM]
    action = wisdom_action(spell)
    if not action:
        return rules
    weapon = ch.weapon
    # A sheet swing interval can include haste, which already affects opportunity frequency.
    speed = (weapon.get("weapon") or {}).get("speed") or None
    # Aura IDs differ from the spell IDs of the mana returns.
    rank = spell["spell_id"]
    judged_rank = {20166: 20186, 20356: 20354, 20357: 20355}.get(rank, "unknown")
    def rates(effect, triggers, aura):
        return {key: procs.fit(ch.proc_rows, effect, key, aura, weapon.get("item_id"), speed, flat)[0]
                for key in sorted(triggers)}
    model = procs.Wisdom(rates("Seal", procs.SEAL.triggers, rank),
                         rates("Judgement", procs.JUDGED.triggers, judged_rank),
                         spell["melee_mana"], spell["judgement_mana"], evidence["swings"],
                         evidence["extra_swings"], evidence["landing"], evidence["judge_landing"],
                         fury_returns=procs.multiplicity(ch.proc_rows, "Judgement", "Judgement of Fury"))
    # The flat proc comparison reuses the projected, haste-adjusted action.
    action = rules.actions.get(WISDOM) or action
    return replace(rules, actions={**rules.actions, WISDOM: action}, wisdom=model)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--inputs", type=Path, help="fpl_export.py file that supplies the character")
    parser.add_argument("--check", type=Path, nargs="+", help="Compare formula and log values for these exports")
    parser.add_argument("--sv", type=Path)
    parser.add_argument("--mob-level", type=float, help="Enemy level (default: the export's)")
    parser.add_argument("--mob-armor", type=float, help="Enemy armor (default: the export's, or a level estimate)")
    parser.add_argument("--mobs", type=int, nargs="+", default=[1, 2, 3, 5])
    parser.add_argument("--length", type=float, help="Pull length in seconds (default: the export's median)")
    parser.add_argument("--start-mana", type=float, help="Starting mana fraction (default: the export's median)")
    parser.add_argument("--recorded", action="store_true", help="Use the sheet as recorded, buffs included")
    parser.add_argument("--set", nargs="*", metavar="KEY=VALUE",
                        help="Change character or enemy values, such as LEVEL=48 SP=120 MOB_RAW_HIT=500")
    parser.add_argument("--min-prevention", type=float, default=0.0, metavar="SHARE",
                        help="Pick the highest-threat order that prevents at least this share (0-1) of the most "
                             "damage any order prevents")
    parser.add_argument("--shieldsworn", action="store_true",
                        help="Also run each fight with the Shieldsworn talent (Forever), everything else equal")
    parser.add_argument("--step", type=float, default=0.5)
    parser.add_argument("--beam-width", type=int, default=64)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if not 0 <= args.min_prevention <= 1:
        parser.error("--min-prevention takes a share from 0 to 1")
    try:
        if args.check:
            text = check(args.check, args.sv)
        elif args.inputs:
            data = model_modes.load_inputs(args.inputs)
            consts = fpl_common.load_constants()
            db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
            ch = Character(data, db, consts, "recorded" if args.recorded else "buff_independent",
                           parse_overrides(args.set))
            summary = data["log_summary"]
            mobs = [round(ch.fight["N_MOBS"])] if any(k.upper() == "N_MOBS" for k in parse_overrides(args.set))                 else args.mobs
            text = theory(ch, args.mob_level, mobs, args.length or summary["pull_s_median"],
                          args.start_mana if args.start_mana is not None else summary["start_mana_median_pct"] / 100,
                          args.mob_armor, args.step, args.beam_width, args.min_prevention,
                          args.shieldsworn)
        else:
            parser.error("give --inputs or --check")
    except (ValueError, OSError, KeyError, fpl_common.Stop) as exc:
        parser.exit(2, f"Cannot build the theoretical rotation: {exc!r}\n")
    if args.report:
        write_atomic(args.report, text)
        print(f"-> {args.report}")
    else:
        print(text)


if __name__ == "__main__":
    main()
