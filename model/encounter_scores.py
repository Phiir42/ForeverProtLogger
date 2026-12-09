"""Score full loadout swaps for one encounter against the exported loadout."""
import model_modes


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
    return dict(weights=evaluated["weights"], rows=rows, replacements=replacements)
