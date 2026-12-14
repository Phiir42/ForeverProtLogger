"""Summarize saved inventory against the scored swaps and complete sets for a PC gear report."""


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
    if item.get("set_id") or item.get("set_name"):
        return "Check other set combinations", result
    if (item.get("unscored") or item.get("use_effect") or item.get("enchant_partial")
            or any(s.get("caveats") or s.get("scenarios") for s in scores.values())):
        return "Check special uses", result
    if not all((p.get("gear") or {}).get("exact") for p in profiles):
        return "Set search incomplete", result
    if any(worn.get("key") == key for worn in cache["equipped"].values()):
        return "Same variant as equipped", result
    return "No gain in tested swaps or winning sets", result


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
             "Stamina equivalents, including conditional totals for the selected slot. A set can use a piece that loses alone. "
             "These comparisons cover the saved build and listed fights only. A missing score is unknown."]
    if inventory.get("bank_date"):
        notes.append(f"The last bank scan was {_cell(inventory['bank_date'])}.")
    if not inventory.get("bags_scanned"):
        notes.append("Bag coverage is unconfirmed.")
    return notes + ["", "| Item | Saved location | Combat use or limitation | Best displayed swap | Other tooltip details |",
                    "|---|---|---|---|---|", *rows]
