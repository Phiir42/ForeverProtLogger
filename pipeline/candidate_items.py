"""Item records for the candidate lists (config/candidates/*.yaml) and the per-item scores the addon reads for them.

A candidate list gives each item's name, Wowhead id, equip_loc and stats in the model's stat names.
build_item_scores.py scores the list as hypothetical bag items and keeps the scores by item id in the table's
catalog, so a tooltip for a listed item the character does not carry shows a full model score instead of the
addon's stat estimate. prescore_items.py and gear_plan.py score the same records for their reports.
"""
import re

import fpl_items

PLACEHOLDER_ID = 990000     # candidate ids: 990001, 990002, ... (real ids aren't needed to score)


def effect_line(text):
    """A candidate list's effect line as the game prints it: Wowhead's text drops "Equip: " from equip effects
    (item_effects.parse reads the "(Proc chance: ..., ... cooldown)" Wowhead appends)."""
    if re.match(r"^(?:Equip|Use|Chance on hit|Set|\(\d\) Set):", text):
        return text
    return "Equip: " + text


def records(spec, spike_per_block):
    """Item records in the export's shape, from the candidate list."""
    out = []
    for i, it in enumerate(spec.get("items") or [], start=1):
        stats = dict(it.get("stats") or {})
        unscored = list(it.get("unscored") or [])
        per_block = it.get("stats_per_block_damage")
        if per_block:
            stats["Shield spike damage"] = per_block / spike_per_block
        item_id = PLACEHOLDER_ID + i
        rec = dict(name=it["name"], item_id=item_id, link=f"|Hitem:{item_id}::::::::|h[{it['name']}]|h",
                   slot=None, equip_loc=it["equip_loc"], req_level=it.get("req_level"), usable=True,
                   stats=stats, enchant={}, unscored=unscored, set_id=None, set_name=None, set_lines=[],
                   weapon=it.get("weapon"), temp_enchants=None, equip_limit=it.get("equip_limit", 0),
                   source=it.get("from"))
        if "mithril_spike" in it:
            rec["mithril_spike"] = it["mithril_spike"]
        effects, unread = fpl_items.read_effects([effect_line(u) for u in unscored if not u.startswith("Set bonuses of ")],
                                          name=it["name"])
        rec["unscored"] = [u for u in unscored if u.startswith("Set bonuses of ")] + [
            u for u in unscored if effect_line(u) in unread]
        if effects:
            rec["effects"] = effects
            procs = [e["text"] for e in effects if fpl_items.assumed_rate(e)]
            if procs:
                rec["procs"] = procs
        out.append(rec)
    return out


def catalog(cache, cands, spec):
    """Take the candidates' rows out of cache["items"] and return them as {Wowhead item id: entry}. Candidates
    without an id stay out of the catalog; their rows are dropped, since they are not in the character's bags."""
    out = {}
    for i, (rec, it) in enumerate(zip(cands, spec.get("items") or []), start=1):
        entry = cache["items"].pop(f"item:{PLACEHOLDER_ID + i}:0:0:0:0:0:0", None)
        if entry and isinstance(it.get("id"), int):
            out[it["id"]] = entry
    return out
