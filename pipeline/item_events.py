#!/usr/bin/env python3
"""Score one item swap on the event simulator: the item's stats and its procs played on the pulls talent_events.py
plays (the complete recorded and projected pulls of the 1, 2-4 and 5+ attacker bands near your level and the single
boss pulls), with the group healer, each band's installed order and paired seeds.

The swap's stat changes go onto each pull's sheet through the rate model's conversions (stat_steps: Strength to
attack power and block value, Stamina to health, Defense to avoidance and armor with Toughness, as
gear_comparison.changed applies them). The new item's procs that the simulator plays (pull_rules.item_procs: damage,
heals, mana, per-hit reductions and extra attacks) are added to the worn items' procs and the
old item's are taken off. Item damage counts as damage and threat like any other. The value is talent_events.Scorer's,
in Stamina equivalents per band, and per boss for the single boss band.

Usage: python pipeline/item_events.py --inputs EXPORT.json --history inputs/auto/dungeon-history.json
       --rotation RotationData.lua --stats "Armor=181,Strength=12,Stamina=5,Defense=-7,Spell power=-7"
       [--line "Equip: Deals 20 to 30 Physical damage every time you block."] [--old-line ...]
       [--talent Shieldsworn] [--runs 4] [--report out.md]
"""
import argparse
from collections import Counter, defaultdict
from dataclasses import replace
import math
from pathlib import Path
import sys

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import fpl_common
from pipeline import gear_trials
from model import item_effects
from model import pull_rules
from pipeline import talent_history as te
from pipeline.generated import write_atomic


def parse_stats(text):
    """{"Armor": 181.0, ...} from "Armor=181,Strength=12"."""
    out = {}
    for part in filter(None, (p.strip() for p in (text or "").split(","))):
        name, _, v = part.partition("=")
        out[name.strip()] = float(v)
    return out


def sheet_delta(steps, stats):
    """The sheet change (stat_steps keys) of an item's stat changes."""
    delta: defaultdict[str, float] = defaultdict(float)
    for name, amount in stats.items():
        if name not in steps:
            raise ValueError(f"no stat step for {name!r}; known: {', '.join(sorted(steps))}")
        per, _ = steps[name]
        for key, v in per.items():
            delta[key] += v * amount
    return dict(delta)


def procs_of(lines, speed, item_id=None):
    """Use the same client proc rates for candidate and worn gear. Reject partial comparisons."""
    procs = []
    for text in lines:
        effects = item_effects.with_known_rate(item_effects.parse(text), item_id)
        if not effects:
            raise ValueError(f"unrecognized item effect: {text}")
        for effect in effects:
            played = pull_rules.item_procs([effect], speed)
            if not played:
                reason = effect.get("reason") or f"no event rule for {effect.get('trigger')} {effect.get('kind')}"
                raise ValueError(f"{text}: {reason}")
            procs.extend(played)
    return tuple(procs)


class ItemEvents(te.Events):
    """talent_events.Events with one item swap applied to every pull when swap is set."""
    added_procs: tuple[pull_rules.ItemProc, ...]
    swap: tuple[dict[str, float], tuple[pull_rules.ItemProc, ...], tuple[str, ...]] | None = None

    def build_case(self, sheet, enc, ranks, stamina=0.0):
        sheet, enc = super().build_case(sheet, enc, ranks, stamina)
        if self.swap:
            stats, added, removed = self.swap
            steps = self.ctx.base.model.stat_steps(sheet.char, {}, sheet.talents, sheet.values)
            sheet = gear_trials.changed(sheet, sheet_delta(steps, stats), 1)
            remaining = Counter(removed)
            kept = []
            for proc in sheet.item_procs:
                if remaining[proc.name]:
                    remaining[proc.name] -= 1
                else:
                    kept.append(proc)
            sheet = replace(sheet, item_procs=tuple(kept) + added)
        return sheet, enc


def _boss(enc):
    return next((m.name for m in enc.mobs if m.boss), None) or max(enc.mobs, key=lambda m: m.hp or 0).name


def per_boss(events, scorer, metrics, base, band=te.le.BOSS_BAND):
    """{boss name: (value, pulls)} in the single boss band, each against the base build's reference order."""
    if band not in metrics:
        return {}
    ref = scorer.reference(band, base)
    names = [_boss(enc) for _, (_, enc, _) in events.bands[band]["cases"]]
    mv = events.mana_value
    s_all = te.summary(scorer.stamina[band][ref], mv)
    b_all = te.summary(base[band][ref], mv)
    s1 = 100 * math.log(b_all["cost"] / s_all["cost"]) / te.STAMINA_STEP
    k = max(range(len(metrics[band])), key=lambda i: scorer.bands({band: [metrics[band][i]]},
                                                                    {band: base[band]})[band]["value"])
    out = {}
    for name in sorted(set(names)):
        idx = [i for i, n in enumerate(names) if n == name]
        b = te.summary([base[band][ref][i] for i in idx], mv)
        m = te.summary([metrics[band][k][i] for i in idx], mv)
        surv = 100 * math.log(b["cost"] / m["cost"])
        thr = 100 * (m["net"] / b["net"] - 1)
        out[name] = ((b_all["scale"] * surv + scorer.lam * thr) / (b_all["scale"] * s1), surv / s1, thr, len(idx))
    return out


def value(inputs, sv, history, rotation, stats, lines, old_lines=(), talents=(), runs=4,
          *, item_id=None, old_id=None):
    ctx = te.tp.make_context(inputs, sv, te.tp.MOBS, None, None, te.tp.STEP, False, None, 1.0)
    events = ItemEvents(ctx, history, rotation, runs, boss=True)
    ranks = dict(ctx.saved)
    for t in talents:
        ranks[t] = ranks.get(t, 0) + 1
    base = events.run(ranks)
    scorer = te.Scorer(events, events.run(ranks, stamina=events.stamina_hp), ctx.lam)
    speed = ctx.base.char.get("W_SPEED") or ctx.base.char.get("SPEED") or 2.0
    events.added_procs = procs_of(lines, speed, item_id)
    removed = tuple(p.name for p in procs_of(old_lines, speed, old_id))
    events.swap = (stats, events.added_procs, removed)
    metrics = events.run(ranks)
    bands = scorer.bands(metrics, base)
    bosses = per_boss(events, scorer, metrics, base)
    events.swap = None
    return ctx, events, bands, bosses


def report(ctx, events, bands, bosses, stats, lines, talents):
    out = ["# Item swap on the event simulator", "",
           f"Level {ctx.base.char['LEVEL']:g} sheet, snapshot {ctx.base.snap['id']}"
           + (f", with {', '.join(talents)} added" if talents else "") + f"; {events.runs} runs per pull.",
           "Stats: " + ", ".join(f"{k} {v:+g}"
                                 for k, v in stats.items()) + (". Lines: " + " ".join(lines) if lines else ""),
           "", "Stamina equivalents (survival part in Stamina, threat net of mana in percent, standard "
           "error of survival).",
           "", "| Band | Pulls | Value | Survival | Threat % | SE |", "|---|---:|---:|---:|---:|---:|"]
    if events.added_procs:
        out[4:4] = [f"Proc on {', '.join(p.triggers)} at {p.chance:.2%} per event, cooldown {p.cooldown:g} s."
                    for p in events.added_procs]
    for band, row in bands.items():
        out.append(f"| {band} | {len(events.bands[band]['cases'])} | {row['value']:+.1f} | {row['survival']:+.1f} | "
                   f"{row['threat']:+.1f} | {row['se'] * 100 / max(row['s1'], 1e-9):.1f} |")
    if bosses:
        out += ["", "| Boss | Pulls | Value | Survival | Threat % |", "|---|---:|---:|---:|---:|"]
        for name, (v, surv, thr, n) in bosses.items():
            out.append(f"| {name} | {n} | {v:+.1f} | {surv:+.1f} | {thr:+.1f} |")
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--inputs", type=Path, required=True, help="the model export (fpl_export.py JSON)")
    ap.add_argument("--sv", type=Path, help="SavedVariables file (default: the export's)")
    ap.add_argument("--history", type=Path, required=True, help="dungeon-history.json")
    ap.add_argument("--rotation", type=Path, required=True, help="the installed RotationData.lua")
    ap.add_argument("--stats", required=True, help='the swap\'s stat changes, "Armor=181,Strength=12"')
    ap.add_argument("--item-id", type=int, help="candidate item ID for its client proc rate")
    ap.add_argument("--old-id", type=int, help="replaced item ID for its client proc rate")
    ap.add_argument("--line", action="append", default=[], help="an effect line of the new item (repeatable)")
    ap.add_argument("--old-line", action="append", default=[], help="an effect line of the item it replaces")
    ap.add_argument("--talent", action="append", default=[], help="a talent point added to the saved build")
    ap.add_argument("--runs", type=int, default=4, help="runs per pull")
    ap.add_argument("--report", type=Path, help="also write the Markdown report")
    args = ap.parse_args(argv)
    stats = parse_stats(args.stats)
    try:
        ctx, events, bands, bosses = value(args.inputs, args.sv, args.history, args.rotation, stats, args.line,
                                           args.old_line, args.talent, args.runs,
                                           item_id=args.item_id, old_id=args.old_id)
    except (ValueError, OSError, KeyError, fpl_common.Stop) as exc:
        ap.exit(2, f"Cannot score the item: {exc!r}\n")
    text = report(ctx, events, bands, bosses, stats, args.line, args.talent)
    if args.report:
        write_atomic(args.report, text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
