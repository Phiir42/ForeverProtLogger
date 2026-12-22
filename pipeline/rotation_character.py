"""Character sheets, learned actions and spell formula diagnostics for the event simulator."""
from collections import Counter
from copy import copy
from dataclasses import replace
from math import prod

from pipeline import fpl_build
from pipeline import fpl_items
from pipeline import fpl_sv
from model import model_modes
from model import procs
from pipeline import recordings
from pipeline import rotation_observations as observations
from model.rotation_calibration import calibrate, crusader_bonus
from model.pull_rules import CRUSADER, FURY, GROUND, JUDGE, SHIELD, STRIKE, SWIFT
from model.cast_replay import Action, DEFAULT_GCD, RotationRules

from model import ability_formulas as af
from pipeline.rotation_ranks import missing_ranks as missing_ranks
from pipeline import wisdom_observations
from model.cast_replay import WISDOM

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
    values, _ = af.assumptions(bases, char["LEVEL"], mob_level, char["HIT"], coeffs, char["CRIT"],
                               char.get("EXP") or 0.0)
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

    def __init__(self, data, db, consts, which="planned", overrides=None):
        # Replays of recorded pulls and solo studies ask for another sheet; its readers must not see the planned one.
        self.data, self.which = data if which == "planned" else model_modes.historical(data), which
        self.snap, self.records, _ = recordings.saved_character(data, db, consts)
        self.spells = observations.spell_rules(self.snap)
        # config const_dps marks the racial's damage as the character's own.
        self.grave = (consts.get("const_dps") or {}).get("Touch of the Grave") == "self"
        self.proc_rows = wisdom_observations.load(consts["character"]["guid"]).get("history", [])
        self.weapon: dict = next((r for r in data.get("items", {}).get("equipped", []) if r["slot"] == 16), {})
        self.model = fpl_build.load_model()
        self.coefficients = coefficients(data)
        self.bases = af.rank_bases(all_ranks(self.snap), fpl_sv.holy_sp(self.snap), self.coefficients)
        state = model_modes.merged(self.model, data, which)[0]
        self.export_level = state["CHAR"]["LEVEL"]
        overrides = dict(overrides or {})
        self.fight = dict(state["FIGHT"], **{k: overrides.pop(k) for k in FIGHT_KEYS if k in overrides})
        char = dict(state["CHAR"])
        # Some recorded exports retain the swing interval and the weapon tooltip but omit base speed.
        if not char.get("W_SPEED") and (self.weapon.get("weapon") or {}).get("speed"):
            char["W_SPEED"] = self.weapon["weapon"]["speed"]
        if "AP" in overrides and not {"W_MIN", "W_MAX"} & overrides.keys():
            # The model adds attack power to the weapon's damage only as a change from the sheet's (14 AP per
            # point of DPS), so a different AP moves the weapon damage here.
            speed = ((self.weapon.get("weapon") or {}).get("speed") or char.get("W_SPEED")
                     or char["SPEED"] * sheet_haste(data, which))
            shift = (overrides["AP"] - char["AP"]) / 14 * speed
            char.update(W_MIN=char["W_MIN"] + shift, W_MAX=char["W_MAX"] + shift)
        self.char = {**char, **overrides}

    def _sheets(self, source):
        """The export's CHAR with this character in the place its readers take the sheet from."""
        place = "planned" if self.which == "planned" else "buff_independent"
        return {**self.data["CHAR"], place: {k: dict(value=v, source=source) for k, v in self.char.items()}}

    def formula_data(self, fight):
        """A copy of the export whose ability values come from ability_formulas, for this enemy level."""
        chars = self._sheets("formula")
        return with_formulas({**self.data, "CHAR": chars}, self.snap, self.char, fight["MOB_LVL"])

    def log_data(self):
        """The export's own log values, with the same multiplying Righteous Fury, for comparison."""
        chars = self._sheets("log")
        assumptions = dict(self.data["ASSUMPTIONS"], RF=dict(value="mult", source="formula"))
        return {**self.data, "CHAR": chars, "ASSUMPTIONS": assumptions}


def rules_for(ch, data, fight, *, haste=None):
    """Use sheet timing unless a pull-start multiplier replaces the sheet's haste."""
    spells = ch.spells
    current = sheet_haste(data, getattr(ch, "which", "planned"))
    if haste is None:
        haste = current
    relative = haste / current
    if relative != 1:
        # The export measures melee uptime against hasted swing intervals. Scale regular
        # swings before calibration so Reckoning and weapon damage per hit stay independent.
        active = fight.get("MELEE_ACTIVE")
        if active is None:
            active = model_modes.merged(ch.model, data, "planned")[0]["ASSUMPTIONS"]["MELEE_ACTIVE"]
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
    """Rank costs and base cooldowns for the event setup and the formula check."""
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
    # The event loop applies haste using the active sheet at cast time.
    return actions, power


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


def wisdom_action(spell):
    if not spell.get("melee_mana") or not spell.get("judgement_mana") or spell.get("mana_cost") is None:
        return None
    return Action(spell["mana_cost"], gcd=spell.get("gcd") or 1.5, seal=WISDOM)


def with_wisdom(ch, rules, evidence, flat=False):
    """rules with the Seal of Wisdom action and the Wisdom proc model fitted to your logs (procs.fit per trigger), or
    rules unchanged when the spellbook has no usable Wisdom. flat=True fits one rate per
    trigger without the weapon speed."""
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
