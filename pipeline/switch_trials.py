"""Measure the thresholds at which the addon's Auto objective changes the order it shows."""
import math
import statistics
from dataclasses import replace

from pipeline.live_encounters import LOW_HEALTH, SAVE_SHARE
from pipeline import pull_replay as replay
from pipeline.replay_experiment import BANDS
from pipeline import recordings

ps = replay.ps

# Health shares at which Survival replaces Threat. 0 never switches, 1 always plays Survival.
HEALTH_LEVELS = (0.0, 0.2, 0.35, 0.5, 0.65, 1.0)
# Projected party threat as a share of yours under which Sustain replaces Threat. 0 never switches.
SAVE_LEVELS = (0.0, 0.2, 0.35, 0.5, 0.65, 0.8, 0.9)
BUILD = 0.95          # RotationAdvice.lua's "Build threat" share, kept fixed while SAVE_LEVELS vary
TREND_SECONDS = 3.0   # R.pressure projects the closing rate this far ahead
# R.pressure compares readings at most 2 s apart. Readings under 0.5 s apart are skipped here: sim events can come
# milliseconds apart and would make the closing rate noise, where the client's threat events are about 0.5 s apart.
READING_AGE = (0.5, 2.0)
GAPS = ((-math.inf, 2, "0-2 levels below or higher"), (3, 5, "3-5 below"), (6, 7, "6-7 below"),
        (8, 10, "8-10 below"), (11, math.inf, "11+ below"))


def band_of_count(n):
    """The pack band of n attackers."""
    return BANDS[0] if n <= 1 else BANDS[1] if n <= 4 else BANDS[2]


JUDGE_SOON = 1.5    # s: a Judgement ready within this long lets Bank change the seal to Wisdom (a judgement)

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


class Bank(ps.Priority):
    """Plays `inner` and judges Wisdom on your target while mana is under `below` of maximum: Seal of Wisdom,
    Judgement, then back to the inner order's seal; with `hold`, keeps Seal of Wisdom up until mana reaches `hold`
    of maximum, unless more than `hold_most` enemies are engaged. A Priority with no order of its own, so the
    simulator wakes it when a cooldown or a seal ends."""

    def __init__(self, inner, below, hold=None, hold_most=None):
        super().__init__(())
        self.inner, self.below, self.hold, self.hold_most = inner, below, hold, hold_most
        self.sim, self.holding = None, False

    def __call__(self, sim):
        if sim is not self.sim:
            self.sim, self.holding = sim, False
        share = sim.mana / sim.max_mana
        crowded = self.hold_most is not None and sim.engaged > self.hold_most
        if self.holding and (share >= self.hold or crowded):
            self.holding = False
        judged = sim.wisdom_on_target()
        want = sim.focus is not None and share < self.below and not judged
        lock = False
        if want or self.holding:
            if not sim.seal_up(ps.WISDOM):
                soon = any(name in sim.spells and sim.ready.get(name, 0.0) <= sim.now + JUDGE_SOON
                           for name in ps.JUDGEMENTS)
                if (soon or self.holding) and sim.usable(ps.WISDOM):
                    sim.cast(ps.WISDOM)
                    return
            else:
                lock = True
            if (self.hold is not None and share < self.hold and not crowded
                    and (judged or sim.seal_up(ps.WISDOM))):
                self.holding = True
        sim.seal_lock = lock or (self.holding and sim.seal_up(ps.WISDOM))
        try:
            self.inner(sim)
        finally:
            sim.seal_lock = False


class Auto(ps.Priority):
    """The Auto objective restricted to the switches under test: Survival under `health` of maximum, Threat when
    party threat is urgent, Sustain when it is low. Set survival_first=False to measure the cost of putting
    urgent threat first. A Priority with no order of its own, as Switch."""

    def __init__(self, policies, health, save, survival_first=True):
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
    from pipeline import live_encounters
    from pipeline.enemy_lifetimes import death_duration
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
        mana_end=mean(lambda r: r.mana_end), at_risk=mean(lambda r: r.at_risk),
        seconds=mean(lambda r: death_duration(r, encounter) if encounter else r.seconds),
        killed=mean(lambda r: len(r.deaths)), survival=sum(costs) / n if costs else None)


def experiment_row(orders, runs):
    """A row_for function for sim_errors.pull_rows and log_sheet_replays.log_rows."""
    def row_for(case):
        """One replayed pull's row: its identifying fields, and the measures under the Threat order switching to
        Survival at each health share, under Auto at each sustain threshold (grouped pulls) or under Threat and Speed
        with enemies dying from your damage (solo pulls)."""
        trace, setup, encounter, start, seed = case.trace, case.setup, case.encounter, case.start, case.seed
        band = band_of_count(len(encounter.mobs))
        spells = setup.spells
        policies = {k: priority(order, reserve, spells) for k, (order, reserve) in orders[band].items()}
        order, reserve = orders[band]["sustain"]
        ground = {n for n, spell in spells.items() if n == ps.GROUND or spell.family == ps.GROUND}
        policies["sustain_single"] = priority([n for n in order if n not in ground], reserve, spells)
        fixed = case.unmodeled_casts(spells)
        grouped = bool(trace.get("party_heals")) or any(m.rival is not None for m in encounter.mobs)
        usual = statistics.median_low([m.level for m in encounter.mobs])
        hp = setup.char["HP"]

        def play(policy, enc=encounter):
            return measures(ps.simulate(setup, enc, start, policy, casts=fixed, runs=runs, seed=seed), hp, enc)

        out = dict(**case.identity(), enemy_level=usual, band=band,
                   grouped=grouped, healer=encounter.healer is not None, regen=case.regen, health={}, save={})
        for share in HEALTH_LEVELS:
            test = low_health(share)
            policy = policies["threat"] if share == 0 else policies["survival"] if share == 1 else \
                Switch(policies["threat"], policies["survival"], test)
            out["health"][str(share)] = play(policy)
        if grouped:
            for save in SAVE_LEVELS:
                out["save"][str(save)] = play(Auto(policies, 0.0, save))
            out["urgent_first"] = play(Auto(policies, LOW_HEALTH, SAVE_SHARE, survival_first=False))
            out["survival_first"] = play(Auto(policies, LOW_HEALTH, SAVE_SHARE, survival_first=True))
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
    from pipeline import rotation_character as rt
    from pipeline import seal_planner as sp
    matched = recordings.match_recordings(data, consts)
    singles = [(s, n) for s, n in matched if s.get("n_attackers") == 1] or matched
    ch = rt.Character(data, db, consts)
    measured, _, _ = recordings.encounter_inputs(singles, consts)
    fight = dict(ch.fight, **measured)
    fight.update(N_MOBS=1, MOB_ARMOR=rt.af.mob_armor(fight["MOB_LVL"]))
    sheet = sp.replay.event_setup(ch, fight)
    out = []
    if sp.WISDOM not in sheet.spells:
        return out
    for pct in percents:
        for t in seconds:
            _, results = sp.comparison(sheet, fight, t, pct, True)
            fury, wisdom = results["Fury"], results["Wisdom"]
            out.append(dict(percent=pct, seconds=t, mana=wisdom["end"] - fury["end"],
                            threat=wisdom["threat"] - fury["threat"], taken=wisdom["taken"] - fury["taken"],
                            incomplete=wisdom["reason"], max_mana=sheet.char["MANA"]))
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
    """Lines of the switch threshold report: the change per pull from switching to Survival below each health share,
    from Auto's sustain thresholds on grouped pulls, urgent-first against survival-first, and Speed against Threat on
    solo pulls."""
    yield "# Auto objective switch thresholds"
    yield ""
    grouped = [r for r in rows if r["grouped"]]
    yield (f"{len(rows)} recorded pulls replayed, {len(grouped)} of them with another player's damage or healing. "
           "The first row of each table gives its means per pull; each other cell is the mean change per pull "
           "against the first row, ± two standard errors across pulls. "
           "Survival cost (live_encounters.survival_costs, pulls with the healer only) is percent of the healer's "
           "mana pool per pull. Lowest health changes are in points of maximum health; damage taken, "
           "threat and damage dealt are "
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
