"""Measure when the defensive cooldowns and self-heals are worth using, on replayed recorded pulls.

Each pull is played with the installed RotationData.lua's Threat order for its band (as switch_thresholds.py plays
it) and with one rule added in front of it: cast Templar's Bulwark, Lay on Hands, Divine Shield, Divine
Protection, Blessing of Protection, Holy Light or Flash of Light on yourself while your health is under a share of
maximum (pull_sim.Emergency, which presses REACTION seconds after health first fell under the share). Every
policy meets the same dice (common seeds), so the differences are paired.

The recorded pull's own casts of those spells, their heals and Lay on Hands' mana are taken out, and every one of
them starts ready with no Forbearance, so a row answers "with it ready, at what health is it worth pressing".
A pull where a party member healed you is played twice: with the group's healer as modeled, and with the healer
gone (out of mana, dead or busy). The second is where an emergency button matters; deaths with a healer are rare.

The owner's objective decides: deaths and lowest health (survival) first, then damage taken, threat and damage.
Uses per pull are reported beside them, because a use spends a cooldown the next pulls do not have: Lay on Hands
20 minutes, Bulwark 4, the other three 5, and Forbearance blocks the other three and Bulwark for 50 s.

Run once per export (--inputs) or per set of combat logs (--template, --logs) to write rows, then once over the
row files for the report.
"""
import argparse
import math
import statistics
from dataclasses import replace

import _paths  # noqa: F401
import pull_replay as replay
import switch_trials as st

ps = replay.ps

DEFENSIVE = (ps.BULWARK, ps.LAY_ON_HANDS, ps.DIVINE_SHIELD, ps.DIVINE_PROTECTION, ps.PROTECTION, ps.HOLY_LIGHT,
             ps.FLASH)
SELF_HEALS = (ps.LAY_ON_HANDS, ps.HOLY_LIGHT, ps.FLASH)
# Health shares at which each spell is tried. The emergency buttons are tried low, the heals higher, because a
# cast with a cast time has to start before the damage it answers.
SHARES = {ps.BULWARK: (0.3, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0), ps.LAY_ON_HANDS: (0.1, 0.2, 0.3, 0.4),
          ps.DIVINE_SHIELD: (0.15, 0.3),
          ps.DIVINE_PROTECTION: (0.15, 0.3), ps.PROTECTION: (0.15, 0.3), ps.HOLY_LIGHT: (0.35, 0.5, 0.7),
          ps.FLASH: (0.5, 0.7)}
# The orders the advice would use together: Bulwark first, then the others below it, a heal on top.
LADDERS = {
    "Bulwark 70%, Lay on Hands 20%": ((ps.BULWARK, 0.7), (ps.LAY_ON_HANDS, 0.2)),
    "Bulwark 70%, Divine Shield 30%, Lay on Hands 20%": ((ps.BULWARK, 0.7), (ps.DIVINE_SHIELD, 0.3),
                                                         (ps.LAY_ON_HANDS, 0.2)),
}
# Seconds from a use to the next (tooltips): a pull whose rule finds the spell cooling down plays as the order alone
# in chained().
COOLDOWNS = {ps.BULWARK: 240.0, ps.LAY_ON_HANDS: 1200.0, ps.DIVINE_SHIELD: 300.0, ps.DIVINE_PROTECTION: 300.0,
             ps.PROTECTION: 300.0, ps.HOLY_LIGHT: 0.0, ps.FLASH: 0.0}
CHAIN_TRIALS = 400


def policy_keys():
    keys = ["none"] + [f"{name} {share:.0%}" for name, shares in SHARES.items() for share in shares]
    return keys + list(LADDERS)


def policies(base):
    out = {"none": base}
    for name, shares in SHARES.items():
        for share in shares:
            out[f"{name} {share:.0%}"] = ps.Emergency(base, ((name, share),))
    for key, rules in LADDERS.items():
        out[key] = ps.Emergency(base, rules)
    return out


def measures(results, max_hp, encounter=None):
    n = len(results)
    out = st.measures(results, max_hp, encounter)
    for name in DEFENSIVE:
        out["uses " + name] = sum(sum(1 for _, cast in r.casts if cast == name) for r in results) / n
    out["immune"] = sum(r.counts.get("immune", 0) for r in results) / n
    return out


def strip(trace, encounter, start, casts):
    """The pull without the recorded casts of DEFENSIVE, their heals and Lay on Hands' mana, with all of them
    ready and no Forbearance."""
    drains = {c["t"] for c in trace["casts"] if c["name"] == ps.LAY_ON_HANDS}
    heals = tuple((h["t"], h["amount"]) for h in replay.recorded_heals(trace) if h.get("name") not in SELF_HEALS)
    mana = tuple(e for e in encounter.mana_events if e[0] not in drains)
    encounter = replace(encounter, self_heals=heals, mana_events=mana)
    start = replace(start, cooldowns={k: v for k, v in start.cooldowns.items() if k not in DEFENSIVE},
                    forbearance_left=0.0, bulwark_left=0.0, bulwark_pool=0.0)
    return encounter, start, [c for c in casts if c[1] not in DEFENSIVE]


def experiment_row(orders, runs):
    """A row_for function for sim_errors.pull_rows and log_sheet_replays.log_rows."""
    def row_for(trace, setup, encounter, start, casts, _runs, seed, *, zone, log, index, when, level, regen,
                low=None):
        n = len(encounter.mobs)
        band = st.band_of_count(n)
        spells = {**setup.spells, **setup.held_spells}
        if not any(name in spells for name in DEFENSIVE):
            return None
        setup = replace(setup, spells=spells)
        order, reserve = orders[band]["threat"]
        base = st.priority(order, reserve, spells)
        fixed = [c for c in casts if c[1] not in replay.MODELED and (spells[c[1]].family or c[1]) != ps.GROUND]
        encounter, start, fixed = strip(trace, encounter, start, fixed)
        grouped = encounter.healer is not None
        hp = setup.char["HP"]
        scenes = {"as recorded": encounter if encounter.healer is not None or encounter.heal_per_second is not None
                  else replace(encounter, heal_per_second=0.0)}
        if grouped:
            scenes["healer gone"] = replace(encounter, healer=None, heal_per_second=0.0)
        out = dict(zone=zone, log=log, index=index, start=when, level=level, band=band, healer=grouped,
                   enemy_level=statistics.median_low([m.level for m in encounter.mobs]), regen=regen,
                   spells=sorted(n for n in DEFENSIVE if n in spells), scenes={})
        for scene, enc in scenes.items():
            out["scenes"][scene] = {
                key: measures(ps.simulate(setup, enc, start, policy, casts=fixed, runs=runs, seed=seed), hp, enc)
                for key, policy in policies(base).items()}
        return out
    return row_for


def _diff(rows, scene, key, measure):
    pairs = [(r["scenes"][scene]["none"].get(measure), r["scenes"][scene][key].get(measure)) for r in rows
             if scene in r["scenes"] and key in r["scenes"][scene]]
    pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
    if len(pairs) < 2:
        return None, None
    d = [b - a for a, b in pairs]
    return statistics.mean(d), statistics.stdev(d) / math.sqrt(len(d))


def chained(rows, scene, key, trials=CHAIN_TRIALS):
    """Mean change per pull against the order alone when the spell's cooldown carries over from pull to pull: the
    pulls of each log in time order, the rule's row where the spell is ready, the order alone's where it is cooling
    down. A pull uses the spell with its row's uses per run as the chance, half way through the pull. Survival,
    lowest health and deaths are shares per pull; damage taken and threat are shares of the order alone's total."""
    from datetime import datetime
    import random
    spell = next(n for n in DEFENSIVE if key.startswith(n))
    pulls = sorted((r for r in rows if scene in r["scenes"] and key in r["scenes"][scene]),
                   key=lambda r: (r["log"], r["start"]))
    names = ("survival", "lowest", "died", "taken", "threat")
    total = {m: sum(r["scenes"][scene]["none"].get(m) or 0.0 for r in pulls) for m in names}
    sums = dict.fromkeys(names, 0.0)
    for trial in range(trials):
        rng, ready, log = random.Random(trial), -math.inf, None
        for r in pulls:
            none, rule = r["scenes"][scene]["none"], r["scenes"][scene][key]
            at = datetime.fromisoformat(r["start"]).timestamp()
            if r["log"] != log:
                ready, log = -math.inf, r["log"]
            if at < ready:
                continue
            if rng.random() < min(1.0, rule.get("uses " + spell, 0.0)):
                ready = at + none["seconds"] / 2 + COOLDOWNS[spell]
            for m in names:
                if rule.get(m) is not None and none.get(m) is not None:
                    sums[m] += rule[m] - none[m]
    out = {m: sums[m] / trials / len(pulls) for m in ("survival", "lowest", "died")}
    out.update({m: sums[m] / trials / total[m] if total[m] else None for m in ("taken", "threat")})
    return out


def report(rows):
    """Lines of the defensive threshold report: for each scene (healer gone, as recorded) and band, the change per pull
    from adding each health-threshold rule to the Threat order, then the same changes when the spell is still cooling
    down from an earlier pull."""
    yield "# Defensive cooldowns and self-heals by health threshold"
    yield ""
    yield ("Each row adds one rule in front of the installed Threat order: cast the spell on yourself while health "
           f"is under the share (pressed {ps.REACTION} s after health first falls under it). The first row is the "
           "order alone, with means per pull; other rows give the mean change per pull against it, ± two standard "
           "errors across pulls. Survival cost is percent of the healer's mana pool per pull "
           "(live_encounters.survival_costs), with the healer only. Deaths are per 100 pulls. Lowest "
           "health is in points of maximum. Damage taken "
           "and threat are percent of the first row's total. Uses are casts per 100 pulls.")
    shown = (("survival", "Survival cost", 100, False),
             ("died", "Deaths /100", 100, False), ("lowest", "Lowest health", 100, False),
             ("taken", "Damage taken", None, True), ("threat", "Threat", None, True),
             ("mana_end", "Mana at end", 1, False), ("at_risk", "Time at risk", 1, False))
    for scene in ("healer gone", "as recorded"):
        for band in (None,) + st.BANDS:
            subset = [r for r in rows if scene in r["scenes"] and (band is None or r["band"] == band)]
            if not subset:
                continue
            yield ""
            yield f"## {scene.capitalize()}, {band or 'all bands'}"
            yield ""
            yield f"{len(subset)} pulls."
            yield ""
            yield "| Rule | " + " | ".join(s[1] for s in shown) + " | Uses /100 |"
            yield "| --- | " + " | ".join("---:" for _ in shown) + " | ---: |"
            first = []
            for measure, _, scale, relative in shown:
                values = [r["scenes"][scene]["none"][measure] for r in subset
                          if r["scenes"][scene]["none"].get(measure) is not None]
                mean = statistics.mean(values) if values else None
                first.append("" if mean is None else f"{mean:,.0f}" if relative else f"{mean * scale:.2f}")
            yield "| none | " + " | ".join(first) + " | |"
            for key in policy_keys()[1:]:
                cells = []
                for measure, _, scale, relative in shown:
                    v, se = _diff(subset, scene, key, measure)
                    if v is not None and relative:
                        total = sum(r["scenes"][scene]["none"][measure] for r in subset) / len(subset)
                        v, se, scale = (v / total, se / total, 100) if total else (None, None, 1)
                    cells.append("" if v is None else f"{v * scale:+.2f} ± {2 * se * scale:.2f}")
                spell = next((n for n in DEFENSIVE if key.startswith(n)), None)
                uses = [sum(r["scenes"][scene][key].get("uses " + n, 0) for n in DEFENSIVE) for r in subset
                        if key in r["scenes"][scene]]
                use = f"{100 * statistics.mean(uses):.1f}" if uses and (spell or key in LADDERS) else ""
                yield f"| {key} | " + " | ".join(cells) + f" | {use} |"
    yield ""
    yield "## Cooldowns carried between pulls, as recorded"
    yield ""
    yield ("Mean change per pull against the order alone when a rule finds its spell cooling down from an earlier pull "
           f"of the same log ({CHAIN_TRIALS} draws of which pulls use it; chained()). Survival cost, lowest health and "
           "deaths per 100 pulls in points; damage taken and threat in percent of the order alone's total.")
    yield ""
    yield "| Rule | Survival cost | Lowest health | Deaths /100 | Damage taken | Threat |"
    yield "| --- | ---: | ---: | ---: | ---: | ---: |"
    for key in policy_keys()[1:]:
        if key in LADDERS or not any(key in r["scenes"].get("as recorded", {}) for r in rows):
            continue
        c = chained(rows, "as recorded", key)
        yield (f"| {key} | " + " | ".join("" if c[m] is None else f"{100 * c[m]:+.2f}"
                                          for m in ("survival", "lowest", "died", "taken", "threat")) + " |")


def main():
    import replay_experiment as rx
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    rx.add_arguments(parser, "Trials per pull and policy")
    args = parser.parse_args()
    if args.inputs or args.logs:
        rows = rx.replay_rows(args, parser, lambda orders: experiment_row(orders, args.runs))
        rx.write_rows(args.rows[0], args.runs, [r for r in rows if r])
        return
    rows = st.unique([row for f in rx.read_files(args.rows) for row in f["rows"]])
    rx.emit("\n".join(report(rows)) + "\n", args.out)


if __name__ == "__main__":
    main()
