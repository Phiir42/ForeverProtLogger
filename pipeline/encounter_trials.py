"""Paired Monte Carlo trials for scheduled and adaptive rotations."""
from collections import Counter, defaultdict
from copy import copy
from dataclasses import replace
from heapq import heappop, heappush
from statistics import mean, median

import numpy as np

from forever_prot_weights_model import mean_stacks
from rotation_search import EPSILON
import defense_calibration as dc
import adaptive_rotation as adaptive
import rotation_conditions as rc
import rotation_theory as rt
import seal_planner
import talent_optimizer as talents

N = 2000
SEED = 7301


def _decision_times(r, policy, duration, schedule):
    """Check policy cutoffs and legal windows between attacks, plus timers from paid casts."""
    expires = {rt.FURY: r.fury_duration, rt.WISDOM: r.wisdom_duration, rt.SHIELD: r.shield_duration}
    timers = {}
    for name, action in policy.actions.items():
        for start, end in action.legal_windows:
            schedule(start)
            if name == rt.SHIELD:
                schedule(end)  # The end of a shield window can release reserved mana.
        gcd = action.gcd_seconds(r.gcd)
        cooldown = action.cooldown
        if (action.family or name) == rt.GROUND and rt.GROUND in r.actions:
            cooldown = max(cooldown, r.actions[rt.GROUND].cooldown,
                           r.consecration_ticks * r.consecration_tick_interval)
        timers[name] = {s for s in (gcd, cooldown, expires.get(name, 0)) if s > EPSILON}
    if policy.plan == "Late Wisdom":
        schedule(duration - 15)
    if policy.plan in ("Hold Wisdom", "Late Wisdom"):
        schedule(duration - 5)
    if rt.GROUND in r.actions and policy.ranks:
        schedule(duration - r.consecration_tick_interval)
    return timers


def simulate(r, ev, duration, fraction, casts, counts, stack_hp, oil=False, n=N, seed=SEED, plan=None,
             spirit_delay=0, *, starting_mana=None):
    """Use the absolute starting balance when supplied, otherwise use the starting fraction."""
    i, a, t = ev["incoming"], ev["assumptions"], ev["talents"]
    miss, dodge, parry, crit, block, mobs, speed = i["incoming_table"]
    avoid = miss + dodge + parry
    # The share of enemy swings from behind, which can miss, crit or hit but are never dodged, parried or blocked.
    behind = i.get("behind_share") or 0.0
    regular = i["regular_swings"]
    dt = 1 / int(np.ceil(max(4, 1/speed, regular)))
    steps = int(np.ceil(duration/dt))
    attack_rng = np.random.default_rng(seed)
    # Optional melee oil rolls must leave attack, spell and Wisdom rolls paired across setups. So must the rolls
    # for the side a swing comes from.
    seeds = np.random.SeedSequence(seed).spawn(4)
    spell_rng, wisdom_rng, melee_oil_rng, arc_rng = map(np.random.default_rng, seeds)
    policy = adaptive.Policy(r, plan, n) if plan else None
    events, eligible_at = [], {}

    def schedule(when, mask=True):
        if when <= 0 or when >= duration - EPSILON or abs(when - round(when / dt) * dt) <= EPSILON:
            return
        # Different sums of fractional cooldowns can produce the same time to within a nanosecond.
        key = round(when, 9)
        if key in eligible_at:
            eligible_at[key] = eligible_at[key] | mask
        else:
            heappush(events, (when, key))
            eligible_at[key] = mask

    timers = _decision_times(r, policy, duration, schedule) if policy else {}
    wisdom, judged, gained = np.zeros((3, n))
    track = bool(policy and "Wisdom" in plan)
    phases = attack_rng.random((mobs + 1, n))
    timeline = defaultdict(list)
    if not policy:
        # A fixed cast must wait for its full cooldown and the mana earned up to its timestamp.
        for when, name in casts:
            if 0 <= when < duration:
                timeline[when].append(name)
        events = sorted((when, None) for when in timeline if when != round(when / dt) * dt)
    hp_cap = i["health"] - stack_hp * mean_stacks(duration)
    hp = np.full(n, hp_cap, float)
    # A round trip through a fraction can lose enough mana to reject an exactly affordable spell.
    mana = np.full(n, fraction*r.max_mana if starting_mana is None else starting_mana, float)
    threat, absorb, stacks, stack_end, red, red_end, shield, shield_end, fury, refund, reck, regen = np.zeros((12, n))
    regen[:] = spirit_delay
    short = np.zeros(n, bool)
    ticks = defaultdict(list)
    white = ev["white_threat_per_second"]
    lands = max(1e-9, i["swings_out"] * i["landing"])
    resolve_p = dc.fitted(counts, "resolve", .75)
    stack_p = dc.fitted(counts, "stack", .5)
    oil_p = min(1, counts.get("oil_hits", 0) / max(1, counts.get("oil_attacks", 0))) if oil else 0
    bolt = counts.get("oil_damage", 0) * (1+a["RF_ALL"]) / max(1, counts.get("oil_hits", 0))

    step = 0
    while step < steps or events:
        attack_step = not events or events[0][0] >= step*dt
        if attack_step:
            now = step*dt
            alive = deciding = hp > 0
            for mask, value in ticks.pop(step, ()):
                threat += (mask & alive)*value
            # The same spell and attack rolls apply to a time step across all plans.
            rolls = dict(zip((rt.JUDGE, rt.SWIFT, rt.STRIKE, "oil"), spell_rng.random((4, n))))
            step += 1
        else:
            now, key = heappop(events)
            deciding = hp > 0
            if policy:
                deciding &= eligible_at.pop(key)
        if policy:
            left = duration - now
            if abs(left - r.consecration_tick_interval) <= EPSILON:
                left = r.consecration_tick_interval
            choices = policy.choose(now, left, deciding, mana, fury, wisdom, judged, shield, shield_end)
        else:
            choices = ((name, deciding) for name in timeline.get(now, ()))
        for name, eligible in choices:
            action = r.actions[name]
            if name in (rt.JUDGE, rt.SWIFT):
                eligible = eligible & ((fury > now) | (wisdom > now))
            pay = eligible & (mana >= action.cost)
            if policy:
                for delay in timers[name]:
                    schedule(now + delay, pay)
            short |= eligible & ~pay
            mana[pay] -= action.cost
            if action.cost:
                regen[pay] = now + 5
            if name == rt.FURY:
                wisdom[pay] = 0
                fury[pay] = now + r.fury_duration
            elif name == rt.WISDOM:
                fury[pay] = 0
                wisdom[pay] = now + r.wisdom_duration
            elif name == rt.SHIELD:
                shield[pay] = np.inf if r.shield_charges is None else r.shield_charges
                shield_end[pay] = now+r.shield_duration
            elif (action.family or name) == rt.GROUND:
                value = r.consecration_threat_per_tick
                if action.ground_primary_threat_per_tick is not None:
                    value = (min(4, mobs)*action.ground_primary_threat_per_tick
                             + max(0, mobs-4)*(action.ground_extra_threat_per_tick or 0))
                for k in range(1, r.consecration_ticks+1):
                    due = now+k*r.consecration_tick_interval
                    if due <= duration + EPSILON:
                        ticks[max(step, round(due/dt))].append((pay, value))
            else:
                chance = i["landing"] if name == rt.STRIKE else i["judge_landing"]
                hit = pay & (rolls[name] < chance)
                if name in (rt.JUDGE, rt.SWIFT):
                    judged[hit & (wisdom > now)] = now + r.wisdom_debuff_duration
                    hit &= fury > now
                threat += hit * (action.threat / max(chance, 1e-9))
                if name == rt.STRIKE and oil_p:
                    threat += (hit & (rolls["oil"] < oil_p))*bolt
            if track and name not in (rt.SHIELD, rt.WISDOM, rt.FURY):
                ground = (action.family or name) == rt.GROUND
                trigger = "Judgement of Fury" if name in (rt.JUDGE, rt.SWIFT) else action.family or name
                gain = adaptive.returns(r.wisdom, trigger, pay if ground else hit,
                                        wisdom > now, judged > now, wisdom_rng)
                gained += np.minimum(gain, r.max_mana-mana)
                mana[:] = np.minimum(r.max_mana, mana+gain)

        # Keep the original attack interval's regeneration, split at payment opportunities.
        end = min(duration, step*dt)
        if events:
            end = min(end, events[0][0])
        span = end - now
        spirit_seconds = np.maximum(0, end - np.maximum(now, regen))
        mana += alive*(span*(ev["passive_mana"] + a["MANA_SPRING"]) + spirit_seconds*r.spirit_mana_per_second)
        if not attack_step:
            np.minimum(mana, r.max_mana, out=mana)
            continue
        span = min(dt, duration-now)
        threat += alive * span * (r.base_threat_per_second-white)
        phases[0] += span*regular
        hits = ((phases[0] >= 1) & (attack_rng.random(n) < i["landing"]) & alive).astype(int)
        phases[0] %= 1
        for phase in phases[1:]:
            phase += span/speed
            swing = (phase >= 1) & (hp > 0)
            phase %= 1
            u, proc, extra, heal, gain, land = attack_rng.random((6, n))
            holy = (shield > 0) & (now < shield_end)
            active = (red > 0) & (now < red_end)
            cutoff = avoid + block + holy*t["HS_BLOCK"] + active*t["REDOUBT"]
            rear = swing & (arc_rng.random(n) < behind) if behind else np.zeros(n, dtype=bool)
            contact = swing & (u >= np.where(rear, miss, avoid))
            blocked = contact & ~rear & (u < cutoff)
            critical = contact & ~blocked & (u < np.where(rear, miss, cutoff) + crit)
            shield[holy & blocked] -= 1
            threat += (holy & blocked)*ev["shield_damage_threat_per_proc"]
            red[active & blocked] -= 1
            refresh = (swing if t["REDOUBT_ANY_SWING"] else contact) & (proc < t["REDOUBT_PROC"])
            red[refresh], red_end[refresh] = 5, now+10
            returns = blocked & (now >= refund)
            mana[returns] += r.max_mana*ev["refund_fraction"]
            refund[returns] = now+a["SS_ICD"]
            bonus = blocked & (now >= reck) & (extra < t["RECK_BLOCK"])
            reck[bonus] = now+1.5
            hits += (bonus | (critical & (extra < t["RECK_CRIT"]))) & (land < i["landing"])
            dmg = np.maximum(0, (contact.astype(float)+critical)*i["physical_hit"]-blocked*i["block_value"])
            used = np.minimum(absorb, dmg)
            absorb -= used
            hp -= dmg-used
            if stack_hp:
                stacks[now >= stack_end] = 0
                add = (dmg > used) & (gain < stack_p)
                stacks[add] = np.minimum(20, stacks[add]+1)
                stack_end[add] = now+30
            hp += (blocked & (hp > 0) & (heal < resolve_p))*(i["resolve"]/resolve_p)
            hp = np.minimum(hp, hp_cap+stacks*stack_hp)
        mana = np.minimum(mana, r.max_mana)
        hits[hp <= 0] = 0
        if track:
            for j in range(int(hits.max())):
                gain = adaptive.returns(r.wisdom, "Melee", hits > j, wisdom > now, judged > now, wisdom_rng)
                gained += np.minimum(gain, r.max_mana-mana)
                mana = np.minimum(r.max_mana, mana+gain)
            judged[(hits > 0) & (judged > now)] = now+r.wisdom_debuff_duration
        threat += hits*(white+(fury > now)*r.fury_threat_per_second)/lands
        if oil_p:
            for j in range(mobs+1):
                threat += ((hits > j) & (melee_oil_rng.random(n) < oil_p))*bolt
        absorb += hits*(fury > now)*i["absorb_per_swing"]
        hp -= i["magic_dps"]*span
    for mask, value in ticks.get(steps, ()):
        threat += (mask & (hp > 0))*value
    return dict(tps=threat/duration, dead=hp <= 0, short=short, hp=np.maximum(0, hp), mana=mana,
                spirit_delay=np.maximum(0, regen-duration),
                policy=policy, wisdom=gained)


def comparison(r, ev, seconds, fraction, counts, stack, oil, fixed, rival):
    mobs = ev["incoming"]["incoming_table"][5]
    rows = [("Fixed Fury", fixed)]
    for plan in adaptive.plans(r, mobs):
        rows.append((plan, simulate(r, ev, seconds, fraction, (), counts, stack, oil, plan=plan)))
    lines = ["", "#### Adaptive rotation", "",
             "| Plan | Mean TPS | Paired Δ TPS (95%) | Death | Below rival | End mana | Used Wisdom | "
             "Judged Wisdom | Wisdom mana | Delayed ground | Lower rank |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    best, score = "Fixed Fury", fixed["tps"].mean()
    for name, result in rows:
        tps, policy = result["tps"], result["policy"]
        diff = tps-fixed["tps"]
        margin = 1.96*diff.std(ddof=1)/np.sqrt(len(diff))
        risk = f"{np.mean(tps < rival):.2%}" if rival is not None else "—"
        judged = policy.used & policy.judged_once if policy else None
        use = (f"{policy.used.mean():.1%} | {judged.mean():.1%} | {result['wisdom'].mean():.0f} | "
               f"{policy.delayed.mean():.1%} | {policy.lower.mean():.1%}" if policy else "— | — | — | — | —")
        lines.append(f"| {name} | {tps.mean():.1f} | {diff.mean():+.1f} ± {margin:.1f} | "
                     f"{result['dead'].mean():.2%} | {risk} | {result['mana'].mean():.0f} | {use} |")
        if "Wisdom" in name and not judged.any():
            continue
        if (diff.mean() > margin and tps.mean() > score and result["dead"].sum() <= fixed["dead"].sum()
                and (rival is None or np.sum(tps < rival) <= np.sum(fixed["tps"] < rival))):
            best, score = name, tps.mean()
    lines += ["", f"**{best}** is the suggested plan for this start and duration."]
    return lines


def variants(ch):
    yield "Equipped", ch, {}
    try:
        nodes, old = talents.tree(ch.snap["talents"])
    except ValueError:
        nodes = None
    if nodes and old["Toughness"] and old["Anticipation"] < talents.CAPS["Anticipation"]:
        new = dict(old, Toughness=old["Toughness"]-1, Anticipation=old["Anticipation"]+1)
        if talents.legal(nodes, new):
            yield "Toughness −1, Anticipation +1", talents.sheet(ch, old, new), {}
    mm = rt.gear.model_modes
    state = mm.merged(ch.model, ch.data, "buff_independent")[0]
    options = mm.evaluate_gear(ch.model, {**ch.data, "items": ch.records}, state, [],
                               general=False, options_only=True)
    for option in options:
        item, old = option["item"], option["old"]
        clone = copy(ch)
        if item.get("equip_loc") in mm.WEAPON_LOCS:
            clone.char = mm.weapon_char(ch.char, old["weapon"], item["weapon"])
            clone.weapon = item
        delta = {k:v for k,v in option["total"].items() if k not in ("Use healing per pull", "Use mana per pull")}
        yield f"{item['name']} ({option['where']}, slot {option['slot']})", clone, delta


def character(data, db, consts):
    ch = rt.Character(data, db, consts)
    counts = data.get("defense_calibration")
    if counts is None:
        counts = dc.load(consts["character"]["guid"]).get("counts", {})
        values = dict(data["TALENTS"])
        dc.apply(rt.gear.fe.talents(ch.snap), values, {}, counts)
        ch.data = dict(data, TALENTS=values)
    return ch, counts


def _confirmed_mp5(group, addons, snapshot, info, consts):
    """Mean mana per five seconds from buffs confirmed at recorded pull starts."""
    blessing, camp = [], []
    for saved, _ in group:
        pulls = [addons[i] for i in saved.get("addon_ids", ()) if i in addons]
        buffs = rc._pull_buffs(pulls, saved, info, consts)
        blessing.append(rc.blessing_mp5(buffs, snapshot, info, pulls))
        # Encounter profiles have no individual passive tick readings to infer missing auras.
        rate = 0
        if buffs and "Camp Benefits" in buffs:
            rate, _ = rc._camp_rate(buffs, snapshot, info, {"inside": {"positive_steps": {}}})
        camp.append(5 * (rate or 0))
    return mean(blessing), mean(camp)


def describe(data, db, consts, groups):
    ch, counts = character(data, db, consts)
    choices = list(variants(ch))
    addons = {p["id"]: p for p in rt.gear.fe.recorded_pulls(db)}
    info = db.get("buff_info") or {}
    lines = ["", "## Encounter trials", "",
             f"Each setup uses {N:,} paired fights (seed {SEED}), full starting health, median pull length and "
             "starting mana, and the equipped Fury cast schedule for gear and talent comparisons. "
             "Missed casts need more mana than was available. "
             "Death stops threat. There is no outside healing or active item use. Enemy swings have random starting "
             "times and fixed intervals. Hit sizes, passive threat and non-melee damage use averages. "
             "Attacks use steps of at most a quarter second. Fixed casts use their scheduled times. "
             "Adaptive plans also check cooldowns, "
             "legal windows and time limits between steps. Stamina stacks increase maximum health only.",
             "", "All plans use the projected mana cap for their gear. Buff income averages confirmed rates "
             "across pull starts, with zero for unconfirmed effects. Block refunds are simulated separately.",
             "", "On single targets the rival finishes at 90% of equipped median TPS. Falling below this hypothetical "
             "rival estimates end-of-fight threat risk. Actual aggro changes are unknown. The paired 95% interval "
             "for mean TPS change covers simulation noise only. Zero observed failures still allow rare failures.",
             "", "Adaptive plans use equipped gear. Retry Fury checks again as mana arrives. Delay reserves mana "
             "for Holy Shield due within five seconds. Downrank also tries cheaper Consecration ranks. Wisdom "
             "plans use the same reserve and ranks on one target. Judge Wisdom opens with Wisdom and returns to "
             "Fury after applying the debuff. Hold Wisdom waits for 50% mana or five seconds left. Late Wisdom "
             "starts with Fury and tries the hold rule at 30% mana or less with at least 15 seconds left.",
             "", "Action percentages count fights with at least one use. Delayed ground includes unaffordable "
             "Consecrations even if never cast. Wisdom mana is mean usable income. A Wisdom plan needs at least "
             "one fight with a successful Wisdom judgement to be suggested. All fights count in the averages. "
             "The suggestion maximizes mean "
             "TPS among plans whose paired interval beats fixed Fury without more simulated deaths or rival losses. "
             "Otherwise it keeps fixed Fury. Ending mana is shown separately. Intervals are per comparison."]
    for label, group in groups:
        measured, _, samples = rt.gear.encounter_inputs(group, consts)
        starts = [s for s, _ in samples if s is not None]
        if not starts:
            continue
        fraction, seconds = median(starts), median(d for _, d in samples)
        blessing, camp = _confirmed_mp5(group, addons, ch.snap, info, consts)
        extra_mana = (blessing + camp) / 5
        caps = [p["mana"]["max"] for _, p in group if (p.get("mana") or {}).get("max")]
        fight = {**{k:ch.fight[k] for k in rt.FIGHT_KEYS}, **measured, "T_PULL":seconds}
        haste = Counter(s.get("haste") or 1 for s, _ in group).most_common(1)[0][0]
        oil = sum(((s.get("weapon_enchant") or {}).get("start") or {}).get("name") == "Shadow Oil"
                  for s, _ in group) > len(group)/2
        for index, (name, clone, delta) in enumerate(choices):
            rules, ev = seal_planner.projected(clone, dict(fight, rotation_delta=delta), haste)
            # The planner expects average block income. Trials pay refunds on simulated blocks.
            rules = replace(rules, base_mana_per_second=rules.base_mana_per_second + extra_mana)
            ev = dict(ev, passive_mana=ev["passive_mana"] + extra_mana)
            a = ev["assumptions"]
            stack = (a["STACKING_STA"]+delta.get("Stacking Stamina", 0))*a["HP_PER_STA"]*a["KINGS"]
            if not index:
                casts = seal_planner.simulate(rules, seconds, fraction*100, "Fury").casts
            result = simulate(rules, ev, seconds, fraction, casts, counts, stack, oil, seed=SEED)
            tps = result["tps"]
            if not index:
                base = tps
                rival = .9*np.median(base) if measured["N_MOBS"] == 1 else None
                plans = comparison(rules, ev, seconds, fraction, counts, stack, oil, result, rival)
                target = f", rival {rival:.1f} TPS" if rival is not None else ""
                recorded = f" (recorded median {median(caps):,.0f})" if caps else ""
                passive = ev["passive_mana"] + a["MANA_SPRING"]
                lines += ["", f"### {label} ({seconds:.1f}s, {fraction:.0%} mana{target})", "",
                          f"Equipped mana cap {rules.max_mana:,.0f}{recorded}. "
                          f"Passive regeneration {passive:.2f} mana/s ({5 * passive:.2f} MP5) includes "
                          f"{blessing:.2f} MP5 from Warchief's Blessing and {camp:.2f} MP5 from Mana Well. "
                          f"Spirit adds {rules.spirit_mana_per_second:.2f} mana/s after five seconds without spending.",
                          "",
                          "| Setup | Death | Missed cast | Below rival | Mean TPS | 5th percentile | Lowest TPS | "
                          "Mean Δ TPS (95%) | 5th percentile HP left |",
                          "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
            diff = tps-base
            risk = f"{np.mean(tps < rival):.2%}" if rival is not None else "—"
            change = f"{diff.mean():+.2f} ± {1.96*diff.std(ddof=1)/np.sqrt(N):.2f}" if index else "—"
            lines.append(f"| {name} | {result['dead'].mean():.2%} | {result['short'].mean():.2%} | {risk} | "
                         f"{tps.mean():.1f} | {np.percentile(tps,5):.1f} | {tps.min():.1f} | {change} | "
                         f"{np.percentile(result['hp'],5):.0f} |")
        lines.extend(plans)
    return "\n".join(lines)+"\n"
