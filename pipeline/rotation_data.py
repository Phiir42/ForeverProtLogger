"""The addon's RotationData.lua table, built from a rotation_report.analyze result.

complete_profiles adds the planned orders for each pack size and objective (event_objectives), the seal plans, the
Consecration plan and the orders from all recorded pulls (rotation_cumulative); rotation_table.addon_data turns the
result into the table the addon loads, which rotation_report.py --addon-data writes.
"""
import json
import statistics

from pipeline import aura_comparison, live_encounters
from pipeline import event_objectives
from pipeline import dungeon_tips
from pipeline import rotation_cumulative
from pipeline import seal_events
from model.pull_rules import (
    CRUSADER, EXORCISM, FURY, GROUND, HOLY_WRATH, JUSTICE,
)
from pipeline.rotation_table import ATTACKERS, addon_data, apply_timing, live_plans  # noqa: F401  (rd.addon_data etc.)


def enemy_history(path, guid, cap):
    """{zone: {npc_id: median seconds alive, damage and share of mana spent}} from the dungeon history, over pulls
    with one enemy that died while your maximum mana was within 15% of cap. An NPC needs three such pulls. Party
    size is not in the history, so solo and grouped pulls are pooled."""
    if not path.exists():
        return {}
    try:
        archive = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if archive.get("guid") != guid or archive.get("version") != 3:
        return {}
    groups: dict[tuple[str, int], list[dict]] = {}
    for session in archive["sessions"].values():
        for row in session["rows"]:
            if len(row["enemies"]) != 1 or not row["cap"] or abs(row["cap"] - cap) > .15 * cap:
                continue
            mob = row["enemies"][0]
            if mob["life"] and mob["life"] > 0:
                groups.setdefault((row["zone"], mob["id"]), []).append(row)
    history: dict[str, dict[int, dict]] = {}
    for (zone, npc), rows in groups.items():
        if len(rows) < 3:
            continue
        costs = [(r["mana"] - r["end"]) / r["cap"] for r in rows
                 if r["mana"] is not None and r["end"] is not None]
        entry = dict(samples=len(rows), name=rows[-1]["enemies"][0]["name"],
                     seconds=statistics.median(r["enemies"][0]["life"] for r in rows),
                     damage=statistics.median(r["damage"] for r in rows))
        if len(costs) >= 3:
            entry["fraction"] = statistics.median(costs)
        history.setdefault(zone, {})[npc] = entry
    return history


def opener_seconds(profile, enemies, fallback):
    """Seconds the opener plans for: a single boss's own median life from enemies when known, since it can die
    well before the last add. Otherwise use the cumulative boss band, never one export alone."""
    ids = profile.get("npcs", [])
    if len(ids) == 1 and ids[0] in enemies:
        return enemies[ids[0]]["seconds"]
    return fallback


def event_opening(label, checks, order):
    """An event order without Crusader starts in Fury at every mana level, unless sealing Crusader before the pull
    wins the boss band's live_encounters.prepull_check."""
    if label == "Single boss" and checks and CRUSADER not in order:
        pick = live_encounters.prepull_pick([checks.get("prepull")]) or {}
        return dict(seal=CRUSADER if pick.get("pick") == CRUSADER else FURY)
    return None


def encounter_durations(result):
    """{profile: median pull seconds} from pulls whose policy replay had no issues, for profiles with two or more.
    Empty when the pulls were recorded at another character level."""
    if set(result["combat_levels"]) != {result["level"]}:
        return {}
    durations = {}
    for name, profile in result["profiles"].items():
        samples = [p["duration"] for p in profile["pulls"]
                   if p.get("policy") and not p["policy"]["issues"] and p["duration"] > 0
                   and not p.get("boss_exclusion")]
        if len(samples) >= 2:
            durations[name] = statistics.median(samples)
    return durations


def band_order(selected, checks, character):
    """The in-game order for a band: its chosen priority with Hammer of Justice where live_encounters.justice_check placed
    it. Hammer of Wrath is in no group order. One pull at a time it passed on one enemy, because a pull's mana is priced
    at a flat rate there. Over 8 whole runs of 5 to 19 December 2026 with mana carried and enemies that die from damage
    (357 pulls, 48 trials, two standard errors), leaving it out changes the survival cost by -0.13 +/- 0.07% and threat by
    +0.20 +/- 0.06% (research/whole_kills.py)."""
    order = list(selected["priority"])
    # Hammer of Justice on your target where live_encounters.justice_check placed it. Its "low" place needs
    # your health in the addon, which the order cannot carry, so it stays out of the table.
    justice = checks.get("justice")
    if justice and justice["place"] in ("first", "early", "last") and JUSTICE in character.spells:
        order = list(live_encounters.with_justice(tuple(order), justice["place"]))
    return order


def complete_profiles(result, character, enemies=None, sessions=None, *, cumulative=None, installed=None):
    """Supply every pull size's plans from the exported character. sessions is the dungeon history: with it,
    each size's order, fight length and enemy come from all recorded pulls (rotation_cumulative) and replace
    the order fitted to the newest run. installed is the RotationData.lua the game has, whose auras a close comparison
    keeps."""
    profiles = dict(result["profiles"])
    if sessions and cumulative is None:
        cumulative = live_encounters.rotation_orders(character, sessions)
    if cumulative and installed:
        aura_comparison.keep_installed(cumulative, installed)
    bands = cumulative["bands"] if cumulative else {}
    plans, measured, openings, event_bands = _band_plans(result, character, sessions, cumulative, profiles)
    lifetimes = rotation_cumulative.lifetimes(sessions, character.char["LEVEL"])
    _apply_band_orders(result, character, enemies, cumulative, bands, profiles)
    return dict(result, profiles=profiles, plans=plans, encounter_plans=measured, opening_plans=openings,
                event_plans=event_bands,
                seal_grids=seal_events.history_grids(character, cumulative, profiles),
                lifetimes=lifetimes, cumulative=cumulative,
                dungeon_tips=dungeon_tips.build(sessions, lifetimes, dungeon_tips.exorcism_ids(),
                                                 dungeon_tips.mana_ids()))


def _band_plans(result, character, sessions, cumulative, profiles):
    """(plans, encounter plans, openings, event trials) for each pull size from the event simulator; adds a theory
    profile for each size and boss the run lacks, with the survival order where no history measured the size."""
    plans, measured, openings, event_bands = {}, {}, {}, {}
    durations = encounter_durations(result)
    bands = cumulative["bands"] if cumulative else {}
    weighted = rotation_cumulative.weigh(sessions or {}, character.char["LEVEL"])
    reserve = 0.
    # With no measured history these durations and counts are planning assumptions.
    for label, mobs, seconds in (("1 attacker", 1, 12), ("Single boss", 1, 45),
                                  ("2-4 attackers", 3, 20), ("5+ attackers", 5, 25)):
        band = bands.get(label)
        if band:
            seconds, mobs = band["seconds"], band["mobs"]
        names = [n for n in durations if (n if ATTACKERS.fullmatch(n) else "Single boss") == label]
        # The plans for a pull that opens at part mana are read only for a profile measured in the newest run. They are
        # over half of these fights, so without such a profile they are not played.
        trial = event_objectives.event_band_plans(character, weighted, label, band,
                                                   (cumulative or {}).get("mana_value", 0.), reserve, mobs, seconds,
                                                   openings=bool(names))
        if not trial:
            continue
        plans[label] = trial["plans"]
        event_bands[label] = trial
        if label == "1 attacker":
            reserve = max(0., trial["plans"]["sustain"]["spend"])
        for name in names:
            measured[name] = trial["plans"]
            openings[name] = trial["openings"]
        if label == "Single boss":
            # Failed utility comparisons exclude timing samples, but the panel still needs the boss IDs.
            for name, identity in result.get("boss_identities", {}).items():
                if name not in profiles:
                    profiles[name] = dict(identity, pulls=[], theory=True, model_seconds=seconds, model_mobs=mobs)
        if label not in profiles:
            profiles[label] = dict(pulls=[], theory=True, model_seconds=seconds, model_mobs=mobs)
        if not band:
            for name, profile in profiles.items():
                if (name if ATTACKERS.fullmatch(name) else "Single boss") == label:
                    profiles[name] = dict(profile, priority=trial["plans"]["survival"]["priority"], reserve=False)
    return plans, measured, openings, event_bands


def _apply_band_orders(result, character, enemies, cumulative, bands, profiles):
    """Give each profile its band's chosen order, reserve, opening, Exorcism and Holy Wrath places and aura."""
    boss_choices = {}
    for label, band in bands.items():
        selected = live_encounters.choice(band)
        checks = band.get("event") or {}
        order = band_order(selected, checks, character)
        names = [label] if label != "Single boss" else [n for n in profiles if not ATTACKERS.fullmatch(n)]
        for name in names:
            base = profiles.get(name) or dict(pulls=[], theory=True, model_seconds=band["seconds"],
                                              model_mobs=band["mobs"])
            profiles[name] = dict(base, priority=order, reserve=selected["reserve"])
            opening = event_opening(label, checks, order)
            if label == "Single boss" and not opening:
                seconds = opener_seconds(base, (enemies or {}).get(result["zone"], {}), band["seconds"])
                if seconds not in boss_choices:
                    sheet, fight = seal_events.single_target(character, band, seconds)
                    boss_choices[seconds] = seal_events.boss_opener(
                        sheet, fight, profiles[name], seconds, cumulative["mana_value"])
                opening = boss_choices[seconds]
            if opening:
                profiles[name]["opening"] = opening
            # Where Exorcism and Holy Wrath go against Undead and Demon targets (live_encounters checks).
            for field, spell in (("exorcism", EXORCISM), ("holy_wrath", HOLY_WRATH)):
                if (checks.get(field) or {}).get("place") and spell in character.spells:
                    profiles[name][field] = checks[field]["place"]
            # Holy Wrath cast before the pull from up to 20 yards (Start.holy_wrath_before): no pushback and no swing
            # during the cast. The addon offers it before a pull and keeps the place above for combat.
            if (checks.get("holy_wrath") or {}).get("before") and HOLY_WRATH in character.spells:
                profiles[name]["holy_wrath_before"] = True
            # The aura the event simulator picks for the band (live_encounters.aura_check).
            aura = checks.get("aura")
            if aura and aura["pick"] in character.spells:
                profiles[name]["aura"] = aura["pick"]
                # Pull seconds left from which changing to it in combat pays for its global cooldown.
                if aura.get("swap_seconds") is not None:
                    profiles[name]["aura_swap"] = aura["swap_seconds"]


def ground_plan_report(result):
    """The report section listing, per encounter and opening mana, the Consecration ranks each plan cast."""
    measured = result.get("encounter_plans") or {}
    if not measured:
        return ""
    lines = ["", "## Consecration by opening mana", "",
             "The limit is the highest rank allowed by the priority. The Casts column lists the ranks used "
             "in order. Full means the highest learned rank. None means the simulation never cast Consecration. "
             "A later refund or a different fight length can change the live choice.", "",
             "Sustain with reserve protects the next trash budget when mana is readable. The other Sustain "
             "row uses the plan for hidden mana. The simulations protect Holy Shield when due within "
             "five seconds. Single simulations show damage relative to Speed at the same opening mana. "
             "Event plans show mean duration in seconds. They retain the rank limit "
             "but no individual cast sequence.", ""]
    for name, full in measured.items():
        starts = {**result.get("opening_plans", {}).get(name, {}), 100: full}
        lines += [f"### {name}", "",
                  "| Start | Objective | Limit | Casts | Net mana spent | Damage vs Speed or kill time |",
                  "|---:|---|---|---|---:|---:|"]
        for pct, plans in sorted(starts.items()):
            if not plans:
                continue
            fastest = plans["speed"].get("damage")
            for key, label in (("reserved_sustain", "Sustain with reserve"), ("sustain", "Sustain"),
                               ("speed", "Speed"), ("survival", "Survival")):
                if key not in plans:
                    continue
                plan = plans[key]
                limit = plan.get("ground_rank", "Full") if GROUND in plan["priority"] else "Skip"
                if fastest is None:
                    casts = "Not recorded" if GROUND in plan["priority"] else "None"
                    comparison = f"{plan['seconds']:.1f} s"
                else:
                    casts = ", ".join(map(str, plan["ground_casts"])) or "None"
                    comparison = f"{plan['damage']/fastest:.1%}" if fastest > 0 else "Unknown"
                lines.append(f"| {pct}% | {label} | {limit} | {casts} | {plan['spend']:.1f} | {comparison} |")
        lines.append("")
    return "\n".join(lines)


def event_plan_report(result):
    """The report section listing each pull size's Speed, Sustain and Survival plans from the event simulator, with
    the kill time, mana spent and survival cost each plan measured."""
    measured = result.get("event_plans") or {}
    if not measured:
        return ""
    lines = ["", "## Objective plans on the event simulator", "",
             "The group healer plays each sampled fight. Speed kills soonest or deals the most damage in fixed "
             "time. Sustain spends the least mana while keeping at least 90% of Speed's pace. Speed and Sustain "
             "choose among orders tied for the best survival. Survival cost is in shares of the healer's mana "
             "pool per pull. The table starts at full mana.", ""]
    for label, band in measured.items():
        duration = "Fixed time" if band.get("fixed") else "Kill time"
        trials = f" {band['runs']} paired trials per fight." if band.get("runs") else ""
        lines += [f"### {label}", "", f"{band['pulls']} pulls as {band['shapes']} shapes, {band['orders']} candidate "
                  f"orders.{trials}", "", f"| Objective | Order | {duration} (s) | Mana spent | Survival cost |",
                  "|---|---|---:|---:|---:|"]
        for key, name in (("speed", "Speed"), ("sustain", "Sustain"), ("reserved_sustain", "Sustain with reserve"),
                          ("survival", "Survival")):
            plan = band["plans"].get(key)
            if not plan:
                continue
            def display(n):
                return f"{n} (Rank {plan['ground_rank']})" if n == GROUND and plan.get("ground_rank") else n
            order = " > ".join(map(display, plan["priority"]))
            cost = f"{plan['survival']:.3f}" if plan.get("survival") is not None else "Unknown"
            lines.append(f"| {name} | {order} | {plan['seconds']:.1f} | {plan['spend']:.0f} | {cost} |")
        lines.append("")
    return "\n".join(lines)
