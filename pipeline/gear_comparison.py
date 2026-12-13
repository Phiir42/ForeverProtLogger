"""Compare rate and event stat changes on the cumulative rotation's melee pulls."""
import argparse
from dataclasses import replace
import math
from pathlib import Path

import pull_sim_report as replay
import rotation_cumulative as history

ps, gear, rt = replay.ps, replay.gear, replay.theory


def changed(setup, delta, step):
    """Apply the rate model's item conversion to a sheet whose displayed chances already include Defense."""
    c, a = setup.char.copy(), setup.values.copy()
    for key, value in delta.items():
        if key not in ("BV", "SCRIT"):
            c[key] += step * value
    # Incoming table in pull_sim uses sheet chances plus level difference, and DEF for miss and crit.
    for key in ("DODGE", "PARRY", "BLOCK"):
        c[key] += 0.04 * step * delta.get("DEF", 0)
    a["BV_OFFSET"] += step * delta.get("BV", 0)
    if c.get("HOLY_CRIT") is not None:
        c["HOLY_CRIT"] += step * delta.get("INT", 0) / a["INT_PER_SPELL_CRIT"]
    elif "SCRIT" in delta:
        c["HOLY_CRIT"] = c["CRIT"] + c["INT"] / a["INT_PER_SPELL_CRIT"]
    if "SCRIT" in delta:
        c["HOLY_CRIT"] += step * delta["SCRIT"]
    # Sheet weapon damage includes AP at the unhasted weapon speed (rotation_theory.Character).
    for key in ("W_MIN", "W_MAX"):
        c[key] += step * delta.get("AP", 0) * (c.get("W_SPEED") or c["SPEED"]) / 14
    return replace(setup, char=c, values=a,
                   table=ps.formula_table(c["LEVEL"], c["HIT"], c["CRIT"], c["EXP"]))


def calibrated(setup, summary):
    light = summary.get("light") or {}
    return replace(setup, lf_share=light["share"]) if light.get("share") is not None else setup


def sample_blocks(ch, base, fight, summary, choice, runs):
    """Collect blocked swings using the cumulative order, duration, living count and starting mana."""
    samples = []
    base = calibrated(base, summary)
    policy = replay.policy_for(choice["priority"], choice["reserve"], base.spells)
    for i, shape in enumerate(summary["shapes"]):
        _, enc, start = replay.described_pull(base, fight, shape["mobs"], shape["seconds"], shape["start"],
                                              first_death=1)
        if choice["crusader"]:
            start = replace(start, seal=ps.CRUSADER)
        for j in range(runs):
            ps.Pull(base, enc, start, policy, seed=i * runs + j, block_samples=samples).run()
    if not samples or fight["MOB_RAW_HIT"] <= 0:
        return None, 0
    k = ch.model.armor_constant(fight["MOB_LVL"])
    reference = fight["MOB_RAW_HIT"] * (1 - base.talents["IMP_RF"]) * k / (base.char["ARMOR"] + k)
    return ch.model.block_response(samples, reference, ps.Pull(base, enc, start).block_value), len(samples)


def compare(ch, summary, choice, runs, use_blocks=False):
    enemy = summary["fight"]
    # Control experiment. Remove non-melee damage, set healing and stacking health from both sides.
    fight = dict(ch.fight, **enemy)
    fight.update(MOB_ARMOR=rt.af.mob_armor(enemy["MOB_LVL"]), PHYS_SHARE=1,
                 BEHIND=0.08 if summary["mobs"] == 1 else ch.model.FIGHT["BEHIND"])
    for school in ch.model.RES_SCHOOLS:
        fight["MAG_" + school] = 0
    base = calibrated(replay.setup_for(ch, fight)[0], summary)
    base = replace(base, values=dict(base.values, KROLDOK_HEAL_PER_BLOCK=0, STACKING_STA=0))
    if use_blocks:
        fight["block_response"], _ = sample_blocks(ch, base, fight, summary, choice, BLOCK_RUNS)
    steps = ch.model.stat_steps(base.char, fight, base.talents, base.values)
    swaps = {name: {name: step} for name, (_, step) in steps.items()}
    swaps["base"] = {}
    setups = {name: changed(base, delta, step) for name, (delta, step) in steps.items()}
    setups["base"] = base
    policy = replay.policy_for(choice["priority"], choice["reserve"], base.spells)
    rate, event = ({name: [0., 0., 0.] for name in swaps} for _ in range(2))
    for i, shape in enumerate(summary["shapes"]):
        n, length, start = shape["mobs"], shape["seconds"], shape["start"]
        values = dict(base.values, START_MANA=start, T_PULL=length)
        rows = ch.model.model(base.char, dict(fight, N_MOBS=n), base.talents, values,
                              swaps=swaps, swaps_only=True)["swaps"]
        for name, setup in setups.items():
            for j, key in enumerate(("net_dtps", "threat", "dps")):
                rate[name][j] += rows[name][key] * length
            # n is already average living enemies. Keep them for the entire shape.
            _, enc, initial = replay.described_pull(setup, fight, n, length, start, first_death=1)
            if choice["crusader"]:
                initial = replace(initial, seal=ps.CRUSADER)
            for result in ps.simulate(setup, enc, initial, policy, runs=runs, seed=i * runs):
                event[name][0] += result.taken["melee"]
                event[name][1] += result.threat
                event[name][2] += sum(result.damage_by_source.values())

    def effects(totals, name):
        taken, threat, damage = totals[name]
        t0, h0, d0 = totals["base"]
        hp = setups[name].char["HP"] / base.char["HP"]
        return 100 * math.log(hp * t0 / taken), 100 * (threat / h0 - 1), 100 * (damage / d0 - 1)

    return {name: (step, effects(rate, name), effects(event, name)) for name, (_, step) in steps.items()}


# Computation budget, a judgment. Repeatability and sample sizes are in docs/parser-validation.md.
BLOCK_RUNS = 40


def orders(ch, sessions):
    level = ch.char["LEVEL"]
    summaries = history.summarize(history.weigh(sessions, level), level)

    def rules(mobs, enemy):
        fight = {k: ch.fight[k] for k in rt.FIGHT_KEYS}
        fight.update(enemy, N_MOBS=mobs, T_PULL=30, MOB_ARMOR=rt.af.mob_armor(enemy["MOB_LVL"]))
        r = rt.rules_for(ch, ch.formula_data(fight), fight, haste=rt.typical_haste(ch.data))[0]
        return replace(r, wisdom=None, actions={k: v for k, v in r.actions.items() if k != "Seal of Wisdom"})

    bands = history.build(sessions, level, rules)["bands"]
    return summaries, bands


def pack_blocks(ch, sessions):
    summaries, bands = orders(ch, sessions)
    out = {}
    for band, row in bands.items():
        if band not in gear.PACKS or row["faults"]:
            continue
        fight = dict(ch.fight, **row["fight"])
        fight.update(MOB_ARMOR=rt.af.mob_armor(fight["MOB_LVL"]), N_MOBS=row["mobs"],
                     BEHIND=0.08 if band == "1 attacker" else ch.model.FIGHT["BEHIND"])
        setup = replay.setup_for(ch, fight)[0]
        response, count = sample_blocks(ch, setup, fight, summaries[band], row["choice"], BLOCK_RUNS)
        if response:
            out[band] = response, count
    return out


def report(ch, sessions, runs, use_blocks=False):
    summaries, bands = orders(ch, sessions)
    if not bands:
        raise ValueError("No cumulative bands with measured enemies")
    yield f"# Level {ch.char['LEVEL']:g} melee stat comparison"
    yield f"\nEach pair shows rate / event. {runs} paired runs per shape. Survival is 100 × change in log(HP / damage rate)."
    for band, row in bands.items():
        choice = row["choice"]
        yield f"\n## {band} ({row['pulls']} pulls, {row['weight']:.1f} weighted, {row['shapes']} shapes)\n"
        yield ", ".join(choice["priority"])
        if row["light"]["grants"]:
            yield f"\nLight's Fury grants {row['light']['share']:.1%} of seal damage ({row['light']['grants']} grants)."
        yield "\n| Item stat | Added | Survival | Threat change (%) | Damage change (%) |"
        yield "|---|---:|---:|---:|---:|"
        for name, (step, rate, event) in compare(ch, summaries[band], choice, runs, use_blocks).items():
            cells = " | ".join(f"{x:+.3f} / {y:+.3f}" for x, y in zip(rate, event))
            yield f"| {name} | {step} | {cells} |"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--history", type=Path, default=gear.ROOT / "inputs/auto/dungeon-history.json")
    parser.add_argument("--sample-blocks", action="store_true", help="Use simulated blocked hits in the rate model")
    parser.add_argument("--runs", type=int, default=100)
    args = parser.parse_args()
    cfg = gear.fe.load_constants()
    data = gear.model_modes.load_inputs(args.inputs)
    db = gear.fe.load_sv(data.get("saved_variables") or cfg["paths"]["saved_variables"])
    sessions = history.history_sessions(args.history, cfg["character"]["guid"])
    if args.runs < 1 or not sessions:
        parser.error("Positive run count and matching dungeon history required")
    print("\n".join(report(rt.Character(data, db, cfg), sessions, args.runs, args.sample_blocks)))
