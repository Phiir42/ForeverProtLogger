"""Score full loadout swaps for one encounter against the exported loadout."""

from functools import partial

from model import biomes
from model import enchant_values
from model import enchants
from model import event_weights
from model import item_effects
from model import line_values
from model import model_modes
from model import item_lines
from model import paladin_mods
from model import gear_regret
from model import gear_sets


PLAIN_ARMOR_SLOTS = (1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 15)

# How far each stat's value in Stamina equivalents was off when whole runs were predicted before they were played:
# the RMS of (predicted - played) value per point over the RMS of the played value, with the seed noise of the
# simulator removed. Measured on 26 pull-size groups of 8 dungeon runs, each predicted from the sessions before it
# (pipeline/holdout_runs.py, 40 runs per shape, survival by lowest health; docs/parser-validation.md "Whole runs
# predicted before they were played"). Attack power and Strength were inside the seed noise by lowest health; their
# figures come from survival by damage taken on the same runs. Stamina is the unit, so it carries no error of its own.
WEIGHT_ERROR = {"Armor": 0.71, "Block value": 0.45, "Defense": 0.53, "Dodge (1%)": 0.41, "Intellect": 0.86,
                "Attack power": 0.61, "Strength": 0.48, "Hit (1%)": 0.88}
# pipeline/after_run.py measures the same errors again after each dungeon run and writes them to
# inputs/auto/weight-errors.json; pipeline/weight_error_file.py reads them, and error_table lays them over these.
# Unmeasured stats (Agility, Parry, Block chance, Spirit, spell power, resistances and the rest): a judgement, the
# middle of the measured range. Weapon damage and speed take the Attack power figure, the nearest measured stat.
DEFAULT_WEIGHT_ERROR = 0.7
WEAPON_ERROR = WEIGHT_ERROR["Attack power"]


def error_table(measured=None):
    """WEIGHT_ERROR with the stats measured after recent runs (weight_error_file.measured_errors) in their place."""
    return {**WEIGHT_ERROR, **(measured or {})}


def weight_errors(weights, table=None):
    """Each stat's expected error per point in Stamina equivalents for these weights; table is error_table's
    (WEIGHT_ERROR when None)."""
    table = table or WEIGHT_ERROR
    return {stat: round(abs(w) * table.get(stat, DEFAULT_WEIGHT_ERROR), 4)
            for stat, w in weights.items() if stat != "Stamina" and w}


def score_margin(errors, stats, weapon=0.0, weapon_error=WEAPON_ERROR):
    """The expected error of a swap's value from its stat changes, with the stats' errors taken as independent.
    A value no larger than this is no measurable difference."""
    total = sum((errors.get(stat, 0.0) * v) ** 2 for stat, v in stats.items() if isinstance(v, (int, float)))
    return round((total + (weapon_error * (weapon or 0.0)) ** 2) ** 0.5, 2)


def rate_error(items, assumptions, weights, channel_weights):
    """The expected error of a swap's value from the proc rates of its items' effects (item_effects.rate_sd), each
    effect's value taken at the linear weights. A proc whose rate is assumed carries a wide error, so the score
    doesn't call such an item better than a close alternative."""
    rates = assumptions.get("ITEM_RATES")
    if not rates:
        return 0.0
    w = {**(weights or {}), **(channel_weights or {})}
    total = 0.0
    for item in items:
        for e in model_modes.item_effects_of(item):
            sd = item_effects.rate_sd(e)
            if sd:
                value = sum(w.get(k, 0.0) * v for k, v in item_effects.equivalents(e, rates).items())
                total += (value * sd) ** 2
            total += (w.get("Stamina", 0.0) * paladin_mods.dice_error(e, rates)) ** 2
    return total ** 0.5


def with_rate_error(margin, extra):
    return round((margin ** 2 + extra ** 2) ** 0.5, 2) if extra else margin


def sheet_value(data, key):
    """A measured value of the export's planned sheet, or None where the model would use its default."""
    v = model_modes.planned_char(data).get(key)
    return v.get("value") if isinstance(v, dict) else v


def encounter_inputs(model_module, data, fight_overrides):
    """The model inputs for one encounter: the export's planned character with the fight overrides applied to
    the section that has each key, the creature type shares and the item effect rates. Raises ValueError for an
    unknown override."""
    inputs, _, _ = model_modes.merged(model_module, data, "planned")
    if data.get("_event_weights"):
        inputs["event_weights"] = data["_event_weights"]
        # A group with no incoming spell hits has no measured school shares. The whole export's
        # school mix would give, for example, a physical Wrex pull credit for resisting Blazeroar's fire.
        for school in model_module.RES_SCHOOLS:
            inputs["FIGHT"]["MAG_" + school] = 0.0
    if data.get("_block_response"):
        inputs["FIGHT"]["block_response"] = data["_block_response"]
    for key, value in fight_overrides.items():
        if key == "swing_mix":
            inputs["FIGHT"][key] = value
            continue
        if key in ("RACE_SHARES", "TYPE_SHARES"):
            continue
        for section in ("FIGHT", "ASSUMPTIONS", "TALENTS"):
            if key in inputs[section]:
                inputs[section][key] = value
                break
        else:
            raise ValueError(f"Unknown encounter input: {key}")
    inputs["ASSUMPTIONS"]["TYPE_SHARES"] = with_listed(type_shares(data), fight_overrides.get("TYPE_SHARES"))
    # Races an item line names (Trolls) are not creature types; pipeline/creature_races.py measures their share of
    # the profile's attackers by creature ID.
    if fight_overrides.get("RACE_SHARES"):
        inputs["ASSUMPTIONS"]["RACE_SHARES"] = dict(fight_overrides["RACE_SHARES"])
    inputs["ASSUMPTIONS"]["ITEM_RATES"] = item_effects.rates(inputs)
    return inputs


def type_shares(data):
    """Share of the recorded enemies of each creature type, from the export's per-pull creature types (enemies the
    addon read a type for). Item effects against one type count at this share (item_effects._type_factor)."""
    counts: dict[str, int] = {}
    for p in data.get("per_pull") or []:
        if p.get("skip"):
            continue
        for kind in (p.get("creature_types") or {}).values():
            counts[kind] = counts.get(kind, 0) + 1
    total = sum(counts.values())
    return {k: v / total for k, v in counts.items()} if total else {}


def with_listed(read, listed):
    """The type shares the addon read, with the Undead and Demon shares counted by creature ID (`listed`,
    creature_targets.shares) in their place. The addon reads no types inside instances, so its readings are outdoor
    enemies. They only split what the counted types leave."""
    if listed is None:
        return read
    others = {k: v for k, v in read.items() if k not in listed}
    left = max(0.0, 1 - sum(listed.values())) / (sum(others.values()) or 1.0)
    return {**listed, **{k: v * left for k, v in others.items()}}


def _plain_replacements(items):
    """Copies without set bonuses, unscored effects, procs or hit for the tooltip comparison."""
    proxies = []
    for worn in map(enchants.base_item, items.get("equipped") or []):
        if worn.get("slot") not in PLAIN_ARMOR_SLOTS:
            continue
        stats = dict(worn.get("stats") or {})
        hit = stats.pop("Hit (1%)", 0)
        if worn.get("set_id") or worn.get("unscored") or worn.get("procs") or hit > 0:
            proxies.append(dict(name=worn["name"], equip_loc=worn.get("equip_loc"), _replacement_slot=worn["slot"],
                                stats=stats, usable=True))
    return proxies


def _regret(model, data, fight_overrides, pulls, items, bare):
    """[(owned item, situation, what selling it could cost)] of gear_regret.gaps, or [] without repeats of the stat
    values. The situation is None for the encounter as it is. An item whose effect counts more in some areas or against
    some creatures has another row for each, with every pull in such an area or against such creatures only. It has None
    for the cost where no known zone has the area. A weapon that would lose the worn one's enchant has a row for the case
    that it gets the same one: its options without enchants (bare) compare the two weapons alone.
    items are the character's items that made those options, so that an item has the same number everywhere."""
    repeats = data.get("_weight_repeats")
    if not repeats:
        return []

    def found(overrides, matched=None):
        inputs, options = encounter_inputs(model, data, overrides), bare
        if overrides is not fight_overrides:
            options = []
            model_modes.evaluate_gear(model, {**data, "items": items}, inputs, pulls, general=False, inventory=options,
                                      options_only=True)
        priced = enchant_values.with_weapon_enchants(options, inputs)
        options = [plain if plain["i"] == matched else option for plain, option in zip(options, priced)]
        return gear_regret.gaps(model, data, without_missing_spike(data, inputs), pulls, options, repeats)

    owned = {option["i"]: option["item"] for option in bare if option["item"].get("link")}
    rows: list[tuple[dict, tuple | None, dict | None]] = [
        (owned[i], None, goals) for i, goals in found(fight_overrides).items() if i in owned]
    lost = {option["i"]: worn["name"] for option in bare if option["i"] in owned
            and option["item"].get("equip_loc") in model_modes.WEAPON_LOCS
            and (worn := (option["old"] or {}).get("enchant_part"))
            and worn["name"] != (option["item"].get("enchant_part") or {}).get("name")}
    for i, name in lost.items():
        if goals := found(fight_overrides, matched=i).get(i):
            rows.append((owned[i], ("enchant", name), goals))
    special: dict[tuple, list] = {}
    for i, item in owned.items():
        for situation in gear_regret.situations(item):
            special.setdefault(situation, []).append(i)
    for (kind, name), wanted in special.items():
        zone = biomes.zone_in(name) if kind == "area" else None
        if kind == "area" and zone is None:
            rows += [(owned[i], (kind, name), None) for i in wanted]
            continue
        there = dict(ZONE=zone) if zone else dict(TYPE_SHARES={name: 1.0}, RACE_SHARES={name: 1.0})
        costs = found({**fight_overrides, **there})
        rows += [(owned[i], (kind, name), costs[i]) for i in wanted if i in costs]
    return rows


def score_profile(model_module, data, fight_overrides, pulls, *, sets_only=False, errors_table=None):
    """Score one profile using the buff-independent character and its recorded inventory.

    fight_overrides contains model fight, talent or assumption names. pulls contains
    (starting mana fraction, combat length in seconds) samples for that encounter.
    Each item and slot comparison needs a finite time to death on every pull
    for a Stamina score. The gear search considers all eligible items for
    damage, threat and mana.
    Replacements isolate the effects and hit lost by swapping an affected worn
    item for a plain one with its other modeled stats. They anchor marginal
    estimates for unrecorded plain gear, for which the tooltip excludes hit.
    """
    inputs = encounter_inputs(model_module, data, fight_overrides)

    items = data.get("items") or {}
    proxies = _plain_replacements(items)
    candidates = {**items, "bags": [*(items.get("bags") or []), *proxies]}
    inventory: list[dict] = []
    evaluated = model_modes.evaluate_gear(model_module, {**data, "items": candidates}, inputs, pulls,
                                          general=False, inventory=inventory, options_only=sets_only,
                                          score_swaps=model_modes.item_values)
    gear_args = (model_module, data, without_missing_spike(data, inputs), pulls,
                 enchant_values.with_weapon_enchants(inventory, inputs))
    plan = gear_sets.best_plan(*gear_args)
    if data.get("_run_trinkets"):
        # pipeline/score_tables.py takes this out again, once it has the values of every pull size.
        plan["run"] = dict(gear_sets.trinket_values(*gear_args), refit=partial(gear_sets.best_plan, *gear_args))
    if sets_only:
        return plan
    table = errors_table or WEIGHT_ERROR
    errors = weight_errors(evaluated["weights"], table)
    channels = effect_weights(model_module, inputs, pulls)
    rows, replacements = [], {}
    for row in evaluated["rows"]:
        slot = row["slot"]
        swapped = [x for x in (row["item"], row["old"]) if x]
        value = dict(delta=row["delta"], caveats=row["caveats"],
                     margin=with_rate_error(score_margin(errors, row.get("total") or {},
                         row.get("weapon"), table["Attack power"]),
                                            rate_error(swapped, inputs["ASSUMPTIONS"], evaluated["weights"], channels)),
                     **({"survival": row["survival"]} if row.get("survival") is not None else {}),
                     **({"scenarios": row["scenarios"]} if row.get("scenarios") else {}))
        if row["item"].get("_replacement_slot") is not None:
            replacements[slot] = value
        else:
            rows.append(dict(item=row["item"], slot=slot, equipped=row["old"], where=row["where"], **value))
    return dict(gear=plan, regret=_regret(model_module, data, fight_overrides, pulls, candidates, inventory),
                weights=evaluated["weights"], survival_weights=evaluated.get("survival_weights"),
                rows=rows, replacements=replacements,
                curves={name: [[x, s + inputs["ASSUMPTIONS"]["LAM"] * t, s] for x, s, t in points]
                        for name, points in inputs.get("event_weights", {}).get("curves", {}).items()},
                weight_errors=errors, weapon_preview=weapon_preview(model_module, data, inputs, pulls),
                enchants=enchant_values.values(model_module, data, inputs, pulls, errors, model_modes.item_values),
                worn=worn_values(model_module, data, inputs, pulls, errors, table["Attack power"]),
                auras=aura_values(model_module, data, inputs, pulls),
                effect_rates=effect_rates(inputs), effect_weights=channels,
                line_values=line_values.values_for(inputs, evaluated["weights"], channels),
                line_errors=line_values.errors_for(inputs, evaluated["weights"], channels, errors))


# A unit of each item channel the addon prices effects of unscored items in; sized so the change is well above
# the model's rounding and small against the fight (Stamina equivalents are per unit).
EFFECT_UNITS = {"Item physical damage per s": 10.0, "Item Holy damage per s": 10.0, "Item magic damage per s": 10.0,
                "Guardian damage per s": 10.0,
                "Proc healing per s": 5.0, "Use healing per s": 5.0,
                "Absorb per s": 5.0, "Extra attack chance": 0.05, "Threat (%)": 1.0,
                "Incoming damage (%)": -1.0, "Enemy armor": -100.0, "Health": 100.0}
RATE_KEYS = ("hits", "spells", "attacks", "struck", "blocks", "weapon_speed", "t_pull", "interval",
             "n_mobs", "feared_s",
             "fear_pulls", "boss")


def effect_rates(inputs):
    """The event rates of item_effects.rates the addon needs, rounded for the data file."""
    r = inputs["ASSUMPTIONS"].get("ITEM_RATES") or item_effects.rates(inputs)
    out = {k: round(float(r[k]), 4) for k in RATE_KEYS}
    if r.get("use_band"):
        out["use_band"] = r["use_band"]
    return out


def effect_weights(model, inputs, pulls):
    """Stamina equivalents of one unit of each item channel in EFFECT_UNITS, for the addon's estimates."""
    swaps = {k: {k: u} for k, u in EFFECT_UNITS.items()}
    vals = model_modes.item_values(model, inputs, pulls, swaps)
    return {k: round(vals[k] / EFFECT_UNITS[k], 4) for k in swaps if k in vals}


def weapon_preview(model, data, inputs, pulls):
    """Marginal value of +1 weapon DPS and +0.1 seconds at constant weapon DPS."""
    main = next((r for r in data["items"]["equipped"] if r.get("slot") == 16), None)
    if not model_modes.complete_weapon(main) or any(sheet_value(data, k) is None for k in ("W_MIN", "W_MAX", "SPEED")):
        return
    assert main is not None  # complete_weapon requires a worn main hand.
    w = main["weapon"]
    speed = w["speed"]
    dps = (w["min"] + w["max"]) / (2 * speed)
    inputs = without_missing_spike(data, inputs)
    chars = {}
    for key, damage, seconds in (("dps", dps + 1, speed), ("speed", dps, speed + .1)):
        new = dict(min=damage * seconds, max=damage * seconds, speed=seconds)
        chars[key] = model_modes.weapon_char(inputs["CHAR"], w, new)
    try:
        values = model_modes.swap_values(model, inputs, pulls, {"dps": {}, "speed": {}}, chars, general=False)
    except model.SurvivalRateError:
        return
    return dict(dps=dps, speed=speed, per_dps=values["dps"], per_second=values["speed"] * 10)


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


without_missing_spike = enchant_values.without_missing_spike


SKIPPED_SLOTS = (4, 19)     # shirt and tabard


def _worn_loss(worn, data, inputs, sets, resolve, zero_misses):
    """(stats lost by taking worn off, caveats, the character with bare hands for a weapon or None, its swimming
    stats, whether it has land or swim lines) for worn_values."""
    a = inputs["ASSUMPTIONS"]
    char = None
    land, swim = model_modes.land_and_swim(worn)
    lose = model_modes.plus(worn.get("stats"), model_modes.use_effect_stats(worn, a), land)
    notes = []
    if item_lines.has_eye(worn):
        lose["Cursed Murloc Eye"] = 1
        notes.append(item_lines.eye_note(a.get("MURLOC_SHARE", 0.)))
    loss, unknown = model_modes.set_loss(worn, {}, sets, resolve, a)
    if loss:
        lose = model_modes.plus(lose, loss["stats"])
        notes += [model_modes.effect_caveat(t, lost=True) for t in loss["unscored"]]
    if unknown:
        notes.append("Set bonus threshold unknown")
    loc = worn.get("equip_loc")
    if loc in model_modes.WEAPON_LOCS or loc == "INVTYPE_2HWEAPON":
        if (worn.get("weapon") and worn["weapon"].get("speed")
                and all(sheet_value(data, k) is not None for k in ("W_MIN", "W_MAX", "SPEED"))):
            w = worn["weapon"]
            char = model_modes.weapon_char(inputs["CHAR"], w, model_modes.UNARMED)
            notes.append("Damage and speed counted against bare hands")
        else:
            notes.append("Weapon damage and speed not counted")
    elif loc == "INVTYPE_SHIELD":
        notes.append("Shield block chance and Holy Shield not counted")
    hit = lose.get("Hit (1%)", 0)
    if hit > 0 and zero_misses and not inputs.get("event_weights", {}).get("curves"):
        notes.append(f"Counts its {hit:g}% hit as if you were right at the hit cap")
    notes += model_modes.unscored_caveats(worn)
    return lose, notes, char, swim, bool(swim or land)


def _removal_scores(model_module, inputs, pulls, removals, chars, swaps, caveats):
    """Score removals on the original sheet and weapon changes against their own sheets."""
    survival: dict[object, float] = {}
    vals = model_modes.item_values(model_module, inputs, pulls, removals, survival=survival)
    for key, c1 in chars.items():
        try:
            vals[key] = model_modes.swap_values(model_module, inputs, pulls, {key: swaps[key]}, {key: c1},
                                                general=False, survival=survival)[key]
        except model_module.SurvivalRateError:
            # If the bare-hands comparison fails, keep the stats-only value when available.
            if key in removals:
                caveats[key] = ["Weapon damage and speed not counted"
                                if n == "Damage and speed counted against bare hands" else n for n in caveats[key]]
    return vals, survival


def _add_summons(worn_items, vals, out):
    for w in worn_items:
        extra = model_modes.summon_value(w, vals)
        if w["slot"] in out and extra:
            out[w["slot"]]["value"] += extra
            out[w["slot"]]["caveats"].append(f"Counts its summoned weapon at {extra:+.1f}")


def worn_values(model_module, data, inputs, pulls, errors=None, weapon_error=WEAPON_ERROR):
    """Each worn item's own value: what you would lose by taking it off and leaving the slot empty, in Stamina
    equivalents for this encounter. It counts the item's stats (a shield's armor and block value included), use
    effect and the scored set bonuses it holds up, without its enchant (enchant_values scores that). A weapon's damage
    and speed count against bare hands (model_modes.UNARMED, without Holy Strike, which needs a weapon). A shield's
    block chance and Holy Shield are left out, as the caveat says. Like the upgrade comparisons, a use effect counts
    as a change from a baseline without it."""
    items = data.get("items") or {}
    inputs = without_missing_spike(data, inputs)
    swaps, caveats, chars, swim_keys = _worn_swaps(data, inputs, items)
    if not swaps:
        return {}
    worn_items = [w for w in items.get("equipped") or [] if w.get("slot") in swaps]
    main = next((w for w in items.get("equipped") or [] if w.get("slot") == 16), None)
    summoned, summon_chars = model_modes.summon_swaps(inputs, worn_items, main)
    swaps.update(summoned)
    chars.update(summon_chars)
    removals = {k: v for k, v in swaps.items() if not isinstance(k, str)}
    vals, survival = _removal_scores(model_module, inputs, pulls, removals, chars, swaps, caveats)
    # A weapon's value against bare hands includes its damage and speed, so its whole value takes the weapon error.
    out = {slot: dict(value=-vals[slot], caveats=caveats[slot],
                      **({"survival": -survival[slot]} if slot in survival else {}),
                      **({"margin": score_margin(errors, swaps[slot], -vals[slot] if slot in chars else 0.0,
                                                 weapon_error)}
                         if errors is not None else {}))
           for slot in removals if slot in vals}
    _add_summons(worn_items, vals, out)
    scenarios = model_modes.stack_values(model_module, inputs, pulls, removals, chars, model_modes.item_values)
    for label, values in scenarios:
        for slot, value in values.items():
            if slot in out:
                out[slot].setdefault("scenarios", []).append(dict(label=label, value=-value - out[slot]["value"]))
    _add_water_values(model_module, data, inputs, pulls, out, (swaps, chars, swim_keys))
    return out


def _worn_swaps(data, inputs, items):
    """(removal by slot, caveats by slot, bare-hands character by slot, swim speed keys by slot) of each worn item,
    without its enchant."""
    a = inputs["ASSUMPTIONS"]
    zero_misses = all(a.get(k) == 0 for k in ("OWN_MISS", "JUDGE_MISS", "CONS_MISS"))
    sets = {s["set_id"]: s for s in items.get("sets") or []}
    resolve = a.get("KROLDOK_HEAL_PER_BLOCK")
    swaps, caveats, chars, swim_keys = {}, {}, {}, {}
    for worn in map(enchants.base_item, items.get("equipped") or []):
        slot = worn.get("slot")
        if slot is None or slot in SKIPPED_SLOTS:
            continue
        lose, notes, char, swim, situational = _worn_loss(worn, data, inputs, sets, resolve, zero_misses)
        if situational:
            swim_keys[slot] = swim
        if char is not None:
            chars[slot] = char
        swaps[slot] = {k: -v for k, v in lose.items()}
        caveats[slot] = notes
    return swaps, caveats, chars, swim_keys


def _add_water_values(model_module, data, inputs, pulls, out, removal):
    """In water: the same removal with the swim speed, against your speed in water, as a scenario row."""
    swaps, chars, swim_keys = removal
    water = {slot: model_modes.plus(swaps[slot], swim, sign=[1, -1]) for slot, swim in swim_keys.items()}
    water = {s: v for s, v in water.items() if s in out and model_modes.differs_in_water(v, data)}
    vals_w = model_modes.water_values(model_module, inputs, data, pulls, water, chars, general=False)
    for slot in water:
        if slot not in vals_w:
            out[slot]["caveats"].append("Underwater value not available")
    for slot, value in vals_w.items():
        out[slot].setdefault("scenarios", []).append(dict(
            label=model_modes.swim_label(swim_keys[slot]), value=-value - out[slot]["value"]))


PRIMARY = ("Strength", "Agility", "Stamina", "Intellect", "Spirit")


def _fresh_blessings(d, swaps, pulls, result, costs):
    """Include fresh casts only when the same pulls can afford every blessing."""
    caps = {}
    paid = {}
    if costs and all(costs.get(name, 0) > 0 for name in result):
        caps = {name: d["CHAR"]["MANA"] + delta.get("Intellect", 0) * d["ASSUMPTIONS"]["MANA_PER_INT"]
                for name, delta in swaps.items()}
        # Keep the same pulls for all choices. A larger mana pool is not a free refill.
        if min(caps.values()) > 0 and min(s for s, _ in pulls) * caps["off"] >= max(costs[n] for n in result):
            paid = {name: dict(cost=costs[name], threat=0, speed=0, sustain=0) for name in result}

    return paid, caps


def _unmeasured_blessings(model_module, d, pulls, choices, costs):
    swaps = {name: delta for name, (_, delta) in choices.items()}
    result = {name: dict(spell_id=spell, threat=0, speed=0, sustain=0)
              for name, (spell, _) in choices.items() if name != "off"}
    paid, caps = _fresh_blessings(d, swaps, pulls, result, costs)

    def accumulate(effect, on, off):
        effect["threat"] += (on["threat"] - off["threat"]) / len(pulls)
        effect["speed"] += (on["dps"] - off["dps"]) / len(pulls)
        if on["mana_left"] is None or off["mana_left"] is None:
            effect.pop("sustain", None)
        elif "sustain" in effect:
            effect["sustain"] += (on["mana_left"] - off["mana_left"]) / len(pulls)

    for start, duration in pulls:
        # Primary stat changes already include Kings, unlike raw item points.
        a = dict(d["ASSUMPTIONS"], KINGS=1, START_MANA=start, T_PULL=duration)
        rows = model_module.model(c=d["CHAR"], f=d["FIGHT"], t=d["TALENTS"], a=a,
                                  swaps=swaps, swaps_only=True, threat_only=True)["swaps"]
        off = rows["off"]
        for name, effect in result.items():
            accumulate(effect, rows[name], off)
            if paid and off["mana_left"] is not None:
                fraction = (start * caps["off"] - costs[name]) / caps[name]
                fresh = model_module.model(c=d["CHAR"], f=d["FIGHT"], t=d["TALENTS"],
                                           a=dict(a, START_MANA=min(1, fraction)), swaps={name: swaps[name]},
                                           swaps_only=True, threat_only=True)["swaps"][name]
                accumulate(paid[name], fresh, off)
    if all("sustain" in row for row in result.values()):
        for name, values in paid.items():
            result[name]["fresh"] = values
    return result


def _unmeasured_auras(model_module, d, pulls, learned, swaps):
    swaps = {"off": {}, **swaps}
    effects = {name: dict(spell_id=entry[0], threat=0, speed=0, survival=0) for name, entry in learned.items()}
    for start, duration in pulls:
        a = dict(d["ASSUMPTIONS"], RET=False, START_MANA=start, T_PULL=duration)
        results = model_module.model(c=d["CHAR"], f=d["FIGHT"], t=d["TALENTS"], a=a,
                                     swaps=swaps, swaps_only=True, threat_only=True)["swaps"]
        off = results["off"]
        for name, row in effects.items():
            on = results[name]
            row["threat"] += (on["threat"] - off["threat"]) / len(pulls)
            row["speed"] += (on["dps"] - off["dps"]) / len(pulls)
            # Do not award survival credit for increasing an existing healing surplus.
            row["survival"] += (max(0, off["net_dtps"]) - max(0, on["net_dtps"])) / len(pulls)
    return effects


def _as_points(change, kings):
    """A blessing's change in sheet stats as item points: the measured price of a primary stat point carries
    Blessing of Kings' multiplier (stat_changes.stat_steps), which a sheet value already holds."""
    return {k: v / kings if k in PRIMARY else v for k, v in change.items()}


def blessing_effects(model_module, data, fight, pulls, choices, costs=None):
    """Each learned blessing's change against no blessing on the encounter's simulator measurements: threat and
    damage per second (threat, speed) and mana left at a pull's end (sustain). With every cast's cost known and the
    recorded pulls' starting mana enough for each, also the same with the cast paid from that mana (fresh), priced
    with the measured value of mana at the pull's start ("Use mana per pull")."""
    if not pulls or not choices or "off" not in choices:
        return {}
    d = without_missing_spike(data, encounter_inputs(model_module, data, fight))
    kings = d["ASSUMPTIONS"].get("KINGS") or 1.0
    swaps = {name: _as_points(delta, kings) for name, (_, delta) in choices.items()}
    moved = event_weights.outcomes(model_module, d, swaps)
    mana = event_weights.outcomes(model_module, d, {"cast": {"Use mana per pull": -1.0}}).get("cast")
    if moved.keys() != choices.keys() or (costs and mana is None):
        return _unmeasured_blessings(model_module, d, pulls, choices, costs)
    off = moved["off"]
    result = {}
    for name, (spell, _) in choices.items():
        if name == "off":
            continue
        threat, dps, _, spend = (x - y for x, y in zip(moved[name], off))
        result[name] = dict(spell_id=spell, threat=threat, speed=dps, sustain=-spend)
    if (mana is not None and costs and result and all(costs.get(name, 0) > 0 for name in result)
            and min(start for start, _ in pulls) * d["CHAR"]["MANA"] >= max(costs[n] for n in result)):
        for name, row in result.items():
            paid = [costs[name] * x for x in mana]
            row["fresh"] = dict(cost=costs[name], threat=row["threat"] + paid[0], speed=row["speed"] + paid[1],
                                sustain=row["sustain"] - paid[3])
    return result


def aura_effects(model_module, data, fight, pulls, learned):
    """Each learned aura's change against no aura on the encounter's simulator measurements, per second: threat,
    damage (speed) and damage taken removed (survival)."""
    inputs = encounter_inputs(model_module, data, fight)
    d = without_no_aura(data, without_missing_spike(data, inputs))
    if not learned or d is None or not pulls:
        return {}
    swaps: dict[str, dict[str, float]] = {}
    for name, (_, stat, points) in learned.items():
        if stat == "Armor":
            points /= d["TALENTS"].get("TOUGHNESS", 1) or 1
        swaps[name] = {stat: points}
    moved = event_weights.outcomes(model_module, d, swaps)
    missing = {k: swaps[k] for k in learned if k not in moved}
    result = _unmeasured_auras(model_module, d, pulls, {k: learned[k] for k in missing}, missing) if missing else {}
    result.update({name: dict(spell_id=learned[name][0], threat=row[0], speed=row[1], survival=-row[2])
                   for name, row in moved.items()})
    return result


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
    resist: dict[str, dict[str, float]] = {
        f"{stat} +{n}": {stat: n} for stat in RES_AURA_STATS for n in RES_AURA_POINTS
    }
    resist.update({f"Devotion Aura +{n}": {"Armor": n / toughness} for n in DEVOTION_ARMOR})
    swaps = {"Retribution Aura": {"Retribution Aura": 1}, "armor": {"Armor": 100 / toughness}, **resist}
    try:
        vals = model_modes.swap_values(model_module, off, pulls, swaps, general=False)
    except model_module.SurvivalRateError:
        # A hypothetical resistance rank can cover all net damage even when the ranks learned do not.
        vals = {}
        for name, change in swaps.items():
            try:
                vals.update(model_modes.swap_values(model_module, off, pulls, {name: change}, general=False))
            except model_module.SurvivalRateError:
                if name in ("Retribution Aura", "armor"):
                    return None
    return {"Retribution Aura": vals["Retribution Aura"], "Armor per point": vals["armor"] / 100,
            **{k: vals[k] for k in resist if k in vals}}
