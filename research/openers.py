"""Casts before a pull, orders for a boss with adds and orders that depend on the number of enemies, on the recorded pulls.

    python -m research.openers --inputs C:\\CharacterExport\\inputs\\auto --out OUT.json [--runs 16] [--groups ...]
    python -m research.openers --report OUT.json

The installed order of each pull size is played on the pulls that size's checks use (research/flip_trials.py), with the
installed aura, and every arm changes one thing on the same pulls and random rolls. The inputs folder is only read.

The groups are the three trash sizes, a boss alone and a boss with adds. The addon shows the order of the current number
of attackers when a boss has adds (RotationProfile.lua, R.profile), so that is the installed way there ("by count").

Each arm's change is against the installed way: its survival cost (survival_cost.survival_costs), its threat net of mana
and its damage, with a standard error over the pulls, which holds both the spread between pulls and the rolls.
"""
from __future__ import annotations

import argparse
import json
import math
from dataclasses import replace
from pathlib import Path

from model import pull_sim as ps
from pipeline import aura_comparison as auras
from pipeline import enemy_lifetimes, sim_pool, survival_cost
from pipeline import live_encounters as le
from pipeline import priority_comparison as pc
from research import flip_trials

ONE, FEW, MANY = "1 attacker", "2-4 attackers", "5+ attackers"
BOSS, ADDS = "Boss alone", "Boss with adds"
FIELDS = ("cost", "lowest", "died", "taken", "seconds", "threat", "spend", "dealt", "healer", "loose")
# A spell's global cooldown before a pull, without haste.
GCD = ps.AURA_GCD
SEED = 77_000_000


class ByCount(ps.Priority):
    """The order of the number of enemies on you now: `ways` holds (least enemies, Priority), largest first. A
    Priority, so that the simulator wakes it as it wakes any order."""

    def __init__(self, ways):
        super().__init__(())
        self.ways = ways

    def __call__(self, sim):
        next(way for least, way in self.ways if sim.engaged >= least)(sim)


def band_for(count):
    return ONE if count <= 1 else FEW if count <= 4 else MANY


def by_count(keys, spells, boss=None):
    """The addon's choice for a boss with adds: the boss order (`boss`, else the one for a single enemy) with one enemy
    on you, else the order of the number of attackers."""
    ways = [(5, keys[MANY]), (2, keys[FEW]), (0, boss or keys[ONE])]
    return ByCount([(least, pc.policy_for(*usable(key, spells), spells)) for least, key in ways])


def usable(key, spells):
    order, reserve = key
    return tuple(n for n in order if n in spells), reserve


def opened(start, setup, seal=None, shield=None, ground=None):
    """The start with casts made before the first enemy arrives: the seal long before, Holy Shield `shield` seconds and
    Consecration `ground` seconds before. A cast pays its mana, starts its cooldown and the five-second rule, and what
    is left of the global cooldown runs into the pull. Mana that regenerates on the way in is not counted."""
    if seal:
        start = replace(start, seal=seal)
    cooldowns, mana, since, gcd = dict(start.cooldowns), start.mana, start.since_spend, start.gcd_left
    extra = {}
    for name, ago in ((ps.SHIELD, shield), (ps.GROUND, ground)):
        if ago is None or name not in setup.spells or mana < setup.spells[name].cost:
            continue
        spell = setup.spells[name]
        cooldowns[name] = max(0.0, spell.cooldown - ago)
        mana -= spell.cost
        since = ago if since is None else min(since, ago)
        gcd = max(gcd, GCD - ago)
        if name == ps.SHIELD:
            extra.update(shield_left=setup.shield_seconds - ago, shield_charges=setup.shield_charges)
        else:
            extra.update(ground_left=setup.ground_ticks * setup.ground_interval - ago)
    return replace(start, cooldowns=cooldowns, mana=mana, since_spend=since, gcd_left=gcd, **extra)


def shifted(order, name, place):
    """The order with name moved: "first" and "last" among the spells other than seals and Judgements."""
    rest = [n for n in order if n != name]
    if place == "last":
        return (*rest, name)
    at = next((i for i, n in enumerate(rest) if n not in ps.SEALS and n not in ps.JUDGEMENTS), len(rest))
    return (*rest[:at], name, *rest[at:])


def arms(group, keys, boss_key, seals, spells):
    """{arm: (policy, seal before the pull, Holy Shield's and Consecration's seconds before it, spent mana counted)}."""
    installed = {ONE: keys[ONE], FEW: keys[FEW], MANY: keys[MANY], BOSS: boss_key}
    seal = seals["boss" if group in (BOSS, ADDS) else group]
    other = ps.FURY if seal == ps.CRUSADER else ps.CRUSADER

    def policy(key):
        return pc.policy_for(*usable(key, spells), spells)
    if group == ADDS:
        base = by_count(keys, spells, boss_key)
        out = {"installed (by count)": (base, seal, None, None)}
        for label, key in (("boss order", boss_key), ("1 attacker order", keys[ONE]), ("2-4 order", keys[FEW]),
                           ("5+ order", keys[MANY])):
            out[label] = (policy(key), seal, None, None)
        main, reserve = keys[FEW]
    else:
        base = policy(installed[group])
        out = {"installed": (base, seal, None, None)}
        main, reserve = installed[group]
    out[f"{other} before"] = (base, other, None, None)
    for ago in (0.5, 1.5, 3.0):
        out[f"Holy Shield {ago:g} s before"] = (base, seal, ago, None)
    out["Consecration 1.5 s before"] = (base, seal, None, 1.5)
    out["Consecration 1.5 s, Holy Shield 3 s before"] = (base, seal, 3.0, 1.5)
    out["Fury, Holy Shield 1.5 s before"] = (base, ps.FURY, 1.5, None)
    out["Crusader, Holy Shield 1.5 s before"] = (base, ps.CRUSADER, 1.5, None)
    # The order's own places, with the mana guard for Holy Shield on and off.
    tried = {}
    for name in (ps.SHIELD, ps.GROUND, ps.STRIKE):
        for place in ("first", "last"):
            if name in spells:
                tried[f"{name} {place}"] = (shifted(main, name, place), reserve)
        tried[f"without {name}"] = (tuple(n for n in main if n != name), reserve and name == ps.STRIKE)
    tried["Holy Shield's mana kept" if not reserve else "Holy Shield's mana not kept"] = (main, not reserve)
    for label, key in tried.items():
        if key != (main, reserve):
            out[label] = (policy(key), seal, None, None)
    # Conditions the addon can read: seconds since the pull began and the number of attackers.
    for wait in (1.5, 3.0, 5.0):
        p = policy((main, reserve))
        p.not_before = {ps.GROUND: wait}
        out[f"Consecration not before {wait:g} s"] = (p, seal, None, None)
    if group != ONE and group != BOSS:
        for least in (2, 3, 4, 5):
            p = policy((main, reserve))
            p.min_targets = {ps.GROUND: least}
            out[f"Consecration on {least}+ enemies"] = (p, seal, None, None)
            p = policy((main, reserve))
            p.min_targets = {ps.SHIELD: least}
            out[f"Holy Shield on {least}+ enemies"] = (p, seal, None, None)
        q = policy((shifted(main, ps.GROUND, "last"), reserve))
        out["Consecration first on 4+, last below"] = (ByCount([(4, policy((shifted(main, ps.GROUND, "first"),
                                                                             reserve))), (0, q)]), seal, None, None)
    return out


def outcome(result, setup, enc):
    cost = survival_cost.survival_costs([result], enc, setup.char["HP"])[0]
    try:
        seconds = enemy_lifetimes.comparison_seconds(result, enc)
    except ValueError:
        seconds = enc.max_seconds
    return (cost, survival_cost.lowest_share(result, setup.char["HP"]), float(result.died_at is not None),
            result.taken["melee"] + result.taken["other"], max(le.MIN_PULL_SECONDS, seconds), result.threat, 0.0,
            sum(result.damage_by_source.values()), result.healing.get("healer_mana", 0.0), result.at_risk)


def play(cases, arm, runs, seed=SEED):
    """Per pull, the mean over runs of FIELDS."""
    policy, seal, shield, ground = arm
    changed = [(sheet, enc, opened(start, sheet, seal, shield, ground)) for _, (sheet, enc, start) in cases]
    played = sim_pool.simulate_many((sheet, enc, start, policy, (), runs, seed + 1000 * i)
                                    for i, (sheet, enc, start) in enumerate(changed))
    out = []
    for (_, (_, _, first)), (sheet, enc, _), results in zip(cases, changed, played, strict=True):
        rows = [outcome(r, sheet, enc) for r in results]
        means = [math.fsum(r[k] for r in rows) / len(rows) for k in range(len(FIELDS))]
        # Mana spent since before the casts ahead of the pull.
        means[FIELDS.index("spend")] = first.mana - math.fsum(r.mana_end for r in results) / len(results)
        out.append(means)
    return out


def groups(world):
    """{group: cases} with the installed aura on."""
    out = {}
    for name, band in world.bands.items():
        cases = band.cases
        if band.armor and band.worn is not None:
            cases = auras.arm(cases, band.worn, 0 if band.aura == le.RETRIBUTION else band.armor,
                              band.aura == le.RETRIBUTION)
        if name == le.BOSS_BAND:
            out[BOSS] = [c for c in cases if len(c[1][1].mobs) == 1]
            out[ADDS] = [c for c in cases if len(c[1][1].mobs) > 1]
        else:
            out[name] = cases
    return {name: cases for name, cases in out.items() if cases}


def installed_seals(rotation, world):
    from pipeline import lua_data
    table = lua_data.read_table(rotation, "FPLRotationData")
    by_band = table.get("prepull_bands") or {}
    return {**{b: by_band.get(b, world.seal) for b in (ONE, FEW, MANY)}, "boss": world.opening or world.seal}


def compare(rows, base, weights, mana_value):
    """{measure: (change against base, its standard error, base)} with the changes of cost, net threat and damage as
    shares of base's."""
    f = {name: i for i, name in enumerate(FIELDS)}
    total = math.fsum(weights)
    out = {}
    for name, value in (("cost", lambda r: r[f["cost"]]), ("net threat", lambda r: r[f["threat"]] - mana_value
                                                          * r[f["spend"]]),
                        ("threat", lambda r: r[f["threat"]]), ("dealt", lambda r: r[f["dealt"]]),
                        ("taken", lambda r: r[f["taken"]]), ("seconds", lambda r: r[f["seconds"]]),
                        ("spend", lambda r: r[f["spend"]]), ("healer", lambda r: r[f["healer"]]),
                        ("lowest", lambda r: r[f["lowest"]]), ("died", lambda r: r[f["died"]])):
        level = math.fsum(w * value(r) for w, r in zip(weights, base)) / total
        deltas = [value(r) - value(b) for r, b in zip(rows, base, strict=True)]
        mean = math.fsum(w * d for w, d in zip(weights, deltas)) / total
        se = math.sqrt(math.fsum((w * (d - mean)) ** 2 for w, d in zip(weights, deltas))) / total
        scale = 1.0 if name in ("lowest", "died") else abs(level) or 1.0
        out[name] = (mean / scale, se / scale, level)
    return out


def report(data):
    lines = []
    for group, g in data["groups"].items():
        names = list(g["arms"])
        base = g["arms"][names[0]]
        first = compare(base, base, g["weights"], data["mana_value"])
        lines += ["", f"## {group}: {len(base)} pulls, effective {effective(g['weights']):.0f}, "
                  f"{data['runs']} runs each", "",
                  f"{names[0]}: cost {first['cost'][2]:.3f} pools, lowest health {first['lowest'][2]:.1%}, died "
                  f"{first['died'][2]:.2%}, {first['seconds'][2]:.1f} s, threat {first['threat'][2]:.0f}, mana "
                  f"{first['spend'][2]:.0f}", "",
                  "| Arm | Survival cost | Net threat | Threat | Mana | Damage | Taken | Lowest | Died |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for name in names[1:]:
            c = compare(g["arms"][name], base, g["weights"], data["mana_value"])

            def cell(key, c=c):
                return f"{100 * c[key][0]:+.1f} ± {200 * c[key][1]:.1f}"
            lines.append(f"| {name} | " + " | ".join(cell(k) for k in ("cost", "net threat", "threat", "spend", "dealt",
                                                                       "taken", "lowest", "died")) + " |")
    return "\n".join([f"Mana value {data['mana_value']:.2f}. Changes in percent of the installed way's (lowest health "
                      "and deaths in points), ± two standard errors over pulls.", *lines])


def effective(weights):
    return math.fsum(weights) ** 2 / math.fsum(w * w for w in weights)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--runs", type=int, default=16)
    parser.add_argument("--sample", type=int)
    parser.add_argument("--groups", nargs="+")
    parser.add_argument("--mana-value", type=float)
    args = parser.parse_args()
    if args.report:
        print(report(json.loads(args.report.read_text(encoding="utf-8"))))
        return
    files = flip_trials.find(args.inputs)
    world = flip_trials.load(files, args.mana_value, args.sample, gear=False)
    keys = {name: world.bands[name].key for name in (ONE, FEW, MANY)}
    seals = installed_seals(files.rotation, world)
    data = dict(mana_value=world.mana_value, runs=args.runs, seals=seals, keys={k: list(v) for k, v in keys.items()},
                boss=list(world.bands[le.BOSS_BAND].key), groups={})
    for group, cases in groups(world).items():
        if args.groups and group not in args.groups:
            continue
        spells = cases[0][1][0].spells
        played = {}
        for name, arm in arms(group, keys, world.bands[le.BOSS_BAND].key, seals, spells).items():
            played[name] = play(cases, arm, args.runs)
        data["groups"][group] = dict(weights=[w for w, _ in cases], arms=played,
                                     sizes=[len(enc.mobs) for _, (_, enc, _) in cases])
        args.out.write_text(json.dumps(data), encoding="utf-8")
        print(group, "done", flush=True)
    print(report(data))


if __name__ == "__main__":
    main()
