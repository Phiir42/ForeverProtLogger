"""Write Exorcism comparisons from the learned spellbook, character export and weighted dungeon history."""
from dataclasses import replace
import re
from statistics import fmean

import ability_comparison
from gear_comparison import enemy_health, gear, history, ps, replay
import live_encounters


def spell_for(ch):
    rule = ch.spells.get(ps.EXORCISM) or {}
    power = gear.fe.holy_sp(ch.snap)
    match = re.search(r"Causes (\d+) to (\d+) Holy damage to an Undead or Demon target", rule.get("tooltip") or "")
    if (not match or power is None or rule.get("cast_time") != 0
            or gear.fe.level_of(ch.snap) != ch.char["LEVEL"]
            or not all((rule.get(k) or 0) > 0 for k in ("mana_cost", "cooldown", "gcd"))):
        raise ValueError("Need the learned instant Exorcism tooltip, Holy power and cast costs at this level.")
    # The tooltip already includes the snapshot bonus. The simulated sheet can differ.
    low, high = (int(x) - ps.EXORCISM_COEFFICIENT * power for x in match.groups())
    if not 0 < low <= high:
        raise ValueError("Invalid Exorcism damage range.")
    return ps.Spell(cost=rule["mana_cost"], cooldown=rule["cooldown"], gcd=rule["gcd"], holy_range=(low, high))


def variants(order):
    order = tuple(order)
    yield "Skip", order
    # Keep the opener and Holy Shield ahead of optional damage.
    index = next((i for i, n in enumerate(order) if n in (ps.STRIKE, ps.GROUND, ps.HAMMER)), len(order))
    if index < len(order):
        yield "Before other damage spells", (*order[:index], ps.EXORCISM, *order[index:])
    yield "Last", (*order, ps.EXORCISM)


def compare(cases, order, reserve, spell, runs, seed, *, weights=None):
    """One row per order variant (variants) with Exorcism learned and every enemy Undead: mean casts, damage taken,
    threat and damage per second, mana at the end, Holy Shield casts and lowest health, over runs paired trials per
    case. With weights, enemies die from damage and the cases are weighted."""
    if runs < 1 or not cases:
        raise ValueError("Need a positive run count and at least one encounter.")
    finite = weights is not None
    rows = []
    for label, priority in variants(order):
        totals = []
        for i, (setup, encounter, start) in enumerate(cases):
            setup = replace(setup, spells={**setup.spells, ps.EXORCISM: spell})
            encounter = replace(encounter, mobs=tuple(replace(m, creature_type="Undead") for m in encounter.mobs))
            policy = replay.policy_for(priority, reserve, setup.spells)
            if reserve and ps.SHIELD in setup.spells:
                policy.reserve[ps.EXORCISM] = setup.spells[ps.SHIELD].cost
            samples = []
            for r in ps.simulate(setup, encounter, start, policy, runs=runs, seed=seed + i * runs):
                if finite:
                    enemy_health.require_kill(r, encounter)
                samples.append((sum(n == ps.EXORCISM for _, n in r.casts), r.taken["melee"] + r.taken["other"],
                                r.seconds, r.threat, sum(r.damage_by_source.values()), r.mana_end,
                                sum(n == ps.SHIELD for _, n in r.casts), r.lowest_share if finite else 0))
            totals.append(tuple(map(fmean, zip(*samples))))
        casts, taken, seconds, threat, damage, mana, shields, lowest = (
            fmean(column, weights=weights) for column in zip(*totals))
        if seconds <= 0:
            raise ValueError("No elapsed combat time for Exorcism comparison.")
        rows.append(dict(label=label, order=priority, casts=casts, taken=taken, tps=threat / seconds,
                         dps=damage / seconds, mana=mana, shields=shields, lowest=lowest, seconds=seconds))
    return rows


def report(ch, sessions, runs, seed):
    """Markdown report comparing orders with and without Exorcism for each band, at a fixed duration and with enemies
    that die from damage, from runs paired trials starting at seed."""
    spell = spell_for(ch)
    lines = ["# Exorcism on an eligible target", "",
             f"Level {ch.char['LEVEL']:g}. {ch.spells[ps.EXORCISM]['rank']}. "
             f"{spell.cost:g} mana, {spell.cooldown:g} s cooldown, {spell.gcd:g} s base global cooldown. "
             f"{runs} paired trials per sample starting at seed {seed}.", "",
             "Every focus is assumed to be an Undead or Demon in range. The fixed-duration comparison keeps the rounded mean "
             "enemy count alive for the whole fight. Seal of Fury is paid before combat. Exorcism uses "
             "Judgement's miss rate and normal Holy threat. The second comparison lets enemies die earlier or "
             "later, keeping recorded party hits and modeling a group healer. "
             "This comparison does not change live advice."]
    weighted = history.weigh(sessions, ch.char["LEVEL"])
    for label, summary, choice, cases in ability_comparison.bands(ch, sessions):
        rows = compare(cases, choice["priority"], choice["reserve"], spell, runs, seed)
        lines.extend(["", f"## {label}", "",
                      f"{summary['pulls']} pulls, weight {summary['weight']:.2f}, {len(cases)} samples."
                      + (" Exorcism and Consecration reserve Holy Shield mana." if choice["reserve"] else ""), ""])
        for r in rows:
            lines.append(f"- {r['label']}. " + ", ".join(r["order"]) + ".")
        lines.extend(["", "Fixed duration", "",
                      "| Priority | Exorcisms | Holy Shields | Melee taken | Threat/s | Damage/s | Ending mana |",
                      "|---|---:|---:|---:|---:|---:|---:|"])
        for r in rows:
            lines.append(f"| {r['label']} | {r['casts']:.2f} | {r['shields']:.2f} | {r['taken']:.1f} | "
                         f"{r['tps']:.1f} | {r['dps']:.1f} | {r['mana']:.1f} |")
        finite = live_encounters.finite_setup(ch, weighted, label)
        if finite is None:
            continue
        sample, fight, base = finite
        full = live_encounters.qualifying_cases(weighted, label, sample, fight, base)
        weights, encounters = zip(*full)
        rows = compare(encounters, choice["priority"], choice["reserve"], spell, runs, seed, weights=weights)
        lines.extend(["", f"Recorded enemy health and party hits, {len(full)} pulls in {sample['sessions']} "
                      f"sessions, weight {sum(weights):.2f}. Damage taken includes non-melee hits.", "",
                      "| Priority | Exorcisms | Holy Shields | Lowest HP | Taken | Seconds | Threat/s | Damage/s | Ending mana |",
                      "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"])
        for r in rows:
            lines.append(f"| {r['label']} | {r['casts']:.2f} | {r['shields']:.2f} | {r['lowest']:.2%} | "
                         f"{r['taken']:.1f} | {r['seconds']:.2f} | {r['tps']:.1f} | {r['dps']:.1f} | {r['mana']:.1f} |")
    if not any(line.startswith("## ") for line in lines):
        raise ValueError("No pack band with a consistent priority and sufficient history.")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    ability_comparison.run(report, __doc__)
