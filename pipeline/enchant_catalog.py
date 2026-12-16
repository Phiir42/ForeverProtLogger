"""The enchant catalogue: enchants a protection paladin can put on gear, scored per profile beside the ones on your
items so the tooltip can name an enchant's value and the alternatives for a slot.

config/enchants.yaml holds the list. Each entry is one enchant effect (the enchant ID in an item link) with the
inventory slots it can go on and what it gives. Regenerate it from wowsims/forever's item database (MIT licence,
assets/database/db.json, which carries Forever's enchant effect IDs and stats) with

    python pipeline/enchant_catalog.py --wowsims <path to db.json> --out config/enchants.yaml

Entries whose effect the model has no rule for (Lifestealing, Icy Chill, Unholy Weapon, Recovery, Revelation, Insight,
slaying, two-hand, ranged, resistance and profession enchants) are left out by WANTED; EXTRA adds the effects the
database lists without stats.
"""
import argparse
import re
from pathlib import Path

import yaml

import _paths  # noqa: F401  (model/ on the import path)
import enchants
import item_effects

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "config" / "enchants.yaml"

# wowsims proto Stat index -> the model's stat. Spell damage and Holy damage both count as Spell power: a
# protection paladin's spell damage is Holy (judgement). Healing power has no model stat and is left out.
STATS = {0: "Strength", 1: "Agility", 2: "Stamina", 3: "Intellect", 5: "Spell power", 9: "Spell power",
         13: "Spirit", 14: "Attack power", 22: "Defense", 24: "Block value", 27: "Armor", 28: "Armor", 31: "MP5"}
# wowsims ItemType -> inventory slots (head, neck, shoulder, back, chest, wrist, hands, waist, legs, feet, weapon)
SLOTS = {1: [1], 2: [2], 3: [3], 4: [15], 5: [5], 6: [9], 7: [10], 8: [6], 9: [7], 10: [8], 13: [16]}
SHIELD = 2              # wowsims enchantType of a shield-only weapon enchant; 1 is two-hand only, 5 off-hand frill
# Effects without stats in the database, from Wowhead Forever's spell tooltips (read 2026-12-16).
EXTRA = {
    803: dict(effect="Fiery Weapon"),           # spell 13898: "often strike for 40 additional fire damage"
    1900: dict(effect="Crusader"),              # spell 20034: heals 75 to 125 and +100 Strength for 15 sec
    463: dict(spike=True),                      # Mithril Shield Spike, item 7967 (constants.yaml gear)
    943: dict(weapon_damage=3),                 # spell 13693: "3 additional points of damage"
    805: dict(weapon_damage=4),                 # spell 13943: "4 additional points of damage"
    1897: dict(weapon_damage=5),                # spell 20031: "5 additional points of damage"
    863: dict(stats={"Block (1%)": 2}),         # spell 13689: "+2% chance to block"
    7664: dict(stats={"Crit (1%)": 1}),         # spell 1220623: "1% critical strike chance"
    2622: dict(stats={"Dodge (1%)": 1}),        # spell 25086: "a 1% chance to dodge"
    2613: dict(stats={"Threat (%)": 2}),        # spell 25072: "increase threat from all attacks and spells by 2%"
    911: dict(stats={"Movement speed (%)": 4}),     # spell 13890 on Forever: "movement speed by 4%"
    8737: dict(stats={"Movement speed (%)": 8}),    # spell 1328948: "movement speed by 8%"
}


def wanted(e):
    """An enchant worth listing: one-hand weapon, shield or armor slot, with a scored stat or an EXTRA effect."""
    if e["type"] not in SLOTS or e["type"] == 13 and e.get("enchantType") not in (None, SHIELD):
        return False
    if e["effectId"] in EXTRA:
        return True
    return any(v and i in STATS for i, v in enumerate(e["stats"]))


def from_wowsims(db):
    """The catalogue entries from wowsims' db.json, one per enchant effect ID, slots merged."""
    out = {}
    for e in db["enchants"]:
        if not wanted(e):
            continue
        slots = [17] if e["type"] == 13 and e.get("enchantType") == SHIELD else list(SLOTS[e["type"]])
        slots += [s for t in e.get("extraTypes") or [] for s in SLOTS.get(t, [])]
        row = out.setdefault(e["effectId"], dict(id=e["effectId"], spells=[], slots=[], stats={}))
        row["spells"].append(f"{e['name']} ({e['spellId']})")
        row["slots"] = sorted(set(row["slots"]) | set(slots))
        for i, v in enumerate(e["stats"]):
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
    """A stats-only enchant that another one beats on every slot it goes on: same stats, each at least as large."""
    if set(row) - {"id", "spells", "slots", "stats", "name"}:
        return False
    st = row.get("stats") or {}
    for slot in row["slots"]:
        if not any(o is not row and slot in o["slots"] and set(o.get("stats") or {}) == set(st)
                   and all(o["stats"][k] >= v for k, v in st.items()) and o["stats"] != st for o in rows):
            return False
    return True


def name_of(row):
    """A short name: the stats ("+7 Strength", "+4 All Stats") for an enchant of plain stats, else its first spell's
    name without the "Enchant <slot> - " part."""
    if row["id"] in EXTRA or not row.get("stats"):
        return re.sub(r"^Enchant [\w-]+ - ", "", row["spells"][0].split(" (")[0])
    return enchants.stats_name(row["stats"])


def load(path=PATH):
    return yaml.safe_load(path.read_text(encoding="utf-8")) or []


def records(consts=None, path=PATH):
    """Item-like records of the catalogue for enchants.enchant_part: an "item:0:<id>" link, the enchant's stats,
    its proc effects (item_effects), Mithril Spike and weapon damage."""
    out = []
    for e in load(path):
        text = f"Enchanted: {e['effect']}" if e.get("effect") else None
        out.append(dict(name=e["name"], link=f"item:0:{e['id']}", enchant_name=e["name"], enchant=dict(e.get("stats") or {}),
                        effects=item_effects.parse(text) if text else [], unscored=[], catalog_slots=e["slots"],
                        mithril_spike=bool(e.get("spike")), enchant_weapon_damage=e.get("weapon_damage")))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wowsims", type=Path, required=True, help="wowsims/forever assets/database/db.json")
    ap.add_argument("--out", type=Path, default=PATH, help="catalogue to write (default config/enchants.yaml)")
    args = ap.parse_args(argv)
    import json
    rows = from_wowsims(json.loads(args.wowsims.read_text(encoding="utf-8")))
    head = ("# Enchants scored per profile beside the ones on your gear (pipeline/enchant_catalog.py).\n"
            "# Source: wowsims/forever assets/database/db.json (MIT licence), read 2026-12-16, with the effects in\n"
            "# enchant_catalog.EXTRA from Wowhead Forever's spell tooltips. id is the enchant ID in an item link.\n")
    body = "".join("- " + yaml.safe_dump(r, sort_keys=False, width=1000, default_flow_style=True).strip() + "\n"
                   for r in rows)
    args.out.write_text(head + body, encoding="utf-8")
    print(f"{len(rows)} enchants written to {args.out}")


if __name__ == "__main__":
    main()
