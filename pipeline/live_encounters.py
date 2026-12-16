"""Check live pack priorities and sample gear blocks on the same historical enemies."""

import math
import re
from dataclasses import replace
from functools import lru_cache

import fpl_export as fe
import enemy_health
import incoming_healing
import pull_sim_report as replay
import rotation_cumulative as history

ps, rt = replay.ps, replay.theory

# Decision margin, a judgement. Round up the fixed-time melee error (7.5% on 17 pulls)
# and finite HP damage and modeled threat errors (6.93% and 6.36% on 12 overlapping pulls).
# Require both batches on multiple sessions. This is not a confidence interval.
TOLERANCE = .08
# Build time judgement. Check the same decision in two disjoint sets of random streams.
TRIALS = 4
# Same paired trial budget as the gear exposure audit. A separate seed range keeps
# confirmation rolls independent of the 24-shape search (parser validation).
CONFIRM_RUNS = 40
# Paired trials per qualifying pull for Hammer of Wrath's place, a build time judgement. On 260 and 196
# pack pulls, 6 and 4 trials each put the rise in damage taken at 2.1% +/- 0.4% and 2.2% +/- 0.2%
# (parser validation).
HAMMER_RUNS = 4
# Independent seed blocks of HAMMER_RUNS for hammer_check, so the net threat change has a paired standard error.
# On 80 level 50 boss pulls one block kept Hammer of Wrath at +0.9 net TPS; 30 blocks put the change at
# -1.5 +/- 0.3 with 4 of 30 blocks above zero (parser validation). Eight blocks are a build time judgement:
# about a minute more per refresh across the four bands.
HAMMER_BLOCKS = 8
# Paired trials per qualifying pull for the aura check, a build time judgement. On the 1, 2-4 and 5+ attacker bands at
# level 49, 8 trials (two seeds) and 4 trials (a third seed) gave the same pick and Devotion's change in damage taken
# within 0.1 points (docs/parser-validation.md, "Devotion Aura and Retribution Aura").
AURA_RUNS = 4


def variants(order, reserve, spells):
    """Keep the proposed opener. Test shield timing, the mana reserve and each optional ability."""
    yield order, reserve
    if ps.SHIELD in order and ps.GROUND in order:
        yield order, not reserve
    if ps.SHIELD in order:
        others = tuple(s for s in order if s != ps.SHIELD)
        pos = next((i for i, s in enumerate(others) if s not in ps.JUDGEMENTS), len(others))
        yield others[:pos] + (ps.SHIELD,) + others[pos:], reserve
    for spell in (ps.GROUND, ps.STRIKE):
        if spell in order:
            yield tuple(s for s in order if s != spell), reserve and spell != ps.GROUND
        elif spell in spells:
            yield order + (spell,), reserve
            if spell == ps.STRIKE and ps.GROUND in order:
                # Holy Strike ahead of Consecration, as the Sustain and Survival orders place it. On 166 replayed
                # pulls of 5 or more enemies (1 to 15 December) the Survival order with it there made 3.6% more
                # threat than the 5+ Threat order without it (docs/parser-validation.md, "Health cue thresholds
                # under the survival cost").
                i = order.index(ps.GROUND)
                yield order[:i] + (spell,) + order[i:], reserve


# Survival as one cost in the group healer's mana (shares of its pool per pull), the owner's objective of
# 15 December 2026: your safety, the healer's work and the damage the rest of the group takes come first, then
# threat, then damage, each weighted by what it costs the healer.
#   survival = healer mana spent + LOWEST_RATE x share of your maximum health missing at your lowest point
#              + TAKEN_RATE x the group's damage while another member out-threatens you, as a share of your health
# Both rates come from the pack bands (2-4 and 5+ attackers, 187 pulls, level 51 sheet, snapshot 206, installed
# orders, 10 runs a pull; seal_comparison.py --rates): the healer spends 0.327 of its pool per maximum health of
# damage you take (0.315 and 0.333 by band), and starting each heal at LOWEST_SHIFT of its measured threshold buys
# a maximum health at your lowest point for 1.198 of its pool (1.106 and 1.263). On single enemies the healer casts
# too little for its own slope (1.88 and 0.16 from 18 pulls), so the pack rates apply everywhere. A group member's
# damage on an enemy is its threat (a judgement: the logs carry no threat), and the top member does
# TOP_THREAT_SHARE of the group's damage on an enemy (1,381 enemies in the 19 logs: 0.635 weighted by
# damage; 1.000 with one other dealer, 0.526 with four or more). Enemy-seconds above 110% of your threat
# (pull_sim's at_risk) times the enemy's swing per second before armor give the group's damage.
# That group damage is scaled to the logs by pack size (GROUP_SCALE): enemy melee on other party members in your
# grouped pulls of the 19 logs came to 197, 245 and 769 a pull with 1, 2-4 and 5+ enemies (37, 96 and
# 121 pulls; seal_comparison.py --logs), against 263, 1,150 and 2,942 modeled for the installed orders on the
# level 51 bands (18, 96 and 91 pulls). The model switches an enemy the moment a member passes 110% of your threat
# and counts its swing before armor, block and the member's avoidance; the scale takes up that difference.
TOP_THREAT_SHARE = 0.635
GROUP_SCALE = ((1, 197 / 263), (4, 245 / 1150), (math.inf, 769 / 2942))
LOWEST_RATE, TAKEN_RATE = 1.198, 0.327
LOWEST_SHIFT = 0.7


def group_swing_rate(enc):
    """The group's damage per second at risk (an enemy's swing per second before armor, scaled to the logs by
    GROUP_SCALE), which times Result.at_risk gives the damage the rest of the group takes."""
    return (sum(m.swing / m.speed * m.swing_uptime for m in enc.mobs) / len(enc.mobs)
            * next(scale for most, scale in GROUP_SCALE if len(enc.mobs) <= most))


def survival_costs(results, enc, hp):
    """Each run's survival cost in the healer's mana pool (the formula above), or None without the healer or a
    tracked health."""
    if enc.healer is None or not results or results[0].health_min is None:
        return None
    per_s = group_swing_rate(enc)
    return [r.healing.get("healer_mana", 0.0) + LOWEST_RATE * (1 - max(0.0, r.health_min) / hp)
            + TAKEN_RATE * r.at_risk * per_s / hp for r in results]


def survival(r):
    """A row's survival cost, or its damage taken for a row without the healer."""
    return r["survival"] if r.get("survival") is not None else r["taken"]


def safe_rows(rows):
    """Rows tied for the best survival: within two standard errors or TAKEN_TOLERANCE of the least survival cost.
    Rows without the healer keep the earlier rule (lowest health within two standard errors, then damage taken
    within TAKEN_TOLERANCE). The input order is kept."""
    if all(r.get("survival") is not None for r in rows):
        best = min(rows, key=survival)
        return [r for r in rows
                if r["survival"] <= best["survival"] + max(
                    2 * (r["survival_se"] ** 2 + best["survival_se"] ** 2) ** 0.5,
                    history.TAKEN_TOLERANCE * best["survival"])]
    kept = survivors(rows)
    least = min(r["taken"] for r in kept)
    return [r for r in kept if r["taken"] <= least * (1 + history.TAKEN_TOLERANCE)]


def survivors(rows):
    """The rows whose mean lowest health is within two standard errors of the best row's: survival first, the
    owner's choice of 14 December 2026 (lowest health with the healer modeled, then damage taken). The input
    order is kept. Rows without a lowest health all stay."""
    if not all(r.get("lowest") is not None for r in rows):
        return rows
    best = max(rows, key=lambda r: r["lowest"])
    return [r for r in rows
            if r["lowest"] >= best["lowest"] - 2 * (r["lowest_se"] ** 2 + best["lowest_se"] ** 2) ** 0.5]


def tied(rows):
    """The rows select() treats as tied with its pick: safe on survival (safe_rows) and within TOLERANCE of the
    best net threat. Empty when the incumbent wins on survival alone."""
    incumbent = rows[0]
    safe = safe_rows(rows)
    least = min(survival(r) for r in safe)
    if incumbent not in safe and survival(incumbent) <= least * (1 + TOLERANCE) and (
            incumbent.get("survival") is not None or incumbent in survivors(rows)):
        return []
    top = max(r["value"] for r in safe)
    return [r for r in safe if r["value"] >= top - abs(top) * TOLERANCE]


def recorded_tiebreak(cases, keys, mana_value, seed):
    """Break a tie among the orders `keys` (the projection's pick first) on the band's recorded pulls, the owner's
    rule of 15 December 2026: the projected shapes differ from a run's own pulls by up to TOLERANCE, while the
    recorded pulls are measured with paired seeds. Each order plays HAMMER_BLOCKS seed blocks of HAMMER_RUNS on
    every pull; a challenger replaces the pick when its survival cost is lower by more than two paired standard
    errors, or when it is not higher by more than two and its threat net of mana is higher by more than two. Of
    several, the lowest survival cost wins, then the most net threat. Returns the winning key and the rows."""
    stride = max(1, len(cases)) * HAMMER_RUNS
    blocks = [[measure(cases, key, mana_value, HAMMER_RUNS, seed + k * stride) for key in keys]
              for k in range(HAMMER_BLOCKS)]

    def diff(i, field):
        d = [b[i][field] - b[0][field] for b in blocks]
        mean = sum(d) / len(d)
        se = (sum((x - mean) ** 2 for x in d) / (len(d) - 1) / len(d)) ** 0.5 if len(d) > 1 else 0.
        return mean, se
    field = "survival" if all(b[0].get("survival") is not None for b in blocks) else "taken"
    rows = [pooled([b[i] for b in blocks]) for i in range(len(keys))]
    winners = []
    for i in range(1, len(keys)):
        cost, cost_se = diff(i, field)
        gain, gain_se = diff(i, "value")
        rows[i].update(tiebreak_cost=cost, tiebreak_cost_se=cost_se, tiebreak_gain=gain, tiebreak_gain_se=gain_se)
        if cost < -2 * cost_se or (cost <= 2 * cost_se and gain > 2 * gain_se and gain > 0):
            winners.append((cost < -2 * cost_se, -cost if cost < -2 * cost_se else 0., gain, i))
    if not winners:
        return keys[0], rows
    return keys[max(winners)[3]], rows


def select(rows):
    """The incumbent is first and wins unresolved ties. Price remaining mana as in rotation_cumulative."""
    incumbent = rows[0]
    safe = safe_rows(rows)
    least = min(survival(r) for r in safe)
    # A reversal on survival alone must also clear the measured replay error.
    if incumbent not in safe and survival(incumbent) <= least * (1 + TOLERANCE) and (
            incumbent.get("survival") is not None or incumbent in survivors(rows)):
        return incumbent
    top = max(r["value"] for r in safe)
    tied = [r for r in safe if r["value"] >= top - abs(top) * TOLERANCE]
    most = max(r["dps"] for r in tied)
    return next(r for r in tied if r["dps"] >= most * (1 - TOLERANCE))


def healer_runs(cases, policy, seed, runs=2, scale=1.0):
    """(healer mana, health at your lowest, damage taken) per pull, weighted, with the healer's start thresholds
    scaled by `scale`."""
    mana = low = taken = n = 0.
    for i, (weight, (sheet, enc, start)) in enumerate(cases):
        if scale != 1.0:
            enc = replace(enc, healer=replace(enc.healer, start_deficit=tuple(x * scale
                                                                              for x in enc.healer.start_deficit)))
        for r in ps.simulate(sheet, enc, start, policy, runs=runs, seed=seed + i * runs):
            mana += weight * r.healing.get("healer_mana", 0.0)
            low += weight * max(0.0, r.health_min)
            taken += weight * (r.taken["melee"] + r.taken["other"])
            n += weight
    return mana / n, low / n, taken / n


def measure(cases, key, mana_value, runs, seed, below=None, keep=0.0):
    """The weighted means of one (order, reserve) over the cases, runs trials each from seed: damage taken, seconds,
    threat and its value net of mana, damage per second, lowest health and, when every case has a modeled healer, the
    survival cost in the healer's mana with its standard error. keep is mana every Consecration cast must leave."""
    order, reserve = key
    spells = cases[0][1][0].spells
    policy = replay.policy_for(order, reserve, spells)
    policy.below = below or {}
    if keep:
        # Mana Consecration must leave, on top of any Holy Shield reserve: Sustain's reserve for the next pull.
        policy.reserve = dict(policy.reserve, **{n: policy.reserve.get(n, 0.0) + keep for n, sp in spells.items()
                                                 if (sp.family or n) == ps.GROUND})
    damage = seconds = threat = spend = dealt = n = 0.
    low = low_var = 0.
    tracked = True
    scored = all(enc.healer is not None for _, (_, enc, _) in cases)
    cost = cost_var = mana_total = group = 0.
    for i, (weight, (sheet, enc, start)) in enumerate(cases):
        results = ps.simulate(sheet, enc, start, policy, runs=runs, seed=seed+i*runs)
        if scored and results[0].health_min is not None:
            per_s = group_swing_rate(enc)
            c = ps._stats(survival_costs(results, enc, sheet.char["HP"]))
            cost += weight * c["mean"]
            cost_var += (weight * c["se"]) ** 2
            mana_total += weight * sum(r.healing.get("healer_mana", 0.0) for r in results) / len(results)
            group += weight * sum(r.at_risk * per_s for r in results) / len(results)
        for r in results:
            enemy_health.require_kill(r, enc)
            damage += weight * (r.taken["melee"] + r.taken["other"])
            seconds += weight * r.seconds
            threat += weight * r.threat
            spend += weight * (start.mana - r.mana_end)
            dealt += weight * sum(r.damage_by_source.values())
            n += weight
        if results[0].health_min is None:
            tracked = False
            continue
        # Lowest health as a share of maximum, a pull's mean over its runs weighted as the pull.
        h = ps._stats([max(0.0, r.health_min) / sheet.char["HP"] for r in results])
        low += weight * h["mean"]
        low_var += (weight * h["se"]) ** 2
    if seconds <= 0:
        raise ValueError("No elapsed combat time for priority comparison")
    weights = sum(w for w, _ in cases)
    scored = scored and tracked
    return dict(priority=order, reserve=reserve, taken=damage/n, seconds=seconds/n, threat=threat/seconds,
                value=(threat - mana_value * spend)/seconds, spend=spend/n, dps=dealt/seconds,
                lowest=low / weights if tracked else None, lowest_se=low_var ** 0.5 / weights if tracked else None,
                survival=cost / weights if scored else None, survival_se=cost_var ** 0.5 / weights if scored else None,
                healer_mana=mana_total / weights if scored else None, group_taken=group / weights if scored else None)


def compare(cases, choice, mana_value, confirm, runs=TRIALS, recorded=None):
    """Choose the band's order: the best variant of the current choice in both of two independent batches, else the
    current choice. Orders tied in both batches are replayed on the recorded pulls (recorded_tiebreak) when given.
    The pick is then checked by removing each spell in turn and confirmed with confirm runs."""
    spells = cases[0][1][0].spells

    @lru_cache(maxsize=None)
    def score(order, reserve, batch):
        return measure(cases, (order, reserve), mana_value, runs, batch*len(cases)*runs)

    initial = tuple(choice["priority"]), choice["reserve"]
    candidates = list(dict.fromkeys(variants(*initial, spells)))
    batches = [[score(*key, batch) for key in candidates] for batch in range(2)]
    winners = [select(rows) for rows in batches]
    keys = [(r["priority"], r["reserve"]) for r in winners]
    selected = keys[0] if keys[0] == keys[1] else initial
    # Orders tied with the pick in both batches go to the recorded pulls (recorded_tiebreak).
    ties = [k for k in candidates if all(any((r["priority"], r["reserve"]) == k for r in tied(rows))
                                         for rows in batches)]
    tiebreak = None
    if recorded is not None and selected in ties and len(ties) > 1:
        keys_in = [selected] + [k for k in ties if k != selected]
        broken, rows = recorded_tiebreak(recorded(), keys_in, mana_value, 2*len(cases)*runs + CONFIRM_RUNS * 7000)
        tiebreak = dict(rows=rows, chosen=broken, changed=broken != selected)
        selected = broken

    def paired(key):
        a, b = (score(*key, i) for i in range(2))
        combined = dict(a, **{k: (a[k]+b[k])/2 for k in ("taken", "spend", "seconds")})
        if a.get("lowest") is not None and b.get("lowest") is not None:
            combined.update(lowest=(a["lowest"] + b["lowest"]) / 2,
                            lowest_se=(a["lowest_se"] ** 2 + b["lowest_se"] ** 2) ** 0.5 / 2)
        if a.get("survival") is not None and b.get("survival") is not None:
            combined.update({k: (a[k] + b[k]) / 2 for k in ("survival", "healer_mana", "group_taken")},
                            survival_se=(a["survival_se"] ** 2 + b["survival_se"] ** 2) ** 0.5 / 2)
        for k in ("threat", "value", "dps"):
            combined[k] = (a[k]*a["seconds"] + b[k]*b["seconds"]) / (a["seconds"] + b["seconds"])
        return combined

    def check(key):
        order, reserve = key
        without = {}
        for name in order:
            if name == ps.SWIFT:
                continue
            remaining = tuple(s for s in order if s != name and not (name == ps.JUDGE and s == ps.SWIFT))
            without[name] = paired((remaining, reserve and ps.GROUND in remaining and ps.SHIELD in remaining))
        best = paired(key)
        # A second removal was outside the initial neighborhood. Reject a change contradicted by it.
        faults = [name for name in (ps.STRIKE, ps.GROUND)
                  if name in without and select([best, without[name]]) is not best]
        if ps.SHIELD in spells and ps.SHIELD not in order:
            faults.append(ps.SHIELD)
        return best, without, faults

    best, without, faults = check(selected)
    rejected = bool(faults and selected != initial)
    if rejected:
        best, without, faults = check(initial)
    verification = None
    if not rejected and selected != initial and not (tiebreak and tiebreak["changed"]):
        verification = confirm(initial, selected)
        if select(verification) is not verification[1]:
            best, without, faults = check(initial)
    return dict(choice=best, without=without, faults=faults, original=paired(initial), agree=keys[0] == keys[1],
                verification=verification, tiebreak=tiebreak,
                rejected=rejected, runs=2*runs, candidates=len(candidates))


# Speed, Sustain and Survival on the event simulator, the owner's definitions of 16 December 2026: Speed kills the
# band's enemies soonest (on Maraudon snapshot 216 every candidate killed within 4% of the others, so Speed is
# mostly the band's order and matters for the addon's mana projection), Sustain spends the least mana, Survival has the lowest survival cost (survival_costs).
# Speed and Sustain choose among the orders tied for the best survival (safe_rows), as the band's own order does,
# and play without the Holy Shield reserve; Survival plays with it, as the addon plays each plan
# (Rotation.lua sets reserve_shield for Survival only). Sustain must kill within 1 / SUSTAIN_PACE of Speed's time:
# the rate model's floor of 90% of Speed's damage carried over to kill time, a judgement.
SUSTAIN_PACE = 0.9
# Opening mana, in percent of maximum, for the plans the addon uses when a pull starts below full mana.
OPENING_MANA = (25, 50, 75)


def plan_entry(row):
    """A measured row as an addon plan: the order with Consecration's rank limit split off as in
    rotation_table.addon_data, and the per-pull kill time and mana the addon projects spend from."""
    order, ground_rank = [], None
    for name in row["priority"]:
        match = re.fullmatch(r"(.+) \(Rank (\d+)\)", name)
        base = match[1] if match else name
        if base == ps.GROUND and match and ps.GROUND not in order and ground_rank is None:
            ground_rank = int(match[2])
        if base not in order:
            order.append(base)
    plan = dict(priority=order, seconds=row["seconds"], spend=row["spend"], taken=row["taken"],
                threat=row["threat"], survival=row.get("survival"))
    if ground_rank is not None:
        plan["ground_rank"] = ground_rank
    return plan


def objective_choice(rows):
    """{speed, sustain, survival} rows from measured (order, reserve) rows, the band's own order first; see
    SUSTAIN_PACE. Rows within TOLERANCE of the best kill time or mana, or within safe_rows of the least survival
    cost, are tied, and a tie goes to the earliest row, so the band's order keeps a tied objective."""
    plain = [r for r in rows if not r["reserve"]] or rows
    guarded = [r for r in rows if r["reserve"]] or rows
    safe = safe_rows(plain)
    fastest = min(r["seconds"] for r in safe)
    speed = next(r for r in safe if r["seconds"] <= fastest * (1 + TOLERANCE))
    paced = [r for r in safe if r["seconds"] * SUSTAIN_PACE <= speed["seconds"] + 1e-9]
    least = min(r["spend"] for r in paced)
    sustain = next(r for r in paced if r["spend"] <= least + abs(least) * TOLERANCE)
    return dict(speed=speed, sustain=sustain, survival=safe_rows(guarded)[0])


def event_plans(ch, sessions, band, orders, mana_value, reserve=0.0):
    """The band's Speed, Sustain and Survival plans measured on the event simulator, at full mana and at each
    OPENING_MANA, from the candidate `orders` (the band's event order and its variants, and the rate model's plans).
    With reserve > 0, reserved_sustain is Sustain while every Consecration leaves that much mana. None when the band
    has no calibrated enemies (finite_setup)."""
    finite = finite_setup(ch, history.weigh(sessions, ch.char["LEVEL"]), band)
    if finite is None:
        return None
    summary, fight, base = finite
    cases = [(1., healed(enemy_health.dynamic_case(base, fight, shape))) for shape in summary["shapes"]]
    keys = []
    for order in orders:
        order = tuple(n for n in order if n in base.spells)
        if not order:
            continue
        for flag in (False, True) if ps.SHIELD in order and ps.GROUND in base.spells else (False,):
            if (order, flag) not in keys:
                keys.append((order, flag))
    if not keys:
        return None
    # One seed for every order: paired comparisons, in a range apart from refine's batches and checks.
    seed = (2 * len(cases) * TRIALS + CONFIRM_RUNS) * 6000

    def rows(pct=100, keep=0.0, only=None):
        played = cases if pct == 100 else [
            (w, (sheet, enc, replace(start, mana=sheet.char["MANA"] * pct / 100))) for w, (sheet, enc, start) in cases]
        return [measure(played, key, mana_value, TRIALS, seed, keep=keep) for key in keys if only is None or key[1] == only]

    def plans(measured):
        return {k: plan_entry(r) for k, r in objective_choice(measured).items()}

    full_rows = rows()
    full = plans(full_rows)
    if reserve > 0:
        fastest = objective_choice(full_rows)["speed"]["seconds"]
        held = safe_rows(rows(keep=reserve, only=False))
        eligible = [r for r in held if r["seconds"] * SUSTAIN_PACE <= fastest + 1e-9]
        if eligible:
            least = min(r["spend"] for r in eligible)
            pick = next(r for r in eligible if r["spend"] <= least + abs(least) * TOLERANCE)
        else:
            pick = min(held, key=lambda r: (round(r["seconds"], 6), round(r["spend"], 6)))
        full["reserved_sustain"] = dict(plan_entry(pick), ground_reserve=reserve, meets_floor=bool(eligible))
    openings = {pct: plans(rows(pct)) for pct in OPENING_MANA}
    return dict(plans=full, openings=openings, pulls=summary["pulls"], shapes=len(cases), orders=len(keys))


def hammer_check(full, key, mana_value, seed):
    """Hammer of Wrath last in the order against the order without it, on every qualifying pull.

    The cast takes a second in which nothing is dodged, parried or blocked and delays the next white swing
    by a swing time. It stays out of an order when it lowers your lowest health by more than two standard errors,
    when it raises damage taken past the survival tolerance, or when its gain in threat net of mana is not more than
    two paired standard errors above zero over HAMMER_BLOCKS seed blocks: a smaller gain is a tie, and the tie goes
    to the order without it, which takes less damage."""
    order, reserve = key
    order = tuple(s for s in order if s != ps.HAMMER)
    stride = max(1, len(full)) * HAMMER_RUNS
    blocks = [[measure(full, (names, reserve), mana_value, HAMMER_RUNS, seed + k * stride)
               for names in (order, order + (ps.HAMMER,))] for k in range(HAMMER_BLOCKS)]
    without, added = (pooled([b[i] for b in blocks]) for i in (0, 1))
    gains = [b[1]["value"] - b[0]["value"] for b in blocks]
    gain = sum(gains) / len(gains)
    gain_se = (sum((g - gain) ** 2 for g in gains) / (len(gains) - 1) / len(gains)) ** 0.5 if len(gains) > 1 else 0.
    return dict(without=without, added=added, pulls=len(full), runs=HAMMER_RUNS * HAMMER_BLOCKS,
                gain=gain, gain_se=gain_se,
                rejected=(not any(r is added for r in safe_rows([without, added]))
                          or gain <= 2 * gain_se or gain <= 0))


def pooled(rows):
    """The mean of equally sized measure() rows from different seeds. Lowest health keeps a standard error of the
    pooled mean."""
    out = dict(rows[0])
    for field in ("taken", "seconds", "threat", "value", "spend", "dps"):
        out[field] = sum(r[field] for r in rows) / len(rows)
    if all(r.get("lowest") is not None for r in rows):
        out["lowest"] = sum(r["lowest"] for r in rows) / len(rows)
        out["lowest_se"] = sum(r["lowest_se"] ** 2 for r in rows) ** 0.5 / len(rows)
    if all(r.get("survival") is not None for r in rows):
        for field in ("survival", "healer_mana", "group_taken"):
            out[field] = sum(r[field] for r in rows) / len(rows)
        out["survival_se"] = sum(r["survival_se"] ** 2 for r in rows) ** 0.5 / len(rows)
    return out


# Where Exorcism can go in an order: before the first of Holy Strike, Consecration and Hammer of Wrath ("early"),
# so the opener and Holy Shield stay ahead of it, or last. The variants exorcism_comparison.py reported.
EXORCISM_PLACES = ("early", "last")


def with_exorcism(order, place):
    """The order with Exorcism at a place of EXORCISM_PLACES. The addon (RotationAdvice.lua) inserts it the same way."""
    order = tuple(n for n in order if n != ps.EXORCISM)
    if place == "early":
        i = next((i for i, n in enumerate(order) if n in (ps.STRIKE, ps.GROUND, ps.HAMMER)), len(order))
        return order[:i] + (ps.EXORCISM,) + order[i:]
    return order + (ps.EXORCISM,)


def exorcism_check(full, key, mana_value, seed, spell):
    """Exorcism's place in the order when every enemy of the pull is Undead or Demon, on every qualifying pull.

    The objective is the order's own: lowest health first (survivors), then damage taken within the survival
    tolerance, then threat net of mana, then damage. Exorcism goes in when the order without it takes more damage
    than TOLERANCE, the replay error, past the least; otherwise only when it adds more than TOLERANCE of net
    threat, since smaller differences in either measure are inside the model's error."""
    order, reserve = key
    typed = [(w, (replace(sheet, spells={**sheet.spells, ps.EXORCISM: spell}),
                  replace(enc, mobs=tuple(replace(m, creature_type="Undead") for m in enc.mobs)), start))
             for w, (sheet, enc, start) in full]
    rows = [measure(typed, (names, reserve), mana_value, HAMMER_RUNS, seed)
            for names in (tuple(n for n in order if n != ps.EXORCISM),
                          *(with_exorcism(order, place) for place in EXORCISM_PLACES))]
    best = exorcism_choice(rows)
    place = None if best is None else EXORCISM_PLACES[rows.index(best) - 1]
    return dict(rows=rows, place=place, pulls=len(full), runs=HAMMER_RUNS)


def exorcism_choice(rows):
    """The row with the added ability that exorcism_check or justice_check keeps, or None. rows[0] is the order
    without it."""
    without = rows[0]
    safe = safe_rows(rows)
    least = min(survival(r) for r in safe)
    added = [r for r in safe if r is not without]
    if not added:
        return None
    top = max(r["value"] for r in added)
    tied = [r for r in added if r["value"] >= top - abs(top) * TOLERANCE]
    most = max(r["dps"] for r in tied)
    best = next(r for r in tied if r["dps"] >= most * (1 - TOLERANCE))
    # Without it the order stays when its survival is within the replay error of the pick's and the pick's net
    # threat gain is within it too.
    if (survival(without) <= (survival(best) if best.get("survival") is not None else least) * (1 + TOLERANCE)
            and (without.get("survival") is not None or without in survivors(rows))
            and best["value"] <= without["value"] + abs(without["value"]) * TOLERANCE):
        return None
    return best


# Where Hammer of Justice can go in an order: ahead of everything ("first"), where Exorcism's early place is
# ("early"), last, or ahead of everything once your health is under LOW_HEALTH ("low"). It goes on your target.
JUSTICE_PLACES = ("first", "early", "last", "low")
# The health share under which the addon switches to its survival objective (docs/parser-validation.md, "Auto
# objective switch thresholds"): the addon can already show a change at this line.
LOW_HEALTH = 0.50


def with_justice(order, place):
    """The order with Hammer of Justice at a place of JUSTICE_PLACES. The addon (RotationAdvice.lua) inserts it the
    same way."""
    order = tuple(n for n in order if n != ps.JUSTICE)
    if place in ("first", "low"):
        return (ps.JUSTICE,) + order
    if place == "early":
        i = next((i for i, n in enumerate(order) if n in (ps.STRIKE, ps.GROUND, ps.HAMMER, ps.EXORCISM)), len(order))
        return order[:i] + (ps.JUSTICE,) + order[i:]
    return order + (ps.JUSTICE,)


def justice_check(full, key, mana_value, seed, spell):
    """Hammer of Justice's place in the order, on every qualifying pull. A stun delays the target's swings, spell
    hits and heals by its length (pull_sim). The rule is exorcism_check's: it goes in only when the order without
    it takes more damage than TOLERANCE past the least, or when it adds more than TOLERANCE of net threat."""
    order, reserve = key
    order = tuple(n for n in order if n != ps.JUSTICE)
    stunning = [(w, (replace(sheet, spells={**sheet.spells, ps.JUSTICE: spell}), enc, start))
                for w, (sheet, enc, start) in full]
    rows = [measure(stunning, (order, reserve), mana_value, HAMMER_RUNS, seed)]
    for place in JUSTICE_PLACES:
        below = {ps.JUSTICE: LOW_HEALTH} if place == "low" else None
        rows.append(measure(stunning, (with_justice(order, place), reserve), mana_value, HAMMER_RUNS, seed, below))
    best = exorcism_choice(rows)
    place = None if best is None else JUSTICE_PLACES[rows.index(best) - 1]
    return dict(rows=rows, place=place, pulls=len(full), runs=HAMMER_RUNS)


# Where Holy Wrath can go: ahead of everything ("first"), before the first of Holy Strike, Consecration, Hammer of
# Wrath and Exorcism ("early"), or last. The addon adds it, like Exorcism, only against an Undead or Demon target.
HOLY_WRATH_PLACES = ("first", "early", "last")


def with_holy_wrath(order, place):
    """The order with Holy Wrath at a place of HOLY_WRATH_PLACES. The addon (RotationAdvice.lua) inserts it the same
    way, after Exorcism's own insertion."""
    order = tuple(n for n in order if n != ps.HOLY_WRATH)
    if place == "first":
        return (ps.HOLY_WRATH,) + order
    if place == "early":
        i = next((i for i, n in enumerate(order) if n in (ps.STRIKE, ps.GROUND, ps.HAMMER, ps.EXORCISM)), len(order))
        return order[:i] + (ps.HOLY_WRATH,) + order[i:]
    return order + (ps.HOLY_WRATH,)


def holy_wrath_check(full, key, mana_value, seed, spell, exorcism=None):
    """Holy Wrath's place in the order when every enemy of the pull is Undead or Demon, on every qualifying pull. Its
    2 s cast leaves you unable to dodge, parry or block and hits set it back (pull_sim); it hits and stuns every
    engaged enemy. `exorcism` is (Spell, place) when the band's order uses Exorcism against these enemies: both
    orders then hold it where the addon puts it. The rule is exorcism_check's."""
    order, reserve = key
    order = tuple(n for n in order if n not in (ps.HOLY_WRATH, ps.EXORCISM))
    extra = {ps.HOLY_WRATH: spell}
    if exorcism is not None:
        extra[ps.EXORCISM] = exorcism[0]
        order = with_exorcism(order, exorcism[1])
    typed = [(w, (replace(sheet, spells={**sheet.spells, **extra}),
                  replace(enc, mobs=tuple(replace(m, creature_type="Undead") for m in enc.mobs)), start))
             for w, (sheet, enc, start) in full]
    rows = [measure(typed, (order, reserve), mana_value, HAMMER_RUNS, seed)]
    rows += [measure(typed, (with_holy_wrath(order, place), reserve), mana_value, HAMMER_RUNS, seed)
             for place in HOLY_WRATH_PLACES]
    best = exorcism_choice(rows)
    place = None if best is None else HOLY_WRATH_PLACES[rows.index(best) - 1]
    return dict(rows=rows, place=place, pulls=len(full), runs=HAMMER_RUNS)


# Where Turn Undead can go: ahead of everything, last, or ahead of everything under LOW_HEALTH.
TURN_PLACES = ("first", "last", "low")


def turn_check(full, key, mana_value, seed, spell):
    """Turn Undead's place in the order when every enemy of the pull is Undead, on every qualifying pull. It goes
    on the hardest hitting Undead enemy other than your target (pull_sim.turn_target). The rule is
    exorcism_check's."""
    order, reserve = key
    order = tuple(n for n in order if n != ps.TURN)
    typed = [(w, (replace(sheet, spells={**sheet.spells, ps.TURN: spell}),
                  replace(enc, mobs=tuple(replace(m, creature_type="Undead") for m in enc.mobs)), start))
             for w, (sheet, enc, start) in full]
    rows = [measure(typed, (order, reserve), mana_value, HAMMER_RUNS, seed)]
    for place in TURN_PLACES:
        below = {ps.TURN: LOW_HEALTH} if place == "low" else None
        names = order + (ps.TURN,) if place == "last" else (ps.TURN,) + order
        rows.append(measure(typed, (names, reserve), mana_value, HAMMER_RUNS, seed, below))
    best = exorcism_choice(rows)
    place = None if best is None else TURN_PLACES[rows.index(best) - 1]
    return dict(rows=rows, place=place, pulls=len(full), runs=HAMMER_RUNS)


def turn_spell(ch):
    """The learned Turn Undead as a pull_sim Spell, or None without its cost, cooldown, cast time or the tooltip's
    longest fear."""
    import re
    rule = (ch.spells or {}).get(ps.TURN) or {}
    flee = re.search(r"flee for up to (\d+(?:\.\d+)?) sec", rule.get("tooltip") or "")
    if not (flee and rule.get("mana_cost") and rule.get("cooldown") and rule.get("cast_time") and rule.get("gcd")):
        return None
    return ps.Spell(cost=rule["mana_cost"], cooldown=rule["cooldown"], gcd=rule["gcd"], cast_time=rule["cast_time"],
                    flee_seconds=float(flee.group(1)))


def justice_rule(ch):
    """The learned Hammer of Justice as a pull_sim Spell with its stun. Raises ValueError when the export lacks its
    rank's duration, cost, cooldown or global cooldown."""
    rule = ch.spells.get(ps.JUSTICE) or {}
    if not all(rule.get(k) for k in ("duration", "mana_cost", "cooldown", "gcd")):
        raise ValueError("Need a learned Hammer of Justice with a duration, cost, cooldown and global cooldown.")
    return ps.Spell(cost=rule["mana_cost"], cooldown=rule["cooldown"], gcd=rule["gcd"],
                    stun_seconds=rule["duration"])


def exorcism_rule(ch):
    """The learned Exorcism as a pull_sim Spell. Raises ValueError when the export lacks its tooltip, Holy power or
    costs at the character's level."""
    rule = ch.spells.get(ps.EXORCISM) or {}
    power = fe.holy_sp(ch.snap)
    match = re.search(r"Causes (\d+) to (\d+) Holy damage to an Undead or Demon target", rule.get("tooltip") or "")
    if (not match or power is None or rule.get("cast_time") != 0
            or fe.level_of(ch.snap) != ch.char["LEVEL"]
            or not all((rule.get(k) or 0) > 0 for k in ("mana_cost", "cooldown", "gcd"))):
        raise ValueError("Need the learned instant Exorcism tooltip, Holy power and cast costs at this level.")
    # The tooltip already includes the snapshot bonus. The simulated sheet can differ.
    low, high = (int(x) - ps.EXORCISM_COEFFICIENT * power for x in match.groups())
    if not 0 < low <= high:
        raise ValueError("Invalid Exorcism damage range.")
    return ps.Spell(cost=rule["mana_cost"], cooldown=rule["cooldown"], gcd=rule["gcd"], holy_range=(low, high))


def holy_wrath_rule(ch, stun=True):
    """The learned Holy Wrath as a pull_sim Spell with its stun (none with stun=False). Raises ValueError when the
    export lacks its tooltip, Holy power, cast time or costs at the character's level."""
    rule = ch.spells.get(ps.HOLY_WRATH) or {}
    power = fe.holy_sp(ch.snap)
    text = rule.get("tooltip") or ""
    match = re.search(r"causing (\d+) to (\d+) Holy damage to all Undead and Demon targets", text)
    held = re.search(r"stunning them for (\d+(?:\.\d+)?) sec", text)
    if (not match or not held or power is None or not (rule.get("cast_time") or 0) > 0
            or fe.level_of(ch.snap) != ch.char["LEVEL"]
            or not all((rule.get(k) or 0) > 0 for k in ("mana_cost", "cooldown", "gcd"))):
        raise ValueError("Need the learned Holy Wrath tooltip, Holy power, cast time and costs at this level.")
    # The tooltip already includes the snapshot's Holy power, as Exorcism's does (assumed: no cast to check yet).
    low, high = (int(x) - ps.HOLY_WRATH_COEFFICIENT * power for x in match.groups())
    if not 0 < low <= high:
        raise ValueError("Invalid Holy Wrath damage range.")
    return ps.Spell(cost=rule["mana_cost"], cooldown=rule["cooldown"], gcd=rule["gcd"], cast_time=rule["cast_time"],
                    holy_range=(low, high), stun_seconds=float(held[1]) if stun else None)


def holy_wrath_spell(ch, stun=True):
    """The learned Holy Wrath as a pull_sim Spell, or None when the export lacks what holy_wrath_rule needs."""
    if ps.HOLY_WRATH not in (ch.spells or {}):
        return None
    try:
        return holy_wrath_rule(ch, stun)
    except ValueError:
        return None


def justice_spell(ch):
    """The learned Hammer of Justice as a pull_sim Spell with its stun, or None when the export lacks its rank's
    duration, cost, cooldown or global cooldown."""
    if ps.JUSTICE not in (ch.spells or {}):
        return None
    try:
        return justice_rule(ch)
    except ValueError:
        return None


def exorcism_spell(ch):
    """The learned Exorcism as a pull_sim Spell, or None when the export lacks its tooltip, Holy power or costs."""
    if ps.EXORCISM not in (ch.spells or {}):
        return None
    try:
        return exorcism_rule(ch)
    except ValueError:
        return None


RETRIBUTION, DEVOTION = "Retribution Aura", "Devotion Aura"


def devotion_armor(ch):
    """Devotion Aura's armor from the learned rank's tooltip, or None."""
    match = re.search(r"Gives (\d+) additional armor", ((ch.spells or {}).get(DEVOTION) or {}).get("tooltip") or "")
    return int(match[1]) if match else None


def worn_devotion(ch, base):
    """Armor to remove before comparing auras, or None if the comparison lacks evidence."""
    if base.values.get("RET"):
        return 0
    if not rt.af.usable_rank(RETRIBUTION, ch.bases.get(RETRIBUTION, {}), ch.char["LEVEL"]):
        return None
    # The export keeps our aura on the sheet. Its rank may be lower than the spellbook's.
    for buff in (ch.data.get("buffs") or {}).get("kept") or ():
        if buff.get("mine") and buff.get("name") == DEVOTION:
            amount = (buff.get("effects") or {}).get("armor")
            if amount and 0 < amount <= base.char["ARMOR"]:
                return amount
    return None


def aura_check(full, key, mana_value, seed, armor, worn=0):
    """Retribution Aura or Devotion Aura for a band, on every qualifying pull with the group healer.

    The objective is the order's own: survival cost first (safe_rows), then threat net of mana, then damage.
    Retribution wins ties.
    The simulator plays only you: Devotion's armor on the rest of the party and Retribution's damage on enemies
    that hit them
    (the logs credit that damage to the party member) are left out."""
    if worn:
        full = [(w, (replace(sheet, values=dict(sheet.values, RET=True),
                            char=dict(sheet.char, ARMOR=sheet.char["ARMOR"] - worn)), enc, start))
                for w, (sheet, enc, start) in full]
    devotion = [(w, (replace(sheet, values=dict(sheet.values, RET=False),
                             char=dict(sheet.char, ARMOR=sheet.char["ARMOR"] + armor)), enc, start))
                for w, (sheet, enc, start) in full]
    rows = [measure(full, key, mana_value, AURA_RUNS, seed), measure(devotion, key, mana_value, AURA_RUNS, seed)]
    safe = safe_rows(rows)
    top = max(r["value"] for r in safe)
    tied = [r for r in safe if r["value"] >= top - abs(top) * TOLERANCE]
    most = max(r["dps"] for r in tied)
    best = next(r for r in tied if r["dps"] >= most * (1 - TOLERANCE))
    return dict(rows=rows, pick=(RETRIBUTION, DEVOTION)[rows.index(best)], pulls=len(full), runs=AURA_RUNS,
                armor=armor)


# Seals compared with Seal of Fury (seal_check): Fury's place taken by Seal of Light ("light") or Seal of Justice
# ("justice"), Seal of Light and its Judgement ahead of Fury on each new target ("light opener"), or Seal of Light
# ahead of everything while your health is under LOW_HEALTH and Fury otherwise ("light low").
SEAL_VARIANTS = ("light", "light opener", "light low", "justice")
SEAL_RUNS = 4


def seal_setup(ch):
    """{field: value} for pull_sim.Setup and {name: Spell} for the learned Seal of Light and Seal of Justice, read
    from their tooltips; a seal whose tooltip lacks a number is left out."""
    spells, fields = {}, {}
    known = ch.spells or {}
    light = known.get(ps.LIGHT) or {}
    text = light.get("tooltip") or ""
    seal_heal = re.search(r"chance to heal the Paladin for (\d+)", text)
    judged_heal = re.search(r"chance of healing the attacker for (\d+)", text)
    if light.get("mana_cost") and seal_heal and judged_heal:
        spells[ps.LIGHT] = ps.Spell(cost=light["mana_cost"], gcd=replay.GCD)
        fields.update(light_seal_heal=float(seal_heal[1]), light_judged_heal=float(judged_heal[1]))
        seconds = re.search(r"judge an enemy for (\d+(?:\.\d+)?) sec", text)
        if seconds:
            fields["light_seconds"] = float(seconds[1])
    justice = known.get(ps.JUSTICE_SEAL) or {}
    stun = re.search(r"chance to stun for (\d+(?:\.\d+)?) sec", justice.get("tooltip") or "")
    if justice.get("mana_cost") and stun:
        spells[ps.JUSTICE_SEAL] = ps.Spell(cost=justice["mana_cost"], gcd=replay.GCD)
        fields["justice_stun_seconds"] = float(stun[1])
    return spells, fields


def with_seal(order, variant):
    """The order for a SEAL_VARIANTS entry. The addon has no such orders."""
    if variant in ("light opener", "light low"):
        return (ps.LIGHT,) + tuple(n for n in order if n != ps.LIGHT)
    seal = ps.LIGHT if variant == "light" else ps.JUSTICE_SEAL
    if ps.FURY in order:
        return tuple(seal if n == ps.FURY else n for n in order)
    return order + (seal,)


def seal_check(full, key, mana_value, seed, spells, fields):
    """Seal of Fury against SEAL_VARIANTS on every qualifying pull with the group healer. Under Light or Justice the
    pull opens with that seal up where it would open with Fury, as a paladin who chose it would seal before the
    pull. The pick follows the order's objective (exorcism_choice): another seal replaces Fury only when Fury takes
    more damage than TOLERANCE past the least, or the other adds more than TOLERANCE of net threat."""
    order, reserve = key
    rows = [measure(full, key, mana_value, SEAL_RUNS, seed)]
    used = []
    for variant in SEAL_VARIANTS:
        seal = ps.JUSTICE_SEAL if variant == "justice" else ps.LIGHT
        if seal not in spells:
            continue
        cases = []
        for w, (sheet, enc, start) in full:
            sheet = replace(sheet, spells={**sheet.spells, **spells}, **fields)
            if variant in ("light", "justice") and start.seal == ps.FURY:
                start = replace(start, seal=seal)
            cases.append((w, (sheet, enc, start)))
        below = {ps.LIGHT: LOW_HEALTH} if variant == "light low" else None
        rows.append(measure(cases, (with_seal(order, variant), reserve), mana_value, SEAL_RUNS, seed, below))
        used.append(variant)
    best = exorcism_choice(rows) if len(rows) > 1 else None
    pick = "fury" if best is None else used[rows.index(best) - 1]
    return dict(rows=rows, variants=("fury", *used), pick=pick, pulls=len(full), runs=SEAL_RUNS)


def healed(case):
    """A dynamic_case with the group healer, so the run tracks your health (pull_sim.Healer)."""
    sheet, enc, start = case
    return sheet, replace(enc, healer=incoming_healing.GROUP_HEALER, top_threat_share=TOP_THREAT_SHARE), start


def finite_setup(ch, weighted, band):
    """Calibrate the sheet against complete rosters with reproducible deaths."""
    level = ch.char["LEVEL"]
    summary = enemy_health.summary_for(weighted, level, band)
    if not summary or any("sides" not in e for s in summary["shapes"] for e in s["roster"]):
        return None
    fight = dict(ch.fight, **summary["fight"])
    fight.update(MOB_ARMOR=rt.af.mob_armor(fight["MOB_LVL"]), N_MOBS=summary["mobs"],
                 BEHIND=ch.model.SCENARIOS[1][1]["BEHIND"] if band == "1 attacker" else ch.model.FIGHT["BEHIND"])
    base = enemy_health.calibrated(replay.event_setup(ch, fight), summary)
    return summary, fight, base


def qualifying_cases(weighted, band, summary, fight, base):
    """Keep the recorded party damage and the level weight of every complete pull within LEVEL_GAP levels of the
    nearest (rotation_cumulative.near_levels): each case plays its own enemies, so a far lower one only dilutes
    the band, as in rotation_cumulative.summarize."""
    pulls = history.near_levels([(w, p) for w, p in weighted if history.band_of(p) == band])
    return [(weight, healed(enemy_health.dynamic_case(base, fight, history.pull_shape(
            dict(pull, roster=pull["enemies"]), summary["start"]))))
            for weight, pull in pulls
            if enemy_health.complete(pull) and enemy_health.reproducible(pull)]


BOSS_BAND = "Single boss"


def boss_checks(ch, weighted, row, mana_value, exorcism, holy_wrath=None):
    """Hammer of Wrath, Exorcism and Holy Wrath on the boss order, on every qualifying boss pull. The boss order
    itself stays the timed search's; only these abilities are added or left out. Holy Wrath goes in without its stun
    (holy_wrath_spell(ch, stun=False)): bosses resisted Hammer of Justice (9 immune of 225 casts, mostly bosses).
    None without two sessions of complete, reproducible boss pulls."""
    finite = finite_setup(ch, weighted, BOSS_BAND)
    if finite is None:
        return None
    summary, fight, base = finite
    key = (tuple(row["choice"]["priority"]), row["choice"]["reserve"])
    if not set(key[0]) - {ps.HAMMER} <= base.spells.keys():
        return None
    full = qualifying_cases(weighted, BOSS_BAND, summary, fight, base)
    if not full:
        return None
    checks = dict(pulls=summary["pulls"], sessions=summary["sessions"])
    if ps.HAMMER in base.spells:
        checks["hammer"] = hammer_check(full, key, mana_value, 9_000_000)
    if exorcism is not None:
        checks["exorcism"] = exorcism_check(full, key, mana_value, 9_500_000, exorcism)
    if holy_wrath is not None:
        place = (checks.get("exorcism") or {}).get("place")
        checks["holy_wrath"] = holy_wrath_check(full, key, mana_value, 9_700_000, holy_wrath,
                                                (exorcism, place) if place else None)
    return checks


def installed_orders(path):
    """{band: (order, reserve)} of the pack bands in a RotationData.lua the PC built before, or {} without one."""
    from slpp import slpp as lua
    try:
        text = path.read_text(encoding="utf-8")
        data = lua.decode(text[text.index("{"):])
    except (OSError, ValueError, AttributeError):
        return {}
    profiles = data.get("profiles") if isinstance(data, dict) else None
    out = {}
    for profile in profiles if isinstance(profiles, list) else ():
        if isinstance(profile, dict) and profile.get("label") in history.PACKS and isinstance(profile.get("priority"), list):
            out[profile["label"]] = (tuple(profile["priority"]), bool(profile.get("reserve")))
    return out


def incumbent(choice, installed, spells):
    """The order the comparison starts from and keeps unless a challenger wins both trial batches and the
    confirmation: the installed order where it is still a valid candidate (stability of the advice; the PC
    rebuilds the tables at every save), otherwise the timed search's choice. The installed order loses the
    abilities that rotation_report adds after the choice (Hammer of Wrath, Hammer of Justice)."""
    if not installed or choice.get("crusader"):
        return choice
    order = tuple(n for n in installed[0] if n not in (ps.HAMMER, ps.JUSTICE))
    if not order or not set(order) <= spells.keys() or (ps.SHIELD in spells and ps.SHIELD not in order):
        return choice
    return dict(choice, priority=list(order), reserve=installed[1] and ps.GROUND in order and ps.SHIELD in order,
                installed=True)


def refine(ch, sessions, cumulative, installed=None):
    """Only trash bands with verified multi-session HP and recorded geometry can replace an order. Every pull is
    played with the group healer: a dungeon pull of 2 or more attackers had one in most logs
    (docs/parser-validation.md). `installed` holds the orders of the table built before (installed_orders); each
    band's comparison starts from its installed order, so the shown order changes only when another one wins on
    both trial batches and the confirmation."""
    level = ch.char["LEVEL"]
    weighted = history.weigh(sessions, level)
    exorcism = exorcism_spell(ch)
    justice = justice_spell(ch)
    turn = turn_spell(ch)
    holy_wrath = holy_wrath_spell(ch)
    armor = devotion_armor(ch)
    for band, row in cumulative["bands"].items():
        if band == BOSS_BAND and not row["faults"]:
            checks = boss_checks(ch, weighted, row, cumulative["mana_value"], exorcism,
                                 holy_wrath and holy_wrath_spell(ch, stun=False))
            if checks:
                row["checks"] = checks
        if band not in history.PACKS or row["faults"] or row["choice"]["crusader"]:
            continue
        finite = finite_setup(ch, weighted, band)
        if finite is None:
            continue
        summary, fight, base = finite
        cases = [(1., healed(enemy_health.dynamic_case(base, fight, shape))) for shape in summary["shapes"]]
        if not set(row["choice"]["priority"]) <= base.spells.keys():
            continue

        memo = []

        def qualifying(band=band, summary=summary, base=base, fight=fight, memo=memo):
            # Include every qualifying pull once with its own level weight. A duration
            # sample can overrepresent an atypical starting balance or kill time.
            if not memo:
                memo.append(qualifying_cases(weighted, band, summary, fight, base))
            return memo[0]

        def confirm(initial, selected, qualifying=qualifying, cases=cases):
            return [measure(qualifying(), key, cumulative["mana_value"], CONFIRM_RUNS, 2*len(cases)*TRIALS)
                    for key in (initial, selected)]

        start = incumbent(row["choice"], (installed or {}).get(band), base.spells)
        checked = compare(cases, start, cumulative["mana_value"], confirm, recorded=qualifying)
        checked.update(pulls=summary["pulls"], sessions=summary["sessions"], weight=summary["weight"],
                       installed=bool(start.get("installed")))
        if ps.HAMMER in base.spells and not checked["faults"]:
            c = checked["choice"]
            checked["hammer"] = hammer_check(qualifying(), (tuple(c["priority"]), c["reserve"]),
                                             cumulative["mana_value"], (2*len(cases)*TRIALS + CONFIRM_RUNS) * 1000)
        if exorcism is not None and not checked["faults"]:
            c = checked["choice"]
            checked["exorcism"] = exorcism_check(qualifying(), (tuple(c["priority"]), c["reserve"]),
                                                 cumulative["mana_value"],
                                                 (2*len(cases)*TRIALS + CONFIRM_RUNS) * 2000, exorcism)
        if holy_wrath is not None and not checked["faults"]:
            c = checked["choice"]
            place = (checked.get("exorcism") or {}).get("place")
            checked["holy_wrath"] = holy_wrath_check(qualifying(), (tuple(c["priority"]), c["reserve"]),
                                                     cumulative["mana_value"],
                                                     (2*len(cases)*TRIALS + CONFIRM_RUNS) * 6000, holy_wrath,
                                                     (exorcism, place) if place else None)
        if justice is not None and not checked["faults"]:
            c = checked["choice"]
            checked["justice"] = justice_check(qualifying(), (tuple(c["priority"]), c["reserve"]),
                                               cumulative["mana_value"],
                                               (2*len(cases)*TRIALS + CONFIRM_RUNS) * 3000, justice)
        worn = worn_devotion(ch, base) if armor and not checked["faults"] else None
        if worn is not None:
            c = checked["choice"]
            checked["aura"] = aura_check(qualifying(), (tuple(c["priority"]), c["reserve"]), cumulative["mana_value"],
                                         (2*len(cases)*TRIALS + CONFIRM_RUNS) * 5000, armor, worn)
        if turn is not None and not checked["faults"]:
            c = checked["choice"]
            checked["turn"] = turn_check(qualifying(), (tuple(c["priority"]), c["reserve"]),
                                         cumulative["mana_value"], (2*len(cases)*TRIALS + CONFIRM_RUNS) * 4000, turn)
        row["event"] = checked


def rotation_orders(ch, sessions, installed=None):
    """Preserve both the cumulative comparison and the independent event check for the report. `installed` holds
    the orders of the table built before (live_encounters.installed_orders)."""
    level = ch.char["LEVEL"]

    def rules(mobs, enemy):
        fight = {k: ch.fight[k] for k in rt.FIGHT_KEYS}
        fight.update(enemy, N_MOBS=mobs, T_PULL=30, MOB_ARMOR=rt.af.mob_armor(enemy["MOB_LVL"]))
        r = rt.rules_for(ch, ch.formula_data(fight), fight, haste=rt.typical_haste(ch.data))[0]
        return replace(r, wisdom=None, actions={k: v for k, v in r.actions.items() if k != "Seal of Wisdom"})

    cumulative = history.build(sessions, level, rules)
    refine(ch, sessions, cumulative, installed)
    return cumulative


def orders(ch, sessions, cumulative=None):
    level = ch.char["LEVEL"]
    weighted = history.weigh(sessions, level)
    summaries = history.summarize(weighted, level)
    bands = dict((cumulative or rotation_orders(ch, sessions))["bands"])
    for name, row in bands.items():
        if row.get("event") and not row["event"]["faults"]:
            summaries[name] = enemy_health.summary_for(weighted, level, name)
            bands[name] = dict(row, choice=choice(row))
    return summaries, bands


def choice(row):
    event = row.get("event")
    if event and not event["faults"]:
        return dict(event["choice"], crusader=False)
    return row["choice"]


def lines(event):
    """Report lines for one band's order choice: whether the order changed and why, the tie-break on recorded pulls,
    the confirmation, the chosen priority, the removal check table and the consistency checks."""
    c = event["choice"]
    original = "the installed order" if event.get("installed") else "the original order"
    status = f"retained {original}" if c == event["original"] else "changed the order or reserve"
    if event["faults"]:
        status = "kept the original after a failed check"
    yield (f"Finite HP comparison {status}. {event['pulls']} pulls across {event['sessions']} sessions, "
           f"{event['weight']:.1f} weighted, {event['runs']} trials per shape, {event['candidates']} candidates.")
    yield ("Both batches agreed." if event["agree"] else "The batches disagreed. The original order stays.")
    if event["rejected"]:
        yield "The proposed change failed its removal check. The table checks the original order."
    tiebreak = event.get("tiebreak")
    if tiebreak:
        yield (f"{len(tiebreak['rows'])} orders were tied on the projected shapes; on the {event['pulls']} recorded "
               "pulls (recorded_tiebreak) " + ("a challenger won." if tiebreak["changed"] else "the pick stayed."))
        for r in tiebreak["rows"][1:]:
            yield (", ".join(r["priority"]) + f": survival cost {r['tiebreak_cost']:+.4f} ± "
                   f"{2 * r['tiebreak_cost_se']:.4f}, net TPS {r['tiebreak_gain']:+.2f} ± {2 * r['tiebreak_gain_se']:.2f}"
                   " against the pick.")
    if event["verification"]:
        yield f"Confirmation used all {event['pulls']} qualifying pulls with {CONFIRM_RUNS} independent trials each."
        for label, row in zip(("Original", "Proposed"), event["verification"]):
            yield (f"{label} took {row['taken']:.1f} damage, spent {row['spend']:.0f} mana, and produced "
                   f"{row['threat']:.1f} TPS, {row['value']:.1f} net TPS and {row['dps']:.1f} DPS. "
                   + ", ".join(row["priority"]) + (". Reserve Holy Shield mana." if row["reserve"] else "."))
    yield "Priority with Seal of Fury prepaid"
    yield ", ".join(c["priority"]) + (". Reserve Holy Shield mana." if c["reserve"] else ".")
    yield ""
    yield "| Omitted | Total taken | Seconds | TPS | Net TPS | DPS | Mana spent |"
    yield "|---|---:|---:|---:|---:|---:|---:|"
    for name, r in [("Original", event["original"]), ("None", c), *event["without"].items()]:
        label = "Both Judgements" if name == ps.JUDGE else name
        yield (f"| {label} | {r['taken']:.1f} | {r['seconds']:.2f} | {r['threat']:.1f} | "
               f"{r['value']:.1f} | {r['dps']:.1f} | {r['spend']:.0f} |")
    yield "Removal check failed for " + ", ".join(event["faults"]) if event["faults"] else "Removal check passed."
    yield from check_lines(event)
    yield ""


def band_lines(band):
    """A cumulative band's event simulator lines for rotation_cumulative.report: its comparison and its checks."""
    out = list(lines(band["event"])) if band.get("event") else []
    if band.get("checks"):
        out += [*check_lines(band["checks"]), ""]
    return out


def check_lines(checks):
    """Report lines for the Hammer of Wrath, Exorcism, Holy Wrath, Hammer of Justice, aura and Turn Undead checks of a band (an
    event or a boss band's checks)."""
    hammer = checks.get("hammer")
    if hammer:
        a, b = hammer["without"], hammer["added"]
        change = b["taken"] / a["taken"] - 1 if a["taken"] else 0.0
        verdict = ("It stays out of this order: it raises damage taken past the survival tolerance or its net "
                   "threat gain is within two standard errors of zero." if hammer["rejected"]
                   else "It stays last in this order.")
        yield ""
        yield (f"Hammer of Wrath last in the order, {hammer['pulls']} pulls with {hammer['runs']} paired trials "
               f"each: {b['taken']:.1f} damage taken against {a['taken']:.1f} without it ({change:+.1%}), "
               f"{b['seconds']:.2f} s against {a['seconds']:.2f} s, {b['value']:.1f} against {a['value']:.1f} "
               f"net TPS (paired change {hammer.get('gain', b['value'] - a['value']):+.1f} +/- "
               f"{hammer.get('gain_se', 0.0):.1f}), {b['spend']:.0f} against {a['spend']:.0f} mana. {verdict}")
    exorcism = checks.get("exorcism")
    if exorcism:
        labels = ("Without Exorcism", "Exorcism early", "Exorcism last")
        yield (f"Exorcism against Undead and Demon enemies, {exorcism['pulls']} pulls with {exorcism['runs']} trials "
               f"each: " + ("left out." if exorcism["place"] is None else f"{exorcism['place']}."))
        for label, r in zip(labels, exorcism["rows"]):
            yield (f"{label} took {r['taken']:.1f} damage, spent {r['spend']:.0f} mana, and produced "
                   f"{r['threat']:.1f} TPS, {r['value']:.1f} net TPS and {r['dps']:.1f} DPS.")
    wrath = checks.get("holy_wrath")
    if wrath:
        labels = ("Without Holy Wrath", "Holy Wrath first", "Holy Wrath early", "Holy Wrath last")
        yield (f"Holy Wrath against Undead and Demon enemies, {wrath['pulls']} pulls with {wrath['runs']} trials "
               f"each: " + ("left out." if wrath["place"] is None else f"{wrath['place']}."))
        for label, r in zip(labels, wrath["rows"]):
            low = ("" if r.get("lowest") is None else f", lowest health {r['lowest']:.1%}") + (
                "" if r.get("survival") is None else f", survival cost {r['survival']:.3f} of the healer's mana")
            yield (f"{label} took {r['taken']:.1f} damage{low}, spent {r['spend']:.0f} mana, and produced "
                   f"{r['threat']:.1f} TPS, {r['value']:.1f} net TPS and {r['dps']:.1f} DPS.")
    justice = checks.get("justice")
    if justice:
        labels = ("Without Hammer of Justice", "Hammer of Justice first", "Hammer of Justice early",
                  "Hammer of Justice last", f"Hammer of Justice under {LOW_HEALTH:.0%} health")
        yield (f"Hammer of Justice on your target, {justice['pulls']} pulls with {justice['runs']} trials each: "
               + ("left out." if justice["place"] is None else f"{justice['place']}."))
        for label, r in zip(labels, justice["rows"]):
            low = ("" if r.get("lowest") is None else f", lowest health {r['lowest']:.1%}") + (
                "" if r.get("survival") is None else f", survival cost {r['survival']:.3f} of the healer's mana")
            yield (f"{label} took {r['taken']:.1f} damage{low}, spent {r['spend']:.0f} mana, and produced "
                   f"{r['threat']:.1f} TPS, {r['value']:.1f} net TPS and {r['dps']:.1f} DPS.")
    aura = checks.get("aura")
    if aura:
        yield (f"Aura, {aura['pulls']} pulls with {aura['runs']} paired trials each, Devotion Aura adding "
               f"{aura['armor']} armor: {aura['pick']}.")
        for label, r in zip((RETRIBUTION, DEVOTION), aura["rows"]):
            low = ("" if r.get("lowest") is None else f", lowest health {r['lowest']:.1%}") + (
                "" if r.get("survival") is None else f", survival cost {r['survival']:.3f} of the healer's mana")
            yield (f"{label} took {r['taken']:.1f} damage{low}, spent {r['spend']:.0f} mana, and produced "
                   f"{r['threat']:.1f} TPS, {r['value']:.1f} net TPS and {r['dps']:.1f} DPS.")
    turn = checks.get("turn")
    if turn:
        labels = ("Without Turn Undead", "Turn Undead first", "Turn Undead last",
                  f"Turn Undead under {LOW_HEALTH:.0%} health")
        yield (f"Turn Undead on another Undead enemy, {turn['pulls']} pulls with {turn['runs']} trials each: "
               + ("left out." if turn["place"] is None else f"{turn['place']}."))
        for label, r in zip(labels, turn["rows"]):
            low = ("" if r.get("lowest") is None else f", lowest health {r['lowest']:.1%}") + (
                "" if r.get("survival") is None else f", survival cost {r['survival']:.3f} of the healer's mana")
            yield (f"{label} took {r['taken']:.1f} damage{low}, spent {r['spend']:.0f} mana, and produced "
                   f"{r['threat']:.1f} TPS, {r['value']:.1f} net TPS and {r['dps']:.1f} DPS.")
