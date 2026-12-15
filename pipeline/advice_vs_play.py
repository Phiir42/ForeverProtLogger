"""Compare the addon's advice with the casts you made, on your recorded pulls.

Each recorded pull is played twice with the same dice (common seeds): once with your recorded casts, once with the
order the addon's Auto objective would have shown (switch_thresholds.Auto at the addon's thresholds: Survival under
50% health, Threat when party threat is urgent, Sustain when it is under 80% of yours, otherwise the band's Threat
order from the installed RotationData.lua). Casts the advice does not choose (Hammer of Justice, Lay on Hands,
blessings, Righteous Fury) stay at their recorded times in both. Enemies keep their recorded swing times and
departures, so the difference shows as health, damage taken, threat, damage dealt and mana.

The report gives advice minus recorded per pull, by pack size, solo or grouped, and enemy level, and decides each
pull by the owner's objective in order: lowest health, then damage taken, then threat, then damage dealt, each
counted only past a tolerance.

Run once per export (--inputs) or set of combat logs (--template, --logs) to write rows, then once over the row
files for the report.
"""
import argparse
import json
import math
import statistics
from collections import Counter
from dataclasses import replace
from pathlib import Path

import _paths  # noqa: F401
import pull_sim_report as replay
import switch_thresholds as st

ps = replay.ps

LOW_HEALTH = 0.5   # RotationAdvice.lua LOW_HEALTH
SAVE_SHARE = 0.8   # RotationAdvice.lua SAVE_SHARE
RESERVE = 0.40     # pull_alternatives.RESERVE, repeated for the report text
# A difference smaller than these does not decide a pull: points of maximum health, then percent of the recorded
# damage taken, threat and damage dealt.
TOLERANCE = dict(lowest=0.02, taken=0.02, threat=0.02, dealt=0.02)
TAKEN_FLOOR = 0.01  # a damage taken difference under this share of maximum health does not decide a pull either
LEVELS = ((10, 29), (30, 39), (40, 44), (45, 60))
OBJECTIVE = ("lowest", "taken", "threat", "dealt")
MAX_WAIT = 1.5     # seconds; reaction() ignores longer waits


def measures(results, max_hp):
    out = st.measures(results, max_hp)
    n = len(results)
    counts = Counter(name for r in results for _, name in r.casts)
    out["casts"] = {name: c / n for name, c in counts.items()}
    return out


class Delayed(ps.Priority):
    """Plays `inner` no sooner than `delay` seconds after the global cooldown ends, as a player who presses the
    next button that long after it is ready. A Priority with no order of its own, as switch_thresholds.Switch."""

    def __init__(self, inner, delay):
        super().__init__(())
        self.inner, self.delay, self.pushed = inner, delay, None

    def __call__(self, sim):
        due = sim.gcd_ready + self.delay
        if sim.now + ps.EPS < due:
            if self.pushed != due:
                self.pushed = due
                sim._push(due, ps._WAKE, "react")
            return
        self.inner(sim)


def reaction(casts, setup):
    """Your median wait between the end of one global cooldown and the next cast that has one, from the recorded
    casts, counting waits up to MAX_WAIT (longer ones are waits for a cooldown or an enemy, not reaction)."""
    scale = ps.gcd_scale(setup.char)
    waits, ready = [], None
    for when, name, *_ in sorted(casts, key=lambda c: c[0]):
        spell = setup.spells.get(name)
        if spell is None or not spell.gcd:
            continue
        if ready is not None and 0 <= when - ready <= MAX_WAIT:
            waits.append(when - ready)
        ready = when + spell.gcd * scale
    return statistics.median(waits) if waits else None


def experiment_row(orders, runs):
    """A row_for function for sim_errors.pull_rows and log_sheet_replays.log_rows."""
    def row_for(trace, setup, encounter, start, casts, _runs, seed, *, zone, log, index, when, level, regen,
                low=None):
        band = st.band_of(len(encounter.mobs))
        spells = setup.spells
        policies = policies_for(orders, setup, encounter)
        fixed = [c for c in casts if c[1] not in replay.MODELED and (spells[c[1]].family or c[1]) != ps.GROUND]
        grouped = bool(trace.get("party_heals")) or any(m.rival is not None for m in encounter.mobs)
        hp = setup.char["HP"]
        recorded = ps.simulate(setup, encounter, start, casts=casts, runs=runs, seed=seed)
        auto = st.Auto(policies, LOW_HEALTH, SAVE_SHARE)
        advice = ps.simulate(setup, encounter, start, auto, casts=fixed, runs=runs, seed=seed)
        wait = reaction(casts, setup)
        delayed = ps.simulate(setup, encounter, start, Delayed(st.Auto(policies, LOW_HEALTH, SAVE_SHARE), wait or 0.0),
                              casts=fixed, runs=runs, seed=seed)
        return dict(zone=zone, log=log, index=index, start=when, level=level,
                    enemy_level=statistics.median_low([m.level for m in encounter.mobs]), band=band,
                    grouped=grouped, healer=encounter.healer is not None, regen=regen, log_lowest=low, max_hp=hp,
                    unplayable=sum(len(r.issues) for r in recorded) / runs,
                    reaction=wait, recorded=measures(recorded, hp), instant=measures(advice, hp),
                    advice=measures(delayed, hp))
    return row_for


def policies_for(orders, setup, encounter):
    band = st.band_of(len(encounter.mobs))
    spells = setup.spells
    policies = {k: st.priority(order, reserve, spells) for k, (order, reserve) in orders[band].items()}
    order, reserve = orders[band]["sustain"]
    ground = {n for n, spell in spells.items() if n == ps.GROUND or spell.family == ps.GROUND}
    policies["sustain_single"] = st.priority([n for n in order if n not in ground], reserve, spells)
    return policies


def chain(data, db, consts, orders, runs=20, seed=0, sessions=None):
    """The export's pulls in order, played with your casts and with the advice, the advice's mana carried from pull
    to pull within a stretch as pull_alternatives.play carries it (a pull opens at its recorded mana plus what the
    advice left after the pull before, less what your casts left there; below both its recorded mana and RESERVE
    of maximum, the player drinks up to the lower at DRINK per second). One dict per run and way of playing."""
    import enemy_profiles
    import pull_alternatives as pa
    ch = replay.theory.Character(data, db, consts, which="recorded")
    sample = enemy_profiles.replay_sample(sessions, data)
    _, prepared = replay.prepared_pulls(ch, data, db, consts, None, regen_by_pull=True, historical_build=True,
                                        dual_wield=enemy_profiles.dual_wielders(sample))
    sequence = pa.ordered(prepared)
    pulls = []
    for row, carried in sequence:
        setup, start, _, _ = replay.replay_health(row)
        pulls.append((row, carried, setup, start))

    def play(advice, recorded_ends=None):
        out = []
        for k in range(runs):
            total = dict(threat=0.0, taken=0.0, wait=0.0, deaths=0, lowest=1.0, seconds=0.0)
            ends, dead = [], False
            for i, (row, carried, setup, start) in enumerate(pulls):
                if advice and carried and not dead:
                    cap = setup.char["MANA"]
                    opening = min(cap, max(0.0, start.mana + ends[-1] - recorded_ends[i - 1]))
                    missing = max(0.0, min(start.mana, pa.RESERVE * cap) - opening)
                    total["wait"] += missing / (cap * pa.DRINK)
                    start = replace(start, mana=opening + missing)
                if advice:
                    policy = st.Auto(policies_for(orders, setup, row["encounter"]), LOW_HEALTH, SAVE_SHARE)
                    casts = replay.fixed_casts(row)
                else:
                    policy, casts = None, row["casts"]
                r = ps.Pull(setup, row["encounter"], start, policy, casts, seed + k).run()
                dead = r.died_at is not None
                total["deaths"] += dead
                total["threat"] += r.threat
                total["taken"] += r.taken["melee"] + r.taken["other"]
                total["seconds"] += r.seconds
                if r.lowest_share is not None:
                    total["lowest"] = min(total["lowest"], r.lowest_share)
                ends.append(r.mana_end)
            total["mana_end"] = ends[-1] if ends else None
            total["ends"] = ends
            out.append(total)
        return out

    recorded = play(False)
    ends = [statistics.mean(r["ends"][i] for r in recorded) for i in range(len(pulls))]
    advice = play(True, ends)
    return dict(zone=data["selection"].get("instance"), pulls=len(pulls),
                stretches=sum(not c for _, c, _, _ in pulls), recorded=recorded, advice=advice)


def chain_lines(chains):
    yield ""
    yield "## Whole runs with mana carried between pulls"
    yield ""
    yield ("Each addon-recorded run played in order. The advice opens each pull with the mana it left after the "
           "pull before (as pull_alternatives does) and drinks when it would open below both the recorded mana and "
           f"{100 * RESERVE:.0f}% of maximum. Threat per second counts drinking time. Advice minus your casts, mean over "
           "runs.")
    yield ""
    yield ("| Run | Pulls | Threat/s yours | Threat/s % | Damage taken % | Extra drinking (s) | Lowest health "
           "(points) | Deaths yours → advice |")
    yield "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    for c in chains:
        y, a = c["recorded"], c["advice"]

        def mean(side, get):
            return statistics.mean(get(r) for r in side)
        rate_y = mean(y, lambda r: r["threat"] / r["seconds"])
        rate_a = mean(a, lambda r: r["threat"] / (r["seconds"] + r["wait"]))
        taken_y = mean(y, lambda r: r["taken"])
        yield (f"| {c.get('name') or c['zone']} | {c['pulls']} | {rate_y:.0f} | {100 * (rate_a / rate_y - 1):+.1f} | "
               f"{100 * (mean(a, lambda r: r['taken']) / max(taken_y, 1) - 1):+.1f} | "
               f"{mean(a, lambda r: r['wait']):.1f} | "
               f"{100 * (mean(a, lambda r: r['lowest']) - mean(y, lambda r: r['lowest'])):+.1f} | "
               f"{mean(y, lambda r: r['deaths']):.2f} → {mean(a, lambda r: r['deaths']):.2f} |")


def verdict(row):
    """'helped', 'hurt' or 'same', and the measure that decided it, by the owner's objective order."""
    a, r = row["advice"], row["recorded"]
    for key in OBJECTIVE:
        if a[key] is None or r[key] is None:
            continue
        diff = a[key] - r[key] if key == "lowest" else (a[key] - r[key]) / max(abs(r[key]), 1.0)
        if key == "taken":
            diff = -diff
            if abs(a[key] - r[key]) < TAKEN_FLOOR * row.get("max_hp", 0):
                continue
        if abs(diff) >= TOLERANCE[key]:
            return ("helped" if diff > 0 else "hurt"), key
    return "same", None


def _paired(rows, key, relative):
    pairs = [(r["recorded"][key], r["advice"][key]) for r in rows
             if r["recorded"][key] is not None and r["advice"][key] is not None]
    if len(pairs) < 2:
        return None, None
    if relative:
        base = sum(a for a, _ in pairs)
        if not base:
            return None, None
        d = [(b - a) / base * len(pairs) for a, b in pairs]
    else:
        d = [b - a for a, b in pairs]
    return statistics.mean(d), statistics.stdev(d) / math.sqrt(len(d))


def _cell(value, se, scale, digits):
    if value is None:
        return ""
    return f"{value * scale:+.{digits}f} ± {2 * se * scale:.{digits}f}"


SHOWN = (("lowest", "Lowest health (points)", False, 100, 1), ("died", "Deaths per 100 pulls", False, 100, 1),
         ("taken", "Damage taken %", True, 100, 1), ("threat", "Threat %", True, 100, 1),
         ("dealt", "Damage dealt %", True, 100, 1), ("mana_end", "Mana at end", False, 1, 0),
         ("at_risk", "Seconds at risk", False, 1, 2))


def groups(rows):
    yield "All pulls", rows
    for grouped, label in ((False, "solo"), (True, "grouped")):
        for band in st.BANDS:
            subset = [r for r in rows if r["grouped"] == grouped and r["band"] == band]
            if subset:
                yield f"{band}, {label}", subset
    for low, high in LEVELS:
        subset = [r for r in rows if low <= r["level"] <= high]
        if subset:
            yield f"Your level {low}-{high}", subset
    for _, _, label in st.GAPS:
        subset = [r for r in rows if st.gap_of(r) == label]
        if subset:
            yield f"Enemies {label}", subset
    danger = [r for r in rows if r["recorded"]["lowest"] is not None and r["recorded"]["lowest"] < 0.5]
    if danger:
        yield "Your lowest health under 50% (replayed)", danger


def report(rows):
    yield "# The addon's advice against your recorded casts"
    yield ""
    yield (f"{len(rows)} recorded pulls, each replayed with your casts and with the Auto objective's order, same "
           "dice. Cells are advice minus your casts, mean per pull ± two standard errors across pulls. Damage taken, "
           "threat and damage dealt are percent of your casts' total; lowest health is points of maximum health.")
    yield ""
    yield "## Outcome by group"
    yield ""
    yield ("| Group | Pulls | Helped | Hurt | Same | " + " | ".join(s[1] for s in SHOWN) + " |")
    yield "| --- | ---: | ---: | ---: | ---: | " + " | ".join("---:" for _ in SHOWN) + " |"
    for label, subset in groups(rows):
        tally = Counter(verdict(r)[0] for r in subset)
        cells = [_cell(*_paired(subset, key, rel), scale, digits) for key, _, rel, scale, digits in SHOWN]
        yield (f"| {label} | {len(subset)} | {tally['helped']} | {tally['hurt']} | {tally['same']} | "
               + " | ".join(cells) + " |")
    yield ""
    waits = [r["reaction"] for r in rows if r.get("reaction") is not None]
    if waits:
        yield (f"The advice is pressed your median wait after each global cooldown, measured per pull from your "
               f"casts (median over pulls {statistics.median(waits):.2f} s, waits over {MAX_WAIT} s left out). "
               "The next table presses it at once, to show how much of the difference is timing.")
    yield ""
    yield "## Outcome with the advice pressed at once"
    yield ""
    yield ("| Group | Pulls | Helped | Hurt | Same | " + " | ".join(s[1] for s in SHOWN) + " |")
    yield "| --- | ---: | ---: | ---: | ---: | " + " | ".join("---:" for _ in SHOWN) + " |"
    instant = [dict(r, advice=r["instant"]) for r in rows]
    for label, subset in groups(instant):
        tally = Counter(verdict(r)[0] for r in subset)
        cells = [_cell(*_paired(subset, key, rel), scale, digits) for key, _, rel, scale, digits in SHOWN]
        yield (f"| {label} | {len(subset)} | {tally['helped']} | {tally['hurt']} | {tally['same']} | "
               + " | ".join(cells) + " |")
    yield ""
    yield "## What decided each pull"
    yield ""
    yield "| Group | " + " | ".join(f"Helped by {k}" for k in OBJECTIVE) + " | " + \
        " | ".join(f"Hurt by {k}" for k in OBJECTIVE) + " |"
    yield "| --- | " + " | ".join("---:" for _ in range(2 * len(OBJECTIVE))) + " |"
    for label, subset in groups(rows):
        tally = Counter(verdict(r) for r in subset)
        yield (f"| {label} | " + " | ".join(str(tally[("helped", k)]) for k in OBJECTIVE) + " | "
               + " | ".join(str(tally[("hurt", k)]) for k in OBJECTIVE) + " |")
    yield ""
    yield "## Casts per pull, advice minus yours"
    yield ""
    names = sorted({n for r in rows for side in ("recorded", "advice") for n in r[side]["casts"]})
    names = [n for n in names if any(abs(r["advice"]["casts"].get(n, 0) - r["recorded"]["casts"].get(n, 0)) > 0.05
                                     for r in rows)]
    yield "| Group | " + " | ".join(names) + " |"
    yield "| --- | " + " | ".join("---:" for _ in names) + " |"
    for label, subset in groups(rows):
        cells = []
        for n in names:
            yours = statistics.mean(r["recorded"]["casts"].get(n, 0) for r in subset)
            adv = statistics.mean(r["advice"]["casts"].get(n, 0) for r in subset)
            cells.append(f"{yours:.1f} → {adv:.1f}")
        yield f"| {label} | " + " | ".join(cells) + " |"
    yield ""
    yield "## Pulls where the advice did worst on health"
    yield ""
    yield "| Zone | Start | Pack | Grouped | Your lowest | Advice lowest | Taken % | Threat % |"
    yield "| --- | --- | --- | --- | ---: | ---: | ---: | ---: |"
    tracked = [r for r in rows if r["recorded"]["lowest"] is not None and r["advice"]["lowest"] is not None]
    for r in sorted(tracked, key=lambda r: r["advice"]["lowest"] - r["recorded"]["lowest"])[:15]:
        a, y = r["advice"], r["recorded"]
        yield (f"| {r['zone']} | {str(r['start'])[:16]} | {r['band']} | {'yes' if r['grouped'] else 'no'} | "
               f"{100 * y['lowest']:.0f}% | {100 * a['lowest']:.0f}% | "
               f"{100 * (a['taken'] - y['taken']) / max(y['taken'], 1):+.1f} | "
               f"{100 * (a['threat'] - y['threat']) / max(y['threat'], 1):+.1f} |")


def main():
    import fpl_export as fe
    import rotation_cumulative
    import sim_errors
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rotation-data", type=Path, help="The installed RotationData.lua whose orders are played")
    parser.add_argument("--inputs", type=Path, help="A recorded export to replay")
    parser.add_argument("--sv", type=Path, help="Intact SavedVariables matching the export or the template")
    parser.add_argument("--template", type=Path, help="With --logs: an export whose snapshot is whole")
    parser.add_argument("--logs", type=Path, nargs="+", help="Combat logs to replay with their COMBATANT_INFO sheets")
    parser.add_argument("--runs", type=int, default=20, help="Trials per pull and way of playing")
    parser.add_argument("--history", type=Path, default=Path(fe.REPO) / "inputs/auto/dungeon-history.json")
    parser.add_argument("--rows", type=Path, nargs="+", required=True,
                        help="With --inputs or --logs, the JSON file to write. Otherwise the row files to report on")
    parser.add_argument("--out", type=Path, help="Write the report here instead of printing it")
    parser.add_argument("--chain", action="store_true",
                        help="With --inputs: play the run in order with mana carried between pulls instead")
    args = parser.parse_args()
    if args.inputs or args.logs:
        if not args.rotation_data or len(args.rows) != 1:
            parser.error("replaying needs --rotation-data and one --rows file")
        consts = fe.load_constants()
        sessions = rotation_cumulative.history_sessions(args.history, consts["character"]["guid"])
        row_for = experiment_row(st.load_orders(args.rotation_data), args.runs)
        if args.inputs and args.chain:
            data = replay.gear.model_modes.load_inputs(args.inputs)
            db = fe.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
            result = chain(data, db, consts, st.load_orders(args.rotation_data), args.runs, sessions=sessions)
            result["name"] = args.inputs.stem
            args.rows[0].write_text(json.dumps(dict(chain=result)), encoding="utf-8")
            print(f"{result['pulls']} pulls in order written to {args.rows[0]}")
            return
        if args.inputs:
            data = replay.gear.model_modes.load_inputs(args.inputs)
            db = fe.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
            rows = sim_errors.pull_rows(data, db, consts, runs=args.runs, sessions=sessions, row_for=row_for)
        else:
            import log_sheet_replays as lsr
            if not args.template:
                parser.error("--logs needs --template")
            data = replay.gear.model_modes.load_inputs(args.template)
            db = fe.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
            zones = {r["zone"] for s in sessions.values() for r in s["rows"]}
            template = lsr.Template(data, db, consts)
            rows = []
            for path in args.logs:
                rows += lsr.log_rows(template, path, zones, sessions, args.runs, row_for=row_for)
        args.rows[0].write_text(json.dumps(dict(runs=args.runs, rows=rows)), encoding="utf-8")
        print(f"{len(rows)} pulls written to {args.rows[0]}")
        return
    files = [json.loads(path.read_text(encoding="utf-8")) for path in args.rows]
    rows = st.unique([row for f in files for row in f.get("rows", ())])
    chains = [f["chain"] for f in files if "chain" in f]
    text = "\n".join(report(rows)) + "\n"
    if chains:
        text += "\n".join(chain_lines(chains)) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
