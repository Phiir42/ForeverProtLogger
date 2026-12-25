"""The recorded visits that cooldown_planner.py plays, and how closely the simulator repeats what the logs show."""
import functools
import io
import statistics
from collections import Counter
from dataclasses import replace
from pathlib import Path

from pipeline import carried_runs, enemy_observations, fpl_common, fpl_sv, recorded_encounters, replay_experiment
from pipeline import replay_validation, run_predictions, run_trials
from pipeline.pull_bands import ABOVE
from pipeline.rotation_cumulative import LEVEL_GAP
from research import cooldown_spends as cs, cooldown_windows, dynamic_fights, flip_assumptions

ps = cs.ps
# The shares of maximum health whose crossings accuracy() counts: the installed ladder's three and one half, where the
# Auto objective turns to survival (advice_trials.LOW_HEALTH).
CROSSED = (0.7, 0.5, 0.3, 0.2)
# Seconds after a pull's last event in which a death still belongs to it. The log wrote each of your 10 deaths in a
# recorded pull within a tenth of a second of that event (8 November to 16 December 2026). One second is a judgement.
LATE = 1.0


@functools.cache
def inputs(work, sv):
    """(constants, template, sessions of the dungeon history) from the PC's files. Raises fpl_common.Stop with the
    reason when no export has its whole snapshot in the save."""
    consts = fpl_common.load_constants()
    template, _ = run_predictions.template(consts, fpl_sv.load_sv(Path(sv)), Path(work))
    return consts, template, replay_experiment.history(Path(work) / "dungeon-history.json", consts)


def logs(work, sv):
    """The combat logs of the dungeon history's sessions, oldest session first."""
    consts, _, sessions = inputs(work, sv)
    found = (run_predictions.log_for(consts, key) for key, s in sorted(sessions.items()) if s["rows"])
    return [str(log) for log in found if log]


def read_log(job):
    """The visits of one combat log, as run_trials.log_runs, with your immunities (cooldown_windows) and what the log
    shows for each pull (logged): damage taken, whether you died, the lowest health share (0 when you died) and `fight`,
    the pull with enemies that die from damage (dynamic_fights), None where the log doesn't show every death."""
    work, sv, path = job
    consts, template, sessions = inputs(work, sv)
    rows = [r for s in sessions.values() for r in s["rows"]]
    keep, cases = [], []
    collect = carried_runs.collector(rows, keep)

    def row_for(case):
        collect(case)
        cases.append((replace(case, encounter=keep[-1].encounter), None))
    path = Path(path)
    recorded_encounters.log_rows(template, path, {r["zone"] for r in rows if r.get("zone")}, sessions, 1,
                                 out=io.StringIO(), row_for=row_for)
    if not keep:
        return []
    logged, guid = {}, consts["character"]["guid"]
    deaths, windows = cooldown_windows.read(path, guid)
    finite = dynamic_fights.with_tails(cases, enemy_observations.session_key(path.name), Path(work))
    for pull, (case, _) in zip(keep, finite, strict=True):
        seen = replay_validation.observed(case.trace, pull.setup)
        died = died_in(pull, deaths)
        logged[id(pull)] = dict(taken=seen["melee"] + seen["other"], low=0.0 if died else case.low, died=died,
                                bulwark=seen["bulwark"] or 0.0, fight=dynamic_fights.encounter(case)[0])
    carried_runs.attach_between(keep, carried_runs.own_mana(path, guid))
    out = []
    for run in carried_runs.split_runs(keep):
        name = f"{run[0].zone}, {run[0].stamp[:10]}"
        visit = cs.Visit(name, run, carried_runs.fit_outside(run, carried_runs.gap_check(run)),
                         [logged[id(p)] for p in run])
        visit.windows = [w for w in windows if visit.start <= w["at"] <= visit.end]
        out.append(visit)
    return out


def died_in(pull, deaths):
    """Whether one of your deaths (epoch seconds) falls into the pull."""
    return any(pull.at <= t <= pull.at + pull.seconds + LATE for t in deaths)


# A visit needs this many pulls for a cooldown to come back, as cooldown_runs.read_log (a judgement).
LEAST_PULLS = 8


def grouped(visit):
    """A visit with a healer: a modeled one in at least half of its pulls (a judgement), because the survival cost is
    counted in the healer's mana."""
    healed = sum(p.encounter.healer is not None for p in visit.pulls)
    return len(visit.pulls) >= LEAST_PULLS and 2 * healed >= len(visit.pulls)


def at_level(visit):
    """False when the median enemy is so far below you that the cumulative model would pass the visit over
    (rotation_cumulative.weigh)."""
    levels = sorted(m.level for p in visit.pulls for m in p.encounter.mobs if m.level)
    return not levels or levels[len(levels) // 2] + ABOVE + LEVEL_GAP >= visit.level


def with_fights(visit):
    """The visit with enemies that die from damage wherever the log allows it. Only there can extra damage end a
    fight sooner. The other pulls keep the times at which their enemies left."""
    pulls = [replace(p, encounter=seen["fight"]) if seen["fight"] else p
             for p, seen in zip(visit.pulls, visit.logged, strict=True)]
    return replace(visit, pulls=pulls)


def replay(visit, trial, seed=0):
    """One trial of the casts as they were made, defensive ones included, with mana and cooldowns carried: for each
    pull (damage taken, lowest health share, died, mana at the start, damage Templar's Bulwark absorbed)."""
    carry, out = None, []
    for i, pull in enumerate(visit.pulls):
        recorded = replace(pull, encounter=pull.recorded_encounter, start=pull.recorded_start)
        start = recorded.start if carry is None else carried_runs.opening(recorded, recorded.start, carry, visit.outside)
        sim = ps.Pull(recorded.setup, recorded.encounter, start, None, pull.recorded, cs.seed_of(visit, trial, i, seed))
        result = sim.run()
        carry = carried_runs.after(recorded, sim, result)
        low = 1.0 if result.health_min is None else cs.survival_cost.lowest_share(result, pull.setup.char["HP"])
        out.append((result.taken["melee"] + result.taken["other"], low, result.died_at is not None, start.mana,
                    result.taken["bulwark"]))
    return out


def accuracy(job):
    """How the replay of the casts made compares with the log over one visit's pulls: sums over the pulls whose log
    shows the measure."""
    visit, trials, seed = job
    played = [replay(visit, k, seed) for k in range(trials)]
    out = Counter(pulls=len(visit.pulls))
    for i, (pull, seen) in enumerate(zip(visit.pulls, visit.logged, strict=True)):
        runs = [trial[i] for trial in played]
        out.update(taken_log=seen["taken"], taken=statistics.fmean(r[0] for r in runs),
                   bulwark_log=seen["bulwark"], bulwark=statistics.fmean(r[4] for r in runs),
                   deaths=sum(r[2] for r in runs) / trials, deaths_log=seen["died"])
        if pull.mana_start is not None:
            gap = statistics.fmean(r[3] for r in runs) - pull.mana_start
            out.update(openings=1, opening=gap, opening_off=abs(gap))
        if seen["low"] is None:
            continue
        lows = [r[1] for r in runs]
        off = statistics.fmean(lows) - seen["low"]
        out.update(lows=1, low_log=seen["low"], low=statistics.fmean(lows), low_off=abs(off))
        for share in CROSSED:
            out[f"log<{share}"] += seen["low"] < share
            out[f"sim<{share}"] += sum(low < share for low in lows) / trials
    return dict(out)


def near(visit, level):
    """run_trials.near: the visit's level and enemies are close enough to a character at `level`."""
    return run_trials.near(visit.pulls, level)


# What six levels add to the sheet of a level 54 human paladin with Undead racial offsets in the same gear, with Blessing of
# Kings: base stats, base health and mana of Classic, three attack power and five Defense a level, and the last four points of
# Deflection. The ranks of spells stay as they are.
SIX_LEVELS = dict(LEVEL=6, DEF=30, HP=259 + 15 * 1.1 * 11, MANA=147 + 15 * 1.1 * 7, INT=1.1 * 7, SPI=1.1 * 8, STR=1.1 * 12,
                  AP=18 + 2 * 1.1 * 12, ARMOR=2 * 1.1 * 6 + 146, PARRY=4)
A_LEVEL = 1.046     # hits before armor grow by this much a level in the logs (pipeline/upcoming_dungeons.py)


def raised(visit, hits):
    """The visit as if you and its enemies were six levels higher, each hit `hits` times as large. A stand-in for level 60
    dungeons, not a forecast: pull sizes, spells, the group's speed and the healer's share of your health stay as recorded."""
    pulls = []
    for p in visit.pulls:
        c = dict(p.setup.char)
        for k, v in SIX_LEVELS.items():
            c[k] = c.get(k, 0) + v
        for k in ("W_MIN", "W_MAX"):
            c[k] += SIX_LEVELS["AP"] * (c.get("W_SPEED") or c["SPEED"]) / 14
        setup = replace(p.setup, char=c, table=ps.formula_table(c["LEVEL"], c["HIT"], c["CRIT"], c["EXP"]))
        enc = flip_assumptions.enemy_damage(p.encounter, hits)
        enc = replace(enc, mobs=tuple(replace(m, level=m.level + 6 if m.level else m.level) for m in enc.mobs))
        start = replace(p.start, mana=p.start.mana * c["MANA"] / p.setup.char["MANA"],
                        health=p.start.health and p.start.health * c["HP"] / p.setup.char["HP"])
        pulls.append(replace(p, setup=setup, encounter=enc, start=start))
    return replace(visit, pulls=pulls)
