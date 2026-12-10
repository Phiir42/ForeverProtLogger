"""Score full loadout swaps for one encounter against the exported loadout."""
import math

import ability_formulas
import model_modes

OUTCOME_KEYS = ("OWN_MISS", "MOB_DODGE", "MOB_PARRY", "JUDGE_MISS", "CONS_MISS")


def outcomes_at_level(inputs, level):
    """The export's measured miss, dodge and parry, moved from the level they were pooled at to an encounter's enemy
    level by the formula hit table's difference between the two. Hit and expertise are priced against the encounter's
    enemies, while what the logs measured on top of the formulas stays. GLANCE is left as measured."""
    c, a = inputs["CHAR"], inputs["ASSUMPTIONS"]
    pooled = inputs["FIGHT"]["MOB_LVL"]
    args = dict(hit=c.get("HIT", 0.0), expertise=c.get("EXP", 0.0))

    def table(mob_level):
        # a median level can fall between two: the mean of the two levels' tables
        low = math.floor(mob_level)
        lo, hi = (ability_formulas.hit_table(c["LEVEL"], x, **args) for x in (low, low + 1))
        share = mob_level - low
        return {k: lo[k] + share * (hi[k] - lo[k]) for k in OUTCOME_KEYS}

    old, new = table(pooled), table(level)
    return {k: a[k] + new[k] - old[k] for k in OUTCOME_KEYS}


PLAIN_ARMOR_SLOTS = (1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 15)


def score_profile(model_module, data, fight_overrides, pulls):
    """Score one profile using the buff-independent character and its recorded inventory.

    fight_overrides contains model fight, talent or assumption names. pulls contains
    (starting mana fraction, combat length in seconds) samples for that encounter.
    Profile scores retain each supported slot when an item fits more than one.
    Replacements isolate the effects and hit lost by swapping an affected worn
    item for a plain one with its other modeled stats. They anchor marginal
    estimates for unrecorded plain gear, for which the tooltip excludes hit.
    """
    inputs, _, _ = model_modes.merged(model_module, data, "buff_independent")
    level = fight_overrides.get("MOB_LVL")
    # --formulas has already taken these from the formulas at the encounter's level (marked source "formula")
    from_formulas = any(isinstance(v, dict) and v.get("source") == "formula"
                        for k, v in (data.get("ASSUMPTIONS") or {}).items() if k in OUTCOME_KEYS)
    moved = level is not None and level != inputs["FIGHT"]["MOB_LVL"]
    if moved and not from_formulas and not any(k in fight_overrides for k in OUTCOME_KEYS):
        fight_overrides = {**fight_overrides, **outcomes_at_level(inputs, level)}
    for key, value in fight_overrides.items():
        for section in ("FIGHT", "ASSUMPTIONS", "TALENTS"):
            if key in inputs[section]:
                inputs[section][key] = value
                break
        else:
            raise ValueError(f"Unknown encounter input: {key}")

    items = data.get("items") or {}
    proxies = []
    for worn in items.get("equipped") or []:
        if worn.get("slot") not in PLAIN_ARMOR_SLOTS:
            continue
        stats = model_modes.with_enchant(worn)
        hit = stats.pop("Hit (1%)", 0)
        if worn.get("set_id") or worn.get("unscored") or hit > 0:
            proxies.append(dict(name=worn["name"], equip_loc=worn.get("equip_loc"), _replacement_slot=worn["slot"],
                                stats=stats, usable=True))
    candidates = {**items, "bags": [*(items.get("bags") or []), *proxies]}
    evaluated = model_modes.evaluate_gear(model_module, {**data, "items": candidates}, inputs, pulls, general=False)
    rows, replacements = [], {}
    for row in evaluated["rows"]:
        slot = row["slot"]
        value = dict(delta=row["delta"], caveats=row["caveats"])
        if row["item"].get("_replacement_slot") is not None:
            replacements[slot] = value
        else:
            rows.append(dict(item=row["item"], slot=slot, equipped=row["old"], where=row["where"], **value))
    return dict(weights=evaluated["weights"], rows=rows, replacements=replacements,
                worn=worn_values(model_module, data, inputs, pulls), auras=aura_values(model_module, data, inputs, pulls))


RES_AURA_POINTS = (15, 30, 45, 60, 75, 90)   # resistance a rank of a resistance aura can give (30, 45, 60 in classic)
DEVOTION_ARMOR = (55, 160, 275, 390, 505, 620, 735)   # Devotion Aura's armor by rank; the addon reads yours
RES_AURA_STATS = ("Fire resistance", "Frost resistance", "Shadow resistance", "Nature resistance", "Arcane resistance")


def without_no_aura(data, inputs):
    """The inputs with your own running aura's armor and resistances taken off. The buff-independent character keeps
    your own buffs, so with Devotion Aura up its armor would already be in the character and the aura values would
    depend on which aura was up when the snapshot was taken."""
    char, fight = dict(inputs["CHAR"]), dict(inputs["FIGHT"])
    for b in (data.get("buffs") or {}).get("kept") or []:
        if not (b.get("mine") and str(b.get("name", "")).endswith(" Aura")):
            continue
        if str(b["name"]).endswith(" Resistance Aura") and not b.get("effects"):
            return None     # an export from before own auras' points were recorded: its resistance can't be taken off
        for key, v in (b.get("effects") or {}).items():
            if key == "armor":
                char["ARMOR"] -= v
            elif key.startswith("resist_") and "RES_" + key[7:].upper() in char:
                res = "RES_" + key[7:].upper()
                # the logged magic damage passed the resistance worn then; without a measured one the model takes
                # the character's, which must stay the one with the aura on
                if fight.get("LOG_" + res) is None:
                    fight["LOG_" + res] = char[res]
                # an unreadable resistance comes in as 0: the aura's points can't go below that
                char[res] = max(0, (char[res] or 0) - v)
    return {**inputs, "CHAR": char, "FIGHT": fight}


def without_missing_spike(data, inputs):
    """The inputs with no Mithril Spike damage when the worn shield has no spike."""
    equipped = {r.get("slot"): r for r in (data.get("items") or {}).get("equipped") or []}
    shield = equipped.get(17)
    if shield and shield.get("equip_loc") == "INVTYPE_SHIELD" and model_modes.mithril_spike(shield) is False:
        return {**inputs, "ASSUMPTIONS": {**inputs["ASSUMPTIONS"], "SPIKE_DMG": 0}}
    return inputs


SKIPPED_SLOTS = (4, 19)     # shirt and tabard


def worn_values(model_module, data, inputs, pulls):
    """Each worn item's own value: what you would lose by taking it off and leaving the slot empty, in Stamina
    equivalents for this encounter. It counts the item's stats (a shield's armor and block value included), enchant,
    use effect, Mithril Spike and the scored set bonuses it holds up. The model always has a weapon and a shield
    equipped, so a weapon's damage and speed and a shield's block chance and Holy Shield are left out; the caveats
    say so. Like the upgrade comparisons, a use effect counts as a change from a baseline without it, and the
    same Mithril Spike setting applies (none when the worn shield has no spike)."""
    items = data.get("items") or {}
    inputs = without_missing_spike(data, inputs)
    a = inputs["ASSUMPTIONS"]
    zero_misses = all(a.get(k) == 0 for k in ("OWN_MISS", "JUDGE_MISS", "CONS_MISS"))
    sets = {s["set_id"]: s for s in items.get("sets") or []}
    resolve = a.get("KROLDOK_HEAL_PER_BLOCK")
    swaps, caveats = {}, {}
    for worn in items.get("equipped") or []:
        slot = worn.get("slot")
        if slot is None or slot in SKIPPED_SLOTS:
            continue
        lose = model_modes.plus(model_modes.with_enchant(worn), model_modes.use_effect_stats(worn, a))
        notes = []
        loss, unknown = model_modes.set_loss(worn, {}, sets, resolve)
        if loss:
            lose = model_modes.plus(lose, loss["stats"])
            if loss["unscored"]:
                notes.append("Set effect outside score")
        if unknown:
            notes.append("Set bonus threshold unknown")
        loc = worn.get("equip_loc")
        if loc in model_modes.WEAPON_LOCS or loc == "INVTYPE_2HWEAPON":
            notes.append("Weapon damage and speed not counted")
        elif loc == "INVTYPE_SHIELD":
            notes.append("Shield block chance and Holy Shield not counted")
            if model_modes.mithril_spike(worn):
                lose = model_modes.plus(lose, {"Shield spike damage": a["SPIKE_DMG"]})
        hit = lose.get("Hit (1%)", 0)
        if hit > 0 and zero_misses:
            notes.append(f"Counts its {hit:g}% hit as if you were right at the hit cap")
        if worn.get("unscored"):
            notes.append("Item effects outside score")
        swaps[slot] = {k: -v for k, v in lose.items()}
        caveats[slot] = notes
    if not swaps:
        return {}
    vals = model_modes.swap_values(model_module, inputs, pulls, swaps, general=False)
    return {slot: dict(value=-vals[slot], caveats=caveats[slot]) for slot in swaps}


def aura_values(model_module, data, inputs, pulls):
    """What a paladin aura is worth in this encounter, in Stamina equivalents, against no aura: Retribution Aura's
    whole value, Devotion Aura's per point of armor (an aura's armor isn't raised by Toughness, unlike an item's) and
    each school's resistance aura at each of RES_AURA_POINTS ("Fire resistance +45"), whole because resistance stops
    counting at the cap. The game shows each aura's numbers; the addon reads them from the spellbook and picks the
    best. None when the values can't be had: an old export, or a scenario where the model's survival time breaks
    down; the gear scores don't depend on them."""
    inputs = without_no_aura(data, without_missing_spike(data, inputs))
    if inputs is None:
        return None
    off = {**inputs, "ASSUMPTIONS": {**inputs["ASSUMPTIONS"], "RET": False}}
    toughness = inputs["TALENTS"].get("TOUGHNESS", 1.0) or 1.0
    resist = {f"{stat} +{n}": {stat: n} for stat in RES_AURA_STATS for n in RES_AURA_POINTS}
    resist.update({f"Devotion Aura +{n}": {"Armor": n / toughness} for n in DEVOTION_ARMOR})
    try:
        vals = model_modes.swap_values(model_module, off, pulls, {
            "Retribution Aura": {"Retribution Aura": 1}, "armor": {"Armor": 100 / toughness}, **resist}, general=False)
    except model_module.SurvivalRateError:
        return None
    return {"Retribution Aura": vals["Retribution Aura"], "Armor per point": vals["armor"] / 100,
            **{k: vals[k] for k in resist}}
