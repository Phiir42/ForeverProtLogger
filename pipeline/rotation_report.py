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

import _paths  # noqa: F401  (model/ on the import path)
import ability_formulas as af
import build_item_scores as gear
from fpl_logs import boss_names, boss_sample_exclusion
import mana_order
import rotation_conditions
import rotation_cumulative
import rotation_observations as observations
import seal_planner
from rotation_ranks import consecration_ranks, _learned, trainer_check
from rotation_calibration import calibrate
from rotation_search import Action, DEFAULT_GCD, RotationRules, best_incumbent, optimize, replay, run_priority

FURY, CRUSADER, WISDOM = "Seal of Fury", "Seal of the Crusader", "Seal of Wisdom"
STRIKE, SHIELD, GROUND = "Holy Strike", "Holy Shield", "Consecration"
JUDGE, SWIFT, HAMMER, EXORCISM = "Judgement", "Swift Judgement", "Hammer of Wrath", "Exorcism"
JUSTICE = "Hammer of Justice"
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


def _crusader_limits(trace, carried):
    """Match each observed Judgement to the end of its target's debuff or lifetime."""
    windows = {}
    for guid, enemy in trace["targets"].items():
        end = enemy["death"]
        if end is None and enemy["last"] is not None:
            # Include the last contact, as in opportunities().
            end = enemy["last"] + .001
        if enemy["first"] is not None and end is not None:
            windows[guid] = (enemy["first"], end)

    events = [a for a in trace.get("aura_events", ()) if a["name"] == "Judgement of the Crusader"
              and a.get("target") in windows]

    def expires(guid, start=None):
        end = windows[guid][1]
        for aura in events:
            if aura["target"] == guid and aura["event"] == "removed":
                if start is None or aura["t"] > start:
                    end = min(end, aura["t"])
        return end

    limits = {}
    for cast in trace.get("casts", ()):
        if cast["name"] not in (JUDGE, SWIFT):
            continue
        t, guid = cast["t"], cast.get("target")
        if guid in windows:
            limits[t, cast["name"]] = expires(guid, t)
            continue
        # A success can omit the target. Prefer matching applications within
        # 25 ms. Without a unique recipient use the earliest possible expiry.
        possible = {a["target"] for a in events if a["event"] in ("applied", "refresh")
                    and abs(a["t"] - t) <= .025}
        if not possible:
            possible = {g for g, (start, end) in windows.items() if start <= t < end}
        limits[t, cast["name"]] = min((expires(g, t) for g in possible), default=t)
    settings = dict(crusader_windows=tuple(windows.values()), crusader_cast_limits=limits)
    if carried and carried.get("target") in windows:
        settings["initial_crusader_limit"] = expires(carried["target"])
    return settings


def _mana_gains(trace):
    # Block returns are recalculated for each candidate. Group and item mana stay at observed times.
    return (e for e in trace["mana_changes"] if e["name"] != "Shield Specialization" and e["amount"] > 0)


def opening(trace, conditional_block):
    """Replay settings from a pull's carry-in state, the pull's execute windows, and whether it had one target."""
    counts, execute = opportunities(trace)
    carry = trace["carry_in"]
    single = len(trace["targets"]) == 1
    judged = {"Judgement of the Crusader", "Judgement of Wisdom"}
    auras = {a["name"]: a for a in carry["auras"]
             if a["name"] not in judged or (single and a.get("target") in trace["targets"])}
    seal = next((name for name in auras if name.startswith("Seal of ")), None)
    shield = auras.get(SHIELD) or {}
    last_ground = carry["last_casts"].get(GROUND, -8)
    mana_events = []
    for e in _mana_gains(trace):
        name = e["name"]
        gate = name if name in (WISDOM, "Judgement of Wisdom") else None
        mana_events.append((e["t"], e["amount"], gate))
    settings = dict(
        initial_seal=seal, initial_seal_remaining=(auras.get(seal) or {}).get("remaining"),
        initial_shield_remaining=shield.get("remaining") or 0, initial_shield_charges=shield.get("charges"),
        initial_crusader_remaining=(auras.get("Judgement of the Crusader") or {}).get("remaining") or 0,
        initial_wisdom_remaining=(auras.get("Judgement of Wisdom") or {}).get("remaining") or 0,
        initial_consecration_remaining=max(0, 8 + last_ground), initial_cooldowns=carry["cooldowns"],
        initial_gcd_remaining=carry["gcd"],
        initial_spirit_delay=max(0, 5 + carry["last_spend"]) if carry["last_spend"] is not None else 0,
        target_counts=counts, shield_opportunities=[(e["t"], conditional_block) for e in trace["incoming"]],
        crusader_refresh_times=[e["t"] for e in trace["melee"] if e["event"] == "SWING_DAMAGE"] if single else [],
        mana_events=mana_events, **_crusader_limits(trace, auras.get("Judgement of the Crusader")))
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
    observed_durations: dict | None = None
    post_payment: dict | None = None


def _post_payment(trace, rules, ground_by_id, refunds):
    """Translate verified native orders into indices within each replay timestamp."""
    names = {c["order"]: ground_by_id.get(c["spell_id"]) if c["name"] == GROUND else c["name"]
             for c in trace["casts"] if "order" in c}
    costs = {order: rules.actions[name].cost for order, name in names.items() if name in rules.actions}
    verified = mana_order.post_payment_orders(trace, costs)
    result = {}
    if verified:
        for kind, events in enumerate((_mana_gains(trace), refunds)):
            positions = Counter()
            for event in events:
                t = event["t"]
                cast_order = verified.get(event.get("order"))
                if cast_order is not None:
                    key = (t, names[cast_order])
                    result.setdefault(key, (set(), set()))[kind].add(positions[t])
                positions[t] += 1
    return result


def pull_actions(actions, haste, default_gcd=DEFAULT_GCD):
    """Rank matching uses base cooldowns. Apply pull haste only after all ranks have been matched."""
    result = {}
    for name, action in actions.items():
        base = action.gcd_seconds(default_gcd)
        gcd = observations.effective_gcd(action.family or name, base, haste)
        result[name] = replace(action, gcd=gcd) if gcd != base else action
    return result


def prepare(saved, trace, fields, direct, evidence, spells, conditions, snap, history, spell_power):
    """A Pull from a native trace: actions from the saved spellbook, Consecration ranks by spell ID, and the
    replay of the recorded casts. Casts outside the core rotation keep their times as fixed casts."""
    fight, execute, single = opening(trace, evidence["conditional_block"])
    fight["blocked_windows"] = conditions["blocked_windows"]
    fight["shield_opportunities"] = [(t, prob) for t, prob in fight["shield_opportunities"]
                                      if not any(a <= t < b for a, b in fight["blocked_windows"])]
    shield_windows = conditions["shield_windows"]
    fight["observed_shield_windows"] = shield_windows
    fight["spent_shields"] = conditions.get("spent_shields", ())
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
    casts, observed_durations = [], {}
    hammer_time = observations.hammer_duration(spells.get(HAMMER, {}).get("cast_time"), saved.get("haste"))
    for cast in trace["casts"]:
        name, end = cast["name"], cast["t"]
        elapsed = cast.get("cast_elapsed") if name == HAMMER else None
        nominal = hammer_time if name == HAMMER else spells.get(name, {}).get("cast_time")
        start = max(0, end - (elapsed or nominal or 0))
        casts.append((start, name))
        if elapsed is not None:
            observed_durations[start, name] = end - start
    casts.sort(key=lambda v: v[0])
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
            cast_time = hammer_time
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
            if not contact:
                continue
            # Holy Strike requires a weapon. Unarmed swings still establish melee contact.
            start = min(contact)
            disarms = conditions.get("disarm_windows", ())
            armed = []
            for left, right in disarms:
                if start < left:
                    armed.append((start, left))
                start = max(start, right)
            if not disarms or disarms[-1][1] < trace["length"]:
                armed.append((start, trace["length"] + 0.001))
            # Empty legal_windows means unrestricted. A zero-length window admits no cast.
            windows = tuple(armed) or ((0, 0),)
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
    rules = replace(rules, actions=pull_actions({**actions, **lower}, saved.get("haste"), rules.gcd))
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
    post_payment = _post_payment(trace, rules, by_id, conditions["shield_refunds"]["events"])
    actual = replay(rules, length, mana, casts, observed_durations=observed_durations,
                    post_payment=post_payment, **fight)
    return Pull(saved["index"], saved["log"], length, mana, rules, fight, casts, sorted(fixed, key=lambda v: v[0]),
                actual, observed_durations, post_payment)


def priorities(pulls):
    """Compare shared orders with each Consecration rank as the highest allowed rank."""
    # Each candidate is the same reactive policy across all pulls within this profile.
    # Off-GCD Judgements can be used at the same decision time as a primary spell.
    has_crusader = any(CRUSADER in p.rules.actions for p in pulls)
    has_execute = any(HAMMER in p.rules.actions for p in pulls)
    lower = {n: int(match[1]) for p in pulls for n, act in p.rules.actions.items()
             if act.family == GROUND and act.searchable and GROUND in p.rules.actions
             and act.cost < p.rules.actions[GROUND].cost
             and (match := re.fullmatch(r"Consecration \(Rank (\d+)\)", n))}
    ranks = [GROUND, *sorted(lower, key=lower.get, reverse=True)]
    for order, crusader, reserve, early_execute in product(permutations((FURY, STRIKE, SHIELD, GROUND)),
            (False, True) if has_crusader else (False,), (False, True), (False, True) if has_execute else (False,)):
        names = ([CRUSADER] if crusader else []) + [JUDGE, SWIFT, *([HAMMER] if early_execute else []),
                                                   *order, *([] if early_execute else [HAMMER])]
        index = names.index(GROUND)
        for start in range(len(ranks)):
            yield names[:index] + ranks[start:] + names[index + 1:], reserve


def summary(result):
    """Threat, prevented damage, ending mana, issues and casts of a replay result."""
    return dict(threat=result.threat, prevented=result.prevented, ending_mana=result.mana_remaining,
                issues=list(result.issues), casts=list(result.casts))


def test_priority(pulls, priority, shield_reserve, step, keep_ending=False, *, cast_spacing=0):
    """Replay one priority on every pull; None for a pull with replay issues or lost fixed casts.
    keep_ending reserves the recorded replay's ending mana; shield_reserve keeps Holy Shield's cost
    before every Consecration. Otherwise keep it when the cooldown ends within five seconds."""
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
                             mana_reserve=reserve, shield_window=5, step=step, cast_spacing=cast_spacing, **p.fight)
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

    def select(indices, candidates):
        floor = sum(pulls[i].actual.prevented for i in indices)
        best = None
        for priority, reserve, results in candidates:
            if any(results[i] is None for i in indices):
                continue
            threat = sum(results[i].threat for i in indices)
            prevention = sum(results[i].prevented for i in indices)
            qualifies = prevention + 1e-6 >= floor
            rank = (qualifies, threat if qualifies else prevention, threat, sum(results[i].mana_remaining for i in indices))
            if best is None or rank > best[0]:
                best = rank, priority, reserve, results
        return best

    best = select(range(len(pulls)), trials)
    if best is None:
        raise ValueError("No common tested priority could preserve all fixed utility casts")
    rank, priority, reserve, policies = best
    # Historical ending mana supplies a second budget for players who want to chain pulls.
    # Require every pull to retain both its modeled prevention and its ending mana.
    efficient = None
    # A proposed sequence cannot rely on observed-only cast delays or payment ordering.
    incumbents = [replay(p.rules, p.duration, p.mana, p.casts, **p.fight) if not p.actual.issues else None
                  for p in pulls]
    for order, guard, unrestricted in trials:
        conserved = test_priority(pulls, order, guard, step, keep_ending=True)
        for kept, results in ((False, unrestricted), (True, conserved)):
            for i, (p, result) in enumerate(zip(pulls, results)):
                incumbents[i] = best_incumbent(incumbents[i], result, p.actual.prevented)
            if all(r and r.mana_remaining + 1e-6 >= p.actual.mana_remaining
                   and r.prevented + 1e-6 >= p.actual.prevented for p, r in zip(pulls, results)):
                threat = sum(r.threat for r in results)
                if efficient is None or threat > efficient["threat"]:
                    efficient = dict(priority=order, reserve_shield=guard, reserve_ending=kept,
                                     threat=threat, replays=[summary(r) for r in results])
    rows = []
    for i, (p, policy) in enumerate(zip(pulls, policies)):
        incumbent = incumbents[i]
        candidate = optimize(p.rules, p.duration, p.mana, fixed_casts=p.fixed, minimum_prevention=p.actual.prevented,
                             incumbent=incumbent, beam_width=width, step=step, **p.fight)
        coarse_threat = candidate.threat
        if refine:
            candidate = optimize(p.rules, p.duration, p.mana, fixed_casts=p.fixed, minimum_prevention=p.actual.prevented,
                                 incumbent=candidate, beam_width=2 * width, step=step / 2, **p.fight)
        holdout = None
        if len(pulls) > 1:
            training = select([j for j in range(len(pulls)) if i != j], trials)
            if training and training[3][i] is not None:
                holdout = summary(training[3][i])
        rows.append(dict(index=p.index, log=p.log, duration=p.duration, start_mana=p.mana, fixed=p.fixed,
                         actual=summary(p.actual), policy=summary(policy), search=summary(candidate),
                         holdout=holdout, floor_met=candidate.meets_floor, pruned=candidate.search_pruned,
                         coarse_threat=coarse_threat))
    timing = []
    for spacing in (.25, .5):
        spaced = [(order, guard, test_priority(pulls, order, guard, step, cast_spacing=spacing))
                  for order, guard, _ in trials]
        lookup = {(tuple(order), guard): results for order, guard, results in spaced}
        outcomes = lookup[tuple(priority), reserve]
        tuned = select(range(len(pulls)), spaced)
        # Both orders must be selected without the test pull, then evaluated at the same gap.
        held = []
        for i in range(len(pulls)):
            train = [j for j in range(len(pulls)) if i != j]
            if not train:
                continue
            base = select(train, trials)
            fitted = select(train, spaced)
            if base is None or fitted is None:
                continue
            original = lookup[tuple(base[1]), base[2]][i]
            alternative = fitted[3][i]
            if original is not None and alternative is not None:
                held.append(dict(index=pulls[i].index, log=pulls[i].log, base=original.threat,
                                 fitted=alternative.threat, base_prevention=original.prevented,
                                 fitted_prevention=alternative.prevented, floor=pulls[i].actual.prevented,
                                 mana_delta=alternative.mana_remaining - original.mana_remaining))
        trial = dict(ms=int(1000 * spacing), held=held)
        timing.append(trial)
        if tuned:
            trial["fitted"] = dict(priority=tuned[1], reserve=tuned[2], meets_floor=tuned[0][0],
                                   threat=sum(o.threat for o in tuned[3]),
                                   prevented=sum(o.prevented for o in tuned[3]))
        if any(o is None for o in outcomes):
            trial["unavailable"] = True
            continue
        prevented = sum(o.prevented for o in outcomes)
        trial.update(threat=sum(o.threat for o in outcomes), prevented=prevented,
                     meets_floor=prevented + 1e-6 >= sum(p.actual.prevented for p in pulls),
                     casts=sum(len(o.casts) for o in outcomes),
                     mana_delta=statistics.median(o.mana_remaining - base.mana_remaining
                                                  for o, base in zip(outcomes, policies)))
    return dict(priority=[n for n in priority if any(n in p.rules.actions for p in pulls)], reserve=reserve, spacing_trials=timing,
                policies_tested=len(trials), policy_floor=rank[0], mana_matched=efficient, pulls=rows)


def replay_groups(data, db, consts, reference, formulas, matched, groups, paths, *, errors=None, traces=None):
    """Prepare identical pull replays for both reports. Only the dungeon report accepts partial results."""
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
    snaps = gear.fe.snapshots(db)
    if traces is None:
        traces = {}
    traces.update(observations.extract_timelines(matched, consts, paths, spellbook_snapshots=[*snaps, ref_snap]))
    model = gear.fe.load_model()
    ref_char = gear.model_modes.merged(model, ref, "buff_independent")[0]["CHAR"]
    inputs = gear.model_modes.merged(model, data, "buff_independent")[0]
    char = inputs["CHAR"]
    addons = {p["id"]: p for p in gear.fe.recorded_pulls(db)}
    regen_sources = {s["id"]: s for s in snaps if s.get("id") and gear.fe.level_of(s) == gear.fe.level_of(ref_snap)}
    for name, group in groups:
        fight, _, _ = gear.encounter_inputs(group, consts)
        coverage = ground_coverage([traces[s["log"], s["index"]] for s, _ in group])
        pulls, states = [], []

        def prepare_one(saved, native):
            trace = traces[saved["log"], saved["index"]]
            cond = rotation_conditions.conditions(trace, saved, native, ref_snap, consts,
                        regen_snapshot=regen_sources.get(saved.get("snapshot")),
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
            from pull_haste import replay_fight
            from rotation_theory import sheet_haste
            observed = replay_fight(fight, saved, inputs, sheet_haste=sheet_haste(data, "buff_independent"))
            fields, direct, evidence = calibrate(model, calibration, observed, spells, mana=current_pool, spell_power=sp)
            fields["consecration_primary_threat_per_tick"] *= coverage["fraction"][0]
            fields["consecration_extra_threat_per_tick"] *= coverage["fraction"][1]
            fields.update(shield_duration=spells[SHIELD]["duration"], shield_charges=spells[SHIELD]["charges"],
                          crusader_debuff_duration=spells[CRUSADER]["judgement_duration"] if CRUSADER in spells else 40)
            fields["base_mana_per_second"] = evidence["passive_mana"] + (cond["camp_mp5"] + cond["blessing_mp5"]) / 5
            if cond["snapshot_spirit_mana_per_second"] is not None:
                fields["spirit_mana_per_second"] = (cond["snapshot_spirit_mana_per_second"]
                                                     + (char["SPI"] - ref_char["SPI"]) * inputs["ASSUMPTIONS"]["SPI_REGEN"])
            fields["locked_melee_threat_per_second"] = evidence["white_threat_per_second"]
            pull = prepare(saved, trace, fields, direct, evidence, spells, cond, snap, snaps, sp)
            state = dict(index=saved["index"], observed_mana=cond["start_mana"], max_mana=observed_mana,
                         projected_max_mana=current_pool, spell_power=sp, camp_mp5=cond["camp_mp5"],
                         rf=cond["righteous_fury"], blocked_windows=cond["blocked_windows"],
                         mana_budget=cond["mana_budget"])
            return pull, state

        for saved, native in group:
            try:
                pull, state = prepare_one(saved, native)
            except ValueError as exc:
                if errors is None:
                    raise
                errors[saved["log"], saved["index"]] = str(exc)
                continue
            pulls.append(pull)
            states.append(state)
        yield name, coverage, states, pulls


def analyze(data, db, consts, paths, width, step, reference=None, refine=False, formulas=False):
    """Rotation comparison for each encounter group of the export. reference is an export whose snapshot is at
    the level of the recorded pulls, required when data's snapshot is at another level."""
    matched = gear.match_recordings(data, consts, paths)
    zone, groups = gear.encounter_groups(matched, gear.pooled_zone(data))
    profiles, traces = {}, {}
    for name, coverage, states, pulls in replay_groups(data, db, consts, reference, formulas, matched, groups, paths,
                                                      traces=traces):
        profiles[name] = dict(coverage=coverage, states=states, **compare_profile(pulls, width, step, refine))
    snap = data["snapshot"]
    ref_snap = (reference or data)["snapshot"]
    for name, group in groups:
        if name in profiles:
            profiles[name].update(boss_identity(name, group))
            exclusions = {(saved["log"], saved["index"]): boss_sample_exclusion(native) for saved, native in group}
            for row in profiles[name]["pulls"]:
                reason = exclusions[row["log"], row["index"]]
                if reason:
                    row["boss_exclusion"] = reason
    return dict(zone=zone, snapshot=snap["id"], level=snap["level"],
                seals=seal_planner.build(data, db, consts, matched, traces),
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


def spacing_comparison(trials, count):
    lines = ["", "Reordering for each gap. Both orders run at the indicated spacing. The baseline order "
             "was selected at zero spacing. Each held-out comparison selects both orders on the other "
             "pulls. Prevention counts show how often each order met the recorded pull's target. "
             "Mana is the median held-out change. Only pulls with two legal replays count.", "",
             "| Gap | Threat change on training pulls | Held out | Held-out threat change | "
             "Prevention met, baseline → reordered | Mana change |",
             "|---|---:|---:|---:|---:|---:|"]
    for trial in trials:
        fitted, held = trial.get("fitted"), trial["held"]
        gain = (change_text(fitted["threat"], trial["threat"])
                if fitted and not trial.get("unavailable") else "—")
        row = f"| {trial['ms']} ms | {gain} | {len(held)}/{count} |"
        if not held:
            lines.append(row + " — | — | — |")
            continue
        change = change_text(sum(x["fitted"] for x in held), sum(x["base"] for x in held))
        before, after = (sum(x[k] + 1e-6 >= x["floor"] for x in held)
                         for k in ("base_prevention", "fitted_prevention"))
        mana = statistics.median(x["mana_delta"] for x in held)
        lines.append(f"{row} {change} | {before} → {after} | {mana:+z.1f} |")
    return lines


def describe(result):
    """Markdown rotation report for an analyze result."""
    lines = ["# Protection Paladin rotation comparison", "",
             f"{result['zone']}, level {result['level']} character snapshot #{result['snapshot']}, "
             f"combat recorded at level {', '.join(map(str, result['combat_levels']))}.",
             ""]
    if result.get("trainer_check"):
        lines += ["Check with a trainer for " + ", ".join(result["trainer_check"])
                  + ". The saved spellbook has lower ranks.", ""]
    lines += ["The objective is total threat while preventing at least as much modeled damage as the recorded casts. "
             "The shared priority checks total prevention across the profile. The timed search checks prevention on each "
             "pull separately, so it can give up threat on a pull where the shared priority prevents too little damage. "
             "Both changes are relative to recorded cadence.",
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
            first = next(n for n in profile["priority"] if n == GROUND or n.startswith("Consecration (Rank"))
            lines.append(f"Start with {first} and use a lower listed rank if needed to meet the mana requirement. "
                         "All ranks share the same cooldown and ground effect.")
        lines.append(f"The model tested {profile['policies_tested']} priorities. "
                     + ("The shared priority met the total prevention requirement across the profile."
                        if profile["policy_floor"] else
                        "No tested shared priority met the total prevention requirement. This one had the highest prevention."))
        excluded = Counter(row["boss_exclusion"] for row in rows if row.get("boss_exclusion"))
        if excluded:
            lines.append("Excluded from single-boss timing and mana estimates but retained in the full replays. "
                         + ", ".join(f"{reason} ({count})" for reason, count in sorted(excluded.items())) + ".")
        pools = [s["projected_max_mana"] for s in profile["states"]]
        for variant, label in (("actual", "recorded cadence"), ("policy", "shared priority")):
            mana_pct = statistics.median(100 * row[variant]["ending_mana"] / cap for row, cap in zip(rows, pools))
            lines.append(f"Median modeled mana remaining with the {label} was {mana_pct:.0f}%.")
        if profile.get("spacing_trials"):
            lines += ["", "Minimum time between priority spell starts, including off-global spells. "
                      "These scenarios keep the selected order and fixed utility casts. Utility casts "
                      "are exempt from spacing. Changes compare with the same priority at zero spacing. "
                      "Mana is the median change in ending mana per pull. The prevention target is the "
                      "total modeled damage prevented by the recorded casts.", "",
                      "| Minimum gap | Cast change | Threat change | Prevention change | Mana change | Meets prevention target |",
                      "|---|---:|---:|---:|---:|---|"]
            for trial in profile["spacing_trials"]:
                if trial.get("unavailable"):
                    lines.append(f"| {trial['ms']} ms | Unavailable | — | — | — | — |")
                    continue
                count = sum(len(row["policy"]["casts"]) for row in rows)
                threat = change_text(trial["threat"], totals(rows, "policy")["threat"]).replace("-0.0%", "0.0%")
                prevention = trial["prevented"] - totals(rows, "policy")["prevented"]
                lines.append(f"| {trial['ms']} ms | {trial['casts']-count:+d} | {threat} | "
                             f"{prevention:+z.1f} | {trial['mana_delta']:+z.1f} | "
                             f"{'Yes' if trial['meets_floor'] else 'No'} |")
            lines.extend(spacing_comparison(profile["spacing_trials"], len(rows)))
            lines.append("")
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
                      "Priority change in prevented damage | Search change in prevented damage | Search prevention floor |",
                      "|---:|---:|---:|---:|---:|---:|---:|---:|---:|"])
        for row in rows:
            d = row["duration"]
            scores = [row[k]["threat"] / d for k in ("actual", "policy", "search")]
            delta = round(row["search"]["prevented"] - row["actual"]["prevented"], 1) or 0
            priority_delta = round(row["policy"]["prevented"] - row["actual"]["prevented"], 1) or 0
            lines.append(f"| {row['index']} | {d:.1f} s | {row['start_mana']:.0f} | {scores[0]:.1f} | "
                         f"{scores[1]:.1f} | {scores[2]:.1f} | {priority_delta:+.1f} | {delta:+.1f} | "
                         f"{'met' if row['floor_met'] else 'missed'} |")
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
                  "Hammer of Wrath uses observed enemy health and the saved cast time, and crits for twice the damage as the logs show. "
                  "Exorcism needs a verified creature type. Utility casts retain their recorded times and mana costs when available. "
                  "The control or healing value of those fixed actions is outside the threat comparison.",
                  "", f"Native mana caps, starting fractions and Holy spell power are adjusted by the difference between "
                  f"the selected character sheet and combat-level snapshot #{result['reference_snapshot']}. "
                  "The projected cast costs come from the saved spellbook. The model preserves observed Camp Benefits, external mana "
                  "and the timestamps of Wisdom proc opportunities. Wisdom returns require the corresponding seal or judgement. "
                  "Shield Specialization returns depend on Holy Shield and its internal cooldown. No extra mana is granted to "
                  "explain differences between the replay and recorded mana samples.",
                  "", "The Crusader bonus ends when the judged enemy dies, leaves contact or loses the debuff. "
                  "If the target is uncertain, the model uses the earliest possible expiry among the enemies present at Judgement. "
                  "While the seal is held, "
                  "its separate melee haste and damage tradeoff is uncalibrated. The five-piece Krol'dok Stamina effect and "
                  "unidentified Legacy bonuses have no additional modeled effect."])
    if result["refine"]:
        lines.extend(["", f"A second timed search used {result['step']/2:g}s decisions and up to {2*result['width']} states. "
                      "It retained a feasible first-pass schedule whenever that scored better."])
    lines.extend(seal_planner.describe(result.get("seals")))
    return "\n".join(lines) + "\n"


ATTACKERS = re.compile(r"(\d+)(?:-(\d+)|(\+))? attackers?")


def boss_identity(name, group):
    """An encounter may include adds. Only attach NPC IDs for the matching unit."""
    ids, npcs = set(), set()
    names = boss_names(name)
    for _, native in group:
        for e in native.get("_boss_encounters", []):
            if e["name"] in names and e.get("encounter_id"):
                ids.add(e["encounter_id"])
        for enemy in native.get("attackers", {}).values():
            if enemy.get("name") in names and enemy.get("npc_id"):
                npcs.add(enemy["npc_id"])
    return dict(encounters=sorted(ids), npcs=sorted(npcs), aliases=sorted(names)) if ids or npcs else {}


def apply_timing(table, path):
    """The raw median remains available for later tests even while a correction is in use."""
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


def enemy_history(path, guid, cap):
    """Use killed, isolated enemies with similar mana capacity. Party size is unknown in this archive."""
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
    """Compare Consecration rank limits and skipping the spell on the same timeline."""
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
    """A boss can die well before the last add in its pull."""
    ids = profile.get("npcs", [])
    if len(ids) == 1 and ids[0] in enemies:
        return enemies[ids[0]]["seconds"]
    durations = [p["duration"] for p in profile["pulls"] if p.get("duration") and not p.get("boss_exclusion")]
    return statistics.median(durations) if durations else fallback


def opening_choices(rules, seconds):
    """Compare both precasts at each starting balance, including the cost of the first Judgement."""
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


def encounter_durations(result):
    """Use at least two comparable policy runs at the current character level."""
    if set(result["combat_levels"]) != {result["level"]}:
        return {}
    durations = {}
    for name, profile in result["profiles"].items():
        samples = [p["duration"] for p in profile["pulls"]
                   if p.get("policy") and not p["policy"]["issues"] and p["duration"] > 0 and not p.get("boss_exclusion")]
        if len(samples) >= 2:
            durations[name] = statistics.median(samples)
    return durations


def complete_profiles(result, character, enemies=None, sessions=None, *, cumulative=None):
    """Supply every pull size's plans from the exported character. sessions is the dungeon history: with it,
    each size's order, fight length and enemy come from all recorded pulls (rotation_cumulative) and replace
    the order fitted to the newest run."""
    import rotation_theory as rt
    profiles = dict(result["profiles"])
    plans, measured, openings = {}, {}, {}
    durations = encounter_durations(result)

    def rules_at(seconds, mobs, enemy=None):
        fight = dict({k:character.fight[k] for k in rt.FIGHT_KEYS}, N_MOBS=mobs, T_PULL=seconds)
        if enemy:
            fight.update(enemy, MOB_ARMOR=rt.af.mob_armor(enemy["MOB_LVL"]))
        rules, evidence = rt.rules_for(character, character.formula_data(fight), fight,
                                       haste=rt.typical_haste(character.data))
        # The separate seal table handles mana-dependent Wisdom decisions.
        return replace(rules, wisdom=None, actions={k:v for k,v in rules.actions.items() if k != WISDOM}), evidence

    import live_encounters
    if sessions and cumulative is None:
        import gear_comparison
        cumulative = gear_comparison.rotation_orders(character, sessions)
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
        for name, duration in durations.items():
            band = name if ATTACKERS.fullmatch(name) else "Single boss"
            if band == label:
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
        order = list(selected["priority"])
        checks = band.get("event") or band.get("checks") or {}
        tested = checks.get("hammer")
        if HAMMER in character.spells and HAMMER not in order and not (tested and tested["rejected"]):
            # Last, so it never displaces a measured ability, and left out where the finite health
            # comparison found that its cast raises damage taken past the survival tolerance.
            order.append(HAMMER)
        # Hammer of Justice on your target where live_encounters.justice_check placed it. Its "low" place needs
        # your health in the addon, which the order cannot carry, so it stays out of the table.
        justice = (band.get("event") or {}).get("justice")
        if justice and justice["place"] in ("first", "early", "last") and JUSTICE in character.spells:
            order = list(live_encounters.with_justice(tuple(order), justice["place"]))
        names = [label] if label != "Single boss" else [n for n in profiles if not ATTACKERS.fullmatch(n)]
        for name in names:
            base = profiles.get(name) or dict(pulls=[], theory=True, model_seconds=band["seconds"],
                                              model_mobs=band["mobs"])
            profiles[name] = dict(base, priority=order, reserve=selected["reserve"])
            # Where Exorcism goes when the target is Undead or Demon (live_encounters.exorcism_check).
            exorcism = checks.get("exorcism")
            if exorcism and exorcism["place"] and EXORCISM in character.spells:
                profiles[name]["exorcism"] = exorcism["place"]
            # The aura the event simulator picks for the band (live_encounters.aura_check).
            aura = checks.get("aura")
            if aura and aura["pick"] in character.spells:
                profiles[name]["aura"] = aura["pick"]
    return dict(result, profiles=profiles, plans=plans, encounter_plans=measured, opening_plans=openings,
                seal_grids=seal_planner.history_grids(character, bands),
                lifetimes=rotation_cumulative.lifetimes(sessions, character.char["LEVEL"]), cumulative=cumulative)


def ground_plan_report(result):
    """Show the ranks actually paid for by each encounter simulation."""
    measured = result.get("encounter_plans") or {}
    if not measured:
        return ""
    lines = ["", "## Consecration by opening mana", "",
             "The limit is the highest rank allowed by the priority. The Casts column lists the ranks used "
             "in order. Full means the highest learned rank. None means the simulation never cast Consecration. "
             "A later refund or a different fight length can change the live choice.", "",
             "Sustain with reserve protects the next trash budget when mana is readable. The other Sustain "
             "row uses the plan for hidden mana. The simulations protect Holy Shield when due within "
             "five seconds. Damage compares each result with Speed at the same opening mana.", ""]
    for name, full in measured.items():
        starts = {**result.get("opening_plans", {}).get(name, {}), 100: full}
        lines += [f"### {name}", "",
                  "| Start | Objective | Limit | Casts | Net mana spent | Damage vs Speed |",
                  "|---:|---|---|---|---:|---:|"]
        for pct, plans in sorted(starts.items()):
            if not plans:
                continue
            fastest = plans["speed"]["damage"]
            for key, label in (("reserved_sustain", "Sustain with reserve"), ("sustain", "Sustain"),
                               ("speed", "Speed"), ("survival", "Survival")):
                if key not in plans:
                    continue
                plan = plans[key]
                limit = plan.get("ground_rank", "Full") if GROUND in plan["priority"] else "Skip"
                casts = ", ".join(map(str, plan["ground_casts"])) or "None"
                ratio = f"{plan['damage']/fastest:.1%}" if fastest > 0 else "Unknown"
                lines.append(f"| {pct}% | {label} | {limit} | {casts} | {plan['spend']:.1f} | {ratio} |")
        lines.append("")
    return "\n".join(lines)


def _live_plans(profiles):
    # The addon reevaluates affordability on each decision. It never plays a fixed sequence.
    return {label: {mode: {k: v for k, v in plan.items() if k != "ground_casts"}
                    for mode, plan in variants.items()} for label, variants in profiles.items()}


def addon_data(result, consts, spells):
    """The in-game display's table: each profile's shared priority and the timers the addon needs to follow it."""
    for label, band in (result.get("cumulative") or {}).get("bands", {}).items():
        if band.get("faults"):
            raise ValueError(f"Rotation consistency check failed for {label}. " + ". ".join(band["faults"]))
    profiles, used = [], set()
    for name, profile in result["profiles"].items():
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
        if profile.get("aura"):
            entry["aura"] = profile["aura"]
        if profile.get("theory"):
            entry.update(theory=True, generic=name == "Single boss",
                         model_seconds=profile["model_seconds"], model_mobs=profile["model_mobs"])
        samples = [p for p in profile["pulls"] if p.get("policy") and not p["policy"]["issues"]
                   and not p.get("boss_exclusion")]
        if samples:
            entry["seconds"] = statistics.median(p["duration"] for p in samples)
            entry["spend"] = statistics.median(p["start_mana"]-p["policy"]["ending_mana"] for p in samples)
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
        profiles.append(entry)
    for field in ("plans", "encounter_plans"):
        for variants in result.get(field, {}).values():
            for variant in variants.values():
                used.update(variant["priority"])
    for starts in result.get("opening_plans", {}).values():
        for variants in starts.values():
            for variant in variants.values():
                used.update(variant["priority"])
    grids = {label: seal_planner.encode(plan) for label, plan in result.get("seal_grids", {}).items()}
    if grids:
        used.update(n for n in (FURY, CRUSADER, WISDOM, JUDGE, SWIFT) if n in spells)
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
        if spell.get("mana_cost") is not None:
            rule["cost"] = spell["mana_cost"]
        rules[name] = rule
    # Every active spell the model saw, so the addon can name abilities learned since.
    return dict(zone=result["zone"], level=result["level"], snapshot_id=result["snapshot"],
                guid=consts["character"]["guid"], combat_levels=result["combat_levels"], profiles=profiles, spells=rules,
                known=sorted(spells), lifetimes=result.get("lifetimes", {}),
                rank_levels={name: list(levels) for name, levels in af.RANK_LEVELS.items()},
                seal_grids=grids, plans=_live_plans(result.get("plans", {})),
                encounter_plans=_live_plans(result.get("encounter_plans", {})),
                opening_plans={name: _live_plans(starts) for name, starts in result.get("opening_plans", {}).items()})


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
    parser.add_argument("--read-measurements", type=Path, help=argparse.SUPPRESS)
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
        snap, _, _ = gear.saved_character(data, db, c)
        result["trainer_check"] = trainer_check(snap, result["level"])
        report = describe(result)
        if args.json:
            gear.write_atomic(args.json, json.dumps(result, indent=2, allow_nan=False) + "\n")
        if args.addon_data:
            import rotation_theory as rt
            character = rt.Character(data, db, c)
            enemies = enemy_history(args.addon_data.with_name("dungeon-history.json"),
                                    c["character"]["guid"], character.char["MANA"])
            guid = c["character"]["guid"]
            sessions = rotation_cumulative.planning_sessions(args.addon_data.with_name("dungeon-history.json"), guid)
            cumulative = None
            if sessions and args.read_measurements:
                key = gear.measurement_key(data, guid, sessions,
                                           installed=gear.saved_installed(args.read_measurements))
                evidence = gear.read_measurements(args.read_measurements, key)
                if evidence:
                    cumulative = evidence.get("cumulative")
                    if cumulative:
                        print("Using this refresh's gear simulation for cumulative rotation orders.")
            complete = complete_profiles(result, character, enemies, sessions, cumulative=cumulative)
            report += seal_planner.history_report(complete["seal_grids"])
            report += ground_plan_report(complete)
            if complete["cumulative"]:
                report += rotation_cumulative.report(complete["cumulative"])
            table = addon_data(complete, c, observations.spell_rules(snap))
            apply_timing(table, args.addon_data.with_name("forecast-validation.json"))
            table["enemies"] = enemies
            table["ground_ranks"] = [dict(rank=k, spell_id=v["spell_id"], cost=v["mana"])
                                     for k, v in sorted(_learned(snap).items(), reverse=True) if v["spell_id"]]
            gear.write_atomic(args.addon_data, "-- Generated locally by pipeline/rotation_report.py\nFPLRotationData = "
                              + gear.lua(table) + "\n")
        gear.write_atomic(args.report, report)
    except (ValueError, OSError, gear.fe.Stop) as exc:
        parser.exit(2, f"Cannot compare rotations: {exc}\n")
    print(f"{result['zone']}, {len(result['profiles'])} profiles -> {args.report}")


if __name__ == "__main__":
    main()
