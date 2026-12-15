"""Single-target seal comparisons with independent estimates for the two Wisdom effects."""
from dataclasses import replace
from collections import Counter
from copy import copy
from itertools import product
from math import floor, inf
import procs

from rotation_search import (Action, CRUSADER, EPSILON, FURY, GROUND, JUDGEMENTS,
                             WISDOM, _Fight, _fits, _priority_wakeup)

JOW = "Judgement of Wisdom"
ORDER = (CRUSADER, WISDOM, *JUDGEMENTS, FURY, "Holy Shield", "Holy Strike", GROUND)
SECONDS = (5, 10, 15, 20, 25, 30, 40, 50, 60, 90)
BANDS = (25, 50, 75, 100)
LIVE_BANDS = tuple(range(10, 101, 10))
LIVE_SECONDS = tuple(range(5, 71, 5))
LIVE_MANA_MARGIN = .01  # Fraction of maximum mana the alternative must retain above Fury.


def exposure(trace, name, player):
    """Seconds active on the player or the sole enemy. Ignore another Paladin's judgement."""
    target = player if name == WISDOM else next(iter(trace["targets"]))

    def ours(event):
        return event["name"] == name and event.get("source") == player and event.get("target") == target

    carry = next((e for e in trace["carry_in"]["auras"] if ours(e)), None)
    duration = 30 if name == WISDOM else 40
    end = 0
    if carry:
        end = carry.get("remaining")
        if end is None:
            end = max(0, duration + carry["t"])
    start = total = 0
    for event in trace["aura_events"]:
        if not ours(event):
            continue
        t = event["t"]
        total += max(0, min(t, end) - start)
        start = t
        end = t if event["event"] == "removed" else t + duration
    return total + max(0, min(end, trace["length"]) - start)


def estimate(traces, player, spells):
    """Seal of Wisdom and Judgement of Wisdom returns measured on single-target pulls: pulls and seconds each was up,
    returns counted and mana per second."""
    samples = {}
    for name, field in ((WISDOM, "melee_mana"), (JOW, "judgement_mana")):
        count = pulls = 0
        seconds = 0
        for tr in traces:
            if len(tr["targets"]) != 1:
                continue
            active = exposure(tr, name, player)
            if active > 0:
                seconds += active
                pulls += 1
                count += sum(e["source"] == player and e["name"] == name and
                             e["amount"] + e.get("overflow", 0) > 0 for e in tr["mana_changes"])
        value = spells.get(WISDOM, {}).get(field)
        rate = value * count / seconds if value and count and seconds else 0
        samples[name] = dict(pulls=pulls, count=count, seconds=seconds, rate=rate)
    return samples


def wisdom_action(spell):
    if not spell.get("melee_mana") or not spell.get("judgement_mana") or spell.get("mana_cost") is None:
        return None
    return Action(spell["mana_cost"], gcd=spell.get("gcd") or 1.5, seal=WISDOM)


def with_wisdom(ch, rules, evidence, flat=False):
    """rules with the Seal of Wisdom action and the Wisdom proc model fitted to your logs (procs.fit per trigger), or
    rules unchanged when the spellbook has no usable Wisdom. flat=True fits one rate per trigger without the weapon
    speed."""
    spell = ch.spells[WISDOM]
    action = wisdom_action(spell)
    if not action:
        return rules
    weapon = ch.weapon
    # A sheet swing interval can include haste, which already affects opportunity frequency.
    speed = (weapon.get("weapon") or {}).get("speed") or None
    # Aura IDs differ from the spell IDs of the mana returns.
    rank = spell["spell_id"]
    judged_rank = {20166: 20186, 20356: 20354, 20357: 20355}.get(rank, "unknown")
    def rates(effect, triggers, aura):
        return {key: procs.fit(ch.proc_rows, effect, key, aura, weapon.get("item_id"), speed, flat)[0]
                for key in sorted(triggers)}
    model = procs.Wisdom(rates("Seal", procs.SEAL.triggers, rank),
                         rates("Judgement", procs.JUDGED.triggers, judged_rank),
                         spell["melee_mana"], spell["judgement_mana"], evidence["swings"],
                         evidence["extra_swings"], evidence["landing"], evidence["judge_landing"],
                         fury_returns=procs.multiplicity(ch.proc_rows, "Judgement", "Judgement of Fury"))
    # The flat proc comparison reuses the projected, haste-adjusted action.
    action = rules.actions.get(WISDOM) or action
    return replace(rules, actions={**rules.actions, WISDOM: action}, wisdom=model)


def projected(ch, fight, haste):
    import rotation_theory as rt
    return rt.rules_for(ch, ch.formula_data(fight), fight, haste=haste)


def _priority(plan, state, seal, used, judged, left):
    """Use the active seal for spell eligibility and the cast history for once-per-fight choices."""
    late = plan == "Late" and seal == FURY and state.mana <= .30 * state.mana_cap + EPSILON and left >= 15 - EPSILON
    if not used and plan == "Crusader":
        yield CRUSADER
    elif not used and (plan in ("Wisdom", "Hold") or late):
        yield WISDOM
    elif seal is None:
        yield FURY

    if seal == FURY or (seal in (WISDOM, CRUSADER) and not judged):
        yield from JUDGEMENTS
    elif seal in (WISDOM, CRUSADER) and judged:
        if plan not in ("Hold", "Late") or state.mana >= .5 * state.mana_cap - EPSILON or left <= 5 + EPSILON:
            yield FURY
    if state.charges <= EPSILON or state.shield_end <= state.time + EPSILON:
        yield "Holy Shield"
    yield "Holy Strike"
    if not state.ticks:
        yield GROUND


def simulate(rules, seconds, percent, plan, fury_up=False, *, precast=False):
    """Try one Crusader or Wisdom judgement and allow repeated Fury judgements."""
    return _attempt(rules, seconds, percent, plan, fury_up, precast=precast)[0]


def _attempt(rules, seconds, percent, plan, fury_up=False, *, precast=False):
    """Return the legal sequence and any reason it cannot represent the named plan."""
    swing = rules.melee_swing_seconds
    hits = [i * swing for i in range(1, int(seconds / swing) + 1)] if swing else []
    mana = rules.max_mana * percent / 100
    initial = FURY if fury_up else None
    remaining = None
    delay = 0
    if precast:
        initial = CRUSADER if plan == "Crusader" else FURY
        action = rules.actions[initial]
        mana -= action.cost
        lead = action.gcd_seconds(rules.gcd)
        if action.cost:
            delay = max(0, 5-lead)
        duration = rules.crusader_seal_duration if initial == CRUSADER else rules.fury_duration
        remaining = duration - lead
    fight = _Fight(rules, seconds, initial_spirit_delay=delay, initial_seal=initial,
                   initial_seal_remaining=remaining, crusader_refresh_times=hits)
    state = fight.start(mana)
    names = [n for n in ORDER if n in rules.actions and rules.actions[n].searchable]
    timers = tuple((fight.index[n], rules.actions[n].gcd) for n in names)
    events = list(fight.event_times)
    events.extend(start for n in names for start, _ in rules.actions[n].legal_windows)
    if plan in ("Hold", "Late"):
        events.append(seconds - 5)
    events.sort()
    # A debuff's remaining time cannot tell us whether we already judged this seal.
    used = initial == CRUSADER
    judged = False
    while True:
        time = state.time
        cast_now = set()
        while state.pending is None:
            seal = fight.active_seal(state, time)
            for name in _priority(plan, state, seal, used, judged, seconds - time):
                action = rules.actions.get(name)
                if (not action or not action.searchable or name in cast_now
                        or not _fits(fight, action, time, (inf, inf)) or not fight.can_cast(state, name)):
                    continue
                state = fight.cast(state, name)
                cast_now.add(name)
                if name in (WISDOM, CRUSADER):
                    used = True
                if name in JUDGEMENTS and fight.active_seal(state, time + action.cast_time) in (WISDOM, CRUSADER):
                    judged = True
                break
            else:
                break
        # Poll continuous mana changes every half second, even after a fractional cooldown.
        poll = (floor(2 * (time + EPSILON)) + 1) / 2
        wake = _priority_wakeup(state, timers, events, 0, poll)
        if wake >= seconds - EPSILON:
            break
        state = fight.advance(state, wake)
    incomplete = None
    if plan != "Fury" and not (used and judged):
        incomplete = "seal not judged" if used else "seal not cast"
    return fight.result(fight.advance(state, seconds)), incomplete


def opener(rules, seconds):
    """Compare full mana before either seal, one GCD before contact, without pre-pull regeneration."""
    if not {FURY, CRUSADER, "Judgement"} <= rules.actions.keys():
        return None
    if max(rules.actions[n].cost for n in (FURY, CRUSADER)) > rules.max_mana:
        return None
    fury = simulate(rules, seconds, 100, "Fury", precast=True)
    crusader, incomplete = _attempt(rules, seconds, 100, "Crusader", precast=True)
    if incomplete or fury.issues or crusader.issues:
        return None
    return dict(seal=CRUSADER if crusader.threat > fury.threat else FURY, seconds=seconds,
                threat_delta=crusader.threat-fury.threat, mana_delta=crusader.mana_remaining-fury.mana_remaining,
                damage_taken_delta=crusader.damage_taken-fury.damage_taken)


def compare(rules, seconds, percent, fury_up=False):
    """Keep all simulated results for diagnostics, even when a plan could not be executed."""
    best, results, _ = _compare(rules, seconds, percent, fury_up)
    return best, results


def _compare(rules, seconds, percent, fury_up=False):
    names = ["Fury"]
    if CRUSADER in rules.actions:
        names.append("Crusader")
    if WISDOM in rules.actions and (rules.wisdom or rules.judged_mana_per_second):
        names.append("Wisdom")
        if rules.wisdom or rules.wisdom_mana_per_second:
            names.extend(("Hold", "Late"))
    results, incomplete = {}, {}
    for name in names:
        results[name], reason = _attempt(rules, seconds, percent, name, fury_up)
        if reason:
            incomplete[name] = reason
    base = results["Fury"]
    eligible = [n for n, r in results.items() if n not in incomplete and not r.issues
                and r.damage_taken <= base.damage_taken + 1e-6
                and r.mana_remaining >= base.mana_remaining - 1e-6]
    best = max(eligible, key=lambda n: results[n].threat)
    return best, results, incomplete


def gear_table(ch, fight, haste, rules):
    """Keep pull duration and starting fraction fixed across item changes."""
    import model_modes as mm
    state = mm.merged(ch.model, ch.data, "buff_independent")[0]
    options = mm.evaluate_gear(ch.model, {**ch.data, "items": ch.records}, state, [],
                               general=False, options_only=True)
    def score(name, variant):
        winner, results, incomplete = _compare(variant, 60, 50)
        r = results["Wisdom"]
        counts = Counter(n for _, n in r.casts)
        return dict(name=name, plan=winner, tps=results[winner].threat / 60, incomplete=incomplete.get("Wisdom"),
                    mana=r.wisdom_mana, kept=r.wisdom_kept, end=r.mana_remaining, wisdom_tps=r.threat / 60,
                    casts=[counts[n] for n in ("Holy Strike", "Consecration")])
    base = score("Equipped", rules)
    rows = []
    for option in options:
        item, old = option["item"], option["old"]
        clone = copy(ch)
        if item.get("equip_loc") in mm.WEAPON_LOCS:
            clone.char = mm.weapon_char(ch.char, old["weapon"], item["weapon"])
            clone.weapon = item
        else:
            clone.char = ch.char
        variant, _ = projected(clone, dict(fight, rotation_delta=option["total"], T_PULL=60), haste)
        name = f"{item['name']} ({option['where']}, slot {option['slot']})"
        rows.append(score(name, variant))
    return [base, *sorted(rows, key=lambda r: -r["tps"])]


def gear_lines(rows):
    if not rows:
        return []
    lines = ["", "## Gear and Wisdom", "",
             "One enemy, 60 seconds, 50% starting mana and no active seal. Each legal single swap uses its own "
             "Fury baseline. The plan and threat/s columns show the winning strategy. The other columns hold "
             "Judgement of Wisdom followed by Fury fixed to isolate gear effects. Kept mana caps each cast "
             "outcome at the modeled space before averaging. Later casts use the mean balance. "
             "Melee returns use continuous income, with "
             "other income credited first. This comparison does not change the survival score.", "",
             "| Item | Plan | Threat/s | Wisdom threat/s | Gross mana | Kept mana | End mana | Holy Strikes | Consecrations |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for r in rows:
        name = r["name"].replace("|", r"\|")
        if r.get("incomplete"):
            lines.append(f"| {name} | {r['plan']} | {r['tps']:.1f} | {r['incomplete']} | — | — | — | — | — |")
            continue
        lines.append(f"| {name} | {r['plan']} | {r['tps']:.1f} | {r['wisdom_tps']:.1f} | {r['mana']:.0f} "
                     f"| {r['kept']:.0f} | {r['end']:.0f} | {r['casts'][0]} | {r['casts'][1]} |")
    return lines


def build(data, db, consts, matched, traces):
    """The seal plan from an export's single-target pulls: the grid of best seals by mana and fight length, the
    Wisdom rates and the gear table. None without single-target pulls or without Seal of Fury and Judgement."""
    import rotation_theory as rt
    singles = [(s, n) for s, n in matched if len(traces[s["log"], s["index"]]["targets"]) == 1]
    if not singles:
        return None
    ch = rt.Character(data, db, consts)
    measured, _, _ = rt.gear.encounter_inputs(singles, consts)
    fight = {**{k: ch.fight[k] for k in rt.FIGHT_KEYS}, **measured, "N_MOBS": 1}
    haste = Counter(s.get("haste") or 1 for s, _ in singles).most_common(1)[0][0]
    rules, evidence = projected(ch, fight, haste)
    if not {FURY, "Judgement"} <= rules.actions.keys():
        return None
    samples = estimate(traces.values(), consts["character"]["guid"], ch.spells)
    flat = with_wisdom(ch, rules, evidence, True) if rules.wisdom else None
    plan = grid(rules, samples, len(singles), flat)
    plan.update(haste=haste, trials=sum(r["n"] for r in ch.proc_rows))
    if rules.wisdom:
        plan.update(seal=rules.wisdom.seal, judged=rules.wisdom.judged, fury_returns=rules.wisdom.fury_returns)
        plan["gear"] = gear_table(ch, fight, haste, rules)
    return plan


def grid(rules, samples, count, flat=None):
    """The best seal at each (Fury already up, mana percent, seconds) of the report and of the live table. A choice
    is stable when it holds with Wisdom's rates halved and on the flat fit. A live choice other than Fury also needs
    LIVE_MANA_MARGIN more mana at the end."""
    low = replace(rules, wisdom=replace(rules.wisdom, scale=.5) if rules.wisdom else None,
                  wisdom_mana_per_second=rules.wisdom_mana_per_second / 2,
                  judged_mana_per_second=rules.judged_mana_per_second / 2)

    def evaluate(up, pct, seconds):
        best, results, incomplete = _compare(rules, seconds, pct, up)
        stable = best in ("Fury", "Crusader") or compare(low, seconds, pct, up)[0] == best
        if flat and stable and best not in ("Fury", "Crusader"):
            stable = compare(flat, seconds, pct, up)[0] == best
        scores = {name: [r.threat / seconds, r.mana_remaining, r.damage_taken]
                  for name, r in results.items()}
        return dict(up=up, percent=pct, seconds=seconds, best=best, stable=stable,
                    scores=scores, incomplete=incomplete)

    report = {key: evaluate(*key) for key in product((False, True), BANDS, SECONDS)}
    live_rows = []
    for key in product((False, True), LIVE_BANDS, LIVE_SECONDS):
        row = report.get(key) or evaluate(*key)
        best, scores = row["best"], row["scores"]
        # Even when adjacent choices agree, a small mana advantage can disappear between samples.
        safe = best == "Fury" or scores[best][1] - scores["Fury"][1] + EPSILON >= rules.max_mana * LIVE_MANA_MARGIN
        live_rows.append(dict(up=row["up"], percent=row["percent"], seconds=row["seconds"],
                              best=best, stable=row["stable"] and safe))
    return dict(rows=list(report.values()), live_rows=live_rows, samples=samples, pulls=count, mana=rules.max_mana)


def history_grids(ch, bands):
    """Use the same level-weighted enemy and haste as the cumulative priority search."""
    import rotation_theory as rt
    plans = {}
    for label in ("1 attacker", "Single boss"):
        if label not in bands:
            continue
        band = bands[label]
        fight = {k: ch.fight[k] for k in rt.FIGHT_KEYS}
        fight.update(band["fight"], N_MOBS=1, T_PULL=band["seconds"],
                     MOB_ARMOR=rt.af.mob_armor(band["fight"]["MOB_LVL"]))
        rules, evidence = projected(ch, fight, rt.typical_haste(ch.data))
        if {FURY, "Judgement"} <= rules.actions.keys():
            flat = with_wisdom(ch, rules, evidence, True) if rules.wisdom else None
            plans[label] = grid(rules, {}, band["pulls"], flat)
    return plans


def encode(plan):
    """One ASCII character per choice in RotationAdvice.lua's Fury, mana, seconds order."""
    rows = plan["live_rows"]
    keys = [(r["up"], r["percent"], r["seconds"]) for r in rows]
    if keys != list(product((False, True), LIVE_BANDS, LIVE_SECONDS)):
        raise ValueError("Seal choices must cover the ordered mana and duration grid")
    codes = {"Fury": "F", "Crusader": "C", "Wisdom": "W", "Hold": "H", "Late": "L"}
    return "".join(codes[r["best"]] if r["stable"] else "F" for r in rows)


def history_report(plans):
    lines = ["", "## In-game seal choices by enemy", "",
             "Each table uses the level-weighted enemy from the corresponding rotation comparison. "
             "Counts include projected encounters. The single-run comparison above is diagnostic only. "
             "A missing band has no in-combat seal table. Between sampled values all surrounding choices must agree.",
             "", "F means Fury, C Crusader, W Wisdom, H Hold and L Late. The tables include the mana and "
             "Wisdom sensitivity checks described above."]
    for label, plan in plans.items():
        codes = iter(encode(plan))
        lines += ["", f"### {label} ({plan['pulls']} encounters)", "",
                  "| Fury active | Mana | " + " | ".join(f"{s}s" for s in LIVE_SECONDS) + " |",
                  "|---|---|" + "---|" * len(LIVE_SECONDS)]
        for up, pct in product(("No", "Yes"), LIVE_BANDS):
            lines.append(f"| {up} | {pct}% | " + " | ".join(next(codes) for _ in LIVE_SECONDS) + " |")
    return "\n".join(lines) + "\n"


def describe(plan):
    """The "Single-target seal decisions" section: the plan's assumptions, the winning plan at each starting mana and
    fight length, the threat, ending mana and net damage of every plan, and the gear lines. Says so when no single-
    target model exists."""
    lines = ["", "## Single-target seal decisions", ""]
    if not plan:
        return lines + ["No suitable single-target model available."]
    lines += [f"Projected from {plan['pulls']} single-target pulls with {plan['mana']:.0f} maximum mana. "
              "Each row selects the most threat found without taking more net damage or ending with less mana "
              "than Fury. Only plans that judged their chosen seal can replace Fury. "
              "Compare adjacent times for changes in the winner. A win need not persist at longer durations.",
              "", "Judge Crusader or Wisdom once and return to Fury. Hold keeps Wisdom after judging until the seal "
              "expires, mana reaches 50% or five seconds remain. Late starts with Fury and uses Hold once at or "
              "below 30% mana with at least 15 seconds left.",
              "", "The comparison assumes continuous contact, ready cooldowns and no existing judgement. "
              "It uses Holy Shield before Holy Strike and Consecration. Melee swings refresh the judgement. "
              "It excludes Crusader's separate melee speed and damage changes. Wisdom uses expected returns from "
              "landed swings including Reckoning, Holy Strike, Fury judgements and one roll per Consecration cast. "
              "A dagger (†) marks a Wisdom plan that loses at half returns or with a flat Seal prior. "
              "The live hint skips those plans. It samples 10% to 100% starting mana in 10-point steps and "
              "5 to 70 seconds in five-second steps. An alternative must also finish with at least "
              f"{LIVE_MANA_MARGIN:.0%} of maximum mana more than Fury in the main simulation.", ""]
    if plan.get("seal"):
        lines += [f"Attack speed multiplier {plan['haste']:g}. Calibration includes {plan['trials']} isolated trials "
                  "across all effects and ranks. Zero trials uses theory alone.", ""]
        for label in ("seal", "judged"):
            lines.append("- " + label.title() + " probabilities by trigger — " +
                         ", ".join(f"{k} {v:.1%}" for k, v in plan[label].items()))
        lines += [f"- Mean Wisdom returns per successful Judgement of Fury — {plan['fury_returns']:.2f}",
                  "", "Observed in this run, for comparison only", ""]
    for name, sample in plan["samples"].items():
        rate = f"{sample['rate']:.1f} mana/s" if sample["rate"] else "no measured rate"
        lines.append(f"- {name} — {sample['count']} returns over {sample['seconds']:.1f} s "
                     f"in {sample['pulls']} pulls, {rate}.")
    if any(0 < s["count"] < 10 for s in plan["samples"].values()):
        lines += ["", "Fewer than ten returns were observed for at least one effect. Treat Wisdom estimates as tentative."]
    names = list(plan["rows"][0]["scores"])
    for up in (False, True):
        lines += ["", "### " + ("Fury active with 30 seconds remaining" if up else "No active seal"), "",
                  "| Mana | " + " | ".join(f"{n}s" for n in SECONDS) + " |", "|---|" + "---|" * len(SECONDS)]
        for pct in BANDS:
            picks = [r["best"] + ("" if r["stable"] else "†") for r in plan["rows"]
                     if r["up"] == up and r["percent"] == pct]
            lines.append(f"| {pct}% | " + " | ".join(picks) + " |")
        lines += ["", "<details><summary>Threat/s, ending mana and net damage by strategy</summary>", "",
                  "| Mana | Seconds | " + " | ".join(names) + " |", "|---|---|" + "---|" * len(names)]
        for row in plan["rows"]:
            if row["up"] == up:
                cells = [row.get("incomplete", {}).get(name) or f"{t:.1f} / {m:.0f} / {d:.1f}"
                         for name, (t, m, d) in row["scores"].items()]
                lines.append(f"| {row['percent']}% | {row['seconds']} | " + " | ".join(cells) + " |")
        lines += ["", "</details>"]
    return lines + gear_lines(plan.get("gear"))
