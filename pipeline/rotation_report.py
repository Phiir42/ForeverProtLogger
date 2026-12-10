"""Compare recorded and alternative Protection Paladin rotations on matching native pulls."""
import argparse
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, replace
from itertools import permutations, product
import json
from pathlib import Path
import re
import statistics
import sys

import _paths  # noqa: F401  (model/ on the import path)
import build_item_scores as gear
import rotation_conditions
import rotation_observations as observations
from rotation_ranks import consecration_ranks
from rotation_calibration import calibrate
from rotation_search import Action, RotationRules, optimize, replay, run_priority

FURY, CRUSADER, WISDOM = "Seal of Fury", "Seal of the Crusader", "Seal of Wisdom"
STRIKE, SHIELD, GROUND = "Holy Strike", "Holy Shield", "Consecration"
JUDGE, SWIFT, HAMMER = "Judgement", "Swift Judgement", "Hammer of Wrath"
CORE = {FURY, CRUSADER, WISDOM, STRIKE, SHIELD, GROUND, JUDGE, SWIFT, HAMMER}


def opportunities(timeline):
    """Observed engagement intervals and execute windows. No target is assumed to live past its last contact."""
    changes, execute = Counter(), []
    end = timeline["length"]
    for enemy in timeline["targets"].values():
        start = enemy["first"]
        last = enemy["death"] if enemy["death"] is not None else enemy["last"]
        if start is None or last is None:
            continue
        stop = min(last + 0.001, end)
        changes[max(0, start)] += 1
        changes[stop] -= 1
        began = None
        for reading in enemy["health"]:
            low = 0 < reading["hp"] <= 0.2 * reading["max_hp"]
            if low and began is None:
                began = reading["t"]
            if not low and began is not None:
                execute.append((began, min(stop, reading["t"])))
                began = None
        if began is not None:
            execute.append((began, stop))
    counts, active = [], 0
    for t, delta in sorted(changes.items()):
        active += delta
        if not counts or counts[-1][1] != active:
            counts.append((t, active))
    if not counts or counts[0][0] > 0:
        counts.insert(0, (0, 0))
    return counts, sorted((a, b) for a, b in execute if b > a)


def ground_coverage(timelines):
    """Compare potential contacts with recorded Consecration attempts in completed tick windows."""
    seen = [0, 0]
    capacity = [0, 0]
    for trace in timelines:
        counts, _ = opportunities(trace)
        times = [t for t, _ in counts]
        pulses = {}
        casts = [c["t"] for c in trace["casts"] if c["name"] == GROUND]
        carry = trace["carry_in"]["last_casts"].get(GROUND)
        if carry is not None and carry > -8:
            casts.insert(0, carry)
        for i, start in enumerate(casts):
            for tick in range(1, 9):
                t = start + tick
                if 0 <= t <= trace["length"] and (i == len(casts) - 1 or t <= casts[i + 1] + 0.025):
                    pulses[t] = set()
        for hit in trace["damage"]:
            if hit["name"] == GROUND and pulses:
                t = min(pulses, key=lambda t: abs(t - hit["t"]))
                if abs(t - hit["t"]) <= 0.15:
                    pulses[t].add(hit["target"])
        for t, hits in pulses.items():
            n = max(len(hits), counts[bisect_right(times, min(t + 0.025, trace["length"])) - 1][1])
            for i, count in enumerate((min(n, 4), max(n - 4, 0))):
                capacity[i] += count
            seen[0] += min(len(hits), 4)
            seen[1] += max(len(hits) - 4, 0)
    return dict(seen=seen, possible=capacity, fraction=[a / b if b else 1 for a, b in zip(seen, capacity)])


def opening(trace, conditional_block):
    """Replay settings from a pull's carry-in state, the pull's execute windows, and whether it had one target."""
    counts, execute = opportunities(trace)
    carry = trace["carry_in"]
    auras = {a["name"]: a for a in carry["auras"]}
    seal = next((name for name in auras if name.startswith("Seal of ")), None)
    shield = auras.get(SHIELD) or {}
    last_ground = carry["last_casts"].get(GROUND, -8)
    mana_events = []
    for e in trace["mana_changes"]:
        name = e["name"]
        # Block returns are recalculated for each candidate. Group and item mana are held at observed times.
        if name != "Shield Specialization" and e["amount"] > 0:
            gate = name if name in (WISDOM, "Judgement of Wisdom") else None
            mana_events.append((e["t"], e["amount"], gate))
    single = len(trace["targets"]) == 1
    settings = dict(
        initial_seal=seal, initial_seal_remaining=(auras.get(seal) or {}).get("remaining"),
        initial_shield_remaining=shield.get("remaining") or 0, initial_shield_charges=shield.get("charges"),
        initial_crusader_remaining=(auras.get("Judgement of the Crusader") or {}).get("remaining") or 0,
        initial_wisdom_remaining=(auras.get("Judgement of Wisdom") or {}).get("remaining") or 0,
        initial_consecration_remaining=max(0, 8 + last_ground), initial_cooldowns=carry["cooldowns"],
        initial_gcd_remaining=carry["gcd"], initial_spirit_delay=max(0, 5 + (carry["last_spend"] or -5)),
        target_counts=counts, shield_opportunities=[(e["t"], conditional_block) for e in trace["incoming"]],
        crusader_refresh_times=[e["t"] for e in trace["melee"] if e["event"] == "SWING_DAMAGE"] if single else [],
        mana_events=mana_events)
    return settings, execute, single


@dataclass
class Pull:
    """One native pull prepared for replay: rules, fight settings, recorded and fixed casts, and the recorded replay."""
    index: int
    log: str
    duration: float
    mana: float
    rules: RotationRules
    fight: dict
    casts: list
    fixed: list
    actual: object


def prepare(saved, trace, fields, direct, evidence, spells, conditions, snap, history, spell_power):
    """A Pull from a native trace: actions from the saved spellbook, Consecration ranks by spell ID, and the
    replay of the recorded casts. Casts outside the core rotation keep their times as fixed casts."""
    fight, execute, single = opening(trace, evidence["conditional_block"])
    fight["blocked_windows"] = conditions["blocked_windows"]
    fight["shield_opportunities"] = [(t, prob) for t, prob in fight["shield_opportunities"]
                                      if not any(a <= t < b for a, b in fight["blocked_windows"])]
    shield_windows = conditions["shield_windows"]
    fight["observed_shield_windows"] = shield_windows
    fraction = min(1, evidence["base_block"] / evidence["conditional_block"]) if evidence["conditional_block"] else 1
    refund = fields["max_mana"] * evidence["refund_fraction"]
    fields = dict(fields, shield_mana_per_proc=0, shield_refund_mana=refund, shield_refund_extra_per_proc=1-fraction)
    extra_mana = fields["max_mana"] - conditions["max_mana"]
    fight["mana_caps"] = [(t, cap + extra_mana) for t, cap in conditions["mana_budget"]["pool_changes"]]
    fight["shield_refund_events"] = [(e["t"], max(0, e["amount"] + extra_mana * evidence["refund_fraction"]),
                                      e["holy_shield_active"], fraction) for e in conditions["shield_refunds"]["events"]]
    previous = trace["carry_in"]["last_mana_gains"].get("Shield Specialization")
    fight["initial_refund_icd_remaining"] = max(0, 3 + previous) if previous is not None else 0
    # Native timestamps are CAST_SUCCESS. Instant spells begin then. A completed cast starts earlier.
    casts = sorted(((max(0, c["t"] - (spells.get(c["name"], {}).get("cast_time") or 0)), c["name"])
                    for c in trace["casts"]), key=lambda v: v[0])
    fixed = [(t, n) for t, n in casts if n not in CORE]
    actions = {}
    for n in (JUDGE, SWIFT, FURY, STRIKE, SHIELD, GROUND, CRUSADER, WISDOM, HAMMER, *dict.fromkeys(n for _, n in fixed)):
        rule = spells.get(n, {})
        if n in CORE and not rule:
            continue
        if n == CRUSADER and (not single or not evidence["crusader_power"]):
            continue
        if n == WISDOM and not any(e[2] in (WISDOM, "Judgement of Wisdom") for e in fight["mana_events"]):
            continue
        if n == HAMMER and not execute:
            continue
        threat, bonus = direct.get(n, (0, 0))
        cast_time = 0.0
        if n == HAMMER:
            match = re.search(r"for (\d+) to (\d+) Holy damage", rule["tooltip"])
            if not match or not rule["cast_time"]:
                continue
            # Saved tooltip damage includes the sheet's spell power. Hit and crit use Holy spell assumptions.
            threat = statistics.mean(map(int, match.groups())) * evidence["execute_multiplier"]
            cast_time = rule["cast_time"]
            # Charge expected white/Fury threat for the occupied cast interval.
            threat = max(0, threat - evidence["swing_threat"] * cast_time)
            # The same enemy must remain eligible through completion.
            execute = [(a, b - cast_time + 1e-8) for a, b in execute if b - a >= cast_time]
            if not execute:
                continue
        if n in CORE and n not in (SWIFT,) and rule.get("mana_cost") is None:
            raise ValueError(f"Missing saved mana cost for {n}")
        windows = tuple(execute) if n == HAMMER else ()
        if n == STRIKE:
            contact = [x["t"] for x in trace["melee"]] + [t for t, name in casts if name == STRIKE]
            if contact:
                windows = ((min(contact), trace["length"] + 0.001),)
            else:
                continue
        actions[n] = Action(cost=rule.get("mana_cost") or 0, cooldown=rule.get("cooldown") or 0,
                            gcd=rule.get("gcd") or False, threat=threat, crusader_threat=bonus, cast_time=cast_time,
                            requires_target=n in (JUDGE, SWIFT, STRIKE, HAMMER), legal_windows=windows,
                            searchable=n in CORE, seal=n if n.startswith("Seal of ") else None)
    # Preserve every recorded action even if the local spellbook cannot supply its rules.
    unknown = {n for _, n in casts} - actions.keys()
    for n in unknown:
        actions[n] = Action(cost=spells.get(n, {}).get("mana_cost") or 0, gcd=spells.get(n, {}).get("gcd") or False,
                            searchable=False, seal=n if n.startswith("Seal of ") else None)
        fixed.extend((t, name) for t, name in casts if name == n and (t, name) not in fixed)
    rules = RotationRules(actions=actions, **fields)
    lower, ranks = consecration_ranks(snap, rules, history=history, spell_power=spell_power)
    rules = replace(rules, actions={**actions, **lower})
    by_id = {v["spell_id"]: name for name, v in ranks.items() if name in rules.actions}
    def ground_name(spell_id):
        if spell_id not in by_id:
            raise ValueError(f"No comparable saved Consecration rank for spell {spell_id} on pull {saved['index']}")
        return by_id[spell_id]
    ground_names = iter(ground_name(c["spell_id"]) for c in trace["casts"] if c["name"] == GROUND)
    casts = [(t, next(ground_names) if n == GROUND else n) for t, n in casts]
    prior = next((c for c in reversed(trace["before"]) if c["name"] == GROUND), None)
    if prior and fight["initial_consecration_remaining"] > 0:
        fight["initial_consecration_action"] = ground_name(prior["spell_id"])
    mana = rules.max_mana * conditions["start_mana"] / conditions["max_mana"]
    length = saved["length"]
    actual = replay(rules, length, mana, casts, **fight)
    return Pull(saved["index"], saved["log"], length, mana, rules, fight, casts, sorted(fixed, key=lambda v: v[0]), actual)


def priorities(pulls):
    """(priority order, reserve Holy Shield mana) candidates: every order of Fury, Holy Strike, Holy Shield and
    Consecration, with Crusader first and Hammer of Wrath early where the pulls allow, and lower
    Consecration ranks after Consecration when the pulls have them."""
    # Each candidate is the same reactive policy across all pulls within this profile.
    # Off-GCD Judgements can be used at the same decision time as a primary spell.
    has_crusader = any(CRUSADER in p.rules.actions for p in pulls)
    has_execute = any(HAMMER in p.rules.actions for p in pulls)
    lower = list(dict.fromkeys(n for p in pulls for n, act in p.rules.actions.items() if act.family == GROUND and n != GROUND))
    for order, crusader, reserve, early_execute in product(permutations((FURY, STRIKE, SHIELD, GROUND)),
            (False, True) if has_crusader else (False,), (False, True), (False, True) if has_execute else (False,)):
        names = ([CRUSADER] if crusader else []) + [JUDGE, SWIFT, *([HAMMER] if early_execute else []),
                                                   *order, *([] if early_execute else [HAMMER])]
        yield names, reserve
        if lower:
            index = names.index(GROUND) + 1
            yield names[:index] + lower + names[index:], reserve


def summary(result):
    """Threat, prevented damage, ending mana, issues and casts of a replay result."""
    return dict(threat=result.threat, prevented=result.prevented, ending_mana=result.mana_remaining,
                issues=list(result.issues), casts=list(result.casts))


def test_priority(pulls, priority, shield_reserve, step, keep_ending=False):
    """Replay one priority on every pull; None for a pull with replay issues or lost fixed casts.
    keep_ending reserves the recorded replay's ending mana; shield_reserve keeps Holy Shield's cost
    before Consecration."""
    results = []
    for p in pulls:
        names = [n for n in priority if n in p.rules.actions]
        reserve = {n: p.actual.mana_remaining if keep_ending else 0 for n in names}
        if shield_reserve and SHIELD in p.rules.actions:
            for n in names:
                if (p.rules.actions[n].family or n) == GROUND:
                    reserve[n] = max(reserve[n], p.rules.actions[SHIELD].cost)
        try:
            r = run_priority(p.rules, p.duration, p.mana, names, fixed_casts=p.fixed,
                             mana_reserve=reserve, step=step, **p.fight)
        except ValueError as exc:
            if "preserve fixed casts" not in str(exc):
                raise
            r = None
        results.append(r if r and not r.issues else None)
    return results


def compare_profile(pulls, width, step, refine=False):
    """The shared priority with the most threat that keeps the recorded total prevention, the best
    mana-matched priority, and per-pull timed searches with leave-one-out holdout results."""
    trials = [(priority, reserve, test_priority(pulls, priority, reserve, step))
              for priority, reserve in priorities(pulls)]

    def select(indices):
        floor = sum(pulls[i].actual.prevented for i in indices)
        best = None
        for priority, reserve, results in trials:
            if any(results[i] is None for i in indices):
                continue
            threat = sum(results[i].threat for i in indices)
            prevention = sum(results[i].prevented for i in indices)
            qualifies = prevention + 1e-6 >= floor
            rank = (qualifies, threat if qualifies else prevention, threat, sum(results[i].mana_remaining for i in indices))
            if best is None or rank > best[0]:
                best = rank, priority, reserve, results
        return best

    best = select(range(len(pulls)))
    if best is None:
        raise ValueError("No common tested priority could preserve all fixed utility casts")
    rank, priority, reserve, policies = best
    # Historical ending mana supplies a second budget for players who want to chain pulls.
    # Require every pull to retain both its modeled prevention and its ending mana.
    efficient = None
    for order, guard, unrestricted in trials:
        conserved = test_priority(pulls, order, guard, step, keep_ending=True)
        for kept, results in ((False, unrestricted), (True, conserved)):
            if all(r and r.mana_remaining + 1e-6 >= p.actual.mana_remaining
                   and r.prevented + 1e-6 >= p.actual.prevented for p, r in zip(pulls, results)):
                threat = sum(r.threat for r in results)
                if efficient is None or threat > efficient["threat"]:
                    efficient = dict(priority=order, reserve_shield=guard, reserve_ending=kept,
                                     threat=threat, replays=[summary(r) for r in results])
    rows = []
    for i, (p, policy) in enumerate(zip(pulls, policies)):
        incumbent = policy if (not policy.issues and policy.prevented >= p.actual.prevented
                               and (p.actual.issues or policy.threat >= p.actual.threat)) else p.actual
        candidate = optimize(p.rules, p.duration, p.mana, fixed_casts=p.fixed, minimum_prevention=p.actual.prevented,
                             incumbent=incumbent, beam_width=width, step=step, **p.fight)
        coarse_threat = candidate.threat
        if refine:
            candidate = optimize(p.rules, p.duration, p.mana, fixed_casts=p.fixed, minimum_prevention=p.actual.prevented,
                                 incumbent=candidate, beam_width=2 * width, step=step / 2, **p.fight)
        holdout = None
        if len(pulls) > 1:
            training = select([j for j in range(len(pulls)) if i != j])
            if training and training[3][i] is not None:
                holdout = summary(training[3][i])
        rows.append(dict(index=p.index, log=p.log, duration=p.duration, start_mana=p.mana, fixed=p.fixed,
                         actual=summary(p.actual), policy=summary(policy), search=summary(candidate),
                         holdout=holdout, floor_met=candidate.meets_floor, pruned=candidate.search_pruned,
                         coarse_threat=coarse_threat))
    return dict(priority=[n for n in priority if any(n in p.rules.actions for p in pulls)], reserve=reserve,
                policies_tested=len(trials), policy_floor=rank[0], mana_matched=efficient, pulls=rows)


def analyze(data, db, consts, paths, width, step, reference=None, refine=False, formulas=False):
    """Rotation comparison for each encounter group of the export. reference is an export whose snapshot is at
    the level of the recorded pulls, required when data's snapshot is at another level."""
    snap, _, _ = gear.saved_character(data, db, consts)
    ref = reference or data
    ref_snap, _, _ = gear.saved_character(ref, db, consts)
    if set(data["selection"]["pull_levels"]) != {gear.fe.level_of(ref_snap)}:
        raise ValueError("Supply --reference-inputs for a sheet at the level of the recorded pulls")
    if reference is not None:
        def ledger(d):
            return {(p["log"], p["index"], p["start"]) for p in d["per_pull"] if not p.get("skip")}
        if ledger(ref) != ledger(data):
            raise ValueError("The reference export and projected export must use the same pulls")
    spells = observations.spell_rules(snap)
    matched = gear.match_recordings(data, consts, paths)
    zone, groups = gear.encounter_groups(matched)
    snaps = gear.fe.snapshots(db)
    traces = observations.extract_timelines(matched, consts, paths, spellbook_snapshots=[*snaps, ref_snap])
    model, profiles = gear.fe.load_model(), {}
    ref_char = gear.model_modes.merged(model, ref, "buff_independent")[0]["CHAR"]
    inputs = gear.model_modes.merged(model, data, "buff_independent")[0]
    char = inputs["CHAR"]
    addons = {p["id"]: p for p in gear.fe.recorded_pulls(db)}
    for name, group in groups:
        fight, _, _ = gear.encounter_inputs(group, consts)
        coverage = ground_coverage([traces[s["log"], s["index"]] for s, _ in group])
        pulls, states = [], []
        for saved, native in group:
            trace = traces[saved["log"], saved["index"]]
            cond = rotation_conditions.conditions(trace, saved, native, ref_snap, consts,
                        addon_pulls=[addons[i] for i in saved["addon_ids"] if i in addons], buff_info=db.get("buff_info", {}))
            observed_mana = cond["max_mana"]
            if not observed_mana or cond["start_mana"] is None:
                raise ValueError(f"Missing native starting resources on pull {saved['index']}")
            current_pool = observed_mana + char["MANA"] - ref_char["MANA"]
            sp = char["SP"] + (cond["spell_power"] - ref_char["SP"] if cond["spell_power"] is not None else 0)
            if formulas:  # ability values from game formulas (rotation_theory.py), not the logs' averages
                from rotation_theory import with_formulas
                calibration = with_formulas(data, snap, char, fight.get("MOB_LVL", inputs["FIGHT"]["MOB_LVL"]))
            else:
                calibration = data
            fields, direct, evidence = calibrate(model, calibration, fight, spells, mana=current_pool, spell_power=sp)
            fields["consecration_primary_threat_per_tick"] *= coverage["fraction"][0]
            fields["consecration_extra_threat_per_tick"] *= coverage["fraction"][1]
            fields.update(shield_duration=spells[SHIELD]["duration"], shield_charges=spells[SHIELD]["charges"],
                          crusader_debuff_duration=spells[CRUSADER]["judgement_duration"] if CRUSADER in spells else 40)
            fields["base_mana_per_second"] = evidence["passive_mana"] + cond["camp_mp5"] / 5
            if cond["snapshot_spirit_mana_per_second"] is not None:
                fields["spirit_mana_per_second"] = (cond["snapshot_spirit_mana_per_second"]
                                                     + (char["SPI"] - ref_char["SPI"]) * inputs["ASSUMPTIONS"]["SPI_REGEN"])
            fields["locked_melee_threat_per_second"] = evidence["white_threat_per_second"]
            pulls.append(prepare(saved, trace, fields, direct, evidence, spells, cond, snap, snaps, sp))
            states.append(dict(index=saved["index"], observed_mana=cond["start_mana"], max_mana=observed_mana,
                               projected_max_mana=current_pool, spell_power=sp, camp_mp5=cond["camp_mp5"],
                               rf=cond["righteous_fury"], blocked_windows=cond["blocked_windows"],
                               mana_budget=cond["mana_budget"]))
        profiles[name] = dict(coverage=coverage, states=states, **compare_profile(pulls, width, step, refine))
    return dict(zone=zone, snapshot=data["snapshot"]["id"], level=gear.fe.level_of(snap),
                combat_levels=data["selection"]["pull_levels"], width=width, step=step, profiles=profiles,
                reference_snapshot=ref_snap["id"], refine=refine)


def totals(rows, variant):
    """Threat and prevented damage summed over rows for one variant (actual, policy, search or holdout)."""
    return {name: sum(row[variant][name] for row in rows) for name in ("threat", "prevented")}


def change_text(value, baseline):
    """Change of value from baseline as signed percent text, or "unavailable" for a zero baseline."""
    return f"{100 * (value / baseline - 1):+.1f}%" if baseline else "unavailable"


def cast_counts(rows, variant):
    """Casts per spell over rows for one variant."""
    return Counter(name for row in rows for _, name in row[variant]["casts"])


def sequence(casts, limit=8):
    """The first limit casts as "12.3s Name" text, or "No casts"."""
    return ", ".join(f"{t:.1f}s {name}" for t, name in casts[:limit]) or "No casts"


def describe(result):
    """Markdown rotation report for an analyze result."""
    lines = ["# Protection Paladin rotation comparison", "",
             f"{result['zone']}, level {result['level']} character snapshot #{result['snapshot']}, "
             f"combat recorded at level {', '.join(map(str, result['combat_levels']))}.",
             "", "The objective is total threat while preventing at least as much modeled damage as the recorded casts. "
             "The model selects one priority order for all pulls in each profile. A second search can change the sequence for each "
             "individual pull using its known duration and enemy timeline. Positive threat changes favor the alternative.",
             "", "| Encounter | Pulls | Recorded cadence, modeled TPS | Shared priority TPS | Change | Timed search TPS | Change |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for name, profile in result["profiles"].items():
        rows = profile["pulls"]
        duration = sum(row["duration"] for row in rows)
        actual, policy, search = (totals(rows, variant)["threat"] for variant in ("actual", "policy", "search"))
        lines.append(f"| {name} | {len(rows)} | {actual/duration:.1f} | {policy/duration:.1f} | {change_text(policy, actual)} "
                     f"| {search/duration:.1f} | {change_text(search, actual)} |")
    for name, profile in result["profiles"].items():
        rows = profile["pulls"]
        pr = [n for n in profile["priority"] if n not in (JUDGE, SWIFT) and not n.startswith("Consecration (Rank")]
        lines.extend(["", f"## {name}", "",
                      "Try the first available action in this order. " + " → ".join(pr) + ".",
                      "Use Judgement and Swift Judgement between global cooldowns when a useful seal is active. "
                      "Refresh Fury on expiry. Holy Shield can be renewed after its active charges expire. "
                      "Hammer of Wrath requires an eligible target and time to finish the cast."])
        if CRUSADER in pr:
            lines.append("Judge Crusader once on the same enemy, then switch to Fury. Melee hits can maintain the debuff.")
        if profile["reserve"]:
            lines.append("Only cast Consecration when enough mana remains for Holy Shield.")
        if any(n.startswith("Consecration (Rank") for n in profile["priority"]):
            lines.append("Try rank 3 first, then rank 2 and rank 1 if needed to meet the mana requirement. "
                         "All three ranks share the same cooldown and ground effect.")
        lines.append(f"The model tested {profile['policies_tested']} priorities. "
                     + ("The shared priority met the total prevention requirement across the profile."
                        if profile["policy_floor"] else
                        "No tested shared priority met the total prevention requirement. This one had the highest prevention."))
        pools = [s["projected_max_mana"] for s in profile["states"]]
        for variant, label in (("actual", "recorded cadence"), ("policy", "shared priority")):
            mana_pct = statistics.median(100 * row[variant]["ending_mana"] / cap for row, cap in zip(rows, pools))
            lines.append(f"Median modeled mana remaining with the {label} was {mana_pct:.0f}%.")
        efficient = profile["mana_matched"]
        if efficient:
            gain = change_text(efficient["threat"], totals(rows, "actual")["threat"])
            lines.append(f"Requiring at least the recorded ending mana and prevention on every pull gave {gain} threat "
                         "with the best qualifying shared priority.")
            alternate = [n for n in efficient["priority"] if n not in (JUDGE, SWIFT) and not n.startswith("Consecration (")]
            lines.append("Mana-matched order. " + " → ".join(alternate) + ".")
            if efficient["reserve_ending"]:
                lines.append("This order reserved the recorded cadence's modeled ending mana while choosing casts.")
        else:
            lines.append("No tested shared priority retained both ending mana and prevention on every pull in this profile.")
        held = [row for row in rows if row["holdout"] is not None]
        if held:
            gain = change_text(totals(held, "holdout")["threat"], totals(held, "actual")["threat"])
            safe = sum(row["holdout"]["prevented"] >= row["actual"]["prevented"] - 1e-6 for row in held)
            lines.append(f"Choosing the priority on the other pulls produced {gain} modeled threat on "
                         f"{len(held)}/{len(rows)} held-out pulls combined. It matched or exceeded recorded prevention "
                         f"on {safe}/{len(held)}. All pulls share the same encounter calibration.")
        lines.extend(["", "| Ability | Recorded casts | Shared priority | Timed search |", "|---|---:|---:|---:|"])
        counts = [cast_counts(rows, variant) for variant in ("actual", "policy", "search")]
        for spell in sorted(set().union(*counts)):
            lines.append(f"| {spell} | " + " | ".join(str(c[spell]) for c in counts) + " |")
        lines.extend(["", "| Native pull | Length | Start mana | Recorded TPS | Priority TPS | Search TPS | "
                      "Search change in prevented damage | Prevention floor |",
                      "|---:|---:|---:|---:|---:|---:|---:|"])
        for row in rows:
            d = row["duration"]
            scores = [row[k]["threat"] / d for k in ("actual", "policy", "search")]
            delta = row["search"]["prevented"] - row["actual"]["prevented"]
            lines.append(f"| {row['index']} | {d:.1f} s | {row['start_mana']:.0f} | {scores[0]:.1f} | "
                         f"{scores[1]:.1f} | {scores[2]:.1f} | {delta:+.1f} | {'met' if row['floor_met'] else 'missed'} |")
        median = statistics.median(r["duration"] for r in rows)
        sample = min(rows, key=lambda r: abs(r["duration"] - median))
        lines.extend(["", f"Opening casts on pull #{sample['index']} ({sample['duration']:.1f} s).", "",
                      "- Recorded. " + sequence(sample["actual"]["casts"]),
                      "- Shared priority. " + sequence(sample["policy"]["casts"]),
                      "- Timed search. " + sequence(sample["search"]["casts"])])
        issues = [(r["index"], t, spell, reason) for r in rows for t, spell, reason in r["actual"]["issues"]]
        if issues:
            lines.extend(["", f"The recorded cadence exceeded a modeled constraint {len(issues)} time(s). "
                          "Its casts were retained. The JSON lists every timestamp and discrepancy."])
        coverage = profile["coverage"]
        lines.append("")
        if any(coverage["possible"]):
            lines.append(f"Consecration hit {coverage['seen'][0]} of {coverage['possible'][0]} estimated first-four "
                         f"target opportunities and {coverage['seen'][1]} of {coverage['possible'][1]} additional "
                         "opportunities in observed cast windows. The comparison applies these contact rates to both sequences.")
        else:
            lines.append("No Consecration ticks were available to measure ground coverage. The model assumes contact with engaged targets.")
    lines.extend(["", "## Interpretation", "",
                  f"The timed search considers new actions every {result['step']:g}s and retains up to {result['width']} "
                  "candidate states per decision. Its best sequence is a feasible result of bounded search when the "
                  "per-pull floor is met. Each pull starts independently with its recorded cooldowns and observed carry-in auras. "
                  "Ending mana has no assigned value for the next pull.",
                  "", "Threat is an expected value from the gear model. A native damage event does not measure threat. "
                  "Righteous Fury is assumed active for both sequences using the model's current threat multiplier. "
                  "The logs include pulls without that buff. Healing from the group, taunt timing, and threat on the least secure enemy "
                  "can change which action is best in play.",
                  "", "Enemy contact runs from first to last observation or death. Ground coverage uses measured native ticks. "
                  "Spell range, target position, interruptions, and movement are only partially observed. "
                  "Hammer of Wrath uses observed enemy health and the saved cast time. Its crit multiplier is assumed. "
                  "Exorcism needs a verified creature type. Utility casts retain their recorded times and mana costs when available. "
                  "The control or healing value of those fixed actions is outside the threat comparison.",
                  "", f"Native mana caps, starting fractions and Holy spell power are adjusted by the difference between "
                  f"the selected character sheet and combat-level snapshot #{result['reference_snapshot']}. "
                  "The projected cast costs come from the saved spellbook. The model preserves observed Camp Benefits, external mana "
                  "and the timestamps of Wisdom proc opportunities. Wisdom returns require the corresponding seal or judgement. "
                  "Shield Specialization returns depend on Holy Shield and its internal cooldown. No extra mana is granted to "
                  "explain differences between the replay and recorded mana samples.",
                  "", "The Crusader option applies the saved Holy damage modifier to one continuing target. While the seal is held, "
                  "its separate melee haste and damage tradeoff is uncalibrated. The five-piece Krol'dok Stamina effect and "
                  "unidentified Legacy bonuses have no additional modeled effect."])
    if result["refine"]:
        lines.extend(["", f"A second timed search used {result['step']/2:g}s decisions and up to {2*result['width']} states. "
                      "It retained a feasible first-pass schedule whenever that scored better."])
    return "\n".join(lines) + "\n"


ATTACKERS = re.compile(r"(\d+)(?:-(\d+)|(\+))? attackers?")


def addon_data(result, consts, spells):
    """The in-game display's table: each profile's shared priority and the timers the addon needs to follow it."""
    profiles, used = [], set()
    for name, profile in result["profiles"].items():
        order = []
        for action in profile["priority"]:
            base = re.sub(r" \(Rank \d+\)$", "", action)
            if base not in order:
                order.append(base)
        used.update(order)
        entry = dict(label=name, priority=order, reserve_shield=bool(profile["reserve"]), pulls=len(profile["pulls"]),
                     lower_ranks=[a for a in profile["priority"] if a not in order])
        match = ATTACKERS.fullmatch(name)
        if match:
            low = int(match[1])
            entry.update(kind="pack", min=low, max=int(match[2]) if match[2] else (99 if match[3] else low))
        else:
            entry.update(kind="boss")
        profiles.append(entry)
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
            rule["duration"] = 8                      # rotation_search: consecration_ticks x tick interval
        elif name in (FURY, CRUSADER, WISDOM):
            rule["duration"] = spell["duration"] or 30
            if spell.get("judgement_duration"):
                rule["judgement_duration"] = spell["judgement_duration"]
        rules[name] = rule
    # Every active spell the model saw, so the addon can name abilities learned since.
    return dict(zone=result["zone"], level=result["level"], snapshot_id=result["snapshot"],
                guid=consts["character"]["guid"], combat_levels=result["combat_levels"], profiles=profiles, spells=rules,
                known=sorted(spells))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--reference-inputs", type=Path, help="Matching export of the original combat-level character")
    parser.add_argument("--sv", type=Path)
    parser.add_argument("--logs", nargs="+")
    parser.add_argument("--report", type=Path, default=gear.ROOT / "inputs" / "rotation-comparison.md")
    parser.add_argument("--json", type=Path, help="Write every proposed and recorded cast with its timestamp")
    parser.add_argument("--beam-width", type=int, default=128)
    parser.add_argument("--step", type=float, default=0.5)
    parser.add_argument("--refine", action="store_true", help="Repeat timed search at half the interval and twice the width")
    parser.add_argument("--addon-data", type=Path, help="Also write the in-game display's table (RotationData.lua)")
    parser.add_argument("--formulas", action="store_true",
                        help="Take each ability's damage and hit chances from game formulas instead of the logs")
    args = parser.parse_args()
    try:
        if not (args.beam_width > 0 and 0 < args.step <= 1):
            raise ValueError("Use a positive beam width and a decision interval of at most one second")
        data = gear.model_modes.load_inputs(args.inputs)
        c = gear.fe.load_constants()
        db = gear.fe.load_sv(args.sv or data.get("saved_variables") or c["paths"]["saved_variables"])
        ref = gear.model_modes.load_inputs(args.reference_inputs) if args.reference_inputs else None
        result = analyze(data, db, c, args.logs, args.beam_width, args.step, ref, args.refine, args.formulas)
        gear.write_atomic(args.report, describe(result))
        if args.json:
            gear.write_atomic(args.json, json.dumps(result, indent=2, allow_nan=False) + "\n")
        if args.addon_data:
            snap, _, _ = gear.saved_character(data, db, c)
            table = addon_data(result, c, observations.spell_rules(snap))
            gear.write_atomic(args.addon_data, "-- Generated locally by pipeline/rotation_report.py\nFPLRotationData = "
                              + gear.lua(table) + "\n")
    except (ValueError, OSError, gear.fe.Stop) as exc:
        parser.exit(2, f"Cannot compare rotations: {exc}\n")
    print(f"{result['zone']}, {len(result['profiles'])} profiles -> {args.report}")


if __name__ == "__main__":
    main()
