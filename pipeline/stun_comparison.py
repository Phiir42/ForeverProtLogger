"""Compare a single Hammer of Justice on the first target with the same priority without it."""
import argparse
from dataclasses import replace
from pathlib import Path
from statistics import mean

import gear_comparison as gc
from gear_comparison import gear, history, ps, replay, rt


class OpeningStun(ps.Priority):
    """Compare a single use, including on fights longer than the cooldown."""

    def __init__(self, order, reserve, after_shield=False):
        super().__init__((ps.JUSTICE, *order), reserve=reserve)
        self.after_shield = after_shield

    def wants(self, sim, name, *, check_mana=True):
        if name == ps.JUSTICE:
            if name in sim.ready:
                return False
            if self.after_shield and not any(n == ps.SHIELD for _, n in sim.casts):
                return False
        return super().wants(sim, name, check_mana=check_mana)


def spell_for(ch):
    rule = ch.spells.get(ps.JUSTICE) or {}
    if not all(rule.get(k) for k in ("duration", "mana_cost", "cooldown", "gcd")):
        raise ValueError("Need a learned Hammer of Justice with a duration, cost, cooldown and global cooldown.")
    return ps.Spell(cost=rule["mana_cost"], cooldown=rule["cooldown"], gcd=rule["gcd"],
                    stun_seconds=rule["duration"])


def compare(cases, order, reserve, stun, runs, seed):
    """Each alternative starts with the same enemies and random streams, including on a miss."""
    if runs < 1 or not cases:
        raise ValueError("Need a positive run count and at least one encounter.")
    rows = []
    # Half duration is a sensitivity check. Several 4 s stuns lasted about 2 s.
    durations = (0, stun.stun_seconds / 2, stun.stun_seconds)
    timings = (False, True) if ps.SHIELD in order else (False,)
    for after, duration in [(False, None)] + [(a, d) for a in timings for d in durations]:
        values = []
        for i, (setup, encounter, start) in enumerate(cases):
            normal = replay.policy_for(order, reserve, setup.spells)
            policy = normal
            if duration is not None:
                spells = {**setup.spells, ps.JUSTICE: replace(stun, stun_seconds=duration)}
                setup = replace(setup, spells=spells)
                policy = OpeningStun(normal.order, normal.reserve, after)
            for result in ps.simulate(setup, encounter, start, policy, runs=runs, seed=seed + i * runs):
                values.append((sum(name == ps.JUSTICE for _, name in result.casts),
                               result.counts["swings_in"], result.taken["melee"], result.threat,
                               result.seconds, result.mana_end))
        uses, swings, taken, threat, seconds, mana = map(mean, zip(*values))
        rows.append(dict(after_shield=after, duration=duration, used=uses, swings=swings, taken=taken,
                         tps=threat / seconds, mana=mana))
    return rows


def report(ch, sessions, runs, seed):
    if not sessions:
        raise ValueError("Need the character's dungeon history.")
    stun = spell_for(ch)
    level = ch.char["LEVEL"]
    summaries = history.summarize(history.weigh(sessions, level), level)
    cumulative = gc.rotation_orders(ch, sessions)
    lines = ["# Hammer of Justice on the first target", "",
             f"Level {level:g}. Cost {stun.cost:g} mana and one global cooldown. "
             f"{runs} paired trials per sampled fight, starting at seed {seed}.",
             "", "Try one cast at the first melee opportunity or wait for the first Holy Shield cast. "
             "Each row assumes a result for that cast. A miss still costs mana and time. "
             "Only melee attacks are delayed. No interruption, stun threat or change in enemy lifetime is assumed.",
             "", "The number of enemies is the rounded mean alive in each sampled pull. They remain until "
             "the end. All cases open with Seal of Fury paid. The comparison does not change live advice."]
    for label in gear.PACKS:
        band = cumulative["bands"].get(label)
        if not band or band["faults"]:
            continue
        import live_encounters
        choice = live_encounters.choice(band)
        summary = summaries[label]
        fight = dict(ch.fight, **summary["fight"])
        fight.update(MOB_ARMOR=rt.af.mob_armor(fight["MOB_LVL"]), N_MOBS=summary["mobs"])
        setup = gc.calibrated(replay.setup_for(ch, fight)[0], summary)
        cases = [replay.described_pull(setup, fight, s["mobs"], s["seconds"], s["start"], first_death=1)
                 for s in summary["shapes"]]
        order = choice["priority"]
        rows = compare(cases, order, choice["reserve"], stun, runs, seed)
        lines.extend(["", f"## {label}", "",
                      f"{summary['pulls']} pulls, weight {summary['weight']:.2f}, {len(cases)} samples.",
                      "", "Priority after the optional stun", "", ", ".join(order) + "."
                      + (" Reserve Holy Shield mana." if choice["reserve"] else ""), "",
                      "| Timing | Stun | Cast rate | Enemy swings | Melee damage taken | Change | Threat/s | Ending mana |",
                      "|---|---|---:|---:|---:|---:|---:|---:|"])
        for row in rows:
            duration = row["duration"]
            timing = "No cast" if duration is None else "After Holy Shield" if row["after_shield"] else "First"
            case = "—" if duration is None else "Miss or immune" if duration == 0 else f"{duration:g} s"
            lines.append(f"| {timing} | {case} | {row['used']:.1%} | {row['swings']:.2f} | {row['taken']:.1f} | "
                         f"{row['taken'] - rows[0]['taken']:+.1f} | {row['tps']:.1f} | {row['mana']:.1f} |")
    if not any(line.startswith("## ") for line in lines):
        raise ValueError("No pack band with a consistent priority and sufficient history.")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--sv", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--runs", type=int, default=40, help="Paired trials per fight, a computation limit")
    parser.add_argument("--seed", type=int, default=0)
    gear.history_argument(parser)
    args = parser.parse_args()
    try:
        cfg = gear.fe.load_constants()
        data = gear.model_modes.load_inputs(args.inputs)
        db = gear.fe.load_sv(args.sv or data.get("saved_variables") or cfg["paths"]["saved_variables"])
        sessions = history.history_sessions(args.history, cfg["character"]["guid"])
        text = report(rt.Character(data, db, cfg), sessions, args.runs, args.seed)
        if args.report:
            gear.write_atomic(args.report, text)
        else:
            print(text, end="")
    except (OSError, ValueError, gear.fe.Stop) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
