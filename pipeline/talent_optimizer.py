"""Compare nearby Protection Paladin builds on a single dungeon export."""
import argparse
from copy import copy
from dataclasses import replace
from functools import lru_cache
from itertools import product
from pathlib import Path

import rotation_theory as rt
from rotation_report import pull_actions
from rotation_search import EPSILON, replay
from rotation_theory import gear
from shieldsworn_respec import iron_creed_uptime, IRON_CREED_DR

# Tab, zero-based row, rank limit and x from docs/probe/probe-0.1.3.txt.
# The Paladin tree linked in the report supplies rows and caps for the four unpurchased choices.
LAYOUT = {
    "Redoubt": (2, 0, 5, 6220), "Precision": (2, 1, 3, 5020), "Sacred Duty": (2, 1, 2, 6820),
    "Templar's Bulwark": (2, 2, 1, 5020), "Shield Specialization": (2, 2, 2, 6220),
    "Toughness": (2, 2, 5, 6820), "Swift Judgement": (2, 3, 1, 5020),
    "Improved Righteous Fury": (2, 3, 3, 5620), "Anticipation": (2, 3, 5, None),
    "Stoicism": (2, 4, 2, 5020), "Holy Shield": (2, 4, 1, 5620), "Reckoning": (2, 4, 5, 6220),
    "Iron Creed": (2, 5, 3, None), "Shieldsworn": (2, 6, 1, None),
    "Deflection": (3, 0, 5, None), "Benediction": (3, 0, 5, 10280),
    "Improved Judgement": (3, 1, 2, 9080), "Conviction": (3, 1, 3, 9680),
    "Pursuit of Justice": (3, 2, 2, 10880),
}
VARIED = ("Toughness", "Anticipation", "Deflection", "Iron Creed", "Benediction", "Shieldsworn")
CAPS = {name: LAYOUT[name][2] for name in VARIED}
PREREQUISITES = {"Illumination": ("Reverence", 2), "Boundless Light": ("Holy Shock", 1),
                 "Light's Vigil": ("Holy Shock", 1), "Shield Specialization": ("Redoubt", 5),
                 "Swift Judgement": ("Templar's Bulwark", 1), "Shieldsworn": ("Holy Shield", 1),
                 "Vengeance": ("Seal of Command", 1), "Unsealed Wrath": ("Repentance", 1)}
ORDER = (rt.JUDGE, rt.SWIFT, rt.FURY, rt.SHIELD, rt.STRIKE, rt.GROUND)
DECISION_STEP = .05


def budgets(level, saved, legacy):
    """Class points mapped to minimum total Legacy cost. Never add a bonus to an existing surplus."""
    if (type(level) is not int or type(saved) is not int
            or not min(51, level - 9) <= saved <= min(51, level - 9 + 5)):
        raise ValueError("Saved class points including unspent points do not match the character level")
    result = {saved: 0}
    for rank in range(1, 6):
        points = min(51, level - 9 + rank)
        if 5 + rank <= legacy and points > saved:
            result.setdefault(points, 5 + rank)
    return result


def tree(talents):
    if (not isinstance(talents, dict)
            or any(type(talents.get(k)) is not int or talents[k] < 0 for k in ("points", "unspent"))
            or talents["points"] + talents["unspent"] > 51):
        raise ValueError("Invalid spent or unspent class points")
    entries = gear.fe.as_list(talents.get("nodes"))
    nodes = {}
    for n in entries:
        if (not isinstance(n, dict) or not isinstance(n.get("name"), str) or not n["name"]
                or any(type(n.get(k)) is not int for k in ("tab", "y", "rank", "max_rank"))):
            raise ValueError("Missing talent name, rank, rank limit or coordinates")
        name = n["name"]
        # Check unpurchased nodes too. A wrong row can make a later purchase appear legal.
        row, remainder = divmod(n["y"] - 2130, 600)
        known = LAYOUT.get(name)
        if (n["tab"] not in (1, 2, 3) or remainder or not 0 <= row <= 6 or not 1 <= n["max_rank"] <= 5
                or (name in CAPS or n["rank"]) and n.get("visible", True) is not True
                or known and (n["tab"], row, n["max_rank"]) != known[:3]
                or known and known[3] is not None and n.get("x", known[3]) != known[3]):
            raise ValueError(f"Unexpected Paladin talent position or rank limit for {name}")
        nodes[name] = n
    if (talents.get("staged") or talents.get("unnamed") or len(nodes) != len(entries)
            or not CAPS.keys() <= nodes.keys() or not nodes.get("Holy Shield", {}).get("rank")):
        raise ValueError("Use a complete applied Paladin tree with Holy Shield and all six modeled talents")
    current = {k: n["rank"] for k, n in nodes.items()}
    summary = "/".join(str(sum(n["rank"] for n in entries if n["tab"] == tab)) for tab in (1, 2, 3))
    if sum(current.values()) != talents["points"] or summary != talents.get("summary"):
        raise ValueError("Saved ranks disagree with the class or per-tree point totals")
    if not legal(nodes, current):
        raise ValueError("Saved ranks violate rank limits, row requirements or talent prerequisites")
    return nodes, current


def legal(nodes, ranks):
    if ranks.keys() != nodes.keys():
        return False
    rows = {}
    for name, n in nodes.items():
        if type(ranks[name]) is not int or not 0 <= ranks[name] <= n["max_rank"]:
            return False
        if ranks[name]:
            key = n["tab"], n["y"]
            rows[key] = rows.get(key, 0) + ranks[name]
    spent = {}
    for (tab, y), count in sorted(rows.items()):
        # Forever's saved Paladin rows start at 2130 and are spaced 600 units apart.
        row, remainder = divmod(y - 2130, 600)
        if remainder or row < 0 or spent.get(tab, 0) < 5 * row:
            return False
        spent[tab] = spent.get(tab, 0) + count
    if sum(spent.values()) > 51:
        return False
    return all(not ranks.get(name) or ranks.get(parent, 0) >= required
               for name, (parent, required) in PREREQUISITES.items())


def moved(old, new):
    return sum(max(0, old[k] - new[k]) for k in CAPS)


def candidates(nodes, old, limits, moves):
    fixed = sum(v for k, v in old.items() if k not in CAPS)
    for values in product(*(range(max(0, old[k] - moves), cap + 1) for k, cap in CAPS.items())):
        if fixed + sum(values) not in limits:
            continue
        ranks = {**old, **dict(zip(CAPS, values))}
        if moved(old, ranks) <= moves and legal(nodes, ranks):
            yield ranks


def item_armor(base):
    records = getattr(base, "records", {})
    return sum((r.get(field) or {}).get("Armor", 0)
               for source in ("equipped", "sets") for r in records.get(source) or ()
               for field in ("stats", "enchant"))


def sheet(base, old, ranks):
    ch = copy(base)
    c = ch.char = dict(base.char)
    armor = item_armor(base) or c["ARMOR"] / (1 + .02 * old["Toughness"])
    c["ARMOR"] += .02 * (ranks["Toughness"] - old["Toughness"]) * armor
    defense = 4 * (ranks["Anticipation"] - old["Anticipation"])
    c["DEF"] += defense
    for key in ("DODGE", "PARRY", "BLOCK"):
        c[key] += .04 * defense
    c["PARRY"] += ranks["Deflection"] - old["Deflection"]
    return ch


def shield_refunds(rules, evidence, rank):
    """Shield Specialization checks a 50% chance per rank before the refund cooldown."""
    if rank == 2 or "refund" not in evidence:
        return rules, evidence
    chance = rank / 2
    off, on = evidence["blocks_per_second"]
    full = evidence["refund"]

    def refund(rate):
        return full(rate * chance)

    # The extra rate in the rules is per active second of Holy Shield. Keep the same uptime.
    extra = full(on) - full(off)
    factor = (refund(on) - refund(off)) / extra if extra else 0
    rules = replace(rules, base_mana_per_second=rules.base_mana_per_second - full(off) + refund(off),
                    shield_mana_per_second=rules.shield_mana_per_second * factor)
    return rules, dict(evidence, refund=refund, refund_fraction=evidence["refund_fraction"] * chance)


def priority(old):
    return tuple(name for name in ORDER if name != rt.SWIFT or old.get(rt.SWIFT))


def evaluator(base, old, group, consts, shared):
    measured, fallback, samples = gear.encounter_inputs(group, consts)
    fight = {**{k: base.fight[k] for k in rt.FIGHT_KEYS}, **measured}
    seconds = sum(duration for _, duration in samples)
    order = priority(old)
    targets = [(0, fight["N_MOBS"])]
    schedules = {}

    @lru_cache(None)
    def calibrated(tough, anticipation, deflection):
        ch = sheet(base, old, dict(Toughness=tough, Anticipation=anticipation, Deflection=deflection))
        data = ch.formula_data(fight)
        # An older export may omit enchant information available in its matching snapshot.
        for items in (data.get("items"), getattr(ch, "records", None)):
            data = gear.encounter_scores.without_missing_spike({"items": items}, data)
        data["TALENTS"] = dict(data["TALENTS"], HSTRIKE_THREAT=dict(value=1, source="before Iron Creed"))
        rules, evidence = rt.rules_for(ch, data, fight)
        if not {rt.STRIKE, rt.FURY, rt.SHIELD} <= rules.actions.keys():
            raise ValueError("The export needs Holy Strike, Seal of Fury and Holy Shield")
        rules, evidence = shield_refunds(rules, evidence, old.get("Shield Specialization", 0))
        # The model includes the Eye's Shadow proc in Holy Strike threat even with no white swings.
        a = evidence.get("assumptions", {})
        eye = 0
        if a.get("CURSED_EYE"):
            share = fight.get("MURLOC_SHARE", a["MURLOC_SHARE"])
            eye = a["CURSED_EYE"] * (2 + 6 * share) * (1 + a["RF_ALL"]) * evidence["landing"]
        return rules, evidence, data, eye

    def score(ranks):
        rules, evidence, data, eye = calibrated(ranks["Toughness"], ranks["Anticipation"], ranks["Deflection"])
        # Iron Creed multiplies only Holy Strike's direct threat. Shieldsworn adds its own echo.
        strike = rules.actions[rt.STRIKE]
        cooldown = strike.cooldown
        if old["Shieldsworn"] and cooldown == 6:
            cooldown += rt.SHIELDSWORN_CD
        mult = 1 + .1 * ranks["Iron Creed"]
        strike = replace(strike, cooldown=cooldown, threat=(strike.threat - eye) * mult + eye,
                         crusader_threat=strike.crusader_threat * mult)
        rules = replace(rules, actions={**rules.actions, rt.STRIKE: strike})
        if ranks["Shieldsworn"]:
            rules = rt.with_shieldsworn(rules, evidence, data, base.model, shared)
            if rules is None:
                raise ValueError("Cannot model Shieldsworn at this level")
        cost = (1 - .02 * ranks["Benediction"]) / (1 - .02 * old["Benediction"])
        actions = {k: replace(a, cost=a.cost * cost) for k, a in rules.actions.items()}
        # Toughness and Iron Creed change damage and threat only. The other four talents can
        # change cast timing through cooldowns, costs, block rates or mana returns.
        timing = (ranks["Anticipation"], ranks["Deflection"], ranks["Benediction"], ranks["Shieldsworn"])
        threat = damage = mana = 0
        for index, ((saved, _), (start, length)) in enumerate(zip(group, samples)):
            pull = replace(rules, actions=pull_actions(actions, saved.get("haste")))
            key = index, timing
            opening = rules.max_mana * start
            if key not in schedules:
                plan = rt.run_priority(pull, length, opening, order, step=DECISION_STEP, target_counts=targets)
                if plan.issues:
                    raise ValueError(f"Priority failed at {saved['start']}: {plan.issues[0]}")
                schedules[key] = plan.casts
            # Score every build at the same event boundaries, including the first build of each schedule.
            result = replay(pull, length, opening, schedules[key], tolerance=EPSILON, target_counts=targets)
            if result.issues:
                raise ValueError(f"Priority replay failed at {saved['start']}: {result.issues[0]}")
            uptime = iron_creed_uptime([t for t, name in result.casts if name == rt.STRIKE], length)
            threat += result.threat
            damage += result.damage_taken * (1 - IRON_CREED_DR * ranks["Iron Creed"] * uptime)
            mana += result.mana_remaining
        return threat / seconds, damage / seconds, mana / len(samples)

    return score, seconds, fallback


def winners(rows, baseline, old):
    """A full spend can exclude the current build. Keep both of its dungeon rates as constraints."""
    eligible = [row for row in rows if row[1][0] >= baseline[0] and row[1][1] <= baseline[1]]
    for label, index, sign in (("Threat", 0, 1), ("Defense", 1, -1)):
        if eligible:
            yield label, max(eligible, key=lambda r: (sign * r[1][index], -sign * r[1][1-index],
                                                       -moved(old, r[0]), r[1][2]))


def changes(old, new):
    return ", ".join(f"{k} {old[k]} → {new[k]}" for k in CAPS if old[k] != new[k]) or "Keep current ranks"


def build(data, db, consts, logs=None, legacy=16, moves=2, shared=False):
    ch = rt.Character(data, db, consts)
    talents = ch.snap.get("talents")
    nodes, old = tree(talents)
    level = ch.char["LEVEL"]
    if type(level) is not int or level < 40:
        raise ValueError("The Shieldsworn comparison requires level 40 or higher")
    saved = talents["points"] + talents["unspent"]
    limits = budgets(level, saved, legacy)
    worn = {item["slot"]: item.get("equip_loc") for item in ch.records["equipped"]}
    if worn.get(16) not in gear.model_modes.WEAPON_LOCS or worn.get(17) != "INVTYPE_SHIELD":
        raise ValueError("Holy Strike and Holy Shield require a one-handed weapon and a shield")
    if old.get(rt.SWIFT) and rt.SWIFT not in ch.spells:
        raise ValueError("The saved spellbook is missing the purchased Swift Judgement")
    order = [name for name in priority(old) if name in ch.spells]
    zone, groups = gear.encounter_groups(gear.match_recordings(data, consts, logs), gear.pooled_zone(data))
    profiles = [evaluator(ch, old, group, consts, shared) for _, group in groups]
    seconds = sum(s for _, s, _ in profiles)
    pulls = sum(len(group) for _, group in groups)

    def evaluate(ranks):
        scores = [score(ranks) for score, _, _ in profiles]
        totals = [sum(row[i] * s for row, (_, s, _) in zip(scores, profiles)) / seconds for i in (0, 1)]
        mana = sum(row[2] * len(group) for row, (_, group) in zip(scores, groups)) / pulls
        return ranks, (*totals, mana), scores

    current = evaluate(old)
    rows = {points: [] for points in limits}
    for ranks in candidates(nodes, old, limits, moves):
        rows[sum(ranks.values())].append(current if ranks == old else evaluate(ranks))
    t, d, m = current[1]
    count = sum(map(len, rows.values()))
    armor = item_armor(ch)
    armor_note = (f"Toughness scales {armor:g} armor from equipped items, enchants and active set bonuses."
                  if armor else "Item armor is unavailable. Toughness uses all armor as an estimate.")
    spec = old.get("Shield Specialization", 0)
    refund_note = "This build has no Shield Specialization mana refunds."
    if spec:
        refund_note = (f"Shield Specialization has a {spec / 2:.0%} refund chance per eligible block. "
                       + ("Shieldsworn shares the block refund cooldown." if shared else
                          "Shieldsworn refunds are independent of the block cooldown."))
    legacy_note = "The saved budget includes any existing Legacy bonus. The actual Legacy allocation is unknown."
    if len(limits) > 1:
        legacy_note += (f" Projections assume {legacy} Legacy points, five ranks of Well Rested and the listed "
                        "Talented ranks. Other perks are unscored. Check the unlocks in game before spending points.")
    lines = [f"# Talent comparison for {zone}", "",
             f"Snapshot #{data['snapshot']['id']}, level {level}, {talents['summary']}, "
             f"{talents['unspent']} unspent. Compared {count} {'allocation' if count == 1 else 'allocations'} on "
             f"{pulls} {'pull' if pulls == 1 else 'pulls'} ({seconds:.1f} s).", "",
             f"Current build predicts {t:.2f} threat/s, {d:.2f} net damage/s and {m:.0f} mean ending mana.", "",
             "Each choice must match or beat the current build on both dungeon rates. Threat maximizes threat. "
             "Defense minimizes net damage. Ties on both rates favor fewer moves, then higher ending mana. "
             "Individual encounters and ending mana can get worse. Negative damage changes are better.", "",
             "Each row starts from the saved ranks. Moving between rows may require a respec.", "", legacy_note, "",
             "| Class points | Legacy plan | Goal | Δ threat/s | Δ net damage/s | Δ end mana | Rank changes |",
             "|---:|---|---|---:|---:|---:|---|"]
    detail = []
    for points, cost in limits.items():
        plan = f"Talented {cost-5}/5 ({cost} total, {legacy-cost} left)" if cost else "Saved budget"
        picks = list(winners(rows[points], current[1], old))
        if not picks:
            reason = "No qualifying allocation" if rows[points] else "No legal allocation within the move limit"
            lines.append(f"| {points} | {plan} | — | — | — | — | {reason} |")
        for goal, (ranks, (nt, nd, nm), scores) in picks:
            lines.append(f"| {points} | {plan} | {goal} | {nt-t:+.2f} | {nd-d:+.2f} | {nm-m:+.0f} "
                         f"| {changes(old, ranks)} |")
            for (label, group), before, after in zip(groups, current[2], scores):
                detail.append(f"| {points} | {goal} | {label} | {len(group)} | {before[0]:.2f} → {after[0]:.2f} "
                              f"| {before[1]:.2f} → {after[1]:.2f} | {before[2]:.0f} → {after[2]:.0f} |")
    lines += ["", "## Current and proposed builds by encounter", "",
              "| Points | Goal | Encounter | Pulls | Threat/s | Net damage/s | Mean end mana |",
              "|---:|---|---|---:|---:|---:|---:|", *detail, "", "## Assumptions", "",
              f"Spend the full budget and move at most {moves} spent points. Vary only " + ", ".join(CAPS) + ". "
              "Keep all other talents and gear. Each row requires five points per earlier row in the same tree.",
              "", "The spell priority is " + ", ".join(order) + ". Each pull keeps its duration, starting "
              "mana fraction and recorded haste when available. The model checks casts when cooldowns expire "
              "and when resources or encounter conditions change. "
              "Each pull starts with all cooldowns ready and no active "
              "seal or Holy Shield. All attackers stay in reach at the group mean count. "
              "Net damage includes absorbs and passive healing. Zero means the model cannot distinguish further "
              "mitigation. Mana returns remain uncertain.", "",
              armor_note + f" The model assumes Iron Creed reduces net damage by {IRON_CREED_DR:.0%} per rank "
              "for six seconds after each Holy Strike, averaged over the pull. "
              "The reduction at maximum rank is uncertain. "
              + refund_note + " The model omits spell blocking.", "",
              "[Paladin ranks](https://wowforever.gg/en/talents/paladin/) and "
              "[Legacy prerequisites](https://wowforever.gg/en/talents/legacy/)."]
    for (label, _), (_, _, fallback) in zip(groups, profiles):
        if fallback:
            lines.append(f"\n{label} uses export defaults for " + ", ".join(fallback) + ".")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--sv", type=Path)
    parser.add_argument("--logs", nargs="+")
    parser.add_argument("--out", type=Path, default=gear.ROOT / "inputs" / "talents.md")
    parser.add_argument("--legacy-points", type=int, choices=range(17), default=16)
    parser.add_argument("--moves", type=int, choices=range(6), default=2)
    parser.add_argument("--shared-cooldown", action="store_true")
    args = parser.parse_args()
    try:
        data = gear.model_modes.load_inputs(args.inputs)
        c = gear.fe.load_constants()
        db = gear.fe.load_sv(args.sv or data.get("saved_variables") or c["paths"]["saved_variables"])
        gear.write_atomic(args.out, build(data, db, c, args.logs, args.legacy_points, args.moves, args.shared_cooldown))
    except (ValueError, OSError, gear.fe.Stop) as exc:
        parser.exit(2, f"Cannot compare talents: {exc}\n")
    print(f"Talent report written to {args.out}")


if __name__ == "__main__":
    main()
