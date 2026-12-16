"""The Markdown report of a tooltip score table from build_item_scores.build: the encounter profiles, the value of
each worn item and the upgrade deltas, in Stamina equivalents."""
import _paths  # noqa: F401  (model/ on the import path)
import inventory_review
from recordings import item_key


def scenario_totals(row, base):
    """Each scenario adds one adjustment to the unrounded value for this slot."""
    return "".join(f"; total {x['label']} {base + x['value']:+.2f}" for x in row.get("scenarios") or [])


def report(cache, overlaps=None, inventory=None):
    """Markdown report of a score table: encounter profiles, worn item values and upgrade deltas in Stamina."""
    profiles = cache["profiles"]
    rows = ["# Encounter gear scores", "",
            f"Level {cache['level']}, snapshot #{cache['snapshot_id']}. {cache['zone']} combat at level "
            + ", ".join(map(str, cache["combat_levels"])) + ". Positive values favor the item, in Stamina equivalents.",
            "", "| Encounter | Export pulls | Modeled attackers | Median duration |", "|---|---:|---:|---:|"]
    rows += _profile_lines(cache, profiles, overlaps)
    if inventory:
        rows.extend(inventory_review.lines(cache, inventory, item_key))
    loadouts = [p for p in profiles if p.get("gear")] + cache.get("extra_sets", [])
    rows += _effect_lines(loadouts)
    rows += _set_lines(cache, loadouts)
    if profiles:
        rows += _table_lines(cache, profiles)
    return "\n".join(rows) + "\n"


def _profile_lines(cache, profiles, overlaps):
    """The encounter table's rows and the notes on attackers, auras, pooled inputs, enemy sources and survival."""
    rows = []
    for p in profiles + cache.get("extra_sets", []):
        if not p.get("fight") or p.get("median_seconds") is None:
            continue
        rows.append(f"| {p['label']} | {p['samples']} | {p['fight']['N_MOBS']} | {p['median_seconds']:.1f} s |")
    if overlaps:
        rows += ["", "Pack labels count distinct attackers per pull. For the groups below, gear scores use the "
                 "average number active over the full pull, rounded to at least one. Activity runs from first "
                 "contact to death or last contact.", ""]
        for label, span in overlaps.items():
            rows.append(f"- {label} averaged {span['mean']:.2f} active attackers and peaked at {span['peak']}. "
                        f"Multiple attackers were active for {span['multi_seconds']:.1f} of {span['seconds']:.1f} seconds.")
    if any(p["label"].endswith((" with adds", " (other pulls)")) for p in profiles + cache.get("extra_sets", [])):
        rows += ["", "A plain boss name covers single-boss kills. With adds means multiple attackers "
                 "in a confirmed boss kill. Other pulls include incomplete encounters and mismatched "
                 "kill and pull times."]
    timed = [p for p in profiles + cache.get("extra_sets", []) if p.get("add_auras")]
    if timed:
        rows += ["", "Aura scores weight each interval by duration. Starting mana uses the latest reading "
                 "within one second of the interval start, or pull-opening mana if unavailable.", ""]
    for p in timed:
        timing = " before the kill" if p["label"].endswith(" with adds") else ""
        for count, window in sorted(p.get("add_auras", {}).items()):
            rows.append(f"- {p['label']}, {count} active{timing}. Aura estimates use "
                        f"{window['seconds']:.1f} seconds and {window['swings']} incoming swings.")
    for p in profiles:
        if p["fallback"]:
            rows.append("")
            rows.append(f"Pooled inputs used for {p['label']}: {', '.join(p['fallback'])}.")
    for p in profiles:
        mix = p.get("fight", {}).get("swing_mix")
        if mix:
            shares = ", ".join(f"{s.title()} {v:.1%}" for s, v in mix["damage"].items())
            unit = "pull" if mix["pulls"] == 1 else "pulls"
            rows.extend(["", f"{p['label']} had {mix['samples']} swing attempts in {mix['pulls']} recorded {unit}. "
                         f"Physical attacks account for {mix['physical']:.1%} of weighted attempts. "
                         f"Elemental shares of raw swing damage were {shares}. "
                         "Resistance uses the Classic estimate."])
        if p.get("enemy_history"):
            f, h = p["fight"], p["enemy_history"]
            rows.extend(["", f"{p['label']}: enemy from {h['pulls']} dungeon pulls in the history (weight {h['weight']:g}), "
                             f"level {f['MOB_LVL']:g}, {f['MOB_RAW_HIT']:g} per swing before "
                             f"armor, {f['N_MOBS']} alive on average, one swing per {f['MOB_SPEED']:.2f} s each."])
            rows.append("Starting mana and duration use the cumulative rotation sample. The table counts export pulls.")
            if h.get("event_runs"):
                rows.append(f"Survival and threat per stat follow the event simulation of these pulls "
                            f"({h['event_runs']} paired runs per shape).")
            if h.get("simulated_blocks"):
                rows.append(f"Block damage and Retribution Aura use {h['simulated_blocks']:,} simulated blocks.")
                if h.get("finite_pulls"):
                    rows.append(f"The simulation sampled {h['finite_pulls']} pulls with verified enemy death times.")
    for p in profiles:
        if p.get("survival_floor"):
            rows.extend(["", f"{p['label']}: absorbs and block healing cover the modeled incoming damage. Scored with "
                             f"{p['survival_floor']:.0%} of it getting through, so its survival weights are a lower "
                             "bound and threat, damage and mana set the order."])
    for name, reason in cache["omitted"].items():
        rows.extend(["", f"No survival weights available for {name}. {reason}"])
    return rows


def _effect_lines(loadouts):
    """Learned blessing effects, casting a missing blessing before combat, and learned aura effects."""
    rows = []
    if any(p.get("blessing_effects") for p in loadouts):
        rows += ["", "## Learned blessing effects", "",
                 "Mean changes from no blessing at the same starting mana percentage. Each pull starts after "
                 "buffing. Ending mana includes changes in the size of the mana pool and spell spending.", "",
                 "| Encounter | Blessing | Threat/s | Damage/s | Ending mana |", "|---|---|---:|---:|---:|"]
        for p in loadouts:
            for name, effect in sorted(p.get("blessing_effects", {}).items()):
                mana = f"{effect['sustain']:+.1f}" if "sustain" in effect else "Unknown"
                rows.append(f"| {p['label']} | {name} | {effect['threat']:+.2f} | {effect['speed']:+.2f} | {mana} |")
    fresh = [(p["label"], name, effect["fresh"]) for p in loadouts
             for name, effect in sorted(p.get("blessing_effects", {}).items()) if "fresh" in effect]
    if fresh:
        rows += ["", "### Casting a missing blessing before combat", "",
                 "Each option starts with the same amount of mana before casting. The model pays the spellbook "
                 "cost without adding mana for extra capacity or waiting for recovery. Changes are relative to "
                 "no blessing. Every option must be affordable on every sampled pull.", "",
                 "| Encounter | Blessing | Cost | Threat/s | Damage/s | Ending mana |", "|---|---|---:|---:|---:|---:|"]
        for label, name, effect in fresh:
            rows.append(f"| {label} | {name} | {effect['cost']:g} | {effect['threat']:+.2f} | "
                        f"{effect['speed']:+.2f} | {effect['sustain']:+.1f} |")
    if any(p.get("aura_effects") for p in loadouts):
        rows += ["", "## Learned aura effects", "",
                 "Mean modeled change from no aura for the player. Prevention counts only remaining damage after healing and absorbs.",
                 "", "| Encounter | Aura | Threat/s | Damage/s | Damage prevented/s |", "|---|---|---:|---:|---:|"]
        for p in loadouts:
            for name, effect in sorted(p.get("aura_effects", {}).items()):
                rows.append(f"| {p['label']} | {name} | {effect['threat']:+.2f} | {effect['speed']:+.2f} | {effect['survival']:.2f} |")
    return rows


def _set_lines(cache, loadouts):
    """The best gear sets per encounter and the items those sets use."""
    rows = []
    if loadouts:
        rows += ["", "## Best gear sets", "", "Changes from equipped gear on land. Mana maximizes ending mana "
                 "while retaining at least 95% of equipped threat on average. Bank locations are from the last scan."]
        for p in loadouts:
            plan = p["gear"]
            search = "exhaustive" if plan.get("exact") else "limited search"
            rows.extend(["", f"### {p['label']}", "", f"{plan['tested']} alternatives scored ({search})."])
            for goal, choice in plan.get("objectives", {"balanced": plan}).items():
                rows.extend(["", f"#### {goal.title()}", ""])
                rows.extend("- " + line for line in choice["lines"])
    if cache.get("loadouts"):
        rows += ["", "## Items used in recommended sets", "",
                 "Each comparison covers the entire set. A piece can lose as a single swap and help in combination.",
                 "", "| Item | Set and change from equipped gear |", "|---|---|"]
        for entry in sorted(cache["loadouts"].values(), key=lambda item: item["name"]):
            for line in entry["details"]:
                rows.append(f"| {entry['name']} | {line} |")
    return rows


def _table_lines(cache, profiles):
    """The aura values, the worn items' values and the gear swaps, one column per encounter."""
    rows = []
    return rows
