"""Summarize saved inventory against the scored swaps and complete sets for a PC gear report."""
from collections import Counter, defaultdict

from model.item_lines import PROFESSION_ONLY


def _cell(value):
    return " ".join(str(value).split()).replace("|", "&#124;")


def _comparisons(scores, profiles):
    """Compare each conditional total to the same worn slot as its underlying swap."""
    for index, score in scores.items():
        label = profiles[index - 1]["label"]
        yield score["delta"], label
        for effect in score.get("scenarios", ()):
            yield score["delta"] + effect["value"], f"{label}, {effect['label']}"


def _row(item, cache, key_for):
    """(verdict, comparison) for one bag item: whether a tested set wears it and why not, and its best score change
    against worn gear for any profile. An item whose link has no known variant gets "Unknown variant"."""
    if profession := PROFESSION_ONLY.get(item.get("item_id")):
        return f"Keep for {profession}", "No combat comparison"
    try:
        key = key_for(item.get("link"))
    except ValueError:
        return "Unknown variant", "No comparison"
    profiles = cache["profiles"]
    scores = cache["items"].get(key, {}).get("scores", {})
    selected = cache.get("loadouts", {}).get(key)
    best = max(_comparisons(scores, profiles), default=None, key=lambda pair: pair[0])
    result = "No comparison"
    if best:
        value, label = best
        result = f"{value:+.2f} for {label}" if round(value, 2) else f"Within rounding for {label}"
    if selected:
        return selected["summary"], result
    if not item.get("usable"):
        reason = item.get("why_not") or ""
        if reason.startswith("can't use "):
            reason = reason.removeprefix("can't use ")
        return "Outside the tank comparison" + (f" ({reason})" if reason else ""), result
    if best and round(best[0], 2) > 0:
        return "Compare for this encounter", result
    if not best or len(scores) < len(profiles) or cache.get("omitted") or cache.get("extra_sets"):
        return "Incomplete swap coverage", result
    if not round(best[0], 2):
        return "Tied at displayed precision", result
    return _other_uses(item, scores, cache, key), result


def _other_uses(item, scores, cache, key):
    """Why a negative swap may still be worth keeping."""
    if item.get("set_id") or item.get("set_name"):
        return "Check other set combinations"
    if (item.get("unscored") or item.get("use_effect") or item.get("enchant_partial")
            or any(s.get("caveats") or s.get("scenarios") for s in scores.values())):
        return "Check special uses"
    if not all((p.get("gear") or {}).get("exact") for p in cache["profiles"]):
        return "Set search incomplete"
    if any(worn.get("key") == key for worn in cache["equipped"].values()):
        return "Same variant as equipped"
    return "No gain in tested swaps or winning sets"


def _goal_unit(row):
    return "measured" if row.get("measured") and row["goal"] == "survival" else row["goal"]


def contribution_text(cache, inventory, key_for):
    """Quantify the largest gain per objective only when the variant identifies one saved copy."""
    def key(item):
        try:
            return key_for(item.get("link"))
        except ValueError:
            return None

    counts = Counter(key(item) for source in ("bags", "bank") for item in inventory.get(source) or ())
    counts.update(item["key"] for item in cache.get("equipped", {}).values())
    groups = defaultdict(list)
    for row in inventory.get("copies", ()):
        variant = key(row)
        if variant and counts[variant] == 1:
            groups[variant].append(row)
    labels = {"measured": " survival Stamina equivalents", "balanced": " Stamina equivalents",
              "survival": "% of equipped time to death",
              "threat": "% of equipped threat", "damage": "% of equipped damage", "mana": " ending mana"}
    notes = {}
    for variant, rows in groups.items():
        # Coverage outranks time to death and cannot be summarized as a percentage.
        if any(not r["exact"] or r["covered"] for r in rows):
            continue
        parts = []
        for goal, unit in labels.items():
            gains = [round(r["best"], 9) - round(r["fallback"], 9) for r in rows if _goal_unit(r) == goal]
            if not gains:
                continue
            value = max(gains)
            if not value:
                parts.append("survival tied" if goal == "measured" else f"{goal} tied")
            else:
                parts.append(("under 0.01" if value < .01 else f"{value:.2f}") + unit)
        if parts:
            notes[variant] = "Best modeled gains over sets without this copy (" + ", ".join(parts) + ")."
    return notes


def copy_lines(copies):
    """Markdown table of the best complete set for each goal with and without each saved copy of an item, and the loss
    from removing it. Empty when copies is empty."""
    if not copies:
        return []
    rows = ["", "### Complete sets without one copy", "",
            "Each row excludes one saved copy from every slot and compares the best tested sets for the same goal. "
            "The fallback can keep the worn gear. Both scores are changes from worn gear. "
            "Pulls count the records behind the encounter. Cases count the modeled starting mana and duration pairs. "
            "Balanced uses Stamina equivalents, mana limits survival loss to 2% and threat loss to 1%, "
            "and other goals use percent changes. Losses between percentages are percentage points (pp). "
            "Measured survival uses Stamina equivalents. Fallback survival first counts cases where healing "
            "and absorbs cover incoming damage, then compares time "
            "to death on remaining cases. Limited searches can miss alternatives. "
            "Losses use unrounded scores. Small differences can be below model error. "
            "A tie can depend on keeping another copy. Do not add losses across items.", "",
            "| Item | Saved location | Encounter | Pulls | Cases | Search | Goal | With | Without | Loss |",
            "|---|---|---|---:|---:|---|---|---:|---:|---:|"]
    for row in sorted(copies, key=lambda r: (r["name"], r["source"], str(r["bag"]), str(r["slot"]), r["goal"])):
        goal = row["goal"]
        measured = goal == "survival" and row.get("measured")
        suffix = "" if measured or goal in ("balanced", "mana") else "%"
        if measured:
            goal = "survival (Stamina equivalents)"
        best, fallback = row["best"], row["fallback"]
        diff = round(best, 9) - round(fallback, 9)
        loss = "Tie" if not diff else ("<0.01" if diff < .01 else f"{diff:.2f}") + (" pp" if suffix else "")
        left, right = f"{best:+.2f}{suffix}", f"{fallback:+.2f}{suffix}"
        if row["covered"] > row["without"]:
            left, right = (f"{row[key]} covered" for key in ("covered", "without"))
            loss = f"{row['covered'] - row['without']} covered"
        elif row["covered"]:
            goal = f"survival ({row['covered']} covered)"
            if row["covered"] == row["samples"]:
                left = right = "All covered"
        if not row["swaps"]:
            right += " (worn)"
        where = f"{row['source']} {row['bag']}, slot {row['slot']}"
        values = (row["name"], where, row["label"], row["pulls"], row["samples"], "Full" if row["exact"] else "Limited",
                  goal, left, right, loss)
        rows.append("| " + " | ".join(map(_cell, values)) + " |")
    return rows


def lines(cache, inventory, key_for):
    """Keep saved locations separate even when two copies have the same item key."""
    rows = []
    for source in ("bags", "bank"):
        for item in inventory.get(source) or ():
            use, best = _row(item, cache, key_for)
            name = item.get("name") or item.get("item_id") or "Unknown item"
            where = f"{source} {item.get('bag')}, slot {item.get('bag_slot')}"
            effects = " ".join(dict.fromkeys(item.get("unscored") or ())) or "—"
            rows.append("| " + " | ".join(map(_cell, (name, where, use, best, effects))) + " |")
    if not rows:
        return []
    notes = ["", "## Before selling gear", "",
             "Check saved sets and special uses before selling. Each row shows the best displayed swap in "
             "Stamina equivalents, including conditional totals for the selected slot. A set can use "
             "a piece that loses alone. "
             "These comparisons cover the saved build and listed fights only. A missing score is unknown."]
    if inventory.get("bank_date"):
        notes.append(f"The last bank scan was {_cell(inventory['bank_date'])}.")
    if not inventory.get("bags_scanned"):
        notes.append("Bag coverage is unconfirmed.")
    return notes + ["",
                    "| Item | Saved location | Combat use or limitation | Best displayed swap | Other "
                    "tooltip details |",
                    "|---|---|---|---|---|", *rows, *copy_lines(inventory.get("copies"))]
