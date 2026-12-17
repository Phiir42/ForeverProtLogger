#!/usr/bin/env python3
"""Build the catalog of every equippable WoW Forever item from Forever's own client data.

The source is wowsims/forever (MIT licence), which extracts Forever's game files into assets/database: db.json and
leftover_db.json hold every item the game's item tables list as wearable (Forever's own items included), and
tooltips.json and tooltips_extra.json hold every item's spells and every spell's text. This script reads those files
at a pinned commit and writes config/items/forever_items.json.gz:

- items: one record per item with its slot, armor or weapon type, required and item level, quality, its stats in the
  model's stat names, weapon damage and speed, the stats it adds against a creature type or in an area type, its set,
  and its effect lines as the game prints them ("Equip: ...", "Use: ... (2 Min Cooldown)", "Chance on hit: ...")
- sets: each set's name, pieces and bonuses ("(2) Set: ...")
- unlisted: the wearable items the tooltips name that the item tables leave out (deprecated, test and unused items),
  with their slot and effect lines, so their lines count in the coverage too

Stats the game files state as ratings are turned back into the percentages the tooltips print, at Forever's fixed
rates (assets/db_inputs/basestats-forever/CombatRatings.txt: 12 dodge, 15 parry, 5 block, 10 hit, 14 crit and 10
expertise rating to 1%, defense 1 to 1). Equip spells the game files fold into stats are not repeated as lines; the
lines left are the effects the stats do not hold. Numbers in spell texts that grow with the player are given at level
60 with no stats or talents, which is how Wowhead prints item tooltips.

Usage: python pipeline/forever_catalog.py [--source DIR] [--commit SHA] [--out config/items/forever_items.json.gz]
--source reads a local wowsims/forever assets/database folder instead of downloading the files.
"""
import argparse
import gzip
import json
import math
import re
import sys
import urllib.request
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from model import item_catalog

OUT = item_catalog.PATH
COMMIT = "bac973f933a7a1e6d1fddf366788516a19efa668"     # wowsims/forever master, read 16 December 2026
RAW = "https://raw.githubusercontent.com/wowsims/forever/{commit}/assets/database/{name}"
FILES = ("db.json", "leftover_db.json", "tooltips.json", "tooltips_extra.json")
LEVEL = 60

# proto/common.proto Stat, in the model's stat names; a rating stat carries its rating per 1%.
STATS: dict[int, str | tuple[str, int]]
STATS = {0: "Strength", 1: "Agility", 2: "Stamina", 3: "Intellect", 4: "Healing power", 5: "Spell power",
         6: "Arcane spell power", 7: "Fire spell power", 8: "Frost spell power", 9: "Spell power",
         10: "Nature spell power", 11: "Shadow spell power", 12: "Spell penetration", 13: "Spirit",
         14: "Attack power", 15: "Ranged attack power", 16: "Feral attack power", 17: ("Hit (1%)", 10),
         18: ("Crit (1%)", 14), 19: ("Haste (1%)", 10), 20: "Armor penetration", 21: ("Expertise (1%)", 10),
         22: "Defense", 23: ("Block (1%)", 5), 24: "Block value", 25: ("Dodge (1%)", 12), 26: ("Parry (1%)", 15),
         27: "Armor", 28: "Armor", 29: "Health", 30: "Mana", 31: "MP5", 32: "Arcane resistance",
         33: "Fire resistance", 34: "Frost resistance", 35: "Nature resistance", 36: "Shadow resistance",
         37: "Physical damage", 38: "Armor", 39: "HP5"}
SLOTS = {1: "INVTYPE_HEAD", 2: "INVTYPE_NECK", 3: "INVTYPE_SHOULDER", 4: "INVTYPE_CLOAK", 5: "INVTYPE_CHEST",
         6: "INVTYPE_WRIST", 7: "INVTYPE_HAND", 8: "INVTYPE_WAIST", 9: "INVTYPE_LEGS", 10: "INVTYPE_FEET",
         11: "INVTYPE_FINGER", 12: "INVTYPE_TRINKET", 14: "INVTYPE_RANGED"}
HANDS = {1: "INVTYPE_WEAPONMAINHAND", 2: "INVTYPE_WEAPON", 3: "INVTYPE_WEAPONOFFHAND", 4: "INVTYPE_2HWEAPON"}
# The game's inventory types, for the tooltip-only items (ItemTooltipData.o).
INVTYPES = {1: "INVTYPE_HEAD", 2: "INVTYPE_NECK", 3: "INVTYPE_SHOULDER", 4: "INVTYPE_BODY", 5: "INVTYPE_CHEST",
            6: "INVTYPE_WAIST", 7: "INVTYPE_LEGS", 8: "INVTYPE_FEET", 9: "INVTYPE_WRIST", 10: "INVTYPE_HAND",
            11: "INVTYPE_FINGER", 12: "INVTYPE_TRINKET", 13: "INVTYPE_WEAPON", 14: "INVTYPE_SHIELD",
            15: "INVTYPE_RANGED", 16: "INVTYPE_CLOAK", 17: "INVTYPE_2HWEAPON", 19: "INVTYPE_TABARD",
            20: "INVTYPE_ROBE", 21: "INVTYPE_WEAPONMAINHAND", 22: "INVTYPE_WEAPONOFFHAND", 23: "INVTYPE_HOLDABLE",
            25: "INVTYPE_THROWN", 26: "INVTYPE_RANGEDRIGHT", 28: "INVTYPE_RELIC"}
ARMOR = {1: "Cloth", 2: "Leather", 3: "Mail", 4: "Plate"}
WEAPONS = {1: "Axe", 2: "Dagger", 3: "Fist", 4: "Mace", 5: "Off hand", 6: "Polearm", 7: "Shield", 8: "Staff",
           9: "Sword"}
RANGED = {1: "Bow", 2: "Crossbow", 3: "Gun", 4: "Thrown", 5: "Wand", 6: "Idol", 7: "Libram", 8: "Totem", 9: "Sigil"}
MOB_TYPES = {1: "Beast", 2: "Demon", 3: "Dragonkin", 4: "Elemental", 5: "Giant", 6: "Humanoid", 7: "Mechanical",
             8: "Undead"}
AREA_TYPES = {1: "Forest and Grassland", 2: "Mountainous", 3: "Snowy", 4: "Desert", 5: "Marsh and Swamp",
              6: "Wasteland", 7: "Haunted", 8: "Cavernous", 9: "Volcanic", 10: "Strongholds and Cities", 11: "Day",
              12: "Night", 13: "Water"}
PREFIX = {0: "Use: ", 1: "Equip: ", 2: "Chance on hit: ", 5: "Use: "}

OPS = {"+": lambda a: a[0] + a[1], "-": lambda a: a[0] - a[1], "*": lambda a: a[0] * a[1],
       "/": lambda a: a[0] / a[1] if a[1] else 0, "^": lambda a: a[0] ** a[1], "neg": lambda a: -a[0],
       "max": lambda a: max(a[0], a[1]), "min": lambda a: min(a[0], a[1]), "abs": lambda a: abs(a[0]),
       "floor": lambda a: math.floor(a[0]), "clamp": lambda a: min(max(a[0], a[1]), a[2]),
       "round": lambda a: round(a[0] * 10 ** a[1]) / 10 ** a[1], "cond": lambda a: a[1] if a[0] > 0 else a[2],
       ">": lambda a: float(a[0] > a[1]), ">=": lambda a: float(a[0] >= a[1]), "<": lambda a: float(a[0] < a[1]),
       "=": lambda a: float(a[0] == a[1]), "!=": lambda a: float(a[0] != a[1]),
       "and": lambda a: float(a[0] != 0 and a[1] != 0), "or": lambda a: float(a[0] != 0 or a[1] != 0),
       "not": lambda a: float(a[0] == 0)}


def value(expr):
    """A tooltip expression (ui/sim/proto/tooltips.ts TooltipExpr) for a level-60 player with no stats or talents."""
    if isinstance(expr, (int, float)):
        return expr
    if "v" in expr:
        return LEVEL if expr["v"] == "PL" else 0
    if "t" in expr:
        return 0
    if "fx" in expr:
        return value(expr["fx"]["b"]) + sum(value(s) for s in expr["fx"].get("s", []))
    op = OPS.get(expr["o"])
    return op([value(a) for a in expr["a"]]) if op else 0


def render(segments):
    """A tooltip text from its segments, as renderTooltipText writes it."""
    out = []
    for s in segments or []:
        if isinstance(s, str):
            out.append(s)
        elif "if" in s:
            out.append(render((s["y"] if value(s["if"]) else s["n"]) or []))
        else:
            v = value(s["n"])
            text = f"{abs(v) if s.get('abs') else v:.{s['p']}f}"
            out.append(str(float(text)).rstrip("0").rstrip(".") if s.get("t") else text)
    return re.sub(r"^[ \n]+|[ \n]+$", "", re.sub(r" {2,}", " ", "".join(out)))


def cooldown_text(ms):
    """A use effect's cooldown as Wowhead prints it, "(30 Sec Cooldown)", "(1 Min, 30 Sec Cooldown)"."""
    s = ms / 1000
    if s >= 3600 and s % 3600 == 0:
        return f"({int(s // 3600)} Hrs Cooldown)" if s > 3600 else "(1 Hour Cooldown)"
    if s >= 60:
        m, r = divmod(int(s), 60)
        return f"({m} Min, {r} Sec Cooldown)" if r else f"({m} Min Cooldown)"
    return f"({s:g} Sec Cooldown)"


def model_stats(raw):
    """{model stat: amount} from a {Stat index: amount} map."""
    out: dict[str, float] = {}
    for k, v in (raw or {}).items():
        name = STATS.get(int(k), f"Stat {k}")
        if isinstance(name, tuple):
            name, per = name
            v = round(v / per, 2)
        out[name] = round(out.get(name, 0) + v, 2)
    return out


def effect_lines(tooltip, spells):
    """The item's spells as the game prints them, leaving out a spell with no text (an aura the item's stats
    already hold) and the spell a recipe teaches."""
    out = []
    for trigger, spell, cooldown, *_ in tooltip.get("e") or []:
        if trigger == 6:
            continue
        text = render((spells.get(str(spell)) or {}).get("d"))
        if not text:
            continue
        line = PREFIX.get(trigger, "") + text
        if cooldown and trigger in (0, 5):
            line += " " + cooldown_text(cooldown)
        out.append(line)
    return out


def slot_of(item):
    """The item's equip location (the game's INVTYPE name)."""
    if item.get("type") == 13:
        if item.get("weaponType") == 7:
            return "INVTYPE_SHIELD"
        if item.get("weaponType") == 5:
            return "INVTYPE_HOLDABLE"
        return HANDS.get(item.get("handType"), "INVTYPE_WEAPON")
    if item.get("type") == 14 and item.get("rangedWeaponType") in (6, 7, 8, 9):
        return "INVTYPE_RELIC"
    return SLOTS.get(item.get("type"), "")


def _conditional_stats(rec, scaling):
    vs = {}
    for row in scaling.get("mobTypeStats") or []:
        for mob in row.get("mobTypes") or []:
            vs[MOB_TYPES.get(mob, str(mob))] = model_stats(row.get("stats"))
    if vs:
        rec["stats_vs"] = vs
    areas = {AREA_TYPES.get(row.get("areaType"), str(row.get("areaType"))): model_stats(row.get("stats"))
             for row in scaling.get("areaStats") or []}
    if areas:
        rec["stats_in_area"] = areas


def _proc_and_sources(rec, item):
    rate = item.get("procRate")
    if rate and rate.get("rate"):
        rec["proc_rate"] = {"ppm" if rate.get("kind") == 1 else "chance": rate["rate"] if rate.get("kind") == 1
                            else rate["rate"] / 100, "status": rate.get("status", 0)}
    zones = sorted({src[k].get("zoneId") for src in item.get("sources") or [] for k in src
                    if isinstance(src[k], dict) and src[k].get("zoneId")})
    if zones:
        rec["zones"] = zones


def item_record(item, tooltip, spells):
    """One catalog record from an item database row and its tooltip row."""
    scaling = (item.get("scalingOptions") or {}).get("0") or {}
    rec = {"id": item["id"], "name": item["name"], "quality": item.get("quality", 0), "equip_loc": slot_of(item),
           "req_level": item.get("reqLvl", 0), "item_level": scaling.get("ilvl", 0),
           "stats": model_stats(scaling.get("stats"))}
    kind = (ARMOR.get(item.get("armorType")) if item.get("type") not in (2, 11, 12, 13, 14) else None) \
        or WEAPONS.get(item.get("weaponType")) or RANGED.get(item.get("rangedWeaponType"))
    if kind:
        rec["subclass"] = kind
    if item.get("weaponSpeed"):
        rec["weapon"] = {"min": scaling.get("weaponDamageMin", 0), "max": scaling.get("weaponDamageMax", 0),
                         "speed": item["weaponSpeed"]}
    _conditional_stats(rec, scaling)
    lines = effect_lines(tooltip, spells)
    if lines:
        rec["lines"] = lines
    if tooltip.get("w"):
        rec["stats_from_lines"] = model_stats(tooltip["w"])
    for key, field in (("setId", "set_id"), ("unique", "unique"), ("classAllowlist", "classes"),
                       ("factionRestriction", "faction")):
        if item.get(key):
            rec[field] = item[key]
    _proc_and_sources(rec, item)
    return rec


def load(source, commit):
    """{file name: parsed JSON} from a local folder or the pinned commit on GitHub."""
    out = {}
    for name in FILES:
        if source:
            out[name] = json.loads((Path(source) / name).read_text(encoding="utf-8"))
        else:
            with urllib.request.urlopen(RAW.format(commit=commit, name=name), timeout=120) as r:
                out[name] = json.loads(r.read().decode("utf-8"))
    return out


def build(files, commit):
    """The catalog dict from the four source files."""
    db, left = files["db.json"], files["leftover_db.json"]
    tips, extra = files["tooltips.json"], files["tooltips_extra.json"]
    spells = {**extra["spells"], **tips["spells"]}
    titems = {**extra["items"], **tips["items"]}
    items = [item_record(it, titems.get(str(it["id"])) or {}, spells) for it in db["items"] + left["items"]]
    known = {it["id"] for it in items}
    unlisted = []
    for sid, tip in titems.items():
        if int(sid) in known or tip.get("o") not in INVTYPES:
            continue
        rec = {"id": int(sid), "name": tip.get("n", ""), "equip_loc": INVTYPES[tip["o"]],
               "req_level": tip.get("r", 0), "item_level": tip.get("l", 0)}
        lines = effect_lines(tip, spells)
        if lines:
            rec["lines"] = lines
        unlisted.append(rec)
    sets = {sid: {"name": s["n"], "pieces": s["p"],
                  "bonuses": [[n, render((spells.get(str(sp)) or {}).get("d"))] for n, sp in s["b"]]}
            for sid, s in tips["sets"].items()}
    items.sort(key=lambda r: r["id"])
    unlisted.sort(key=lambda r: r["id"])
    return {"source": f"wowsims/forever {commit} assets/database (Forever client data, MIT licence)",
            "items": items, "sets": sets, "unlisted": unlisted}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--source", help="a local wowsims/forever assets/database folder")
    ap.add_argument("--commit", default=COMMIT, help="the wowsims/forever commit to download from")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args(argv)
    catalog = build(load(args.source, args.commit), args.commit)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(catalog, separators=(",", ":"), sort_keys=True).encode("utf-8")
    with open(args.out, "wb") as f:
        f.write(gzip.compress(data, mtime=0))
    print(f"{len(catalog['items'])} items, {len(catalog['unlisted'])} unlisted, {len(catalog['sets'])} sets "
          f"-> {args.out} ({args.out.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
