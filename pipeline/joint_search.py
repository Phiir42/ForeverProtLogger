"""Compare single item swaps and cast priorities together on level-weighted dungeon pulls."""
import argparse
from dataclasses import replace
from pathlib import Path
from statistics import mean

import gear_comparison as gc
from gear_comparison import gear, history, ps, replay, rt


def scenario(sessions, level, band, enemy):
    rows = [(w, r) for w, r in history.weigh(sessions, level) if history.band_of(r) == band
            and (not enemy or any(e["name"] == enemy for e in r["enemies"]))]
    # Use the same level estimates as all bands, even when looking up one enemy.
    if len({r["session"] for _, r in rows}) < 2:
        raise ValueError("This selection has fewer than two sessions. Use the full band or collect more pulls.")
    summary = history.summarize(rows, level).get(band)
    if not summary or None in summary["fight"].values():
        raise ValueError("Insufficient weighted history or no measured swings for this selection")
    if any("other_hits" not in r for _, r in rows):
        raise ValueError("Rebuild dungeon_history.py to include non-melee hits")
    return summary


def loadouts(ch, base, fight):
    """Use the inventory scorer for slot eligibility, unique items, enchants and set changes."""
    inputs = gear.model_modes.merged(ch.model, ch.data, "buff_independent")[0]
    options = gear.model_modes.evaluate_gear(ch.model, ch.data, inputs, [], general=False, options_only=True)
    steps = ch.model.stat_steps(base.char, fight, base.talents, base.values)
    setups, skipped = {"Equipped": base}, []
    for opt in options:
        item = opt["item"]
        label = f"{item['name']} ({opt['where']}, slot {opt['slot']})"
        changes = {k: v for k, v in opt["total"].items() if v}
        if opt["slot"] in (16, 17) or opt.get("set_break") or changes.keys() - steps.keys():
            skipped.append(label + " requires effects outside the sheet model")
            continue
        # The crafting-speed line has no combat effect. Unknown combat effects cannot be scored as zero.
        effects = [line for record in [item, opt["old"] or {}] for line in record.get("unscored", [])
                   if "Reduces the crafting time" not in line]
        if effects or any(r.get("enchant_partial") for r in (item, opt["old"] or {})):
            skipped.append(label + " has incomplete effect data")
            continue
        sheet = base
        for key, value in changes.items():
            sheet = gc.changed(sheet, steps[key][0], value)
        if label in setups:
            label += f" option {opt['i']}"
        setups[label] = sheet
    return setups, skipped


def choose(rows):
    """Keep survival first. Use the cumulative search's existing survival and threat tolerances."""
    best = min(r["taken"] for r in rows)
    safe = [r for r in rows if r["taken"] <= best * (1 + history.TAKEN_TOLERANCE)]
    if any(r["rival"] for r in safe):
        risk = min(r["risk"] for r in safe)
        safe = [r for r in safe if r["risk"] == risk]
    top = max(r["threat"] for r in safe)
    held = [r for r in safe if r["threat"] >= top * (1 - history.VALUE_TOLERANCE)]
    return max(held, key=lambda r: r["damage"])


def cases(setup, summary, fight, rival):
    for shape in summary["shapes"]:
        _, enc, start = replay.described_pull(setup, fight, shape["mobs"], shape["seconds"],
                                               shape["start"], first_death=1)
        # The supplied threat rate is per enemy. Fixed lifetimes keep the same enemies for every item.
        enc = replace(enc, other_hits=shape["other_hits"], group_dps=rival, group_cleave_dps=rival,
                      top_threat_share=1 if rival else 0, group_delay=0)
        yield setup, enc, start


def play(cases_, label, order, reserve, runs, seed=0, delay=0):
    spells = cases_[0][0].spells
    policy = replay.policy_for(order, reserve, spells)
    if ps.BULWARK in order:
        policy.not_before[ps.BULWARK] = delay
    results = []
    for i, (setup, enc, start) in enumerate(cases_):
        results.extend(ps.simulate(setup, enc, start, policy, runs=runs, seed=seed + i*runs))
    seconds = sum(r.seconds for r in results)
    example = results[len(results)//2]
    enemy_seconds = runs * sum(enc.max_seconds * len(enc.mobs) for _, enc, _ in cases_)
    return dict(label=label, order=order, delay=delay, reserve=reserve, rival=cases_[0][1].group_dps,
                taken=sum(r.taken["melee"] + r.taken["other"] for r in results)/seconds,
                threat=sum(r.threat for r in results)/seconds,
                damage=sum(sum(r.damage_by_source.values()) for r in results)/seconds,
                risk=sum(r.at_risk for r in results)/enemy_seconds,
                paid=mean(r.paid for r in results), mana=mean(r.mana_end for r in results),
                refunds=mean(r.mana_gained["refund"] for r in results),
                example=example.casts, example_mana=cases_[len(cases_)//2][2].mana)


def search(ch, summary, band, runs, rival, ready, seed=0):
    fight = dict(ch.fight, **summary["fight"])
    fight.update(N_MOBS=summary["mobs"], MOB_ARMOR=rt.af.mob_armor(fight["MOB_LVL"]),
                 BEHIND=ch.model.SCENARIOS[1][1]["BEHIND"] if band == "1 attacker" else ch.model.FIGHT["BEHIND"])
    base = gc.calibrated(replay.setup_for(ch, fight)[0], summary)
    if ready and ps.BULWARK not in base.spells:
        raise ValueError("Bulwark cost unavailable on this sheet")
    sheets, skipped = loadouts(ch, base, fight)
    orders = [(tuple(names), keep, 0) for names, keep, _ in history.candidates(base.spells, False)]
    if ready:
        # Search budget judgement. Cover the start, middle or end of a median pull, without foreknowledge
        # of this particular pull's length or damage rolls.
        last = max(0.0, summary["seconds"] - ps.BULWARK_SECONDS)
        orders += [((ps.BULWARK,) + names, keep, delay) for names, keep, _ in orders
                   for delay in sorted({0, last / 2, last})]
    pool = {name: list(cases(sheet, summary, fight, rival)) for name, sheet in sheets.items()}
    # Same random streams on each item. Every candidate gets the full run count.
    rows = [play(group, name, order, reserve, runs, seed, delay)
            for name, group in pool.items() for order, reserve, delay in orders]
    best = choose(rows)
    by_item = [choose([r for r in rows if r["label"] == name]) for name in pool]
    drops = []
    for spell in best["order"]:
        order = tuple(n for n in best["order"] if n != spell)
        drops.append((spell, play(pool[best["label"]], best["label"], order,
                                  best["reserve"] and ps.SHIELD in order and ps.GROUND in order,
                                  runs, seed, best["delay"])))
    # Mandatory spells have diagnostic rows but are outside the candidate set.
    for name, omitted in drops:
        if name in (ps.STRIKE, ps.GROUND, ps.BULWARK) and best["taken"] > omitted["taken"] * (1 + history.TAKEN_TOLERANCE):
            raise ValueError(f"Removing {name} beats the survival threshold")
    return best, by_item, drops, skipped, len(rows)


def report(summary, result, title, runs):
    best, by_item, drops, skipped, count = result
    yield f"# {title}"
    yield f"\n{summary['pulls']} pulls, {summary['weight']:.1f} weighted. {len(summary['shapes'])} shapes, {runs} runs each, {count} combinations."
    yield f"Light's Fury uses {summary['light']['grants']} paired hits. Enemy level {summary['fight']['MOB_LVL']:g}."
    yield "\nStarts with Seal of Fury already paid. Fixed lifetimes and recorded non-melee damage before the two shields."
    yield (f"Damage taken within {history.TAKEN_TOLERANCE:.0%} ties. Within that group minimize time at risk "
           f"if a rival is supplied, then maximize threat. Within {history.VALUE_TOLERANCE:.0%} of the highest "
           "threat, prefer more damage.")
    yield f"\nSelected {best['label']}. Rival threat per second per enemy {best['rival']:g}."
    yield "\nExample casts from one simulation at the middle duration, starting with %.0f mana" % best["example_mana"]
    yield "\n" + ", ".join(f"{t:.1f}s {name}" for t, name in best["example"])
    yield "\n| Gear or omission | Taken/s | Threat/s | Damage/s | At risk | Mana paid | Refund | End mana | Priority |"
    yield "|---|---:|---:|---:|---:|---:|---:|---:|---|"
    for label, row in [("Selected", best), *((r["label"], r) for r in by_item),
                       *(("Without " + name, r) for name, r in drops)]:
        order = ", ".join(f"{n} from {row['delay']:.1f}s" if n == ps.BULWARK else n for n in row["order"]) + (" (reserve Holy Shield)" if row["reserve"] else "")
        yield (f"| {label} | {row['taken']:.2f} | {row['threat']:.2f} | {row['damage']:.2f} | {row['risk']:.2%} | "
               f"{row['paid']:.1f} | {row['refunds']:.1f} | {row['mana']:.1f} | {order} |")
    yield "\nSurvival check passed for optional spells. Removing Seal of Fury tests only its refresh."
    if skipped:
        yield "\n" + "\n".join(skipped)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--inputs", type=Path, required=True)
    p.add_argument("--history", type=Path, default=gear.ROOT / "inputs/auto/dungeon-history.json")
    p.add_argument("--band", choices=history.BANDS, required=True)
    p.add_argument("--enemy", help="Exact name present in the selected pulls")
    p.add_argument("--runs", type=int, default=10)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--rival-tps", type=float, default=0)
    p.add_argument("--bulwark", action="store_true", help="Allow a ready Bulwark without Forbearance")
    args = p.parse_args()
    if args.runs <= 0 or args.seed < 0 or not 0 <= args.rival_tps < float("inf"):
        p.error("Use positive runs and finite nonnegative rival threat")
    cfg = gear.fe.load_constants()
    data = gear.model_modes.load_inputs(args.inputs)
    db = gear.fe.load_sv(data.get("saved_variables") or cfg["paths"]["saved_variables"])
    ch = rt.Character(data, db, cfg)
    sessions = history.history_sessions(args.history, cfg["character"]["guid"])
    try:
        summary = scenario(sessions or {}, ch.char["LEVEL"], args.band, args.enemy)
        result = search(ch, summary, args.band, args.runs, args.rival_tps, args.bulwark, args.seed)
    except ValueError as exc:
        p.error(str(exc))
    print("\n".join(report(summary, result, args.band + (" including " + args.enemy if args.enemy else ""), args.runs)))


if __name__ == "__main__":
    main()
