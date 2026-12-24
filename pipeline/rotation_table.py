"""The addon's RotationData.lua table from a planned rotation result (rotation_data.complete_profiles or
pull_sim_report --advise). Kept apart from rotation_data so pull_sim_report can write the table without importing
the event simulator's planning modules."""
import json
import re
import statistics

from pipeline import seal_grid
from pipeline.rotation_ranks import TRAINER_LEVELS
from model.pull_rules import CRUSADER, EXORCISM, FURY, GROUND, HOLY_WRATH, JUDGE, SHIELD, SWIFT, WISDOM


ATTACKERS = re.compile(r"(\d+)(?:-(\d+)|(\+))? attackers?")


def apply_timing(table, path):
    """Set profile["timing"] from forecast-validation.json: the applied fit's factor (0.75 to 1.25) for this
    character, zone and level. The profile's own median seconds stay as they are."""
    try:
        validation = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return
    if not isinstance(validation, dict) or validation.get("guid") != table["guid"]:
        return
    for fit in validation.get("fits", []):
        if fit["applied"] and fit["zone"] == table["zone"] and fit["level"] == table["level"]:
            for profile in table["profiles"]:
                if profile["label"] == fit["profile"] and profile.get("seconds") and .75 <= fit["factor"] <= 1.25:
                    profile["timing"] = fit["factor"]


def live_plans(profiles):
    """The plans without the simulated rank sequence: the addon checks what it can afford on each decision."""
    return {label: {mode: {k: v for k, v in plan.items() if k != "ground_casts"}
                    for mode, plan in variants.items()} for label, variants in profiles.items()}


def _profile_kind(entry, name, profile, used):
    """Set the pack size bounds or the boss identifiers and opening seal."""
    match = ATTACKERS.fullmatch(name)
    if match:
        low = int(match[1])
        entry.update(kind="pack", min=low, max=int(match[2]) if match[2] else (99 if match[3] else low))
    else:
        entry.update(kind="boss")
        if profile.get("opening"):
            entry["opening"] = profile["opening"]
            used.add(profile["opening"]["seal"])
            used.update(profile["opening"].get("by_mana", {}).values())
        for key in ("encounters", "npcs", "aliases"):
            if profile.get(key):
                entry[key] = profile[key]


def _profile_entry(name, profile, used):
    """One profile's display entry; adds the spells it names to used."""
    order = []
    ground_rank = None
    for action in profile["priority"]:
        match = re.fullmatch(r"(.+) \(Rank (\d+)\)", action)
        base = match[1] if match else action
        if base not in order:
            if base == GROUND and match:
                ground_rank = int(match[2])
            order.append(base)
    used.update(order)
    entry = dict(label=name, priority=order, reserve_shield=bool(profile["reserve"]), pulls=len(profile["pulls"]),
                 lower_ranks=[a for a in profile["priority"] if a not in order])
    if ground_rank is not None:
        entry["ground_rank"] = ground_rank
    if profile.get("exorcism"):
        entry["exorcism"] = profile["exorcism"]
        used.add(EXORCISM)
    if profile.get("holy_wrath"):
        entry["holy_wrath"] = profile["holy_wrath"]
        used.add(HOLY_WRATH)
    if profile.get("holy_wrath_before"):
        entry["holy_wrath_before"] = True
        used.add(HOLY_WRATH)
    if profile.get("aura"):
        entry["aura"] = profile["aura"]
        if profile.get("aura_swap") is not None:
            entry["aura_swap"] = profile["aura_swap"]
    if profile.get("theory"):
        entry.update(theory=True, generic=name == "Single boss",
                     model_seconds=profile["model_seconds"], model_mobs=profile["model_mobs"])
    samples = [p for p in profile["pulls"] if p.get("policy") and not p["policy"]["issues"]
               and not p.get("boss_exclusion")]
    if samples:
        entry["seconds"] = statistics.median(p["duration"] for p in samples)
        entry["spend"] = statistics.median(p["start_mana"]-p["policy"]["ending_mana"] for p in samples)
    _profile_kind(entry, name, profile, used)
    return entry


def _plan_spells(result, used):
    """Add the spells of every objective, encounter and opening plan to used."""
    for field in ("plans", "encounter_plans"):
        for variants in result.get(field, {}).values():
            for variant in variants.values():
                used.update(variant["priority"])
    for starts in result.get("opening_plans", {}).values():
        for variants in starts.values():
            for variant in variants.values():
                used.update(variant["priority"])


def _spell_rules(used, spells):
    """The addon's timer rules for each used spell; raises ValueError for a spell the spellbook lacks."""
    missing = sorted(n for n in used if n not in spells)
    if missing:
        raise ValueError("The saved spellbook has no " + ", ".join(missing))
    rules = {}
    for name in sorted(used):
        spell = spells[name]
        rule = dict(spell_id=spell["spell_id"], cooldown=spell["cooldown"] or 0, gcd=spell["gcd"] != 0)
        if name == SHIELD:
            rule["duration"] = spell["duration"] or 10
        elif name == GROUND:
            rule["duration"] = 8                      # Eight ticks at one second intervals.
        elif name in (FURY, CRUSADER, WISDOM):
            rule["duration"] = spell["duration"] or 30
            if spell.get("judgement_duration"):
                rule["judgement_duration"] = spell["judgement_duration"]
        if spell.get("mana_cost") is not None:
            rule["cost"] = spell["mana_cost"]
        rules[name] = rule
    return rules


def addon_data(result, consts, spells):
    """The in-game display's table: each profile's shared priority and the timers the addon needs to follow it."""
    for label, band in (result.get("cumulative") or {}).get("bands", {}).items():
        if band.get("faults"):
            raise ValueError(f"Rotation consistency check failed for {label}. " + ". ".join(band["faults"]))
    used: set[str] = set()
    profiles = [_profile_entry(name, profile, used) for name, profile in result["profiles"].items()]
    _plan_spells(result, used)
    grids = {label: seal_grid.encode(plan) for label, plan in result.get("seal_grids", {}).items()}
    if grids:
        used.update(n for n in (FURY, CRUSADER, WISDOM, JUDGE, SWIFT) if n in spells)
    prepull = prepull_entry(result)
    used.update(n for n in [prepull.get("prepull_seal"), *prepull.get("prepull_bands", {}).values()] if n in spells)
    rules = _spell_rules(used, spells)
    # Every active spell the model saw, so the addon can name abilities learned since.
    return dict(zone=result["zone"], level=result["level"], snapshot_id=result["snapshot"],
                guid=consts["character"]["guid"], combat_levels=result["combat_levels"],
                profiles=profiles, spells=rules,
                known=sorted(spells), lifetimes=result.get("lifetimes", {}),
                dungeon_tips=result.get("dungeon_tips", {}),
                rank_levels={name: list(levels) for name, levels in TRAINER_LEVELS.items()},
                seal_grids=grids, plans=live_plans(result.get("plans", {})),
                encounter_plans=live_plans(result.get("encounter_plans", {})),
                opening_plans={name: live_plans(starts) for name, starts in result.get("opening_plans", {}).items()},
                **prepull)


def prepull_entry(result):
    """{"prepull_seal": seal} when the event simulator picks a seal other than Seal of Fury to set before a dungeon
    trash pull (live_encounters.prepull_pick), else nothing: the addon then keeps its single-target rule. When the
    pull sizes' own picks differ, "prepull_bands" names each size's seal: the pull's size is unknown before it
    starts, so the addon shows both seals, each labelled with its sizes."""
    cumulative = result.get("cumulative") or {}
    pick = (cumulative.get("prepull") or {}).get("pick")
    entry = dict(prepull_seal=pick) if pick and pick != FURY else {}
    bands = cumulative.get("prepull_bands") or {}
    if len(set(bands.values())) > 1:
        entry["prepull_bands"] = dict(bands)
    return entry
