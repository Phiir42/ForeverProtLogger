"""Check live pack priorities and sample gear blocks on the same historical enemies."""

import math
import re
from dataclasses import replace
from functools import lru_cache

from pipeline import enemy_lifetimes
from pipeline import healer_observations
from pipeline.kit_spells import (  # noqa: F401  (le.exorcism_spell etc. stay readable here)
    exorcism_rule, exorcism_spell, holy_wrath_rule, holy_wrath_spell, justice_rule, justice_spell, turn_spell,
)
from pipeline import pull_replay as replay
from pipeline import rotation_cumulative as history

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
    """Keep the proposed opener. Test shield timing, the mana reserve, each optional ability and, where the order
    opens with Seal of the Crusader, the order without it."""
    yield order, reserve
    if ps.CRUSADER in order:
        # The boss order's opener. On Maraudon snapshot 216 (98 boss pulls) it adds 3% threat per second for 195
        # mana a pull, tied net of mana (docs/parser-validation.md).
        yield tuple(s for s in order if s != ps.CRUSADER), reserve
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
# A run in which you die stops there, so the healer's mana and the group's damage after it are never counted, and its
# cost could fall below a run that survives a long pull (on Lethtendris a resistance aura that kept you alive scored
# worse). Survival comes first, so a death also costs DEATH_COST healer pools: a judgement set so that every run that
# died costs more than the costliest run that survived. On 800 runs of 21 projected bosses at level 52 (snapshot 268)
# runs that died cost 1.5 to 2.8 without it and surviving runs at most 3.3 (archive validation/2026-12-16.md,
# "Boss-specific auras and stuns").
DEATH_COST = 2.0


def group_swing_rate(enc):
    """The group's damage per second at risk (an enemy's swing per second before armor, scaled to the logs by
    GROUP_SCALE), which times Result.at_risk gives the damage the rest of the group takes."""
    return (sum(m.swing / m.speed * m.swing_uptime for m in enc.mobs) / len(enc.mobs)
            * next(scale for most, scale in GROUP_SCALE if len(enc.mobs) <= most))


def lowest_share(result, hp):
    """Your lowest health as a share of your maximum at that moment: the simulator's own share when it has one (a
    recorded pull's maximum changes with buffs, hp_changes), else the lowest health over `hp`."""
    share = getattr(result, "lowest_share", None)
    if share is not None:
        return share
    return max(0.0, result.health_min) / hp


def survival_costs(results, enc, hp):
    """Each run's survival cost in the healer's mana pool (the formula above, plus DEATH_COST for a run in which you
    died), or None without the healer or a tracked health."""
    if enc.healer is None or not results or results[0].health_min is None:
        return None
    per_s = group_swing_rate(enc)
    return [r.healing.get("healer_mana", 0.0) + LOWEST_RATE * (1 - lowest_share(r, hp))
            + TAKEN_RATE * r.at_risk * per_s / hp + DEATH_COST * (r.died_at is not None) for r in results]


def survival(r):
    """A row's survival cost, or its damage taken for a row without the healer."""
    return r["survival"] if r.get("survival") is not None else r["taken"]


def survival_difference_se(row, best):
    """The same random streams remove shared variation in a paired comparison, pull by pull."""
    if not row.get("paired_costs") or not best.get("paired_costs"):
        return math.hypot(row["survival_se"], best["survival_se"])
    variance = weight = 0.
    for (w, values), (_, baseline) in zip(row["paired_costs"], best["paired_costs"], strict=True):
        delta = [a - b for a, b in zip(values, baseline, strict=True)]
        variance += (w * ps.run_stats(delta)["se"]) ** 2
        weight += w
    return math.sqrt(variance) / weight


def safe_rows(rows):
    """Rows tied for the best survival: within two standard errors or TAKEN_TOLERANCE of the least survival cost.
    Rows without the healer keep the earlier rule (lowest health within two standard errors, then damage taken
    within TAKEN_TOLERANCE). The input order is kept."""
    if all(r.get("survival") is not None for r in rows):
        best = min(rows, key=survival)
        return [r for r in rows
                if r["survival"] <= best["survival"] + max(
                    2 * survival_difference_se(r, best),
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
    best net threat. Empty when the incumbent stays on a survival-only reversal (survival_only_reversal)."""
    safe = safe_rows(rows)
    top = max(r["value"] for r in safe)
    if survival_only_reversal(rows, safe, top):
        return []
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


def survival_only_reversal(rows, safe, top):
    """True when the incumbent (rows[0]) is outside the safe rows by less than TOLERANCE of survival cost and its net
    threat is tied with the best safe row's: a reversal on survival alone must also clear the measured replay
    error, so the incumbent stays. An incumbent that is also more than TOLERANCE behind on net threat is replaced."""
    incumbent = rows[0]
    least = min(survival(r) for r in safe)
    return (incumbent not in safe and survival(incumbent) <= least * (1 + TOLERANCE)
            and (incumbent.get("survival") is not None or incumbent in survivors(rows))
            and incumbent["value"] >= top - abs(top) * TOLERANCE)


def select(rows):
    """The incumbent is first and wins unresolved ties. Price remaining mana as in rotation_cumulative."""
    incumbent = rows[0]
    safe = safe_rows(rows)
    top = max(r["value"] for r in safe)
    if survival_only_reversal(rows, safe, top):
        return incumbent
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


def measure(cases, key, mana_value, runs, seed, below=None, *, policy=None, paired=False):
    """The weighted means of one (order, reserve) over the cases, runs trials each from seed: damage taken, seconds,
    threat and its value net of mana, damage per second, lowest health and, when every case has a modeled healer, the
    survival cost in the healer's mana with its standard error."""
    order, reserve = key
    spells = cases[0][1][0].spells
    policy = policy or replay.policy_for(order, reserve, spells)
    policy.below = below or {}
    damage = seconds = threat = spend = dealt = deaths = n = 0.
    low = low_var = 0.
    tracked = True
    scored = all(enc.healer is not None for _, (_, enc, _) in cases)
    cost = cost_var = mana_total = group = 0.
    samples = []
    for i, (weight, (sheet, enc, start)) in enumerate(cases):
        results = ps.simulate(sheet, enc, start, policy, runs=runs, seed=seed+i*runs)
        if scored and results[0].health_min is not None:
            per_s = group_swing_rate(enc)
            values = survival_costs(results, enc, sheet.char["HP"])
            if paired:
                samples.append((weight, values))
            c = ps.run_stats(values)
            cost += weight * c["mean"]
            cost_var += (weight * c["se"]) ** 2
            mana_total += weight * sum(r.healing.get("healer_mana", 0.0) for r in results) / len(results)
            group += weight * sum(r.at_risk * per_s for r in results) / len(results)
        for r in results:
            elapsed = enemy_lifetimes.comparison_seconds(r, enc)
            deaths += weight * (r.died_at is not None)
            damage += weight * (r.taken["melee"] + r.taken["other"])
            seconds += weight * elapsed
            threat += weight * r.threat
            spend += weight * (start.mana - r.mana_end)
            dealt += weight * sum(r.damage_by_source.values())
            n += weight
        if results[0].health_min is None:
            tracked = False
            continue
        # Lowest health as a share of maximum, a pull's mean over its runs weighted as the pull.
        h = ps.run_stats([max(0.0, r.health_min) / sheet.char["HP"] for r in results])
        low += weight * h["mean"]
        low_var += (weight * h["se"]) ** 2
    if seconds <= 0:
        raise ValueError("No elapsed combat time for priority comparison")
    weights = sum(w for w, _ in cases)
    scored = scored and tracked
    return dict(priority=order, reserve=reserve, taken=damage/n, seconds=seconds/n, threat=threat/seconds,
                died=deaths/n,
                **({"paired_costs": samples} if paired and scored else {}),
                value=(threat - mana_value * spend)/seconds, spend=spend/n, dps=dealt/seconds,
                lowest=low / weights if tracked else None, lowest_se=low_var ** 0.5 / weights if tracked else None,
                survival=cost / weights if scored else None, survival_se=cost_var ** 0.5 / weights if scored else None,
                healer_mana=mana_total / weights if scored else None, group_taken=group / weights if scored else None)


def compare(cases, choice, mana_value, confirm, runs=TRIALS, recorded=None):
    """Choose the band's order: the best variant of the current choice in both of two independent batches, else the
    current choice. Orders tied in both batches are replayed on the recorded pulls (recorded_tiebreak) when given.
    The pick is then checked by removing each spell in turn and confirmed with confirm runs. A choice marked held
    (the whole-run pick, run_orders) is kept: it is measured and its removals are reported, but no variant played
    one pull at a time replaces it, and the faults the removals find are reported as single_pull_faults."""
    spells = cases[0][1][0].spells

    @lru_cache(maxsize=None)
    def score(order, reserve, batch):
        return measure(cases, (order, reserve), mana_value, runs, batch*len(cases)*runs)

    initial = tuple(choice["priority"]), choice["reserve"]
    if choice.get("held"):
        return held_result(cases, initial, mana_value, runs)
    options = variants(*initial, spells)
    if choice.get("justice_place"):
        options = ((with_justice(o, choice["justice_place"]), keep) for o, keep in options)
    candidates = list(dict.fromkeys(options))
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


def held_result(cases, key, mana_value, runs):
    """compare()'s result for a held order: both trial batches pooled, each removal measured, no faults."""
    order, reserve = key

    def pooled_key(k):
        return pooled([measure(cases, k, mana_value, runs, batch * len(cases) * runs) for batch in range(2)])
    best = pooled_key(key)
    without = {}
    for name in order:
        if name == ps.SWIFT:
            continue
        remaining = tuple(s for s in order if s != name and not (name == ps.JUDGE and s == ps.SWIFT))
        without[name] = pooled_key((remaining, reserve and ps.GROUND in remaining and ps.SHIELD in remaining))
    single = [name for name in (ps.STRIKE, ps.GROUND) if name in without and select([best, without[name]]) is not best]
    return dict(choice=best, without=without, faults=[], single_pull_faults=single, original=best, agree=True,
                verification=None, tiebreak=None, rejected=False, runs=2 * runs, candidates=1, held=True)


# Speed, Sustain and Survival follow the owner's objectives of 16 December. Sustain must keep
# at least 90% of Speed's killing pace, a judgement. All three use RotationAdvice's shield window.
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


def objective_choice(rows, *, fixed=False):
    """{speed, sustain, survival} rows from measured (order, reserve) rows, the band's own order first; see
    SUSTAIN_PACE. Rows within TOLERANCE of the best kill time or mana, or within safe_rows of the least survival
    cost, are tied, and a tie goes to the earliest row, so the band's order keeps a tied objective."""
    plain = [r for r in rows if not r["reserve"]] or rows
    guarded = [r for r in rows if r["reserve"]] or rows
    safe = safe_rows(plain)
    if fixed:
        speed = max(safe, key=lambda r: r["dps"])
        paced = [r for r in safe if r["dps"] >= speed["dps"] * SUSTAIN_PACE]
    else:
        fastest = min(r["seconds"] for r in safe)
        speed = next(r for r in safe if r["seconds"] <= fastest * (1 + TOLERANCE))
        paced = [r for r in safe if r["seconds"] * SUSTAIN_PACE <= speed["seconds"] + 1e-9]
    least = min(r["spend"] for r in paced)
    sustain = next(r for r in paced if r["spend"] <= least + abs(least) * TOLERANCE)
    return dict(speed=speed, sustain=sustain, survival=safe_rows(guarded)[0])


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
# so the opener and Holy Shield stay ahead of it, or last. The variants the
# Exorcism study reported (archive studies/pipeline/exorcism_comparison.py).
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
# objective switch thresholds"): the addon can already show a change at this line. RotationAdvice.lua's LOW_HEALTH
# (tests/test_lua_constants.py).
LOW_HEALTH = 0.50
# Sustain below this share of your threat makes the addon's group mode "Save mana": RotationAdvice.lua's SAVE_SHARE.
SAVE_SHARE = 0.80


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


def stunning_cases(full, spell):
    return [(w, (replace(sheet, spells={**sheet.spells, ps.JUSTICE: spell}), enc, start))
            for w, (sheet, enc, start) in full]


def justice_check(full, key, mana_value, seed, spell):
    """Hammer of Justice's place in the order, on every qualifying pull. A stun delays the target's swings, spell
    hits and heals by its length (pull_sim). The rule is exorcism_check's: it goes in only when the order without
    it takes more damage than TOLERANCE past the least, or when it adds more than TOLERANCE of net threat."""
    order, reserve = key
    order = tuple(n for n in order if n != ps.JUSTICE)
    stunning = stunning_cases(full, spell)
    rows = [measure(stunning, (order, reserve), mana_value, HAMMER_RUNS, seed)]
    for place in JUSTICE_PLACES:
        below = {ps.JUSTICE: LOW_HEALTH} if place == "low" else None
        rows.append(measure(stunning, (with_justice(order, place), reserve), mana_value, HAMMER_RUNS, seed, below))
    best = exorcism_choice(rows)
    place = None if best is None else JUSTICE_PLACES[rows.index(best) - 1]
    return dict(rows=rows, place=place, pulls=len(full), runs=HAMMER_RUNS)


# Where Holy Wrath can go: ahead of everything, Hammer of Justice's early place, or last. Undead and Demon targets only.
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


def healed(case):
    """A dynamic_case with the group healer, so the run tracks your health (pull_sim.Healer)."""
    sheet, enc, start = case
    return sheet, replace(enc, healer=healer_observations.GROUP_HEALER, top_threat_share=TOP_THREAT_SHARE), start


def finite_setup(ch, weighted, band):
    """Calibrate the sheet against complete rosters with reproducible deaths."""
    level = ch.char["LEVEL"]
    summary = enemy_lifetimes.summary_for(weighted, level, band)
    if not summary or any("sides" not in e for s in summary["shapes"] for e in s["roster"]):
        return None
    fight = dict(ch.fight, **summary["fight"])
    fight.update(MOB_ARMOR=rt.af.mob_armor(fight["MOB_LVL"]), N_MOBS=summary["mobs"],
                 BEHIND=ch.model.SCENARIOS[1][1]["BEHIND"] if band == "1 attacker" else ch.model.FIGHT["BEHIND"])
    base = enemy_lifetimes.calibrated(replay.event_setup(ch, fight), summary)
    return summary, fight, base


def qualifying_cases(weighted, band, summary, fight, base):
    """Keep the recorded party damage and the level weight of every complete pull within LEVEL_GAP levels of the
    nearest (rotation_cumulative.near_levels): each case plays its own enemies, so a far lower one only dilutes
    the band, as in rotation_cumulative.summarize."""
    # Use the same pool as enemy_health.summary_for. A partial high-level pull cannot set the cutoff.
    pulls = history.near_levels([(w, p) for w, p in weighted if history.band_of(p) == band
                                 and enemy_lifetimes.complete(p) and enemy_lifetimes.reproducible(p)])
    return [(weight, healed(enemy_lifetimes.dynamic_case(base, fight, history.pull_shape(
            dict(pull, roster=pull["enemies"]), summary["start"]))))
            for weight, pull in pulls]


BOSS_BAND = "Single boss"


def installed_orders(path):
    """{band: (order, reserve)} of the pack and boss bands in a RotationData.lua the PC built before, or {} without
    one."""
    from pathlib import Path

    from pipeline import lua_data
    try:
        data = lua_data.read_table(Path(path), "FPLRotationData")
    except (OSError, ValueError):
        return {}
    profiles = data.get("profiles") if isinstance(data, dict) else None
    out = {}
    for profile in profiles if isinstance(profiles, list) else ():
        if not isinstance(profile, dict) or profile.get("label") not in history.BANDS:
            continue
        if isinstance(profile.get("priority"), list):
            reserve = profile.get("reserve_shield", profile.get("reserve"))
            out[profile["label"]] = (tuple(profile["priority"]), bool(reserve))
    return out


def incumbent(choice, installed, spells):
    """The order the comparison starts from and keeps unless a challenger wins both trial batches and the
    confirmation: the installed order where it is still a valid candidate (stability of the advice; the PC
    rebuilds the tables at every save), otherwise the full event search's choice. The installed order loses the
    abilities that rotation_report adds after the choice (Hammer of Wrath, Hammer of Justice)."""
    if not installed or choice.get("crusader"):
        return choice
    order = tuple(n for n in installed[0] if n not in (ps.HAMMER, ps.JUSTICE))
    if not order or not set(order) <= spells.keys() or (ps.SHIELD in spells and ps.SHIELD not in order):
        return choice
    return dict(choice, priority=list(order), reserve=installed[1] and ps.GROUND in order and ps.SHIELD in order,
                installed=True)


def checked_order(cases, start, mana_value, qualifying, justice):
    """Test the priority with the stun that will actually precede its spells."""
    def run(sample, initial, recorded):
        def confirm(first, selected):
            return [measure(recorded(), key, mana_value, CONFIRM_RUNS, 2*len(sample)*TRIALS)
                    for key in (first, selected)]

        return compare(sample, initial, mana_value, confirm, recorded=recorded)

    checked = run(cases, start, qualifying)
    if not justice or checked["faults"]:
        return checked
    picked = checked["choice"]
    seed = (2*len(cases)*TRIALS + CONFIRM_RUNS) * 3000
    test = justice_check(qualifying(), (tuple(picked["priority"]), picked["reserve"]), mana_value, seed, justice)
    place = test["place"]
    if place in ("first", "early", "last"):
        initial = dict(start, priority=with_justice(tuple(start["priority"]), place), justice_place=place)
        full = stunning_cases(qualifying(), justice)
        revised = run(stunning_cases(cases, justice), initial, lambda: full)
        # Recheck the stun position if it changed which spells or reserve won.
        chosen = revised["choice"]
        order = tuple(n for n in chosen["priority"] if n != ps.JUSTICE)
        retest = test
        if (order, chosen["reserve"]) != (tuple(picked["priority"]), picked["reserve"]):
            retest = justice_check(qualifying(), (order, chosen["reserve"]), mana_value, seed, justice)
        if not revised["faults"] and retest["place"] == place:
            checked, test = revised, retest
    checked["justice"] = test
    return checked


def held_start(start, pick, spells):
    """The comparison's start with the whole-run pick held (compare), or start when the pick does not fit these
    spells. As incumbent(), the order loses Hammer of Wrath and Hammer of Justice, which the utility checks place."""
    order = tuple(n for n in pick[0] if n not in (ps.HAMMER, ps.JUSTICE))
    if not order or not set(order) <= spells.keys() or (ps.SHIELD in spells and ps.SHIELD not in order):
        return start
    return dict(start, priority=list(order), reserve=pick[1] and ps.GROUND in order and ps.SHIELD in order,
                installed=True, held=True)


def refine(ch, sessions, cumulative, installed=None, held=None):
    """Only bands with verified multi-session HP and recorded geometry can replace an order: the pack bands and,
    by the owner's decision of 16 December 2026, the boss band. Every pull is played with the group healer: a
    dungeon pull of 2 or more attackers had one in most logs (docs/parser-validation.md). `installed` holds the
    orders of the table built before (installed_orders); each
    band's comparison starts from its installed order, so the shown order changes only when another one wins on
    both trial batches and the confirmation. `held` holds the whole-run picks (carried_runs.whole_run_picks): such a
    band plays its pick, and only the utility checks below run on it."""
    level = ch.char["LEVEL"]
    weighted = history.weigh(sessions, level)
    exorcism = exorcism_spell(ch)
    justice = justice_spell(ch)
    turn = turn_spell(ch)
    holy_wrath = holy_wrath_spell(ch)
    armor = devotion_armor(ch)
    for band, row in cumulative["bands"].items():
        boss = band == BOSS_BAND
        # A pack choice that opens with Crusader stays the full search's; the boss order carries its opener in the
        # priority, which variants() tests.
        if row["faults"] or not (boss or (band in history.PACKS and not row["choice"]["crusader"])):
            continue
        finite = finite_setup(ch, weighted, band)
        if finite is None:
            continue
        summary, fight, base = finite
        cases = [(1., healed(enemy_lifetimes.dynamic_case(base, fight, shape))) for shape in summary["shapes"]]
        if not set(row["choice"]["priority"]) <= base.spells.keys():
            continue

        memo = []

        def qualifying(band=band, summary=summary, base=base, fight=fight, memo=memo):
            # Include every qualifying pull once with its own level weight. A duration
            # sample can overrepresent an atypical starting balance or kill time.
            if not memo:
                memo.append(qualifying_cases(weighted, band, summary, fight, base))
            return memo[0]

        start = incumbent(dict(row["choice"], crusader=False) if boss else row["choice"],
                          (installed or {}).get(band), base.spells)
        if (held or {}).get(band):
            start = held_start(start, held[band], base.spells)
        checked = checked_order(cases, start, cumulative["mana_value"], qualifying, justice)
        if not checked["faults"] and ps.JUSTICE in checked["choice"]["priority"]:
            # The other utility checks play this same order, including the stun.
            memo[0] = stunning_cases(qualifying(), justice)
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
            c, place = checked["choice"], (checked.get("exorcism") or {}).get("place")
            # Bosses get it without the stun: they resisted Hammer of Justice (9 immune of 225 casts, mostly bosses).
            checked["holy_wrath"] = holy_wrath_check(
                qualifying(), (tuple(c["priority"]), c["reserve"]), cumulative["mana_value"],
                (2*len(cases)*TRIALS + CONFIRM_RUNS) * 6000, holy_wrath_spell(ch, stun=band != BOSS_BAND),
                (exorcism, place) if place else None)
        if not checked["faults"]:
            late_checks(checked, qualifying, cumulative["mana_value"], (2*len(cases)*TRIALS + CONFIRM_RUNS),
                        base.spells, turn, armor and (armor, worn_devotion(ch, base)))
        row["event"] = checked
    checks = {band: (row.get("event") or {}).get("prepull")
              for band, row in cumulative["bands"].items() if band in history.PACKS}
    cumulative["prepull"] = prepull_pick(list(checks.values()))
    cumulative["prepull_bands"] = {band: pick["pick"] for band, check in checks.items()
                                   if (pick := prepull_pick([check]))}


def late_checks(checked, qualifying, mana_value, stride, spells, turn, aura):
    """The checks refine runs last on a band's checked order: Devotion against Retribution (aura holds the armor
    Devotion adds and the armor of a worn Devotion, worn_devotion), Turn Undead and the seal set before the pull."""
    c = checked["choice"]
    key = (tuple(c["priority"]), c["reserve"])
    if aura and aura[1] is not None:
        checked["aura"] = aura_check(qualifying(), key, mana_value, stride * 5000, *aura)
    if turn is not None:
        checked["turn"] = turn_check(qualifying(), key, mana_value, stride * 4000, turn)
    if ps.CRUSADER in spells:
        checked["prepull"] = prepull_check(qualifying(), key, mana_value, stride * 7000)


def prepull_check(full, key, mana_value, seed):
    """Seal of the Crusader sealed before the pull in place of Seal of Fury, with the same order, on every
    qualifying pull: the first Judgement then puts Crusader's debuff on the target and the order seals Fury again in
    combat. A seal set before the pull costs no global cooldown in combat, unlike the in-combat opener the order
    search tries. Each seal plays HAMMER_BLOCKS seed blocks of HAMMER_RUNS; per block, `gains` holds the weighted
    mean change in threat per pull net of mana (mana_value threat per point) and `costs` the change in survival
    cost (damage taken without the healer). prepull_pick pools the blocks of several bands, because the addon
    picks the seal before it knows how many enemies will join; the boss band's check decides the boss opener alone."""
    crusader = [(w, (sheet, enc, replace(start, seal=ps.CRUSADER) if start.seal == ps.FURY else start))
                for w, (sheet, enc, start) in full]
    stride = max(1, len(full)) * HAMMER_RUNS
    pairs, gains, costs = [], [], []
    for k in range(HAMMER_BLOCKS):
        a, b = (measure(cases, key, mana_value, HAMMER_RUNS, seed + k * stride) for cases in (full, crusader))
        pairs.append((a, b))
        gains.append(b["threat"] * b["seconds"] - a["threat"] * a["seconds"] - mana_value * (b["spend"] - a["spend"]))
        costs.append(survival(b) - survival(a))
    return dict(fury=pooled([a for a, _ in pairs]), crusader=pooled([b for _, b in pairs]), gains=gains,
                costs=costs, weight=sum(w for w, _ in full), pulls=len(full), runs=HAMMER_RUNS * HAMMER_BLOCKS)


def prepull_pick(checks):
    """Seal of the Crusader before a trash pull when, pooled over the bands of `checks` (prepull_check results)
    by their pull weights, it raises threat net of mana by more than two standard errors of the seed blocks and
    does not raise the survival cost by more than two. Otherwise Seal of Fury, the order search's opener."""
    checks = [c for c in checks if c and c["weight"] > 0]
    if not checks:
        return None
    total = sum(c["weight"] for c in checks)

    def blocks(field):
        values = [sum(c["weight"] * c[field][k] for c in checks) / total for k in range(len(checks[0][field]))]
        mean = sum(values) / len(values)
        se = (sum((v - mean) ** 2 for v in values) / (len(values) - 1) / len(values)) ** 0.5 if len(values) > 1 else 0.
        return mean, se

    gain, gain_se = blocks("gains")
    cost, cost_se = blocks("costs")
    pick = ps.CRUSADER if 0 < gain and 2 * gain_se < gain and cost <= 2 * cost_se else ps.FURY
    return dict(pick=pick, gain=gain, gain_se=gain_se, cost=cost, cost_se=cost_se,
                pulls=sum(c["pulls"] for c in checks))


def historical_cases(ch, name, summary):
    """Without reproducible kills, use recorded durations, pack sizes, mana and swing geometry."""
    fight = dict(ch.fight, **summary["fight"])
    fight.update(MOB_ARMOR=rt.af.mob_armor(fight["MOB_LVL"]), N_MOBS=summary["mobs"])
    base = replay.event_setup(ch, fight)
    cases = []
    for shape in summary["shapes"]:
        sheet, enc, start = replay.described_pull(base, dict(fight, BEHIND=shape["behind"]),
                                                 shape["mobs"], shape["seconds"], shape["start"])
        if name == BOSS_BAND:
            enc = replace(enc, mobs=(replace(enc.mobs[0], boss=True), *enc.mobs[1:]))
        cases.append((1., healed((sheet, enc, start))))
    return cases


def rotation_orders(ch, sessions, installed=None, held=None):
    """Search all orders, then check the incumbent and close variants on independent trials and recorded pulls."""
    def setup(weighted, name, summary):
        finite = finite_setup(ch, weighted, name)
        if finite:
            summary, fight, base = finite
            cases = [(1., healed(enemy_lifetimes.dynamic_case(base, fight, s))) for s in summary["shapes"]]
        else:
            cases = historical_cases(ch, name, summary)

        def score(order, reserve):
            # Separate paired streams from the two refinement batches and their confirmations.
            return measure(cases, (order, reserve), 0., TRIALS, 10_000_000)

        return cases[0][1][0].spells, score, summary

    cumulative = history.build(sessions, ch.char["LEVEL"], setup, select)
    refine(ch, sessions, cumulative, installed, held)
    return cumulative


def orders(ch, sessions, cumulative=None):
    level = ch.char["LEVEL"]
    weighted = history.weigh(sessions, level)
    summaries = history.summarize(weighted, level)
    bands = dict((cumulative or rotation_orders(ch, sessions))["bands"])
    for name, row in bands.items():
        if row.get("event") and not row["event"]["faults"]:
            summaries[name] = enemy_lifetimes.summary_for(weighted, level, name)
            bands[name] = dict(row, choice=choice(row))
    return summaries, bands


def choice(row):
    event = row.get("event")
    if event and not event["faults"]:
        # The gear and seal calculations build their own spell sets. band_order inserts the checked stun.
        result = dict(event["choice"], crusader=False)
        if ps.JUSTICE in result.get("priority", ()):
            result["priority"] = tuple(n for n in result["priority"] if n != ps.JUSTICE)
        return result
    return row["choice"]
