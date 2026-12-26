"""Read the catalog of every equippable WoW Forever item (config/items/forever_items.json.gz, written by
pipeline/forever_catalog.py) and pick the items near a level.

An item's level for the window is its required level, or its item level less 5 when the game gives no required
level (quest rewards and vendor items often carry none)."""
import gzip
import json
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "config" / "items" / "forever_items.json.gz"
WINDOW = 10       # judgement: items 10 levels either side of yours are the ones you meet in dungeons and quests
_cache: dict[Path | str, dict] = {}


def read(path=PATH):
    """The catalog: {"items": [...], "unlisted": [...], "sets": {id: {...}}}."""
    path = Path(path)
    if path not in _cache:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            _cache[path] = json.load(f)
    return _cache[path]


def item_level_for_window(item):
    return item.get("req_level") or max(1, (item.get("item_level") or 0) - 5)


def items_near(level, window=WINDOW, path=PATH):
    """Catalog items (not the unlisted ones, which no player can get) within window levels of level, and every trinket
    below: a trinket's effect, unlike armor and stats, can stay worth wearing for many levels (Golden Banana, item
    level 50, left the window at 56)."""
    if not Path(path).exists():
        return []
    return [it for it in read(path)["items"]
            if abs(item_level_for_window(it) - level) <= window
            or it.get("equip_loc") == "INVTYPE_TRINKET" and item_level_for_window(it) < level]


def conditional_lines(item):
    """The "Equip:" lines of the stats an item gives against one creature type, as the game prints them. The catalog holds
    them as numbers (stats_vs), so without these the model knows no such line ("+21 Attack Power against Demons.", Shard
    of the Splithooves). Items whose own lines already state the bonus have none here. The wording for Mechanical enemies
    is unknown, so they are left out."""
    out = []
    for kind, stats in (item.get("stats_vs") or {}).items():
        if kind == "Mechanical" or any(f"against {kind}" in x or f"to {kind}" in x for x in item.get("lines") or ()):
            continue
        name = kind if kind in ("Undead", "Dragonkin") else kind + "s"
        if stats.get("Attack power"):
            out.append(f"Equip: +{stats['Attack power']:g} Attack Power against {name}.")
        if stats.get("Spell power"):
            out.append(f"Equip: Increases damage done to {name} by magical spells and effects by up to "
                       f"{stats['Spell power']:g}.")
    return out


def set_lines(item, catalog):
    """The "(n) Set: ..." lines of the item's set, or []."""
    s = catalog["sets"].get(str(item.get("set_id"))) if item.get("set_id") else None
    return [f"({n}) Set: {text}" for n, text in s["bonuses"]] if s else []
