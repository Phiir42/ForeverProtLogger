"""Item records for the candidate lists (config/candidates/*.yaml) and the per-item scores the addon reads for them.

A candidate list gives each item's name, Wowhead id, equip_loc and stats in the model's stat names.
build_item_scores.py scores the list as hypothetical bag items and keeps the scores by item id in the table's
catalog, so a tooltip for a listed item the character does not carry shows a full model score instead of the
addon's stat estimate. prescore_items.py and gear_plan.py score the same records for their reports.
"""
import re

from pipeline import fpl_items
from model import item_catalog

PLACEHOLDER_ID = 990000     # separate cache keys even when the same item is worn


def effect_line(text):
    """A candidate list's effect line as the game prints it: Wowhead's text drops "Equip: " from equip effects
    (item_effects.parse reads the "(Proc chance: ..., ... cooldown)" Wowhead appends)."""
    if re.match(r"^(?:Equip|Use|Chance on hit|Set|\(\d\) Set):", text):
        return text
    return "Equip: " + text


def set_items():
    """Index the Forever items themselves. Several Soulforge variants share a single set ID."""
    if not item_catalog.PATH.exists():
        return {}
    return {it["id"]: it for it in item_catalog.read()["items"] if it.get("set_id")}


def attach_set(rec, item):
    """The catalog gives each threshold explicitly. Active bonuses come from the worn items."""
    catalog = item_catalog.read()
    rows = [{"l": line} for line in item_catalog.set_lines(item, catalog)]
    if not rows:
        return
    sid = item["set_id"]
    bonuses = fpl_items.set_lines(item, rows)
    rec.update(set_id=sid, set_name=catalog["sets"][str(sid)]["name"], set_lines=bonuses)


def records(spec):
    """Item records in the export's shape, from the candidate list."""
    out = []
    sets = set_items()
    for i, it in enumerate(spec.get("items") or [], start=1):
        stats = dict(it.get("stats") or {})
        unscored = list(it.get("unscored") or [])
        per_block = it.get("stats_per_block_damage")
        if per_block:
            unscored.append(f"Deals {per_block:g} Physical damage every time you block.")
        key = PLACEHOLDER_ID + i
        rec = dict(name=it["name"], item_id=it.get("id") or key, link=f"|Hitem:{key}::::::::|h[{it['name']}]|h",
                   slot=None, equip_loc=it["equip_loc"], req_level=it.get("req_level"), usable=True,
                   stats=stats, enchant={}, unscored=unscored, set_id=None, set_name=None, set_lines=[],
                   weapon=it.get("weapon"), temp_enchants=None, equip_limit=it.get("equip_limit"),
                   source=it.get("from"))
        if "mithril_spike" in it:
            rec["mithril_spike"] = it["mithril_spike"]
        if it.get("id") in sets:
            attach_set(rec, sets[it["id"]])
        lines = [effect_line(u) for u in unscored if not u.startswith("Set bonuses of ")]
        effects, unread = fpl_items.read_effects(lines, item_id=it.get("id"), name=it["name"])
        rec["unscored"] = [u for u in unscored if effect_line(u) in unread or
                           (u.startswith("Set bonuses of ") and not rec["set_lines"])]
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
