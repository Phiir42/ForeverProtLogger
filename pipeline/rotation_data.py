"""The addon's RotationData.lua table, built from a rotation_report.analyze result.

complete_profiles adds the planned orders for each pack size and objective (objective_plans), the seal plans, the
Consecration plan and the orders from all recorded pulls (rotation_cumulative); rotation_table.addon_data turns the
result into the table the addon loads, which rotation_report.py --addon-data writes.
"""
import json
from itertools import permutations, product
import re
import statistics
from dataclasses import replace

import _paths  # noqa: F401  (model/ on the import path)
import live_encounters
import pull_bands
import rotation_cumulative
import seal_planner
import seal_events
from pull_rules import (
    CRUSADER, EXORCISM, FURY, GROUND, HAMMER, HOLY_WRATH, JUDGE, JUSTICE, SHIELD, STRIKE, SWIFT, WISDOM,
)
from rotation_search import run_priority
from rotation_table import ATTACKERS, addon_data, apply_timing, _live_plans  # noqa: F401  (rd.addon_data etc.)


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
    groups = {}
    for session in archive["sessions"].values():
        for row in session["rows"]:
            if len(row["enemies"]) != 1 or not row["cap"] or abs(row["cap"] - cap) > .15 * cap:
                continue
            mob = row["enemies"][0]
            if mob["life"] and mob["life"] > 0:
                groups.setdefault((row["zone"], mob["id"]), []).append(row)
    history = {}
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


def objective_plans(rules, evidence, seconds, mobs, *, start_fraction=1, ground_reserve=0):
    """{speed, sustain, survival} plans for a fight of `seconds` against `mobs` enemies. Every order of Seal of
    Fury, Holy Strike, Holy Shield and Consecration, at each Consecration rank limit, is played with run_priority from
    start_fraction of maximum mana. Speed has the most damage, Sustain the least mana spent with 90% of Speed's
    damage, Survival the most damage prevented; Speed and Sustain choose only among plans within TAKEN_TOLERANCE of
    the most prevention. With ground_reserve > 0, reserved_sustain is Sustain while keeping that much mana for
    Consecration. Empty when no order can be played."""
    if not 0 <= start_fraction <= 1:
        raise ValueError("Starting mana fraction must be between zero and one")
    start_mana = rules.max_mana * start_fraction
    holy = evidence["holy_threat"]
    strike = evidence["talents"]["HSTRIKE_THREAT"]
    ranks = {GROUND: None} if GROUND in rules.actions else {}
    actions = {}
    for name, action in rules.actions.items():
        if action.family == GROUND and name != GROUND:
            match = re.fullmatch(r"Consecration \(Rank (\d+)\)", name)
            if (not match or action.ground_primary_threat_per_tick is None or GROUND not in ranks
                    or action.cost >= rules.actions[GROUND].cost):
                continue
            ranks[name] = int(match[1])
            actions[name] = replace(action,
                ground_primary_threat_per_tick=action.ground_primary_threat_per_tick / holy,
                ground_extra_threat_per_tick=(action.ground_extra_threat_per_tick / holy
                                              if action.ground_extra_threat_per_tick is not None else None))
        elif name == GROUND or (not action.family and name != CRUSADER):
            actions[name] = replace(action, threat=action.threat / holy / (strike if name == STRIKE else 1))
    damage = replace(rules,
        actions=actions,
        fury_threat_per_second=rules.fury_threat_per_second / holy,
        shield_threat_per_proc=evidence["shield_damage_threat_per_proc"] / holy / evidence["assumptions"]["HS_THREAT"],
        shield_fury_threat_per_proc=rules.shield_fury_threat_per_proc / holy,
        consecration_primary_threat_per_tick=rules.consecration_primary_threat_per_tick / holy,
        consecration_extra_threat_per_tick=rules.consecration_extra_threat_per_tick / holy,
        consecration_threat_per_tick=rules.consecration_threat_per_tick / holy,
        base_threat_per_second=0, locked_melee_threat_per_second=0)
    candidates, guarded = [], []
    # Each cast tries the highest affordable rank at or below the plan's limit.
    available = [n for n in ranks if actions[n].searchable and actions[n].cost <= rules.max_mana]
    available.sort(key=lambda n: ranks[n] or float("inf"), reverse=True)
    minimum = {GROUND: max(3 if mobs == 1 else 0, rules.consecration_tick_interval)}
    shield_choices = (True, False) if SHIELD in actions else (False,)
    for start, use_shield in product(range(len(available) + 1), shield_choices):
        allowed = available[start:]
        options = [n for n in (FURY, STRIKE, SHIELD) if n in damage.actions and (n != SHIELD or use_shield)]
        if allowed and seconds >= minimum[GROUND]:
            options.append(GROUND)
        for order in permutations(options):
            priority = [n for n in (JUDGE, SWIFT, *order) if n in damage.actions]
            names = [spell for n in priority for spell in (allowed if n == GROUND else (n,))]
            for keep, results in ((0, candidates), (ground_reserve, guarded)):
                if results is guarded and keep <= 0:
                    continue
                sim = run_priority(damage, seconds, start_mana, names, target_counts=[(0, mobs)],
                                   minimum_remaining=minimum, shield_window=5, mana_reserve={GROUND: keep})
                if sim.issues:
                    continue
                candidate = dict(priority=priority,
                                 damage=sim.threat, prevention=sim.prevented,
                                 ground_casts=[ranks[n] or "Full" for _, n in sim.casts if n in ranks],
                                 spend=start_mana - sim.mana_remaining, seconds=seconds)
                if GROUND in priority and allowed[0] != GROUND:
                    candidate["ground_rank"] = ranks[allowed[0]]
                results.append(candidate)
    if not candidates:
        return {}
    # Staying alive comes before speed and mana: Speed and Sustain choose among the plans whose damage taken
    # is within rotation_cumulative.TAKEN_TOLERANCE of the least, so neither drops Holy Shield to save mana.
    allowance = rotation_cumulative.TAKEN_TOLERANCE * rules.base_damage_per_second * seconds

    def safe(group):
        floor = max(c["prevention"] for c in group) - allowance
        return [c for c in group if c["prevention"] >= floor - 1e-6]

    guarded = safe(guarded) if guarded else guarded
    # Fractional proc totals can differ by floating point summation order.
    speed = max(safe(candidates), key=lambda c: (round(c["damage"], 6), -round(c["spend"], 6)))
    sustain = min((c for c in safe(candidates) if round(c["damage"] - .9 * speed["damage"], 6) >= 0),
                  key=lambda c: (round(c["spend"], 6), -round(c["damage"], 6)))
    survival = max(candidates, key=lambda c: (round(c["prevention"], 6), round(c["damage"], 6)))
    plans = dict(speed=speed, sustain=sustain, survival=survival)
    if guarded:
        # The damage target stays relative to unrestricted Speed. When the reserve
        # makes it unreachable, take the highest damage compatible with the reserve.
        eligible = [c for c in guarded if round(c["damage"] - .9 * speed["damage"], 6) >= 0]
        if eligible:
            pick = min(eligible, key=lambda c: (round(c["spend"], 6), -round(c["damage"], 6)))
        else:
            pick = max(guarded, key=lambda c: (round(c["damage"], 6), -round(c["spend"], 6)))
        plans["reserved_sustain"] = dict(pick, ground_reserve=ground_reserve, meets_floor=bool(eligible))
    return plans


def opener_seconds(profile, enemies, fallback):
    """Seconds the opener plans for: a single boss's own median life from enemies when known, since it can die
    well before the last add, otherwise the median length of the profile's pulls, otherwise fallback."""
    ids = profile.get("npcs", [])
    if len(ids) == 1 and ids[0] in enemies:
        return enemies[ids[0]]["seconds"]
    durations = [p["duration"] for p in profile["pulls"] if p.get("duration") and not p.get("boss_exclusion")]
    return statistics.median(durations) if durations else fallback


def opening_choices(rules, seconds):
    """seal_planner's opener with the precast seal (Fury or Crusader) chosen at each 5% of starting mana, with and
    without Fury already up, counting the first Judgement's cost. None when the planner has no opener."""
    opening = seal_planner.opener(rules, seconds)
    if not opening:
        return None
    points, with_fury = {}, {}
    costs = {seal: rules.actions[seal].cost + rules.actions[JUDGE].cost for seal in (FURY, CRUSADER)}
    for pct in range(5, 101, 5):
        if rules.max_mana * pct / 100 < max(costs.values()):
            continue
        fury, crusader = (seal_planner.simulate(rules, seconds, pct, plan, precast=True)
                          for plan in ("Fury", "Crusader"))
        if fury.issues or crusader.issues:
            continue
        points[pct] = (CRUSADER if crusader.threat > fury.threat + 1e-6
                       and crusader.damage_taken <= fury.damage_taken + 1e-6 else FURY)
        held = seal_planner.simulate(rules, seconds, pct, "Fury", fury_up=True)
        if not held.issues:
            with_fury[pct] = (CRUSADER if crusader.threat > held.threat + 1e-6
                              and crusader.damage_taken <= held.damage_taken + 1e-6 else FURY)
    if points:
        opening["with_fury"] = with_fury
        opening["by_mana"] = points
        opening["seal"] = points.get(100, FURY)
    return opening


def event_opening(label, checks, order):
    """The boss opener when the event simulator decided the Single boss order without Seal of the Crusader: Seal of
    Fury at any mana, since live_encounters.refine plays that order with Seal of Fury precast. None otherwise, which
    keeps seal_planner's opener (opening_choices)."""
    if label == "Single boss" and checks and CRUSADER not in order:
        return dict(seal=FURY)
    return None


def encounter_durations(result):
    """{profile: median pull seconds} from pulls whose policy replay had no issues, for profiles with two or more.
    Empty when the pulls were recorded at another character level."""
    if set(result["combat_levels"]) != {result["level"]}:
        return {}
    durations = {}
    for name, profile in result["profiles"].items():
        samples = [p["duration"] for p in profile["pulls"]
                   if p.get("policy") and not p["policy"]["issues"] and p["duration"] > 0 and not p.get("boss_exclusion")]
        if len(samples) >= 2:
            durations[name] = statistics.median(samples)
    return durations


def event_band_plans(character, sessions, label, band, rate_plans, cumulative, reserve):
    """A band's Speed, Sustain and Survival plans from the event simulator (live_encounters.event_plans), with the
    band's order, its variants and the rate model's plans as candidates. Also the Sustain spend without a reserve,
    which prices the 1 attacker reserve. None for a band with a consistency fault or without calibrated enemies, and
    without the dungeon history; the rate model's plans stay there."""
    if not sessions or band is None or band.get("faults") or label not in pull_bands.BANDS:
        return None
    selected = live_encounters.choice(band)
    orders = [tuple(selected["priority"])]
    orders += [order for order, _ in live_encounters.variants(tuple(selected["priority"]), selected["reserve"],
                                                               character.spells)]
    orders += [tuple(plan["priority"]) for plan in rate_plans.values()]
    mana_value = cumulative["mana_value"] if cumulative else 0.0
    unreserved = live_encounters.event_plans(character, sessions, label, orders, mana_value)
    if unreserved is None:
        return None
    result = (live_encounters.event_plans(character, sessions, label, orders, mana_value, reserve=reserve)
              if reserve > 0 and label != "1 attacker" else unreserved)
    return dict(result, unreserved_sustain=unreserved["plans"]["sustain"]["spend"])


def band_order(selected, checks, character):
    """The in-game order for a band: its chosen priority with Hammer of Wrath last unless the event simulator rejected
    it, and Hammer of Justice where live_encounters.justice_check placed it."""
    order = list(selected["priority"])
    tested = checks.get("hammer")
    if HAMMER in character.spells and HAMMER not in order and not (tested and tested["rejected"]):
        # Last, so it never displaces a measured ability, and left out where the finite health
        # comparison found that its cast raises damage taken past the survival tolerance.
        order.append(HAMMER)
    # Hammer of Justice on your target where live_encounters.justice_check placed it. Its "low" place needs
    # your health in the addon, which the order cannot carry, so it stays out of the table.
    justice = checks.get("justice")
    if justice and justice["place"] in ("first", "early", "last") and JUSTICE in character.spells:
        order = list(live_encounters.with_justice(tuple(order), justice["place"]))
    return order


def complete_profiles(result, character, enemies=None, sessions=None, *, cumulative=None):
    """Supply every pull size's plans from the exported character. sessions is the dungeon history: with it,
    each size's order, fight length and enemy come from all recorded pulls (rotation_cumulative) and replace
    the order fitted to the newest run."""
    import rotation_theory as rt
    profiles = dict(result["profiles"])
    plans, measured, openings, event_bands = {}, {}, {}, {}
    durations = encounter_durations(result)

    def rules_at(seconds, mobs, enemy=None):
        fight = dict({k:character.fight[k] for k in rt.FIGHT_KEYS}, N_MOBS=mobs, T_PULL=seconds)
        if enemy:
            fight.update(enemy, MOB_ARMOR=rt.af.mob_armor(enemy["MOB_LVL"]))
        rules, evidence = rt.rules_for(character, character.formula_data(fight), fight,
                                       haste=rt.typical_haste(character.data))
        # The separate seal table handles mana-dependent Wisdom decisions.
        return replace(rules, wisdom=None, actions={k:v for k,v in rules.actions.items() if k != WISDOM}), evidence

    if sessions and cumulative is None:

        cumulative = live_encounters.rotation_orders(character, sessions)
    bands = cumulative["bands"] if cumulative else {}
    reserve = 0
    for label, mobs, seconds in (("1 attacker", 1, 12), ("Single boss", 1, 45),
                                  ("2-4 attackers", 3, 20), ("5+ attackers", 5, 25)):
        enemy = None
        if label in bands:
            enemy = bands[label]["fight"]
            seconds = bands[label]["seconds"]
            mobs = bands[label]["mobs"] if label != "Single boss" else 1
        rules, evidence = rules_at(seconds, mobs, enemy)
        if label == "1 attacker":
            # Price one ordinary trash pull before applying a reserve to its own choices.
            unguarded = objective_plans(rules, evidence, seconds, mobs)
            reserve = max(0, unguarded.get("sustain", {}).get("spend", 0))
        plans[label] = objective_plans(rules, evidence, seconds, mobs, ground_reserve=reserve)
        measured_band = event_band_plans(character, sessions, label, bands.get(label), plans[label],
                                         cumulative, reserve)
        if measured_band is not None:
            if label == "1 attacker":
                reserve = max(0, measured_band["unreserved_sustain"])
            plans[label] = measured_band["plans"]
            event_bands[label] = measured_band
        for name, duration in durations.items():
            band = name if ATTACKERS.fullmatch(name) else "Single boss"
            if band == label and label in event_bands:
                # The event plans already play every recorded pull of the band, weighted toward this level.
                measured[name] = event_bands[label]["plans"]
                openings[name] = event_bands[label]["openings"]
            elif band == label:
                fitted, inputs = rules_at(duration, mobs, enemy)
                variants = objective_plans(fitted, inputs, duration, mobs, ground_reserve=reserve)
                if variants:
                    measured[name] = variants
                    openings[name] = {pct: objective_plans(fitted, inputs, duration, mobs, start_fraction=pct/100,
                                                          ground_reserve=reserve)
                                      for pct in (25, 50, 75)}
        if label == "Single boss":
            for name, profile in profiles.items():
                if ATTACKERS.fullmatch(name):
                    continue
                duration = opener_seconds(profile, (enemies or {}).get(result["zone"], {}), seconds)
                opening = opening_choices(rules, duration)
                if opening:
                    profile["opening"] = opening
        if label in profiles:
            continue
        _, best, _ = rt.search(rules, seconds, rules.max_mana, mobs, width=1, floor=.9)
        if best:
            order = [n for n in best[1] if n in rules.actions]
            if HAMMER in character.spells:
                order.append(HAMMER)
            profiles[label] = dict(priority=order, reserve=best[2], pulls=[], theory=True,
                                   model_seconds=seconds, model_mobs=mobs)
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
            if opening:
                profiles[name]["opening"] = opening
            # Where Exorcism and Holy Wrath go against Undead and Demon targets (live_encounters checks).
            for field, spell in (("exorcism", EXORCISM), ("holy_wrath", HOLY_WRATH)):
                if (checks.get(field) or {}).get("place") and spell in character.spells:
                    profiles[name][field] = checks[field]["place"]
            # The aura the event simulator picks for the band (live_encounters.aura_check).
            aura = checks.get("aura")
            if aura and aura["pick"] in character.spells:
                profiles[name]["aura"] = aura["pick"]
    return dict(result, profiles=profiles, plans=plans, encounter_plans=measured, opening_plans=openings,
                event_plans={label: {k: v for k, v in band.items() if k != "unreserved_sustain"}
                             for label, band in event_bands.items()},
                seal_grids=seal_events.history_grids(character, cumulative, profiles),
                lifetimes=rotation_cumulative.lifetimes(sessions, character.char["LEVEL"]), cumulative=cumulative)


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
             "Event plans average multiple pulls and show kill time in seconds. They retain the rank limit "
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
             "Each candidate order played every recorded pull of the size, weighted toward your level, with the group "
             "healer (live_encounters.event_plans). Speed kills soonest, Sustain spends the least mana within 1/0.9 of "
             "Speed's kill time, Survival costs the healer least; Speed and Sustain choose among orders tied for the "
             "best survival, and a tie keeps the size's Threat order. Survival cost is in shares of the healer's mana "
             "pool per pull.", ""]
    for label, band in measured.items():
        lines += [f"### {label}", "", f"{band['pulls']} pulls as {band['shapes']} shapes, {band['orders']} candidate "
                  "orders.", "", "| Objective | Order | Kill time (s) | Mana spent | Survival cost |",
                  "|---|---|---:|---:|---:|"]
        for key, name in (("speed", "Speed"), ("sustain", "Sustain"), ("reserved_sustain", "Sustain with reserve"),
                          ("survival", "Survival")):
            plan = band["plans"].get(key)
            if not plan:
                continue
            order = " > ".join(n for n in plan["priority"] if n not in (JUDGE, SWIFT))
            cost = f"{plan['survival']:.3f}" if plan.get("survival") is not None else "Unknown"
            lines.append(f"| {name} | {order} | {plan['seconds']:.1f} | {plan['spend']:.0f} | {cost} |")
        lines.append("")
    return "\n".join(lines)
