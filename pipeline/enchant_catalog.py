"""Writes the enchant catalogue: enchants a protection paladin can put on gear, scored per profile beside the ones on
your items so the tooltip can name an enchant's value and the alternatives for a slot (enchants.catalog_records reads
it).

config/enchants.yaml holds the list. Each entry is one enchant effect (the enchant ID in an item link) with the
inventory slots it can go on and what it gives. Regenerate it from wowsims/forever's item database (MIT licence,
assets/database/db.json, which carries Forever's enchant effect IDs and stats) with

    python pipeline/enchant_catalog.py --wowsims <path to db.json> --out config/enchants.yaml

Enchants another class uses and those of a later content phase are left out (CLASS, PHASE). An entry's level is the
character level its armor kit needs, read from tooltips.json beside db.json; score_tables skips it below that level.

Entries whose effect the model has no rule for (Lifestealing, Icy Chill, Unholy Weapon, Recovery, Revelation, Insight,
slaying, two-hand, ranged, resistance and profession enchants) are left out by WANTED; EXTRA adds the effects the
database lists without stats.
"""
import argparse
import json
import re
from pathlib import Path

import yaml

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from model import enchants

PATH = enchants.CATALOGUE

CLASS = 2               # Paladin, in classAllowlist (Zul'Gurub's head and leg enchants each go to one class)
LEVEL = 50              # the list serves a character of at least this level: a kit it can use hides the weaker ones
PHASE = 1               # the content phase that is open; raise it and regenerate the list when the next one opens

# wowsims proto Stat index -> the model's stat. Spell damage and Holy damage both count as Spell power: a
# protection paladin's spell damage is Holy (judgement). Healing power has no model stat and is left out.
STATS = {0: "Strength", 1: "Agility", 2: "Stamina", 3: "Intellect", 5: "Spell power", 9: "Spell power",
         13: "Spirit", 14: "Attack power", 22: "Defense", 24: "Block value", 27: "Armor", 28: "Armor",
         29: "Health", 31: "MP5", 38: "Armor"}
# wowsims ItemType -> inventory slots (head, neck, shoulder, back, chest, wrist, hands, waist, legs, feet, weapon)
SLOTS = {1: [1], 2: [2], 3: [3], 4: [15], 5: [5], 6: [9], 7: [10], 8: [6], 9: [7], 10: [8], 13: [16]}
SHIELD = 2              # wowsims enchantType of a shield-only weapon enchant; 1 is two-hand only, 5 off-hand frill
# Effects without stats in the database, from Wowhead Forever's spell tooltips (read 2026-12-16).
EXTRA: dict[int, dict] = {
    803: dict(effect="Fiery Weapon"),           # spell 13898: "often strike for 40 additional fire damage"
    1900: dict(effect="Crusader"),              # spell 20034: heals 75 to 125 and +100 Strength for 15 sec
    463: dict(spike=True),                      # Mithril Shield Spike, item 7967 (constants.yaml gear)
    943: dict(weapon_damage=3),                 # spell 13693: "3 additional points of damage"
    805: dict(weapon_damage=4),                 # spell 13943: "4 additional points of damage"
    1897: dict(weapon_damage=5),                # spell 20031: "5 additional points of damage"
    863: dict(stats={"Block (1%)": 2}),         # spell 13689: "+2% chance to block"
    7664: dict(stats={"Crit (1%)": 1}),         # spell 1220623: "1% critical strike chance"
    2622: dict(stats={"Dodge (1%)": 1}),        # spell 25086: "a 1% chance to dodge"
    2545: dict(stats={"Dodge (1%)": 1}),        # Arcanum of Protection, spell 22846: "adds 1% dodge"
    2613: dict(stats={"Threat (%)": 2}),        # spell 25072: "increase threat from all attacks and spells by 2%"
    911: dict(stats={"Movement speed (%)": 4}),     # spell 13890 on Forever: "movement speed by 4%"
    8737: dict(stats={"Movement speed (%)": 8}),    # spell 1328948: "movement speed by 8%"
}


def wanted(e):
    """An enchant worth listing: one-hand weapon, shield or armor slot, with a scored stat or an EXTRA effect."""
    if e["type"] not in SLOTS or e["type"] == 13 and e.get("enchantType") not in (None, SHIELD):
        return False
    if CLASS not in e.get("classAllowlist", [CLASS]) or e["phase"] > PHASE:
        return False
    if e["effectId"] in EXTRA:
        return True
    return any(v and i in STATS for i, v in enumerate(e["unitStats"]["stats"]))


def from_wowsims(db, tooltips=None):
    """The catalogue entries from wowsims' db.json, one per enchant effect ID, slots merged. tooltips is its
    tooltips.json, whose items give the character level an armor kit needs ("r")."""
    items = (tooltips or {}).get("items") or {}
    out: dict[int, dict] = {}
    for e in db["enchants"]:
        if not wanted(e):
            continue
        slots = [17] if e["type"] == 13 and e.get("enchantType") == SHIELD else list(SLOTS[e["type"]])
        slots += [s for t in e.get("extraTypes") or [] for s in SLOTS.get(t, [])]
        row = out.setdefault(e["effectId"], dict(id=e["effectId"], spells=[], slots=[], stats={}))
        row["spells"].append(f"{e['name']} ({e['spellId']})")
        row["slots"] = sorted(set(row["slots"]) | set(slots))
        if level := (items.get(str(e.get("itemId"))) or {}).get("r"):
            row["level"] = level
        for i, v in enumerate(e["unitStats"]["stats"]):
            if v and i in STATS:
                row["stats"][STATS[i]] = max(row["stats"].get(STATS[i], 0), v)
    for eid, row in out.items():
        extra = EXTRA.get(eid, {})
        row["stats"] = {**row["stats"], **extra.get("stats", {})}
        row.update({k: v for k, v in extra.items() if k != "stats"})
        if not row["stats"]:
            del row["stats"]
        row["name"] = row.get("effect") or name_of(row)
    rows = [out[k] for k in sorted(out)]
    return [r for r in rows if not dominated(r, rows)]


def dominated(row, rows):
    """A stats-only enchant that another one beats on every slot it goes on: same stats, each at least as large, and
    usable at LEVEL or at the row's own level."""
    if set(row) - {"id", "spells", "slots", "stats", "name", "level"}:
        return False
    st = row.get("stats") or {}
    for slot in row["slots"]:
        if not any(o is not row and slot in o["slots"] and o.get("level", 0) <= max(LEVEL, row.get("level", 0))
                   and set(o.get("stats") or {}) == set(st)
                   and all(o["stats"][k] >= v for k, v in st.items()) and o["stats"] != st for o in rows):
            return False
    return True


def name_of(row):
    """A short name: the stats ("+7 Strength", "+4 All Stats") for an enchant of plain stats, else its first spell's
    name without the "Enchant <slot> - " part."""
    if row["id"] in EXTRA or not row.get("stats"):
        return re.sub(r"^Enchant [\w-]+ - ", "", row["spells"][0].split(" (")[0])
    return enchants.stats_name(row["stats"])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wowsims", type=Path, required=True,
                    help="wowsims/forever assets/database/db.json, with tooltips.json beside it")
    ap.add_argument("--out", type=Path, default=PATH, help="catalogue to write (default config/enchants.yaml)")
    args = ap.parse_args(argv)
    rows = from_wowsims(*(json.loads(args.wowsims.with_name(name).read_text(encoding="utf-8"))
                          for name in (args.wowsims.name, "tooltips.json")))
    head = ("# Enchants scored per profile beside the ones on your gear (pipeline/enchant_catalog.py).\n"
            "# Source: wowsims/forever assets/database/db.json (MIT licence), read 2026-12-24, with the effects in\n"
            "# enchant_catalog.EXTRA from Wowhead Forever's spell tooltips. id is the enchant ID in an item link.\n")
    body = "".join("- " + yaml.safe_dump(r, sort_keys=False, width=1000, default_flow_style=True).strip() + "\n"
                   for r in rows)
    args.out.write_text(head + body, encoding="utf-8")
    print(f"{len(rows)} enchants written to {args.out}")


if __name__ == "__main__":
    main()
