"""Single-target seal comparisons with independent estimates for the two Wisdom effects."""
from dataclasses import replace
from collections import Counter
from itertools import product

from pipeline import gear_trials
from pipeline import live_encounters as le
from model import model_modes as mm
from model import pull_sim as ps
from model.pull_rules import FURY, GROUND, JUDGEMENTS, WISDOM
from pipeline import pull_replay as replay
from pipeline import recordings
from pipeline import rotation_character as rt
from pipeline import seal_events as seals
from pipeline.seal_grid import encode, history_report, LIVE_BANDS, LIVE_SECONDS  # noqa: F401

JOW = "Judgement of Wisdom"
ORDER = (*JUDGEMENTS, FURY, ps.SHIELD, ps.STRIKE, GROUND)
SECONDS = (5, 10, 15, 20, 25, 30, 40, 50, 60, 90)
BANDS = (25, 50, 75, 100)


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


# Two blocks of four paired trials match the initial live grid budget, a build-time judgement.
def comparison(sheet, fight, seconds, percent, up=False, runs=2 * le.TRIALS, seed=0, worn_hp=None):
    """Paired diagnostic trials. Live choices are calculated separately on the cumulative history. worn_hp is the
    worn sheet's maximum health when `sheet` is a gear change (live_encounters.healed)."""
    _, enc, start = le.healed(replay.described_pull(sheet, fight, 1, seconds, percent / 100), worn_hp)
    start = replace(start, seal=FURY if up else None)
    plans = ["Fury"]
    if WISDOM in sheet.spells:
        plans += ["Wisdom", "Hold"]
        if up:
            plans.append("Late")
    rows = {}
    for name in plans:
        policy = seals.SealPolicy(ORDER, False, sheet.spells, name)
        runs_here = ps.simulate(sheet, enc, start, policy, runs=runs, seed=seed)
        reason = None
        if policy.opening:
            if not all(any(s == policy.opening for _, s in r.casts) for r in runs_here):
                reason = "seal not cast"
            elif not all(seals.judged(r.casts, policy.opening, sheet.seal_seconds) for r in runs_here):
                reason = "seal not judged"
        cost = ps.run_stats(le.survival_costs(runs_here, enc, sheet.char["HP"]))
        casts = Counter(n for r in runs_here for _, n in r.casts)
        kept = sum(r.mana_gained["wisdom_seal"] + r.mana_gained["wisdom_judged"] for r in runs_here)
        overflow = sum(r.wisdom_overflow for r in runs_here)
        threat = sum(r.threat for r in runs_here) / runs
        rows[name] = dict(plan=name, reason=reason, survival=cost["mean"], survival_se=cost["se"],
                          threat=threat, value=threat / seconds,
                          dps=sum(sum(r.damage_by_source.values()) for r in runs_here) / runs / seconds,
                          end=sum(r.mana_end for r in runs_here) / runs,
                          taken=sum(r.taken["melee"] + r.taken["other"] for r in runs_here) / runs,
                          kept=kept / runs, mana=(kept + overflow) / runs,
                          casts=[casts[s] / runs for s in (ps.STRIKE, GROUND)])
    valid = [r for r in rows.values() if not r["reason"] and r["end"] >= rows["Fury"]["end"]]
    return le.select(valid)["plan"], rows


def gear_table(ch, fight, sheet):
    """A stat and weapon comparison. Unimplemented swap channels are named in the report."""
    state = mm.merged(ch.model, ch.data, "buff_independent")[0]
    options = mm.evaluate_gear(ch.model, {**ch.data, "items": ch.records}, state, [],
                               general=False, options_only=True)
    steps = ch.model.stat_steps(sheet.char, fight, sheet.talents, sheet.values)

    def score(name, variant, missing=()):
        winner, results = comparison(variant, fight, 60, 50, worn_hp=sheet.char["HP"])
        r = results["Wisdom"]
        return dict(name=name, plan=winner, tps=results[winner]["value"], incomplete=r["reason"],
                    mana=r["mana"], kept=r["kept"], end=r["end"], wisdom_tps=r["value"],
                    casts=r["casts"], missing=missing)

    rows = []
    for option in options:
        item, old = option["item"], option["old"]
        variant = sheet
        if item.get("equip_loc") in mm.WEAPON_LOCS and old and item.get("weapon") and old.get("weapon"):
            variant = replace(sheet, char=mm.weapon_char(sheet.char, old["weapon"], item["weapon"]))
        delta, missing = Counter(), []
        for stat, value in option["total"].items():
            if not value:
                continue
            if stat not in steps:
                missing.append(stat)
                continue
            for key, factor in steps[stat][0].items():
                delta[key] += factor * value
        name = f"{item['name']} ({option['where']}, slot {option['slot']})"
        rows.append(score(name, gear_trials.changed(variant, delta, 1), missing))
    return [score("Equipped", sheet), *sorted(rows, key=lambda r: -r["tps"])]


def build(data, db, consts, matched, traces, *, gear_only=False):
    """Describe this recording for comparison with the cumulative plans, without changing advice."""
    singles = [(s, n) for s, n in matched if len(traces[s["log"], s["index"]]["targets"]) == 1]
    if not singles:
        return None
    ch = rt.Character(data, db, consts)
    measured, _, _ = recordings.encounter_inputs(singles, consts)
    fight = dict(ch.fight, **measured)
    fight.update(N_MOBS=1, MOB_ARMOR=rt.af.mob_armor(fight["MOB_LVL"]))
    sheet = replay.event_setup(ch, fight)
    if not {FURY, ps.JUDGE} <= sheet.spells.keys():
        return None
    samples = estimate(traces.values(), consts["character"]["guid"], ch.spells)
    plan = dict(samples=samples, pulls=len(singles), mana=sheet.char["MANA"], rows=[])
    if WISDOM in sheet.spells:
        plan["gear"] = gear_table(ch, fight, sheet)
    if not gear_only:
        for up, pct, seconds in product((False, True), BANDS, SECONDS):
            winner, results = comparison(sheet, fight, seconds, pct, up)
            plan["rows"].append(dict(up=up, percent=pct, seconds=seconds, best=winner,
                                     scores={n: (r["value"], r["end"], r["taken"]) for n, r in results.items()},
                                     incomplete={n: r["reason"] for n, r in results.items() if r["reason"]}))
    return plan


def gear_lines(rows):
    if not rows:
        return []
    lines = ["", "## Gear and Wisdom", "",
             "Eight event trials per order on one enemy for 60 seconds, starting at half mana with no seal. "
             "This diagnostic changes weapon damage, speed and convertible stats. It keeps worn procs fixed. "
             "Mana kept excludes overflow. The live advice uses the cumulative history.", "",
             "| Item | Plan | Threat/s | Wisdom threat/s | Gross mana | Kept mana | End mana | Holy "
             "Strikes | Consecrations |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for r in rows:
        name = r["name"].replace("|", r"\|")
        if r.get("missing"):
            name += " (no sheet conversion for " + ", ".join(r["missing"]) + ")"
        if r.get("incomplete"):
            lines.append(f"| {name} | {r['plan']} | {r['tps']:.1f} | {r['incomplete']} | — | — | — | — | — |")
            continue
        lines.append(f"| {name} | {r['plan']} | {r['tps']:.1f} | {r['wisdom_tps']:.1f} | {r['mana']:.0f} "
                     f"| {r['kept']:.0f} | {r['end']:.0f} | {r['casts'][0]:g} | {r['casts'][1]:g} |")
    return lines


def describe(plan):
    """The "Single-target seal decisions" section: the plan's assumptions, the winning plan at each starting mana and
    fight length, the threat, ending mana and incoming damage of every plan, and the gear lines. Says so when no single-
    target model exists."""
    lines = ["", "## Single-target seal decisions", ""]
    if not plan:
        return lines + ["No suitable single-target model available."]
    lines += [f"Diagnostic on {plan['pulls']} single-target pulls with {plan['mana']:.0f} maximum mana. "
              "Each cell compares eight paired event trials. A switch must judge the proposed seal and "
              "retain at least Fury's ending mana. Among those orders the comparison uses survival cost, "
              "threat and damage. Crusader is tested separately on bosses.", "",
              "Hold keeps Wisdom after judging until expiration, half mana or five seconds left. "
              "Late requires active Fury, at most 30% mana and at least 15 seconds left.", ""]
    for name, sample in plan["samples"].items():
        rate = f"{sample['rate']:.1f} mana/s" if sample["rate"] else "no measured rate"
        lines.append(f"- {name} — {sample['count']} returns over {sample['seconds']:.1f} s "
                     f"in {sample['pulls']} pulls, {rate}.")
    if any(0 < s["count"] < 10 for s in plan["samples"].values()):
        lines += ["", "Fewer than ten returns were observed for at least one effect. Treat Wisdom "
                  "estimates as tentative."]
    for up in (False, True):
        names = list(next(r for r in plan["rows"] if r["up"] == up)["scores"])
        lines += ["", "### " + ("Fury active with 30 seconds remaining" if up else "No active seal"), "",
                  "| Mana | " + " | ".join(f"{n}s" for n in SECONDS) + " |", "|---|" + "---|" * len(SECONDS)]
        for pct in BANDS:
            picks = [r["best"] for r in plan["rows"]
                     if r["up"] == up and r["percent"] == pct]
            lines.append(f"| {pct}% | " + " | ".join(picks) + " |")
        lines += ["", "<details><summary>Threat/s, ending mana and damage taken by strategy</summary>", "",
                  "| Mana | Seconds | " + " | ".join(names) + " |", "|---|---|" + "---|" * len(names)]
        for row in plan["rows"]:
            if row["up"] == up:
                cells = [row.get("incomplete", {}).get(name) or f"{t:.1f} / {m:.0f} / {d:.1f}"
                         for name, (t, m, d) in row["scores"].items()]
                lines.append(f"| {row['percent']}% | {row['seconds']} | " + " | ".join(cells) + " |")
        lines += ["", "</details>"]
    return lines + gear_lines(plan.get("gear"))
