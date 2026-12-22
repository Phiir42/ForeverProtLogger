"""Replay recorded casts and mana payments for the performance audit."""
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, replace
import re
import statistics

from pipeline import fpl_build
from pipeline import fpl_sv
from model import model_modes
from pipeline import recordings
from pipeline import mana_order
from pipeline import rotation_conditions
from pipeline import rotation_observations as observations
from model.pull_rules import CRUSADER, FURY, GROUND, HAMMER, JUDGE, SHIELD, STRIKE, SWIFT, WISDOM
from pipeline.rotation_character import pull_actions
from pipeline.rotation_ranks import consecration_ranks
from model.rotation_calibration import calibrate
from model.cast_replay import Action, RotationRules, replay

CORE = {FURY, CRUSADER, WISDOM, STRIKE, SHIELD, GROUND, JUDGE, SWIFT, HAMMER}


def opportunities(timeline):
    """Observed engagement intervals and execute windows. No target is assumed to live past its last contact."""
    changes: Counter[float] = Counter()
    execute = []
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
    counts: list[tuple[float, int]] = []
    active = 0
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
        pulses: dict[float, set[str]] = {}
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


def _target_windows(trace):
    windows = {}
    for guid, enemy in trace["targets"].items():
        end = enemy["death"]
        if end is None and enemy["last"] is not None:
            # Include the last contact, as in opportunities().
            end = enemy["last"] + .001
        if enemy["first"] is not None and end is not None:
            windows[guid] = (enemy["first"], end)
    return windows


def _crusader_limits(trace, carried):
    """Match each observed Judgement to the end of its target's debuff or lifetime."""
    windows = _target_windows(trace)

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


def _opening_mana(trace):
    mana_events = []
    for e in _mana_gains(trace):
        name = e["name"]
        gate = name if name in (WISDOM, "Judgement of Wisdom") else None
        mana_events.append((e["t"], e["amount"], gate))
    return mana_events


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
    mana_events = _opening_mana(trace)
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
    result: dict[tuple[float, str | None], tuple[set[int], set[int]]] = {}
    if verified:
        for kind, events in enumerate((_mana_gains(trace), refunds)):
            positions: Counter[float] = Counter()
            for event in events:
                t = event["t"]
                cast_order = verified.get(event.get("order"))
                if cast_order is not None:
                    key = (t, names[cast_order])
                    result.setdefault(key, (set(), set()))[kind].add(positions[t])
                positions[t] += 1
    return result


def _cast_starts(trace, spells, hammer_time):
    """Recorded casts as (start, name), sorted, and the observed durations of Hammer of Wrath casts by (start, name).
    Native timestamps are CAST_SUCCESS: instant spells begin then, and a completed cast starts earlier."""
    casts, observed_durations = [], {}
    for cast in trace["casts"]:
        name, end = cast["name"], cast["t"]
        elapsed = cast.get("cast_elapsed") if name == HAMMER else None
        nominal = hammer_time if name == HAMMER else spells.get(name, {}).get("cast_time")
        start = max(0, end - (elapsed or nominal or 0))
        casts.append((start, name))
        if elapsed is not None:
            observed_durations[start, name] = end - start
    casts.sort(key=lambda v: v[0])
    return casts, observed_durations


def _fight_inputs(trace, fields, evidence, conditions):
    """(fight, execute windows, single target, rule fields) of a recorded pull: blocked and shield windows, mana caps
    and Shield Specialization refunds from the recorded conditions."""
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
                                      e["holy_shield_active"],
                                      fraction) for e in conditions["shield_refunds"]["events"]]
    previous = trace["carry_in"]["last_mana_gains"].get("Shield Specialization")
    fight["initial_refund_icd_remaining"] = max(0, 3 + previous) if previous is not None else 0
    return fight, execute, single, fields


def _unavailable(n, rule, single, evidence, fight, execute):
    """Whether the pull gives no use for action n: no saved rule, no Crusader power on a single target, no Wisdom
    mana, no execute window for Hammer of Wrath."""
    return ((n in CORE and not rule)
            or (n == CRUSADER and (not single or not evidence["crusader_power"]))
            or (n == WISDOM and not any(e[2] in (WISDOM, "Judgement of Wisdom") for e in fight["mana_events"]))
            or (n == HAMMER and not execute))


def _hammer(rule, evidence, hammer_time, execute):
    """(threat, execute windows) of Hammer of Wrath, or None when its tooltip, cast time or windows rule it out."""
    match = re.search(r"for (\d+) to (\d+) Holy damage", rule["tooltip"])
    if not match or not rule["cast_time"]:
        return None
    # Saved tooltip damage includes the sheet's spell power. Hit and crit use Holy spell assumptions.
    threat = statistics.mean(map(int, match.groups())) * evidence["execute_multiplier"]
    # Charge expected white/Fury threat for the occupied cast interval.
    threat = max(0, threat - evidence["swing_threat"] * hammer_time)
    # The same enemy must remain eligible through completion.
    execute = [(a, b - hammer_time + 1e-8) for a, b in execute if b - a >= hammer_time]
    return (threat, execute) if execute else None


def _fixed_actions(actions, spells, casts, fixed):
    # Preserve every recorded action even if the local spellbook cannot supply its rules.
    unknown = {n for _, n in casts} - actions.keys()
    for n in unknown:
        actions[n] = Action(cost=spells.get(n, {}).get("mana_cost") or 0, gcd=spells.get(n, {}).get("gcd") or False,
                            searchable=False, seal=n if n.startswith("Seal of ") else None)
        fixed.extend((t, name) for t, name in casts if name == n and (t, name) not in fixed)


def _actions(spells, direct, evidence, fight, execute, single, hammer_time, trace, casts, conditions, fixed):
    """The pull's actions by name: the core rotation and every fixed cast the saved spellbook has rules for."""
    actions = {}
    for n in (JUDGE, SWIFT, FURY, STRIKE, SHIELD, GROUND, CRUSADER, WISDOM, HAMMER,
              *dict.fromkeys(n for _, n in fixed)):
        rule = spells.get(n, {})
        if _unavailable(n, rule, single, evidence, fight, execute):
            continue
        threat, bonus = direct.get(n, (0, 0))
        cast_time = 0.0
        if n == HAMMER:
            hammer = _hammer(rule, evidence, hammer_time, execute)
            if hammer is None:
                continue
            (threat, execute), cast_time = hammer, hammer_time
        if n in CORE and n not in (SWIFT,) and rule.get("mana_cost") is None:
            raise ValueError(f"Missing saved mana cost for {n}")
        windows = tuple(execute) if n == HAMMER else ()
        if n == STRIKE:
            windows = rotation_conditions.strike_windows(trace, casts, conditions)
            if windows is None:
                continue
        actions[n] = Action(cost=rule.get("mana_cost") or 0, cooldown=rule.get("cooldown") or 0,
                            gcd=rule.get("gcd") or False, threat=threat, crusader_threat=bonus, cast_time=cast_time,
                            requires_target=n in (JUDGE, SWIFT, STRIKE, HAMMER), legal_windows=windows,
                            searchable=n in CORE, seal=n if n.startswith("Seal of ") else None)
    _fixed_actions(actions, spells, casts, fixed)
    return actions


def prepare(saved, trace, fields, direct, evidence, spells, conditions, snap, history, spell_power):
    """A Pull from a native trace: actions from the saved spellbook, Consecration ranks by spell ID, and the
    replay of the recorded casts. Casts outside the core rotation keep their times as fixed casts."""
    fight, execute, single, fields = _fight_inputs(trace, fields, evidence, conditions)
    hammer_time = observations.hammer_duration(spells.get(HAMMER, {}).get("cast_time"), saved.get("haste"))
    casts, observed_durations = _cast_starts(trace, spells, hammer_time)
    fixed = [(t, n) for t, n in casts if n not in CORE]
    actions = _actions(spells, direct, evidence, fight, execute, single, hammer_time, trace, casts, conditions, fixed)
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


def replay_groups(data, db, consts, reference, formulas, matched, groups, paths, *, errors=None, traces=None):
    """Prepare identical pull replays for both reports. Only the dungeon report accepts partial results."""
    data = model_modes.historical(data)     # recorded pulls: no buff they didn't have
    snap, _, _ = recordings.saved_character(data, db, consts)
    ref = reference or data
    ref_snap, _, _ = recordings.saved_character(ref, db, consts)
    if set(data["selection"]["pull_levels"]) != {fpl_sv.level_of(ref_snap)}:
        raise ValueError("Supply --reference-inputs for a sheet at the level of the recorded pulls")
    if reference is not None:
        def ledger(d):
            return {(p["log"], p["index"], p["start"]) for p in d["per_pull"] if not p.get("skip")}
        if ledger(ref) != ledger(data):
            raise ValueError("The reference export and projected export must use the same pulls")
    spells = observations.replay_spells(snap)
    snaps = fpl_sv.snapshots(db)
    if traces is None:
        traces = {}
    traces.update(observations.extract_timelines(matched, consts, paths, spellbook_snapshots=[*snaps, ref_snap]))
    model = fpl_build.load_model()
    ref_char = model_modes.merged(model, ref, "buff_independent")[0]["CHAR"]
    inputs = model_modes.merged(model, data, "buff_independent")[0]
    char = inputs["CHAR"]
    addons = {p["id"]: p for p in fpl_sv.recorded_pulls(db)}
    regen_sources = {s["id"]: s for s in snaps if s.get("id") and fpl_sv.level_of(s) == fpl_sv.level_of(ref_snap)}
    for name, group in groups:
        fight, _, _ = recordings.encounter_inputs(group, consts)
        coverage = ground_coverage([traces[s["log"], s["index"]] for s, _ in group])
        pulls, states = [], []

        def prepare_one(saved, native):
            """(pull, state) for one matched pull: the native conditions at its start, mana and spell power moved onto
            the current sheet, and ability values from the logs or the game formulas. Raises ValueError when the native
            starting mana is missing."""
            trace = traces[saved["log"], saved["index"]]
            cond = rotation_conditions.conditions(trace, saved, native, ref_snap, consts,
                        regen_snapshot=regen_sources.get(saved.get("snapshot")),
                        addon_pulls=[addons[i] for i in saved["addon_ids"] if i in addons],
                        buff_info=db.get("buff_info", {}))
            observed_mana = cond["max_mana"]
            if not observed_mana or cond["start_mana"] is None:
                raise ValueError(f"Missing native starting resources on pull {saved['index']}")
            current_pool = observed_mana + char["MANA"] - ref_char["MANA"]
            sp = char["SP"] + (cond["spell_power"] - ref_char["SP"] if cond["spell_power"] is not None else 0)
            if formulas:  # ability values from game formulas (rotation_theory.py), not the logs' averages
                from pipeline.rotation_character import with_formulas
                calibration = with_formulas(data, snap, char, fight.get("MOB_LVL", inputs["FIGHT"]["MOB_LVL"]))
            else:
                calibration = data
            from pipeline.pull_haste import replay_fight
            from pipeline.rotation_character import sheet_haste
            observed = replay_fight(fight, saved, inputs, sheet_haste=sheet_haste(data, "buff_independent"))
            fields, direct, evidence = calibrate(model, calibration, observed, spells,
                                                 mana=current_pool, spell_power=sp)
            fields["consecration_primary_threat_per_tick"] *= coverage["fraction"][0]
            fields["consecration_extra_threat_per_tick"] *= coverage["fraction"][1]
            fields.update(shield_duration=spells[SHIELD]["duration"], shield_charges=spells[SHIELD]["charges"],
                          crusader_debuff_duration=spells[CRUSADER]["judgement_duration"] if CRUSADER in spells else 40)
            fields["base_mana_per_second"] = evidence["passive_mana"] + (cond["camp_mp5"] + cond["blessing_mp5"]) / 5
            if cond["snapshot_spirit_mana_per_second"] is not None:
                fields["spirit_mana_per_second"] = (cond["snapshot_spirit_mana_per_second"]
                                                     + (char["SPI"] - ref_char["SPI"])
                                                     * inputs["ASSUMPTIONS"]["SPI_REGEN"])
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


def sequence(casts, limit=8):
    """The first limit casts as "12.3s Name" text, or "No casts"."""
    return ", ".join(f"{t:.1f}s {name}" for t, name in casts[:limit]) or "No casts"
