"""Measure the thresholds at which the addon's Auto objective changes the order it shows.

RotationAdvice.lua (advise, R.pressure) switches from the Threat order to Survival when your health falls below a
share of maximum, to Sustain when the highest party threat projected three seconds ahead is under a share of yours,
to Threat ("Build threat") when it is at or above 95% of yours, and to Speed when you are solo and the enemy is a
number of levels below you. This script replays recorded pulls with policies that make the same switches at
different thresholds and reports what each threshold does to the owner's objective: lowest health (the group's
healer modeled where a party member healed you), then damage taken, then threat, then damage.

Every policy plays a pull with the same dice (common seeds), so the differences between thresholds are paired.
The orders are the installed RotationData.lua's: the profile's priority is Threat, plans[band] holds Speed,
Sustain and Survival. Hammer of Wrath is appended where the spellbook has it, as Rotation.lua does.

Recorded pulls keep each enemy's recorded departure, so a faster order shows as more damage, not a shorter pull.
The solo Speed comparison instead gives each enemy its recorded maximum health and lets it die from your damage.

Run once per export (--inputs) or per set of combat logs (--template, --logs) to write rows, then once over the
row files for the report.
"""
import argparse
import json
import math
import statistics
from dataclasses import replace
from pathlib import Path

import _paths  # noqa: F401
import pull_sim_report as replay

ps = replay.ps

BANDS = ("1 attacker", "2-4 attackers", "5+ attackers")
# Health shares at which Survival replaces Threat. 0 never switches, 1 always plays Survival.
HEALTH_LEVELS = (0.0, 0.2, 0.35, 0.5, 0.65, 1.0)
# Projected party threat as a share of yours under which Sustain replaces Threat. 0 never switches.
SAVE_LEVELS = (0.0, 0.2, 0.35, 0.5, 0.65, 0.8, 0.9)
BUILD = 0.95          # RotationAdvice.lua's "Build threat" share, kept fixed while SAVE_LEVELS vary
LOW_HEALTH = 0.35     # RotationAdvice.lua's Survival share, used for the urgent-against-survival comparison
TREND_SECONDS = 3.0   # R.pressure projects the closing rate this far ahead
# R.pressure compares readings at most 2 s apart. Readings under 0.5 s apart are skipped here: sim events can come
# milliseconds apart and would make the closing rate noise, where the client's threat events are about 0.5 s apart.
READING_AGE = (0.5, 2.0)
GAPS = ((-math.inf, 2, "0-2 levels below or higher"), (3, 5, "3-5 below"), (6, 7, "6-7 below"),
        (8, 10, "8-10 below"), (11, math.inf, "11+ below"))


def band_of(n):
    return BANDS[0] if n <= 1 else BANDS[1] if n <= 4 else BANDS[2]


def load_orders(path):
    """{band: {objective: (order, keep Holy Shield's mana before Consecration)}} from an installed RotationData.lua."""
    from slpp import slpp as lua
    text = Path(path).read_text(encoding="utf-8")
    data = lua.decode(text[text.index("{"):])
    out = {}
    for profile in data["profiles"]:
        label = profile.get("label")
        if label not in BANDS:
            continue
        plans = data["plans"][label]
        # Rotation.lua sets reserve_shield on the Survival variant only.
        out[label] = dict(threat=(tuple(profile["priority"]), False),
                          **{k: (tuple(plans[k]["priority"]), k == "survival")
                             for k in ("speed", "sustain", "survival") if k in plans})
    return out


def priority(order, reserve, spells):
    names = [n for n in order if n in spells]
    if ps.HAMMER in spells and ps.HAMMER not in names:
        names.append(ps.HAMMER)
    return replay.policy_for(tuple(names), reserve, spells)


class Switch(ps.Priority):
    """Plays `base` and changes to `other` while test(sim) holds. It is a Priority with no order of its own so that
    the simulator wakes it when a cooldown or a seal ends, as it wakes the orders it switches between."""

    def __init__(self, base, other, test):
        super().__init__(())
        self.base, self.other, self.test = base, other, test

    def __call__(self, sim):
        (self.other if self.test(sim) else self.base)(sim)


def low_health(share):
    return lambda sim: sim.health is not None and sim.health < share * sim.max_hp


class Pressure:
    """R.pressure on the simulated pull: 'recover' when the highest other player's threat on your target is past
    the 110% at which an enemy changes target, 'build' when the projected demand is at least BUILD of your threat,
    'save' when it is under `save` of yours, otherwise None. None also without a reading 0.5 to 2 s old on the
    same target or without anyone else's threat (solo)."""

    def __init__(self, save):
        self.save = save
        self.sim, self.readings = None, []

    def __call__(self, sim):
        if sim is not self.sim:
            self.sim, self.readings = sim, []
        f = sim.focus
        if f is None or sim.mobs[f].rival is None:
            return None
        now, own, rival = sim.now, sim.threat[f], sim.rival_threat(f)
        self.readings = [r for r in self.readings if r[0] == f and now - r[1] <= READING_AGE[1]]
        prior = next((r for r in reversed(self.readings) if now - r[1] >= READING_AGE[0]), None)
        if not self.readings or now - self.readings[-1][1] >= READING_AGE[0] / 2:
            self.readings.append((f, now, own, rival))
        if rival > 1.1 * own:
            return "recover"
        if own <= 0 or prior is None or own < prior[2]:
            return None
        closing = ((rival - prior[3]) - (own - prior[2])) / (now - prior[1])
        demand = rival + TREND_SECONDS * max(0.0, closing)
        if demand >= BUILD * own:
            return "build"
        if demand < self.save * own:
            return "save"
        return None


class Auto(ps.Priority):
    """The Auto objective restricted to the switches under test: Survival under `health` of maximum, Threat when
    party threat is urgent, Sustain when it is low. survival_first puts low health before urgent threat; the addon
    puts urgent threat first. A Priority with no order of its own, as Switch."""

    def __init__(self, policies, health, save, survival_first=False):
        super().__init__(())
        self.p, self.health, self.survival_first = policies, health, survival_first
        self.pressure = Pressure(save)

    def __call__(self, sim):
        mode = self.pressure(sim)
        low = sim.health is not None and sim.health < self.health * sim.max_hp
        urgent = mode in ("recover", "build")
        if low and (self.survival_first or not urgent):
            key = "survival"
        elif urgent:
            key = "threat"
        elif mode == "save":
            # RotationAdvice.lua's choose() skips Consecration on one attacker while party threat is low.
            key = "sustain_single" if sim.engaged == 1 else "sustain"
        else:
            key = "threat"
        self.p[key](sim)


def finite(trace, encounter):
    """The encounter with each enemy at its recorded maximum health, dying from damage instead of leaving at its
    recorded time. None when an enemy has no recorded maximum health."""
    by_guid = {}
    for guid, t in trace["targets"].items():
        maxima = [h["max_hp"] for h in t.get("health") or () if h.get("max_hp")]
        if maxima:
            by_guid[guid] = max(maxima)
    if any(m.guid not in by_guid for m in encounter.mobs):
        return None
    mobs = tuple(replace(m, hp=by_guid[m.guid], leave=None, killed_by_swing=False) for m in encounter.mobs)
    # The pull ends when the last enemy dies, not at the recording's last event.
    return replace(encounter, mobs=mobs, replay_to_end=False,
                   max_seconds=max(ps.Encounter.max_seconds, 4 * encounter.max_seconds))


def measures(results, max_hp, encounter=None):
    """Means over runs of the quantities the report compares. With the encounter, survival is the mean survival
    cost in the healer's mana (live_encounters.survival_costs; None without the healer)."""
    import live_encounters
    n = len(results)
    costs = live_encounters.survival_costs(results, encounter, max_hp) if encounter is not None else None

    def mean(get):
        return sum(get(r) for r in results) / n
    tracked = results[0].health_min is not None
    return dict(
        lowest=mean(lambda r: max(0.0, r.health_min) / max_hp) if tracked else None,
        died=mean(lambda r: r.died_at is not None),
        taken=mean(lambda r: r.taken["melee"] + r.taken["other"]),
        threat=mean(lambda r: r.threat), dealt=mean(lambda r: sum(r.damage_by_source.values())),
        mana_end=mean(lambda r: r.mana_end), at_risk=mean(lambda r: r.at_risk), seconds=mean(lambda r: r.seconds),
        killed=mean(lambda r: len(r.deaths)), survival=sum(costs) / n if costs else None)


def experiment_row(orders, runs):
    """A row_for function for sim_errors.pull_rows and log_sheet_replays.log_rows."""
    def row_for(trace, setup, encounter, start, casts, _runs, seed, *, zone, log, index, when, level, regen,
                low=None):
        n = len(encounter.mobs)
        band = band_of(n)
        spells = setup.spells
        policies = {k: priority(order, reserve, spells) for k, (order, reserve) in orders[band].items()}
        order, reserve = orders[band]["sustain"]
        ground = {n for n, spell in spells.items() if n == ps.GROUND or spell.family == ps.GROUND}
        policies["sustain_single"] = priority([n for n in order if n not in ground], reserve, spells)
        fixed = [c for c in casts if c[1] not in replay.MODELED and (spells[c[1]].family or c[1]) != ps.GROUND]
        grouped = bool(trace.get("party_heals")) or any(m.rival is not None for m in encounter.mobs)
        usual = statistics.median_low([m.level for m in encounter.mobs])
        hp = setup.char["HP"]

        def play(policy, enc=encounter):
            return measures(ps.simulate(setup, enc, start, policy, casts=fixed, runs=runs, seed=seed), hp, enc)

        out = dict(zone=zone, log=log, index=index, start=when, level=level, enemy_level=usual, band=band,
                   grouped=grouped, healer=encounter.healer is not None, regen=regen, health={}, save={})
        for share in HEALTH_LEVELS:
            test = low_health(share)
            policy = policies["threat"] if share == 0 else policies["survival"] if share == 1 else \
                Switch(policies["threat"], policies["survival"], test)
            out["health"][str(share)] = play(policy)
        if grouped:
            for save in SAVE_LEVELS:
                out["save"][str(save)] = play(Auto(policies, 0.0, save))
            out["urgent_first"] = play(Auto(policies, LOW_HEALTH, 0.8))
            out["survival_first"] = play(Auto(policies, LOW_HEALTH, 0.8, survival_first=True))
        else:
            solo = finite(trace, encounter)
            if solo is not None:
                out["solo"] = {k: play(policies[k], solo) for k in ("threat", "speed")}
        return out
    return row_for


def wisdom_rows(data, db, consts, percents=(2, 5, 8), seconds=tuple(range(2, 31, 2)) + (35, 40, 50, 60)):
    """seal_planner's one-enemy comparison of Seal of Wisdom and its Judgement against keeping Seal of Fury, with
    Fury up and little mana left (the hidden-mana rule's case: Holy Shield or Consecration lacks mana), by the
    seconds the enemy has left. One row per (percent, seconds): Wisdom minus Fury in ending mana, threat and damage
    taken. The fight comes from the export's one-enemy pulls as seal_planner.build takes it."""
    import rotation_theory as rt
    import seal_planner as sp
    from collections import Counter
    matched = replay.gear.match_recordings(data, consts)
    singles = [(s, n) for s, n in matched if s.get("n_attackers") == 1] or matched
    ch = rt.Character(data, db, consts)
    measured, _, _ = rt.gear.encounter_inputs(singles, consts)
    fight = {**{k: ch.fight[k] for k in rt.FIGHT_KEYS}, **measured, "N_MOBS": 1}
    haste = Counter(s.get("haste") or 1 for s, _ in singles).most_common(1)[0][0]
    rules, _ = sp.projected(ch, fight, haste)
    out = []
    for pct in percents:
        for t in seconds:
            fury = sp.simulate(rules, t, pct, "Fury", fury_up=True)
            wisdom, reason = sp._attempt(rules, t, pct, "Wisdom", fury_up=True)
            out.append(dict(percent=pct, seconds=t, mana=wisdom.mana_remaining - fury.mana_remaining,
                            threat=wisdom.threat - fury.threat, taken=wisdom.damage_taken - fury.damage_taken,
                            incomplete=reason or bool(wisdom.issues), max_mana=rules.max_mana))
    return out


def _diffs(rows, get_a, get_b, key, relative=False):
    """Mean over pulls of b - a (or of the totals' ratio when relative) and its standard error across pulls."""
    pairs = [(get_a(r).get(key), get_b(r).get(key)) for r in rows]
    pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
    if len(pairs) < 2:
        return None, None, len(pairs)
    if relative:
        base = sum(a for a, _ in pairs)
        if not base:
            return None, None, len(pairs)
        d = [(b - a) / base * len(pairs) for a, b in pairs]
    else:
        d = [b - a for a, b in pairs]
    return statistics.mean(d), statistics.stdev(d) / math.sqrt(len(d)), len(d)


def _fmt(value, se, pct=False, digits=2):
    if value is None:
        return ""
    scale = 100 if pct else 1
    return f"{value * scale:+.{digits}f} ± {2 * se * scale:.{digits}f}"


def gap_of(row):
    gap = row["level"] - row["enemy_level"]
    return next(label for low, high, label in GAPS if low <= gap <= high)


def unique(rows):
    """One row per pull. A pull the addon recorded and a log replay both cover keeps the addon's row, whose sheet
    comes from the snapshot of its day."""
    kept = {}
    for row in rows:
        key = row["log"], row["index"]
        if key not in kept or (kept[key]["regen"] == "log" and row["regen"] != "log"):
            kept[key] = row
    return list(kept.values())


def report(rows):
    yield "# Auto objective switch thresholds"
    yield ""
    grouped = [r for r in rows if r["grouped"]]
    yield (f"{len(rows)} recorded pulls replayed, {len(grouped)} of them with another player's damage or healing. "
           "The first row of each table gives its means per pull; each other cell is the mean change per pull "
           "against the first row, ± two standard errors across pulls. "
           "Survival cost (live_encounters.survival_costs, pulls with the healer only) is percent of the healer's "
           "mana pool per pull. Lowest health changes are in points of maximum health; damage taken, threat and damage dealt are "
           "percent of the first row's total; mana is mana per pull; time at risk is seconds per pull with another "
           "player's threat on an enemy above 110% of yours.")
    measures_shown = (("survival", "Survival cost", False, True),
                      ("lowest", "Lowest health", False, True), ("died", "Deaths per pull", False, False),
                      ("taken", "Damage taken", True, False), ("threat", "Threat", True, False),
                      ("dealt", "Damage dealt", True, False), ("mana_end", "Mana at end", False, False),
                      ("at_risk", "Time at risk", False, False))

    def table(subset, keys, getter, base_key, title):
        yield ""
        yield f"## {title}"
        yield ""
        yield f"{len(subset)} pulls."
        yield ""
        yield "| Threshold | " + " | ".join(m[1] for m in measures_shown) + " |"
        yield "| --- | " + " | ".join("---:" for _ in measures_shown) + " |"
        base = []
        for key, _, relative, points in measures_shown:
            values = [getter(r, base_key)[key] for r in subset if getter(r, base_key).get(key) is not None]
            mean = statistics.mean(values) if values else None
            base.append("" if mean is None else f"{100 * mean:.1f}%" if points else
                        f"{mean:,.0f}" if relative else f"{mean:.2f}")
        yield f"| {base_key} (mean per pull) | " + " | ".join(base) + " |"
        for k in keys[1:]:
            cells = []
            for key, _, relative, points in measures_shown:
                v, se, _ = _diffs(subset, lambda r: getter(r, base_key), lambda r, k=k: getter(r, k), key, relative)
                cells.append(_fmt(v, se, pct=relative or points, digits=2 if not relative else 2))
            yield f"| {k} | " + " | ".join(cells) + " |"

    def health(r, k):
        return r["health"][k]
    keys = [str(s) for s in HEALTH_LEVELS]
    yield from table(rows, keys, health, "0.0", "Survival below a share of maximum health, all pulls")
    low = [r for r in rows if r["health"]["0.0"]["lowest"] is not None and r["health"]["0.0"]["lowest"] < 0.5]
    yield from table(low, keys, health, "0.0", "The same on pulls whose lowest health under Threat is below 50%")
    for band in BANDS:
        subset = [r for r in rows if r["band"] == band]
        yield from table(subset, keys, health, "0.0", f"Survival below a share of maximum health, {band}")

    def save(r, k):
        return r["save"][k]
    keys = [str(s) for s in SAVE_LEVELS]
    yield from table(grouped, keys, save, "0.0", "Sustain under a share of your threat, grouped pulls")
    for band in BANDS:
        subset = [r for r in grouped if r["band"] == band]
        yield from table(subset, keys, save, "0.0", f"Sustain under a share of your threat, {band}")

    both = [r for r in grouped if "urgent_first" in r]
    yield from table(both, ["urgent_first", "survival_first"], lambda r, k: r[k], "urgent_first",
                     f"Low health ({LOW_HEALTH:.0%}) against urgent party threat, grouped pulls")

    solo = [r for r in rows if r.get("solo")]
    yield ""
    yield "## Speed against Threat when solo, enemies dying from your damage"
    yield ""
    yield (f"{len(solo)} solo pulls. Speed minus Threat per pull, ± two standard errors. Seconds is the pull's "
           "length; lowest health in points of maximum.")
    yield ""
    yield "| Enemy level | Pulls | Seconds | Lowest health | Damage taken | Mana at end |"
    yield "| --- | ---: | ---: | ---: | ---: | ---: |"
    for _, _, label in GAPS:
        subset = [r for r in solo if gap_of(r) == label]
        if not subset:
            continue
        cells = []
        for key, pct, rel in (("seconds", False, False), ("lowest", True, False), ("taken", True, True),
                              ("mana_end", False, False)):
            v, se, _ = _diffs(subset, lambda r: r["solo"]["threat"], lambda r: r["solo"]["speed"], key, rel)
            cells.append(_fmt(v, se, pct=pct))
        yield f"| {label} | {len(subset)} | " + " | ".join(cells) + " |"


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
    parser.add_argument("--runs", type=int, default=20, help="Trials per pull and policy")
    parser.add_argument("--history", type=Path, default=Path(fe.REPO) / "inputs/auto/dungeon-history.json")
    parser.add_argument("--rows", type=Path, nargs="+", required=True,
                        help="With --inputs or --logs, the JSON file to write. Otherwise the row files to report on")
    parser.add_argument("--out", type=Path, help="Write the report here instead of printing it")
    parser.add_argument("--wisdom", action="store_true",
                        help="With --inputs: print the Seal of Wisdom against Fury table at low mana and stop")
    args = parser.parse_args()
    if args.wisdom:
        consts = fe.load_constants()
        data = replay.gear.model_modes.load_inputs(args.inputs)
        db = fe.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
        rows = wisdom_rows(data, db, consts)
        args.rows[0].write_text(json.dumps(rows), encoding="utf-8")
        for r in rows:
            print(r)
        return
    if args.inputs or args.logs:
        if not args.rotation_data or len(args.rows) != 1:
            parser.error("replaying needs --rotation-data and one --rows file")
        consts = fe.load_constants()
        sessions = rotation_cumulative.history_sessions(args.history, consts["character"]["guid"])
        row_for = experiment_row(load_orders(args.rotation_data), args.runs)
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
    rows = unique([row for path in args.rows for row in json.loads(path.read_text(encoding="utf-8"))["rows"]])
    text = "\n".join(report(rows)) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
