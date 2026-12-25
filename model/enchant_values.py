"""Each enchant's value on its own for one encounter, in Stamina equivalents.

Item comparisons leave enchants out (enchants.base_item), so the tooltip shows an enchant's value as its own line.
An enchant on worn gear is valued as what you would lose by taking it off the item it is on; any other enchant (on a
bag or bank item, or in the catalogue of config/enchants.yaml) as what it would add to your sheet. Neither is net
of an enchant it would replace: the addon takes the difference where it compares two.
"""
from model import enchants
from model import item_effects
from model import model_modes
from model import item_lines


PROCS_COUNTED = "Procs counted at their rates"


def without_missing_spike(data, inputs):
    """The inputs with no Mithril Spike damage when the worn shield has no spike."""
    equipped = {r.get("slot"): r for r in (data.get("items") or {}).get("equipped") or []}
    shield = equipped.get(17)
    if shield and shield.get("equip_loc") == "INVTYPE_SHIELD" and model_modes.mithril_spike(shield) is False:
        return {**inputs, "ASSUMPTIONS": {**inputs["ASSUMPTIONS"], "SPIKE_DMG": 0}}
    return inputs


def parts(data):
    """{key: enchant part} for each distinct enchant: worn gear first (worn=True), then bags and bank, then the
    catalogue (data["enchant_catalog"], enchants.catalog_records, with the slots each goes on)."""
    items = data.get("items") or {}
    out = {}
    for where in ("equipped", "bags", "bank"):
        for r in items.get(where) or []:
            part = enchants.enchant_part(r)
            if part and part["key"] not in out:
                out[part["key"]] = dict(part, worn=where == "equipped")
    for r in data.get("enchant_catalog") or []:
        part = enchants.enchant_part(r)
        if not part:
            continue
        if part["key"] in out:
            out[part["key"]]["slots"] = r.get("catalog_slots")
        else:
            out[part["key"]] = dict(part, worn=False, slots=r.get("catalog_slots"))
    return out


def change(part, assumptions, spike_dmg):
    """(model stat change of adding the enchant, caveats for what the change leaves out)."""
    rates = assumptions.get("ITEM_RATES")
    effects = item_effects.stats_for(part["effects"], rates) if rates and part["effects"] else {}
    moves = item_lines.movement_stats(dict(unscored=part["texts"]))
    land = {k: v for k, v in moves.items() if k != "Swim speed (%)"}
    out = model_modes.plus(part["stats"], effects, land)
    caveats = []
    if part["spike"]:
        out["Shield spike damage"] = spike_dmg
        if not spike_dmg or not assumptions.get("SPIKE_PER_BLOCK"):
            caveats.append("No calibrated spike damage in these inputs")
    if moves.get("Swim speed (%)"):
        caveats.append("Underwater value not counted")
    effect_texts = {e.get("text") for e in part["effects"]}
    for t in part["texts"]:
        read = (t in effect_texts or enchants.MITHRIL_SPIKE.match(t) or enchants.SLAYING.match(t)
                or enchants.WEAPON_DAMAGE.match(t)
                or (item_lines.movement_line(t) and t not in part["partial"]))
        if not read:
            caveats.append(model_modes.effect_caveat(t, part=t in part["partial"]))
    if part["effects"]:
        caveats.append(PROCS_COUNTED)
    return out, caveats


def with_weapon_enchants(inventory, inputs):
    """The gear search's options, each weapon's change with the enchant it takes off you and its own (enchants_counted).
    An enchant stays on the old weapon, so a set with an unenchanted weapon is worth that much less. One that adds
    weapon damage, slays one creature type or has a part no rule reads is no whole stat change: such an option stays as
    it is, and its line says so."""
    out = []
    for option in inventory:
        parts = [(option["old"] or {}).get("enchant_part"), option["item"].get("enchant_part")]
        if option["item"].get("equip_loc") in model_modes.WEAPON_LOCS and any(parts):
            (lost, unread), (own, unread_own) = ((({}, []) if p is None else change(p, inputs["ASSUMPTIONS"], 0))
                                                 for p in parts)
            if not (any(p and (p["slaying"] or p["weapon_damage"]) for p in parts)
                    or any(caveat != PROCS_COUNTED for caveat in unread + unread_own)):
                option = dict(option, net=model_modes.plus(option["net"], own, lost, sign=[1, 1, -1]),
                              enchants_counted=True)
        out.append(option)
    return out


def _margin(errors, stats):
    if errors is None:
        return None
    return round(sum((errors.get(k, 0.0) * v) ** 2 for k, v in stats.items()) ** 0.5, 2)


def _weapon_parts(part, main, char, sign):
    """{swap key: sheet} for an enchant's weapon damage on your main hand: "damage" for a Striking enchant (taken
    off the worn weapon for a worn enchant, added otherwise) and "slaying" for a slaying enchant, the weapon with
    its damage added, which counts against one creature type only. Empty without a complete main hand."""
    if not model_modes.complete_weapon(main):
        return {}
    w, out = main["weapon"], {}
    for name, n in (("damage", (part["weapon_damage"] or 0) * sign), ("slaying", (part["slaying"] or (0, 0))[1])):
        if n:
            out[name] = model_modes.weapon_char(char, w, dict(w, min=w["min"] + n, max=w["max"] + n))
    return out


def _score_swaps(model, base, pulls, swaps, chars, score):
    """Score pure stat changes together and changes to the weapon on their own sheets."""
    survival: dict[str | tuple[str, str], float] = {}
    plain = {k: v for k, v in swaps.items() if k not in chars}
    vals = score(model, base, pulls, plain, survival=survival)
    for k, c1 in chars.items():
        try:
            vals[k] = model_modes.swap_values(model, base, pulls, {k: swaps[k]}, {k: c1}, general=False,
                                              survival=survival)[k]
        except model.SurvivalRateError:
            pass
    return vals, survival


def values(model, data, inputs, pulls, errors, score):
    """{key: dict(name, worn, value, caveats, ...)} for every enchant parts() finds. score is
    model_modes.item_values. Weapon damage counts on your worn main hand (_weapon_parts); a slaying enchant
    gets a "vs <type>s" scenario, since it counts against that creature type only."""
    found = parts(data)
    if not found:
        return {}
    spike_dmg = inputs["ASSUMPTIONS"]["SPIKE_DMG"]
    base = without_missing_spike(data, inputs)
    a = base["ASSUMPTIONS"]
    equipped = {r.get("slot"): r for r in (data.get("items") or {}).get("equipped") or []}
    main = equipped.get(model_modes.MAIN_HAND_SLOT)
    swaps, chars, caveats, signs = {}, {}, {}, {}
    for key, part in found.items():
        stats, caveats[key] = change(part, a, spike_dmg)
        signs[key] = -1 if part["worn"] else 1
        swaps[key] = {k: signs[key] * v for k, v in stats.items()}
        weapon = _weapon_parts(part, main, base["CHAR"], signs[key])
        if "damage" in weapon:      # the stats and the damage in one run on the changed sheet
            chars[key] = weapon["damage"]
        elif part["weapon_damage"]:
            caveats[key].append("Weapon damage not counted: no complete main hand")
        if "slaying" in weapon:
            swaps[("slaying", key)], chars[("slaying", key)] = {}, weapon["slaying"]
        elif part["slaying"]:
            caveats[key].append(f"Counts only against {part['slaying'][0].lower()}s: not scored")
    vals, survival = _score_swaps(model, base, pulls, swaps, chars, score)
    out = {}
    for key, part in found.items():
        if key not in vals:
            continue
        entry = dict(name=part["name"], worn=part["worn"], value=signs[key] * vals[key], caveats=caveats[key])
        if key in survival:
            entry["survival"] = signs[key] * survival[key]
        margin = _margin(errors, swaps[key])
        if margin is not None:
            entry["margin"] = margin
        if part["worn"]:
            entry.update(slot=part["slot"], item=part["item"])
        if part.get("slots"):
            entry["slots"] = list(part["slots"])
        if ("slaying", key) in vals:
            entry["scenarios"] = [dict(label=f"vs {part['slaying'][0].lower()}s", value=vals[("slaying", key)])]
        out[key] = entry
    return out
