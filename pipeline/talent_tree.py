"""The Paladin talent tree as the snapshot saves it: positions, rank limits, prerequisites and point budgets, the
check that a set of ranks is a legal build, the builds within a few moved points of the saved one, and the sheet
effects of Toughness, Anticipation and Deflection. talent_path.py values builds with it."""
from copy import copy
from itertools import product

from rotation_theory import gear

# Tab, zero-based row, rank limit and x from docs/probe/probe-0.1.3.txt.
# The Paladin tree linked in the report supplies rows and caps for the four unpurchased choices.
LAYOUT = {
    "Redoubt": (2, 0, 5, 6220), "Precision": (2, 1, 3, 5020), "Sacred Duty": (2, 1, 2, 6820),
    "Templar's Bulwark": (2, 2, 1, 5020), "Shield Specialization": (2, 2, 2, 6220),
    "Toughness": (2, 2, 5, 6820), "Swift Judgement": (2, 3, 1, 5020),
    "Improved Righteous Fury": (2, 3, 3, 5620), "Anticipation": (2, 3, 5, None),
    "Stoicism": (2, 4, 2, 5020), "Holy Shield": (2, 4, 1, 5620), "Reckoning": (2, 4, 5, 6220),
    "Iron Creed": (2, 5, 3, None), "Shieldsworn": (2, 6, 1, None),
    "Deflection": (3, 0, 5, None), "Benediction": (3, 0, 5, 10280),
    "Improved Judgement": (3, 1, 2, 9080), "Conviction": (3, 1, 3, 9680),
    "Pursuit of Justice": (3, 2, 2, 10880),
}
VARIED = ("Toughness", "Anticipation", "Deflection", "Iron Creed", "Benediction", "Shieldsworn")
CAPS = {name: LAYOUT[name][2] for name in VARIED}
PREREQUISITES = {"Illumination": ("Reverence", 2), "Boundless Light": ("Holy Shock", 1),
                 "Light's Vigil": ("Holy Shock", 1), "Shield Specialization": ("Redoubt", 5),
                 "Swift Judgement": ("Templar's Bulwark", 1), "Shieldsworn": ("Holy Shield", 1),
                 "Vengeance": ("Seal of Command", 1), "Unsealed Wrath": ("Repentance", 1)}


def budgets(level, saved, legacy):
    """Class points mapped to minimum total Legacy cost. Never add a bonus to an existing surplus."""
    if (type(level) is not int or type(saved) is not int
            or not min(51, level - 9) <= saved <= min(51, level - 9 + 5)):
        raise ValueError("Saved class points including unspent points do not match the character level")
    result = {saved: 0}
    for rank in range(1, 6):
        points = min(51, level - 9 + rank)
        if 5 + rank <= legacy and points > saved:
            result.setdefault(points, 5 + rank)
    return result


def tree(talents):
    if (not isinstance(talents, dict)
            or any(type(talents.get(k)) is not int or talents[k] < 0 for k in ("points", "unspent"))
            or talents["points"] + talents["unspent"] > 51):
        raise ValueError("Invalid spent or unspent class points")
    entries = gear.fe.as_list(talents.get("nodes"))
    nodes = {}
    for n in entries:
        if (not isinstance(n, dict) or not isinstance(n.get("name"), str) or not n["name"]
                or any(type(n.get(k)) is not int for k in ("tab", "y", "rank", "max_rank"))):
            raise ValueError("Missing talent name, rank, rank limit or coordinates")
        name = n["name"]
        # Check unpurchased nodes too. A wrong row can make a later purchase appear legal.
        row, remainder = divmod(n["y"] - 2130, 600)
        known = LAYOUT.get(name)
        if (n["tab"] not in (1, 2, 3) or remainder or not 0 <= row <= 6 or not 1 <= n["max_rank"] <= 5
                or (name in CAPS or n["rank"]) and n.get("visible", True) is not True
                or known and (n["tab"], row, n["max_rank"]) != known[:3]
                or known and known[3] is not None and n.get("x", known[3]) != known[3]):
            raise ValueError(f"Unexpected Paladin talent position or rank limit for {name}")
        nodes[name] = n
    if (talents.get("staged") or talents.get("unnamed") or len(nodes) != len(entries)
            or not CAPS.keys() <= nodes.keys() or not nodes.get("Holy Shield", {}).get("rank")):
        raise ValueError("Use a complete applied Paladin tree with Holy Shield and all six modeled talents")
    current = {k: n["rank"] for k, n in nodes.items()}
    summary = "/".join(str(sum(n["rank"] for n in entries if n["tab"] == tab)) for tab in (1, 2, 3))
    if sum(current.values()) != talents["points"] or summary != talents.get("summary"):
        raise ValueError("Saved ranks disagree with the class or per-tree point totals")
    if not legal(nodes, current):
        raise ValueError("Saved ranks violate rank limits, row requirements or talent prerequisites")
    return nodes, current


def legal(nodes, ranks):
    if ranks.keys() != nodes.keys():
        return False
    rows = {}
    for name, n in nodes.items():
        if type(ranks[name]) is not int or not 0 <= ranks[name] <= n["max_rank"]:
            return False
        if ranks[name]:
            key = n["tab"], n["y"]
            rows[key] = rows.get(key, 0) + ranks[name]
    spent = {}
    for (tab, y), count in sorted(rows.items()):
        # Forever's saved Paladin rows start at 2130 and are spaced 600 units apart.
        row, remainder = divmod(y - 2130, 600)
        if remainder or row < 0 or spent.get(tab, 0) < 5 * row:
            return False
        spent[tab] = spent.get(tab, 0) + count
    if sum(spent.values()) > 51:
        return False
    return all(not ranks.get(name) or ranks.get(parent, 0) >= required
               for name, (parent, required) in PREREQUISITES.items())


def moved(old, new):
    return sum(max(0, old[k] - new[k]) for k in CAPS)


def candidates(nodes, old, limits, moves):
    fixed = sum(v for k, v in old.items() if k not in CAPS)
    for values in product(*(range(max(0, old[k] - moves), cap + 1) for k, cap in CAPS.items())):
        if fixed + sum(values) not in limits:
            continue
        ranks = {**old, **dict(zip(CAPS, values))}
        if moved(old, ranks) <= moves and legal(nodes, ranks):
            yield ranks


def item_armor(base):
    records = getattr(base, "records", {})
    return sum((r.get(field) or {}).get("Armor", 0)
               for source in ("equipped", "sets") for r in records.get(source) or ()
               for field in ("stats", "enchant"))


def sheet(base, old, ranks):
    ch = copy(base)
    c = ch.char = dict(base.char)
    armor = item_armor(base) or c["ARMOR"] / (1 + .02 * old["Toughness"])
    c["ARMOR"] += .02 * (ranks["Toughness"] - old["Toughness"]) * armor
    defense = 4 * (ranks["Anticipation"] - old["Anticipation"])
    c["DEF"] += defense
    for key in ("DODGE", "PARRY", "BLOCK"):
        c[key] += .04 * defense
    c["PARRY"] += ranks["Deflection"] - old["Deflection"]
    return ch


def winners(rows, baseline, old):
    """A full spend can exclude the current build. Keep both of its dungeon rates as constraints."""
    eligible = [row for row in rows if row[1][0] >= baseline[0] and row[1][1] <= baseline[1]]
    for label, index, sign in (("Threat", 0, 1), ("Defense", 1, -1)):
        if eligible:
            yield label, max(eligible, key=lambda r: (sign * r[1][index], -sign * r[1][1-index],
                                                       -moved(old, r[0]), r[1][2]))


def changes(old, new):
    return ", ".join(f"{k} {old[k]} → {new[k]}" for k in CAPS if old[k] != new[k]) or "Keep current ranks"
