#!/usr/bin/env python3
"""Value the item lines that change a paladin ability (model/paladin_mods.py) on the event simulator.

Each modifier is played on the pulls talent_events.py plays: the complete recorded and projected pulls of the 1, 2-4
and 5+ attacker bands near your level and the single boss pulls, with the group healer, each band's installed order
and the pulls' level weights, paired seeds. Its value against your saved build is talent_events.Scorer's, in Stamina
equivalents per band. Every value is divided by what a point of Stamina saves in the band, so that unit is played
with more runs; a band where it isn't clearly above 0 gets no values (paladin_mods.value then takes other bands). The modifiers valued are those of the effect lines model/line_values.py ships for your level
(candidate lists and catalog items within 10 levels), each at the amounts its lines give.

How a modifier changes the simulator (pull_rules.Setup and Spell):
- cooldown, cost_pct, cost, cast_time, stun, flee, heal_add: the spell's own field; a spell you don't have (Holy
  Shock, Repentance, Cleanse when no order casts it) changes nothing, so its value is 0.
- heal_crit and crit: the heal's or the damage's range times 1 + chance x 0.5 (a critical heal or hit is 1.5 times).
- judge_damage_pct: Seal of Fury's Judgement (JOF_BASE and its spell power coefficient C_JOF).
- judge_duration_pct: Judgement of the Crusader's, Wisdom's and Light's seconds on the target.
- seal_s: the seals' seconds; forbearance_s: Forbearance's seconds; crusader_power and crusader_ap: Judgement of the
  Crusader's Holy bonus and Seal of the Crusader's attack power; light_judged_heal: Judgement of Light's heal.
- strike_cd_beast: Holy Strike's cooldown shorter by the seconds x Judgements per Holy Strike cooldown x the share
  of the pull's enemies that are Beasts.
- shock_light_cast: Holy Light's cast shorter by the seconds when you have Holy Shock.
- shield_block_pct: block value times 1 + percent / 100 on blocks while Holy Shield is up.

Writes JSON {"snapshot", "level", "runs", "method", "bands": {band: {"<mod>=<amount>": Stamina equivalents}}, "errors":
{...} (standard errors from the simulator's dice, the unit's included), "units": {band: [unit, standard error]},
"reasons": {"<mod>=<amount>": why it is worth nothing}},
the file item_effects.rates reads (inputs/auto/ability-modifiers.json by default), and a Markdown report.

Usage: python pipeline/modifier_events.py --inputs EXPORT.json --history inputs/auto/dungeon-history.json
       --rotation RotationData.lua [--sv SV] [--runs 2] [--out inputs/auto/ability-modifiers.json] [--report out.md]
"""
import argparse
import json
import math
from dataclasses import replace
from pathlib import Path
import sys

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import fpl_common
from model import line_values
from model import paladin_mods
from model import pull_sim as ps
from pipeline import talent_history as te
from pipeline.generated import write_atomic

RUNS = 2                 # runs per pull and modifier: a build time judgement (the report gives standard errors)
BOSS_RUNS = 10           # the same for single bosses, whose pulls are few and cheap to play
# Runs per pull for the unit, by band. SIMULATED at level 54: with 2 runs it varied by 21 to 42% from one set of dice to
# the next, at level 60 by 56% on bosses, where 6 of 100 sets put it below 0. These runs bring that to about 10%.
UNIT_RUNS = {"Single boss": 80}
UNIT_RUNS_PACKS = 20
SEAL_NAMES = (ps.FURY, ps.CRUSADER, ps.WISDOM, ps.LIGHT, ps.JUSTICE_SEAL, ps.COMMAND)


def wanted(level):
    """{(mod, amount)} of the ability_mod records in the lines line_values ships for this level."""
    out = set()
    for _, effects in line_values.known_lines(level, judge=False):
        out |= {(e["mod"], e["amount"]) for e in effects if e["kind"] == "ability_mod"}
    return out


def _spells(spells, name):
    return [n for n in (SEAL_NAMES if name == "seals" else (name,)) if n in spells]


def _spell_change(spells, change, name, a):
    """The spells with one spell field changed."""
    out = dict(spells)
    for n in _spells(out, name):
        s = out[n]
        if change == "cooldown":
            s = replace(s, cooldown=max(0.0, s.cooldown - a))
        elif change == "cost_pct":
            s = replace(s, cost=s.cost * (1 - a / 100))
        elif change == "cost":
            s = replace(s, cost=max(0.0, s.cost - a))
        elif change == "cast_time":
            s = replace(s, cast_time=max(0.0, s.cast_time - a))
        elif change == "stun" and s.stun_seconds:
            s = replace(s, stun_seconds=s.stun_seconds + a)
        elif change == "flee" and s.flee_seconds:
            s = replace(s, flee_seconds=s.flee_seconds + a)
        elif change == "heal_add" and s.heal:
            s = replace(s, heal=(s.heal[0] + a, s.heal[1] + a))
        elif change == "heal_crit" and s.heal:
            f = 1 + a / 100 * 0.5
            s = replace(s, heal=(s.heal[0] * f, s.heal[1] * f))
        elif change == "crit" and s.holy_range:
            f = 1 + a / 100 * 0.5
            s = replace(s, holy_range=(s.holy_range[0] * f, s.holy_range[1] * f))
        out[n] = s
    return out


def apply(sheet, enc, mod, a):
    """(sheet, encounter) with one modifier of amount a (see the module docstring)."""
    change, _, name = mod.partition(":")
    if name:
        return replace(sheet, spells=_spell_change(sheet.spells, change, name, a)), enc
    if mod == "judge_damage_pct":
        values = dict(sheet.values)
        for k in ("JOF_BASE", "C_JOF"):
            values[k] = values[k] * (1 + a / 100)
        return replace(sheet, values=values), enc
    if mod == "judge_duration_pct":
        f = 1 + a / 100
        return replace(sheet, crusader_seconds=sheet.crusader_seconds * f, wisdom_seconds=sheet.wisdom_seconds * f,
                       light_seconds=sheet.light_seconds * f), enc
    if mod == "seal_s":
        return replace(sheet, seal_seconds=sheet.seal_seconds + a), enc
    if mod == "forbearance_s":
        return replace(sheet, forbearance_seconds=max(0.0, sheet.forbearance_seconds - a)), enc
    if mod == "crusader_power":
        return replace(sheet, crusader_power=sheet.crusader_power + a), enc
    if mod == "crusader_ap":
        return replace(sheet, crusader_ap=sheet.crusader_ap + a), enc
    if mod == "shield_block_pct":
        return replace(sheet, shield_block_pct=sheet.shield_block_pct + a), enc
    if mod == "light_judged_heal":
        return replace(sheet, light_judged_heal=sheet.light_judged_heal + a), enc
    if mod == "strike_cd_beast":
        spells = dict(sheet.spells)
        if ps.STRIKE in spells and ps.JUDGE in spells and enc.mobs:
            beasts = sum(1 for m in enc.mobs if m.creature_type == "Beast") / len(enc.mobs)
            s, j = spells[ps.STRIKE], spells[ps.JUDGE]
            cut = a * beasts * s.cooldown / max(j.cooldown, 1e-9)
            spells[ps.STRIKE] = replace(s, cooldown=max(s.gcd, s.cooldown - cut))
        return replace(sheet, spells=spells), enc
    if mod == "shock_light_cast":
        if ps.HOLY_SHOCK in sheet.spells:
            return replace(sheet, spells=_spell_change(sheet.spells, "cast_time", ps.HOLY_LIGHT, a)), enc
        return sheet, enc
    raise ValueError(f"unknown ability modifier {mod!r}")


CRUSADER_MODS = ("crusader_power", "crusader_ap", "judge_duration_pct")


class ModifierEvents(te.Events):
    """talent_events.Events that also applies one ability modifier to every pull. A Seal of the Crusader modifier
    also plays each order with Seal of the Crusader first, since the installed orders may leave it out; the scorer
    takes the band's best order, and value_all lets the base build choose from the same orders, so the modifier is worth
    what it adds and not what opening with Seal of the Crusader does without it."""
    modifier: tuple[str, float] | None = None

    def orders_for(self, b, spells):
        out = super().orders_for(b, spells)
        if self.modifier and self.modifier[0] in CRUSADER_MODS and ps.CRUSADER in spells:
            out += [(ps.CRUSADER,) + o for o in out if ps.CRUSADER not in o]
        return out

    def build_case(self, sheet, enc, ranks, stamina=0.0):
        sheet, enc = super().build_case(sheet, enc, ranks, stamina)
        if self.modifier:
            sheet, enc = apply(sheet, enc, *self.modifier)
        return sheet, enc


def measure_units(events, ranks, lam):
    """{band: (% of survival cost a point of Stamina saves with the base build's best order, its standard error)}."""
    own = {name: b.get("runs") for name, b in events.bands.items()}
    for name, b in events.bands.items():
        b["runs"] = UNIT_RUNS.get(name, UNIT_RUNS_PACKS)
    base, more = events.run(ranks), events.run(ranks, stamina=events.stamina_hp)
    for name, b in events.bands.items():
        b["runs"] = own[name] or events.runs
    scorer, out = te.Scorer(events, more, lam), {}
    for name in events.bands:
        best = scorer.reference(name, base)
        rows, other = base[name][best], more[name][best]
        cost, less = (te.summary(r, events.mana_value)["cost"] for r in (rows, other))
        out[name] = (100 * math.log(cost / less) / te.STAMINA_STEP,
                     100 * te.paired_se(rows, other) / cost / te.STAMINA_STEP)
    return out


def value_all(inputs, sv, history, rotation, runs=RUNS, mods=None):
    """(context, events, {band: {key: value}}, {band: {key: standard error}}, {band: (unit, standard error)}) for the
    modifiers (default: wanted()). A band whose unit isn't 2 standard errors above 0 is left out."""
    ctx = te.tp.make_context(inputs, sv, te.tp.MOBS, None, None, te.tp.STEP, False, None, 1.0)
    events = ModifierEvents(ctx, history, rotation, runs, boss=True)
    level = int(ctx.base.char["LEVEL"])
    mods = sorted(mods if mods is not None else wanted(level))
    saved = dict(ctx.saved)
    if te.le.BOSS_BAND in events.bands:
        events.bands[te.le.BOSS_BAND]["runs"] = max(runs, BOSS_RUNS)
    units = measure_units(events, saved, ctx.lam)
    events.bands = {b: v for b, v in events.bands.items() if units[b][0] > 2 * units[b][1]}
    if not events.bands:
        raise ValueError("Stamina saves no measurable survival cost in any band")
    base = events.run(saved)
    scorer = te.Scorer(events, None, ctx.lam, {b: unit for b, (unit, _) in units.items()})
    if any(mod in CRUSADER_MODS for mod, _ in mods):
        events.modifier = ("crusader_power", 0.0)     # the saved build, with the orders these modifiers are played on
        crusader_base = events.run(saved)
    bands: dict[str, dict[str, float]] = {b: {} for b in events.bands}
    errors: dict[str, dict[str, float]] = {b: {} for b in events.bands}
    for mod, a in mods:
        events.modifier = (mod, a)
        per = scorer.bands(events.run(saved), crusader_base if mod in CRUSADER_MODS else base)
        k = paladin_mods.key(dict(mod=mod, amount=a))
        for b, row in per.items():
            bands[b][k] = round(row["value"], 3)
            unit, unit_se = units[b]
            errors[b][k] = round(math.hypot(row["value_se"], row["value"] * unit_se / unit), 3)
    events.modifier = None
    return ctx, events, bands, errors, units


def _cast(events, name, mod):
    """Whether any order a band plays with this modifier casts the spell."""
    if mod in CRUSADER_MODS:
        return True
    names = set(_spells({n: 1 for b in events.bands.values() for n in b["cases"][0][1][0].spells}, name))
    return bool(names & {n for b in events.bands.values() for o in b["orders"] for n in o})


def reasons(events, bands):
    """{key: reason} for the modifiers worth nothing in every band: why the simulated pulls don't gain from it."""
    out = {}
    for k in sorted({k for b in bands.values() for k in b}):
        if any(b.get(k) for b in bands.values()):
            continue
        mod = k.split("=", 1)[0]
        name = mod.partition(":")[2] or {"crusader_power": ps.CRUSADER, "crusader_ap": ps.CRUSADER,
                                         "light_judged_heal": ps.LIGHT,
                        "shock_light_cast": ps.HOLY_SHOCK, "shield_block_pct": ps.SHIELD}.get(mod)
        if name and not _cast(events, name, mod):
            out[k] = f"your simulated pulls don't cast {'your seals' if name == 'seals' else name}"
        elif mod == "strike_cd_beast":
            out[k] = "no Beasts known in your simulated pulls (dungeons hide creature types)"
        else:
            out[k] = "no gain in your simulated pulls"
    return out


def report(ctx, events, bands, errors, units):
    keys = sorted({k for b in bands.values() for k in b})
    lines = ["# Ability modifiers on the event simulator", "",
             f"Level {ctx.base.char['LEVEL']:g}, snapshot {ctx.base.snap['id']}; "
             + "; ".join(f"{b}: {len(events.bands[b]['cases'])} pulls" for b in events.bands)
             + f". {events.runs} runs per pull ({max(events.runs, BOSS_RUNS)} on single bosses), paired with the saved build.",
             "", "A point of Stamina saves this % of survival cost (standard error): "
             + "; ".join(f"{b}: {unit:.3f} ({se:.3f}){'' if b in bands else ', too uncertain, so left out'}"
                         for b, (unit, se) in units.items()) + ".", "",
             "Stamina equivalents per band (standard error from the simulator's dice, the unit's included).", "",
             "| Modifier | " + " | ".join(bands) + " |", "|---|" + "---:|" * len(bands)]
    for k in keys:
        lines.append(f"| {k} | " + " | ".join(f"{bands[b].get(k, 0):+.2f} ({errors[b].get(k, 0):.2f})"
                                               for b in bands) + " |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--inputs", type=Path, required=True, help="the model export (fpl_export.py JSON)")
    ap.add_argument("--sv", type=Path, help="SavedVariables file (default: the export's)")
    ap.add_argument("--history", type=Path, required=True, help="dungeon-history.json")
    ap.add_argument("--rotation", type=Path, required=True, help="the installed RotationData.lua")
    ap.add_argument("--runs", type=int, default=RUNS, help="runs per pull and modifier")
    ap.add_argument("--out", type=Path, default=fpl_common.ABILITY_MODS, help="the JSON table item_effects reads")
    ap.add_argument("--report", type=Path, help="also write a Markdown report")
    args = ap.parse_args(argv)
    try:
        ctx, events, bands, errors, units = value_all(args.inputs, args.sv, args.history, args.rotation, args.runs)
    except (ValueError, OSError, KeyError, fpl_common.Stop) as exc:
        ap.exit(2, f"Cannot value the ability modifiers: {exc!r}\n")
    data = dict(snapshot=ctx.base.snap["id"], level=ctx.base.char["LEVEL"], runs=args.runs, method=paladin_mods.METHOD,
                bands=bands, errors=errors,
                units={b: [round(x, 5) for x in unit] for b, unit in units.items()}, reasons=reasons(events, bands))
    write_atomic(args.out, json.dumps(data, indent=1, sort_keys=True))
    text = report(ctx, events, bands, errors, units)
    if args.report:
        write_atomic(args.report, text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
