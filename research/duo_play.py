"""What to wear and press while questing alone or with one priest who heals you and attacks: the activities as played.

    python -m research.duo_play --setups SETUPS.json --inputs EXPORT.json --sv SAVE.lua --rotation RotationData.lua
        [--only "duo quest" ...] [--sizes 1 2 3 4 5] [--json OUT.json] [--out OUT.md]

Decision: which gear, blessings, aura, seal, order and pull size to use outdoors, alone and with the priest. SETUPS.json holds
the enemies, the priest and the pauses measured in outdoor logs and stays on the PC. situations() turns it into solo_play Kits,
which other studies can use too. Method, assumptions and limits: research/docs/duo-play.md. Nothing in the game changes.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, replace
import json
from pathlib import Path
import re
from statistics import fmean

from model import model_modes
from model import pull_sim as ps
from model.pull_healer import sized_for
from pipeline import fpl_common, fpl_sv, healer_observations
from pipeline.generated import write_atomic
from pipeline.replay_experiment import load_orders
from research import solo_play as solo

# The combat panel's order when you are alone (addon RotationSolo.lua, 24 December 2026).
PANEL = ps.JUDGE, ps.SWIFT, ps.SHIELD, ps.STRIKE, ps.FURY, ps.GROUND


def _spread(counts):
    """((1, 1, 1, 2, ...)) from {"1": 3, "2": 1}. "4+" counts as 4."""
    return tuple(n for k, times in sorted(counts.items()) for n in [int(k.rstrip("+"))] * times)


def partner_of(found, hp, wisdom=0.):
    """A priest of the setups file as a solo_play.Partner. "healer" there replaces fields of the healer fitted on dungeon
    pulls."""
    healer = healer_observations.GROUP_HEALER
    seen = {k: tuple(v) if isinstance(v, list) else v for k, v in (found.get("healer") or {}).items()}
    return solo.Partner(
        healer=sized_for(replace(healer, **seen), hp), mana=found["mana"], dps=found["dps"], cleave=found["cleave"], price=1 / found["damage_per_mana"],
        wand=found["wand_dps"], delay=found["first_damage_s"], regen=found["regen_per_s_between"],
        active=found["regen_per_s_fighting"], drink=found["drink_per_s"], sits=found["drinks_under_share"],
        hits=found["hits_per_s"], gifts={solo.KINGS: 0., solo.WISDOM: wisdom})


def blessing_mana(ch):
    """Mana a second that your Blessing of Wisdom gives."""
    text = (ch.spells.get(solo.WISDOM) or {}).get("tooltip") or ""
    found = re.search(r"(\d+) mana every 5", text)
    return float(found[1]) / 5 if found else 0.


def situations(data, db, consts, setups):
    """({name: Kit}, rotation_character.Character). Each priest of the setups file has a
    name, such as "duo", and brings Fortitude. "solo" has your own buffs only."""
    groups = setups["enemies"]
    near = [*groups["ordinary"], *setups.get("older_ordinary", ())]
    pauses, sizes = setups["pauses"], setups["enemies_per_fight"]
    alone, ch = solo.solo_kit(data, db, consts, near)
    grouped, there = solo.solo_kit(data, db, consts, near, "planned")
    wisdom = blessing_mana(there)
    alone = replace(alone, pauses=tuple(pauses["solo"]), counts=_spread(sizes["solo"]))
    grouped = replace(grouped, pauses=tuple(pauses["duo"]), counts=_spread(sizes["duo"]))
    out = {}
    played = [("solo", alone)]
    for name, found in setups["priests"].items():
        played.append((name, replace(grouped, partner=partner_of(found, grouped.setup.char["HP"], wisdom))))
    for name, kit in played:
        out[f"{name} quest"] = kit
        if groups["demon"]:
            out[f"{name} demons"] = replace(kit, enemies=tuple(groups["demon"]))
        if groups["elite"]:
            out[f"{name} elites"] = replace(kit, enemies=tuple(groups["elite"]), size=1)
    return out, ch


def plans(orders, setup):
    """{name: Plan} to compare: what the panel shows in a group, what it shows alone, and what you pressed in the
    outdoor fights of 25 December 2026 beside the priest."""
    with_wrath = solo.Play((*PANEL, ps.HAMMER), solo.RETRIBUTION, spare=.4)
    pack = solo.Play(PANEL, solo.RETRIBUTION, spare=.4)
    usual = solo.Play((ps.JUDGE, ps.SHIELD, ps.SWIFT, ps.STRIKE, ps.FURY), solo.DEVOTION, opener=ps.FURY)
    return dict(played=solo.Plan(usual, replace(usual, order=(*usual.order, ps.GROUND))),
                group=solo.installed_plan(orders, setup), alone=solo.Plan(with_wrath, pack))


def row(trials, name, kit, plan, rolls=2):
    """What one plan does in one situation, in fights and seconds. absent: the same surprise with the priest gone."""
    absent = replace(kit, partner=None)
    played, stressed, left = trials.play([(name, "routes", kit, plan, rolls), (name, "stressed", kit, plan, rolls),
                                          (f"{name}, priest absent", "stressed", absent, plan, rolls)])
    lows = sorted(x for r in played for x in r["lows"])
    each, pause = (fmean(r[k] for r in played) for k in ("each", "paused"))
    partners = [x for r in played for x in r["partners"]]
    return dict(each=each, sitting=fmean(r["sitting"] for r in played), pause=pause, an_hour=3600 / (each + pause),
                deaths=100 * sum(r["died"] for r in played) / len(lows), low=lows[len(lows) // 20], stressed=stressed,
                absent=left, risk=fmean(r["risk"] for r in played), healing=fmean(r["healed"] for r in played),
                partner=fmean(partners) if partners else None)


HEAD = ("| | Fight and sit, s | Sit, s | Pause, s | Fights an hour | Deaths in 100 | Health left, worst of 20 | "
        "With more joining | Then without the priest | Seconds an enemy prefers the priest | Priest's mana after |")


def told(name, r):
    gone = f"{r['absent'][0]:.0%}, {r['absent'][1]:.1%} die"
    mana = "" if r["partner"] is None else f"{r['partner']:.0%}"
    return (f"| {name} | {r['each']:.1f} | {r['sitting']:.1f} | {r['pause']:.0f} | {r['an_hour']:.0f} | {r['deaths']:.1f} | "
            f"{r['low']:.0%} | {r['stressed'][0]:.0%}, {r['stressed'][1]:.1%} die | {gone} | {r['risk']:.1f} | {mana} |")


def study(trials, ch, data, name, kit, starts):
    """(Markdown lines, JSON) for one situation: the starting plans, the best plan, every change next to it, gear, stats."""
    rows = {k: row(trials, f"{name} start", kit, p) for k, p in starts.items()}
    found = solo.study(trials, ch, kit, starts["alone"], data, fmean(kit.pauses) if kit.pauses else kit.pause)
    best = found["best"]
    rows["best"] = row(trials, best.name, best.kit, best.plan)
    lines = [f"# {name}", "", HEAD, "|---|" + "---:|" * 10, *(told(k, r) for k, r in rows.items()), ""]
    lines += [x.replace("## ", "## Search, ", 1) if x.startswith("## ") else x for x in solo._lines(found)]
    facts = dict(rows=rows, plan=asdict(best.plan), made=found["made"], gear=found["gear"], gain=found["gain"],
                 tried=found["tried"], swapped=found["swapped"], stats=found["stats"])
    return lines, facts


def harder(kit, factor):
    """The kit with enemies that hit this many times as hard."""
    return replace(kit, enemies=tuple(dict(e, raw=e["raw"] * factor, other=e["other"] * factor) for e in kit.enemies))


def tempo(trials, name, kit, plan, pauses=(5., 15., 30., 60., 120.)):
    """The same plan with every pause cut or stretched to a fixed length."""
    lines = [f"# {name}: pauses", "", HEAD, "|---|" + "---:|" * 10]
    facts = {p: row(trials, f"{name}, {p:g} s pauses", replace(kit, pauses=(), pause=p), plan) for p in pauses}
    return [*lines, *(told(f"{p:g} s", r) for p, r in facts.items()), ""], facts


def pull_sizes(trials, name, kit, plan, sizes):
    """Each number of enemies at once, with the plan as it is and with its own best plan, and one after the other."""
    lines = [f"# {name}: enemies at once", "", HEAD.replace("| |", "| Enemies, plan |", 1), "|---|" + "---:|" * 10]
    facts = {}
    for size in sizes:
        sized = replace(kit, size=size, gather=solo.GATHER)
        label = f"{name} x{size}"
        mean = fmean(t for r in trials.play([(label, "routes", sized, plan, 0)])[0] for k in ("one", "pack") for t in r[k])
        sized = replace(sized, joins=(mean / 2, mean / 2))
        best, made, _ = solo.improve(trials, solo.Option("today", f"{label} joined", sized, plan), solo.changes)
        found = {"same": row(trials, best.name, sized, plan), "best": row(trials, best.name, sized, best.plan),
                 "best, hits 1.3 times": row(trials, f"{best.name}, harder", harder(sized, 1.3), best.plan)}
        if size > 1:
            single = replace(kit, size=1, apart=size, gather=solo.GATHER)
            found["one after the other"] = row(trials, f"{label} in turn", single, plan)
            for r in found.values():        # an_hour counts fights
                r["enemies_an_hour"] = r["an_hour"] * (size if r is not found["one after the other"] else 1)
        facts[size] = dict(found, made=made, plan=asdict(best.plan))
        lines += [told(f"{size}, {k}", r) for k, r in found.items()] + [f"| {size}: {'; '.join(made) or 'no change'} |"
                                                                       + " |" * 10]
    return [*lines, ""], facts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--setups", type=Path, required=True)
    parser.add_argument("--inputs", type=Path, required=True, help="the export to use")
    parser.add_argument("--sv", type=Path, required=True, help="the save that holds the export's snapshot")
    parser.add_argument("--rotation", type=Path, required=True)
    parser.add_argument("--only", nargs="+", help="names of situations (default: all)")
    parser.add_argument("--sizes", type=int, nargs="+", default=[], help="also compare these numbers of enemies at once")
    parser.add_argument("--json", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    consts = fpl_common.load_constants()
    setups = json.loads(args.setups.read_text(encoding="utf-8"))
    data = model_modes.load_inputs(args.inputs)
    kits, ch = situations(data, fpl_sv.load_sv(args.sv), consts, setups)
    lines, facts = [], {}
    with solo.Trials() as trials:
        for name, kit in kits.items():
            if args.only and name not in args.only:
                continue
            starts = plans(load_orders(args.rotation), kit.setup)
            found, facts[name] = study(trials, ch, data, name, kit, starts)
            lines += found
            best = solo.Plan(**{k: solo.Play(**v) if k in ("one", "pack") else v for k, v in facts[name]["plan"].items()})
            found, facts[name]["pauses"] = tempo(trials, name, kit, best)
            lines += found
            if args.sizes:
                found, facts[name]["sizes"] = pull_sizes(trials, name, kit, starts["alone"], args.sizes)
                lines += found
            if args.json:
                write_atomic(args.json, json.dumps(facts, default=str) + "\n")
            if args.out:
                write_atomic(args.out, "\n".join(lines) + "\n")
    if not args.out:
        print("\n".join(lines))


if __name__ == "__main__":
    main()
