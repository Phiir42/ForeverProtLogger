"""What each buff, debuff and extra group damage that party members can bring is worth to you.

    python -m research.party_effects --inputs C:\\CharacterExport\\inputs\\auto --out effects.json
        [--level 55|60] [--arms "Mark of the Wild,Battle Shout+Thunder Clap,..."] [--rest 16] [--sample N] [--seeds 2]

Decision: which classes to look for in a group, which curse, totem or shout to ask for, and which blessing to cast on
yourself beside another paladin or a camp buff.

Every arm is a set of effects joined by "+", added to the planned character, who wears your own Kings, your aura and
the buffs in the export. All arms play the same pulls on the same random rolls (flip_trials.measured) and are judged by
survival cost, net threat and seconds. "seed" repeats everything on other rolls.

The effects' sizes are the game files' (assets/database/tooltips.json of github.com/wowsims/forever, read on 25 December
2026). The levels at which their ranks are learned are Classic's, which nobody has checked for every rank. An effect is
up for the whole pull and on every enemy it can reach, so each result is the most the effect can bring.
What a buff does for the other members is not simulated: give it as extra group damage ("Group damage 5% more").

The inputs folder is only read. The report holds no player, enemy or log names.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field, replace
import json
import math
from pathlib import Path

from model.ability_formulas import physical_share
from pipeline import gear_trials
from pipeline.generated import write_atomic
from research import blessings, flip_assumptions, flip_trials

NOTHING = "nothing"
SEED = 9700
# Attack power a melee swing gains or loses per damage per second (the game's rule for every weapon and creature).
AP_PER_DPS = 14
WINDFURY_CHANCE = .2
# Seconds between two pulls of a group run: 63% of a run is fighting (time objective study, 23 December 2026), and a
# pull lasts about 27 s.
REST = 16.


@dataclass(frozen=True)
class Effect:
    """points: item points on your sheet, before Kings and talents. crit: critical strike chance in %, melee and spells.
    ap_cut and hit_cut: attack power, and damage of each physical hit before armor, that enemies lose. slower: how much
    longer the enemies wait between swings, on at most `most` of them. armor_cut: armor every enemy loses. windfury:
    attack power of Windfury Totem's extra attacks, 0 without it. thorns: damage to an enemy for each swing that lands on
    you. group: the share by which the others' damage grows."""
    points: dict = field(default_factory=dict)
    crit: float = 0.
    ap_cut: float = 0.
    hit_cut: float = 0.
    slower: float = 0.
    most: int = 99
    armor_cut: float = 0.
    windfury: float = 0.
    thorns: float = 0.
    group: float = 0.


def _stats(n):
    return dict.fromkeys(("Strength", "Agility", "Stamina", "Intellect", "Spirit"), n)


def effects(level):
    """{name: Effect} with the ranks a party of your level has: those of 60, or the ones learned by 55."""
    top = level >= 60

    def at(sixty, before):
        return sixty if top else before
    return {
        "Power Word: Fortitude": Effect(dict(Stamina=at(70, 56))),
        "Mark of the Wild": Effect(dict(_stats(at(16, 14)), **{"Buff armor": at(385, 324)})),
        "Arcane Intellect": Effect(dict(Intellect=at(31, 22))),
        "Divine Spirit": Effect(dict(Spirit=at(40, 33))),
        "Blood Pact": Effect(dict(Stamina=at(54, 51))),
        "Battle Shout": Effect({"Attack power": at(139, 116)}),
        "Blessing of Might": Effect({"Attack power": at(133, 112)}),
        "Blessing of Wisdom": Effect(dict(MP5=at(40, 36))),
        "Strength of Earth": Effect(dict(Strength=at(53, 42))),
        "Grace of Air": Effect(dict(Agility=at(89, 77))),
        "Mana Spring": Effect(dict(MP5=at(25, 20))),
        "Windfury Totem": Effect(windfury=246),
        "Stoneskin": Effect(hit_cut=30),
        "Critical aura": Effect(crit=3),
        "Thorns": Effect(thorns=18),
        "Thunder Clap": Effect(slower=.2, most=4),
        "Demoralizing": Effect(ap_cut=204),
        "Curse of Weakness": Effect(hit_cut=37),
        "Insect Swarm": Effect({"Dodge (1%)": 2.}),
        "Faerie Fire": Effect(armor_cut=505),
        "Sunder Armor": Effect(armor_cut=at(2250, 1800)),
        "Group damage 5% more": Effect(group=.05),
        "Group damage 10% more": Effect(group=.10),
        "Group damage 10% less": Effect(group=-.10),
    }


def _hurt(mob, effect):
    """The enemy with its physical swings weaker by the lost attack power and the flat cut."""
    if not mob.physical_swing:
        return mob
    cut = effect.ap_cut / AP_PER_DPS * mob.speed + effect.hit_cut
    return replace(mob, swing=max(0., mob.swing - cut),
                   swing_bases=tuple(b if b is None else max(0., b - cut) for b in mob.swing_bases))


def _slowed(enc, effect):
    """The first `most` enemies swing less often and no harder. Recorded swings keep their pattern (respaced)."""
    k, mobs = 1 + effect.slower, []
    for i, m in enumerate(enc.mobs):
        if i >= effect.most or not m.swing_times:
            mobs.append(m if i >= effect.most else replace(m, speed=m.speed * k))
            continue
        count = max(1, round(len(m.swing_times) / k))
        # respaced keeps the damage per second and makes each swing larger by the same factor, which is taken back.
        spaced, size = flip_assumptions.respaced(m, count), len(m.swing_times) / count
        mobs.append(replace(spaced, swing=m.swing, speed=m.speed * k,
                            swing_bases=tuple(b if b is None else b / size for b in spaced.swing_bases)))
    return replace(enc, mobs=tuple(mobs))


def _more_damage(mob, factor):
    party = mob.party
    return mob if party is None else replace(mob, party=replace(
        party, totals=tuple(x * factor for x in party.totals), tail_dps=party.tail_dps * factor))


def _extra_attacks(sheet, enc, attack_power):
    """Windfury Totem's extra attacks at their mean rate: a fifth of the main-hand swings that land, evenly spread."""
    c, target = sheet.char, enc.mobs[0]
    speed = c.get("W_SPEED") or c["SPEED"]
    table = sheet.table(target.level)
    lands = 1 - table["own_miss"] - table["mob_dodge"] - table["mob_parry"]
    gap = c["SPEED"] / (WINDFURY_CHANCE * lands)
    armor = max(0., (target.armor or 0.) + sheet.values.get("ENEMY_ARMOR", 0.))
    hit = ((c["W_MIN"] + c["W_MAX"]) / 2 + attack_power / AP_PER_DPS * speed) * physical_share(armor, c["LEVEL"])
    hits = tuple(((k + .5) * gap, hit * (1 + c["CRIT"] / 100)) for k in range(int(enc.max_seconds / gap)))
    return replace(enc, extra_hits=tuple(sorted((*enc.extra_hits, *hits))))


def applied(ch, cases, effect, rest=0.):
    """The cases with one effect on you, on the enemies and on the others' damage. A pull opens with the same share of
    the changed mana pool (blessings.blessed) and with the mana that the change restores in the `rest` seconds before."""
    points = dict(effect.points)
    armor = points.pop("Buff armor", 0.)
    if points:
        cases = [(w, (new, enc, gear_trials.rested(start, old, new, rest)))
                 for (w, (new, enc, start)), (_, (old, _, _)) in zip(blessings.blessed(ch, cases, points), cases, strict=True)]
    delta = {k: v for k, v in dict(ARMOR=armor, CRIT=effect.crit, SCRIT=effect.crit).items() if v}
    out = []
    for w, (sheet, enc, start) in cases:
        if delta:
            sheet = gear_trials.changed(sheet, delta, 1)
        if effect.armor_cut:
            sheet = replace(sheet, values=dict(sheet.values, ENEMY_ARMOR=sheet.values.get("ENEMY_ARMOR", 0.)
                                               - effect.armor_cut))
        if effect.slower:
            enc = _slowed(enc, effect)
        if effect.ap_cut or effect.hit_cut:
            enc = replace(enc, mobs=tuple(_hurt(m, effect) for m in enc.mobs))
        if effect.group:
            enc = replace(enc, mobs=tuple(_more_damage(m, 1 + effect.group) for m in enc.mobs))
        if effect.windfury:
            enc = _extra_attacks(sheet, enc, effect.windfury)
        if effect.thorns:
            enc = replace(enc, thorns=enc.thorns + effect.thorns)
        out.append((w, (sheet, enc, start)))
    return out


def catalog(ch, level):
    """effects(level) and your own blessing exchanged: another in place of Kings, or beside a camp's 8% to all stats,
    which shares its place with Kings (the larger counts)."""
    out = effects(level)
    own = blessings.own_changes(ch)
    out |= {f"Kings to {name.removeprefix('Blessing of ')}": Effect(points) for name, points in own.items()
            if name != blessings.KINGS}
    lost = own[blessings.OFF]
    camp = {k: v * .2 for k, v in lost.items()}      # 2 of the 10% are lost
    out["Camp 8% without a blessing"] = Effect(camp)
    for name, points in own.items():
        if name not in (blessings.KINGS, blessings.OFF):
            gain = {k: points.get(k, 0.) - lost.get(k, 0.) + camp.get(k, 0.) for k in {*points, *lost}}
            out[f"Camp 8% and {name.removeprefix('Blessing of ')}"] = Effect(gain)
    return out


def arm(ch, cases, name, known, rest=0.):
    for part in name.split("+"):
        part = part.strip()
        if part and part != NOTHING:
            cases = applied(ch, cases, known[part], rest)
    return cases


def study(ch, world, names, known, seeds=2, rest=0.):
    """{band: {arm: [row per seed]}}, each arm against the first one, `nothing`."""
    for part in {p.strip() for n in names for p in n.split("+")} - {NOTHING, *known}:
        raise ValueError(f"No effect is called {part!r}. Known: {', '.join(known)}")
    out = {}
    for band_name, band in world.bands.items():
        arms = [arm(ch, band.cases, n, known, rest) for n in (NOTHING, *names)]
        found = [blessings.played(world, band, arms, SEED + 400 * s) for s in range(seeds)]
        rows = {}
        for i, name in enumerate((NOTHING, *names)):
            rows[name] = [compared(rows_of[i], rows_of[0]) for rows_of in found]
        out[band_name] = dict(pulls=len(band.cases), arms=rows)
        print(band_name, "done", flush=True)
    return out


def compared(row, base):
    """An arm's row with its changes against the arm without effects, in % of that arm's value."""
    def change(key):
        return 100 * (row[key] / base[key] - 1) if base[key] else math.nan
    return dict({k: row[k] for k in ("cost", "value", "seconds", "healer_mana", "lowest", "group_taken", "taken", "died",
                 "dps", "hp", "runs")},
                cost_change=change("cost"), cost_change_se=100 * row["cost_se"] / base["cost"],
                threat_change=change("value"), threat_change_se=100 * row["value_se"] / abs(base["value"]),
                seconds_change=row["seconds"] - base["seconds"])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inputs", type=Path, required=True, help="the folder flip_maps reads; only read")
    ap.add_argument("--level", type=int, default=55, help="the party's level, which sets the ranks of its buffs")
    ap.add_argument("--arms", help='comma-separated sets of effects joined by "+"; default every effect alone')
    ap.add_argument("--rest", type=float, default=REST, help="seconds between pulls in which mana comes back")
    ap.add_argument("--sample", type=int, help="at most this many pulls of each size")
    ap.add_argument("--seeds", type=int, default=2)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    if args.out.resolve().is_relative_to(args.inputs.resolve()):
        ap.error("write the report outside the inputs folder")
    files = flip_trials.find(args.inputs)
    ch = blessings.character(files)
    known = catalog(ch, args.level)
    names = [n.strip() for n in args.arms.split(",")] if args.arms else list(known)
    found = study(ch, flip_trials.load(files, sample=args.sample, gear=False), names, known, args.seeds,
                  args.rest)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(args.out, json.dumps(dict(level=args.level, bands=found), indent=1))


if __name__ == "__main__":
    main()
