r"""When to spend each long cooldown over a dungeon run, tested on recorded visits.

Run from the checkout root on the PC. Reads the newest whole export, the save, the dungeon history, the combat logs and
RotationData.lua. Prints Markdown or writes it to --out, and writes every number to --json. No advice or score changes.

    python -m tools.cooldown_planner --out inputs\local-comparisons\cooldowns.md
    python -m tools.cooldown_planner --last 2 --trials 4 --only "Templar's Bulwark"

Each visit is played on the event simulator with mana, cooldowns and Forbearance carried from pull to pull, so a use
changes your health, the healer's casts and whether you die. One cooldown at a time follows another rule while the rest
follow Chris's habit. Every way of playing a visit meets the same dice. Rules are fitted on visits that ended before the
visit they are tried on.
"""
import argparse
import json
import multiprocessing
import statistics
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from pipeline import carried_runs, fpl_common, run_predictions, run_trials, sim_pool
from pipeline.generated import write_atomic
from tools import cooldown_learning as cl, cooldown_report, cooldown_spends as cs, cooldown_visits as cv

ps = cs.ps
# Visits don't share dice: each starts its own seeds this far after the one before. Longer than any visit's pulls times
# the trials.
SEEDS = 1_000_000
# "On cooldown" spends as soon as the use is not mostly wasted. A potion waits until all of its restore fits. Lay on
# Hands heals to full, so half of maximum health stands for that here (a judgement).
HALF = 0.5
# Calibrations that the pipeline reads from the checkout's own work folder, whatever --work says. Without one the model
# uses its default.
CALIBRATIONS = ("wisdom.json", "conditions-on-you.json")
MEASURES = ("survival", "threat", "dealt", "taken", "healer", "turned", "deaths", "lowest", "seconds")


@dataclass
class Study:
    """What every worker process needs. visits: all that score or train, oldest first, with today's cooldowns. scored:
    the indexes of those that score. char: the character now. fights: play every pull that allows it with enemies that
    die from damage, and not only for the cloud."""
    visits: list
    scored: list
    orders: dict
    spends: dict
    char: dict
    trials: int
    seed: int = 0
    fights: bool = False

    def world(self, name=None):
        """Extra damage saves you something only where it can end a fight sooner, so the cloud is tried there."""
        return "fights" if self.fights or name == cs.CLOUD else "recorded"

    def stage(self, v, world):
        return cv.with_fights(self.visits[v]) if world == "fights" else self.visits[v]

    def earlier(self, v=None):
        """The visits a rule may learn from: those that ended before visit v began, at most MAX_LEVELS_BELOW levels
        lower. v None is the next visit, at today's level."""
        level = self.char["LEVEL"] if v is None else self.visits[v].level
        return [u for u, visit in enumerate(self.visits) if (v is None or visit.end < self.visits[v].start)
                and visit.level >= level - run_trials.MAX_LEVELS_BELOW and cv.at_level(visit)]


def kind(pull):
    """The pull's band in item_effects.USE_POLICY, as cooldown_runs.band: boss, or by the number of its enemies."""
    n = len(pull.encounter.mobs)
    return "boss" if pull.boss else "1" if n <= 1 else "2-4" if n <= 4 else "5+"


def kit(name=None, rule=None, base=None):
    """The rules of every cooldown in the order they are tried: `base` (the habit), with `rule` for `name`."""
    rules = dict(cs.habit() if base is None else base)
    if name:
        rules[name] = rule
    return tuple(rules[n] for n in cs.ORDER if rules.get(n))


def on_cooldown(name, spends, char):
    what = spends[name]
    if what.signal == "attackers":
        limit = 1
    elif what.heal or what.mana:
        limit = 1 - (what.heal / char["HP"] if what.heal else what.mana / char["MANA"])
    else:
        limit = HALF if name == ps.LAY_ON_HANDS else cs.SHARES[0]
    return cs.Rule(name, (limit,) * len(cs.bands(what.signal, "attackers")))


def simple_ways(name, spends, char):
    """{way: rule} that need no history. None never spends."""
    cues = {**cs.ladder(), ps.PROTECTION: cs.protection_cue()}
    out = {"habit": cs.habit().get(name), "never": None, "on cooldown": on_cooldown(name, spends, char)}
    if name in cues:
        out["cue"] = cues[name]
    out["bosses only"] = replace(out.get("cue") or out["on cooldown"], where="boss")
    return out


# ----- work for the pool -----

_study = None


def _adopt(study):
    global _study
    _study = study


def _table(job):
    """One cooldown on one visit: (its Table, what each candidate earned by banding, plans for its own dice)."""
    v, name, plans = job
    study = _study
    world = study.world(name)
    made = cl.build(study.stage(v, world), study.orders, kit(), study.spends, name, study.trials,
                    study.seed + SEEDS * v)
    earned = {banding: cl.earn(made, cl.candidates(made.spend, banding), banding)[0].astype(np.float32)
              for banding in ("attackers", "boss")}
    if not plans:
        return made, earned, {}
    planned = {"hindsight": [cl.hindsight(made, k) for k in range(study.trials)]}
    halves = [np.arange(study.trials) % 2 == half for half in (0, 1)]
    if study.trials > 1:
        # The route is planned on one half of the trials and played on the other, so it never knows the dice.
        routes = [cs.Route(name, cl.route(made, ~half)) for half in halves]
        planned["route known"] = [routes[k % 2] for k in range(study.trials)]
    return made, earned, planned


def summary(visit, played):
    """The totals of one trial of a visit, with the mean lowest health over the pulls that have a modeled healer."""
    lows = [o.low for p, o in zip(visit.pulls, played, strict=True) if p.encounter.healer is not None]
    sums = {k: sum(getattr(o, field) for o in played) for k, field in (
        ("survival", "cost"), ("threat", "threat"), ("dealt", "dealt"), ("taken", "taken"), ("healer", "healer"),
        ("turned", "turned"), ("deaths", "died"), ("seconds", "seconds"))}
    return {**sums, "lowest": statistics.fmean(lows) if lows else 1.0}


def _play(job):
    """One way to play one visit: (mean totals, totals by trial, mean uses by (cooldown, kind of pull))."""
    v, world, rules, planned = job
    study = _study
    visit = study.stage(v, world)
    rows, uses = [], Counter()
    for k in range(study.trials):
        mine = (*rules, planned[k]) if planned else rules
        played = cs.play(visit, study.orders, mine, study.spends, k, study.seed + SEEDS * v)
        rows.append(summary(visit, played))
        uses.update((name, kind(p)) for p, o in zip(visit.pulls, played) for _, name, _ in o.uses)
    return ({m: statistics.fmean(r[m] for r in rows) for m in MEASURES},
            {m: [r[m] for r in rows] for m in ("survival", "threat", "dealt")},
            {key: n / study.trials for key, n in uses.items()})


def _accuracy(v):
    return cv.accuracy((_study.visits[v], _study.trials, _study.seed + SEEDS * v))


class Pool:
    """Runs jobs on worker processes that hold the study, or in this one."""

    def __init__(self, study, workers):
        self.pool = ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn"), initializer=_adopt,
                                        initargs=(study,)) if workers > 1 else None
        _adopt(study)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.pool:
            self.pool.shutdown(cancel_futures=True)

    def run(self, function, jobs, size):
        """{number of the job: result}, the largest jobs first so that none is left alone at the end."""
        order = sorted(range(len(jobs)), key=lambda i: -size(jobs[i]))
        results = (self.pool.map if self.pool else map)(function, [jobs[i] for i in order])
        return dict(zip(order, results, strict=True))


# ----- the study -----

def fitted_ways(study, tables, name, v=None):
    """{way: rule} learned on the visits before visit v (None: the next visit), {} without one."""
    spend = study.spends[name]
    earlier = study.earlier(v)
    if not earlier:
        return {}
    level = study.char["LEVEL"] if v is None else study.visits[v].level
    out = {"now against later": cs.Rule(name, cl.priced(
        [(study.visits[u].level, tables[u, name][0]) for u in earlier], level, spend))}
    for way, banding in (("fitted", "attackers"), ("fitted, boss known", "boss")):
        prior = [(study.visits[u].level, tables[u, name][1][banding]) for u in earlier]
        out[way] = cs.Rule(name, cl.learn(prior, level, spend, banding), banding=banding)
    return out


def kits(fitted):
    """Whole sets of rules. fitted: {cooldown: fitted_ways()}. A cooldown that is not compared keeps the habit."""
    out = {"habit": kit(), "nothing": (), "every cue": kit(base=cs.ladder())}
    if any(fitted.values()):
        for way in ("fitted", "fitted, boss known"):
            out[f"all {way}"] = kit(base={**cs.habit(), **{name: ways[way] for name, ways in fitted.items()}})
        out["fitted, no immunity"] = tuple(r for r in out["all fitted"] if r.name not in ps.IMMUNITY)
    return out


def evaluate(study, names, workers=1, say=lambda text: None):
    """Everything the report shows, as plain data."""
    needed = sorted({u for v in study.scored for u in study.earlier(v)} | set(study.earlier()) | set(study.scored))

    def pulls(v):
        return len(study.visits[v].pulls)
    with Pool(study, workers) as pool:
        began = time.perf_counter()
        jobs = [(v, name, v in study.scored) for v in needed for name in names]
        done = pool.run(_table, jobs, lambda job: pulls(job[0]))
        tables = {jobs[i][:2]: result for i, result in done.items()}
        say(f"valued single uses on {len(needed)} visits in {time.perf_counter() - began:.0f} s")
        fitted = {v: {name: fitted_ways(study, tables, name, v) for name in names} for v in (*study.scored, None)}
        # {(visit, world, rules, way with a plan of its own or None): number of the job}
        plays, wanted = {}, {}
        for v in study.scored:
            for name in names:
                world = study.world(name)
                for way, rule in {**simple_ways(name, study.spends, study.char), **fitted[v][name]}.items():
                    wanted[v, name, way] = plays.setdefault((v, world, kit(name, rule), None), len(plays))
                for way in tables[v, name][2]:
                    wanted[v, name, way] = plays.setdefault((v, world, kit(name), (name, way)), len(plays))
            for way, rules in kits(fitted[v]).items():
                wanted[v, None, way] = plays.setdefault((v, study.world(), rules, None), len(plays))
        began = time.perf_counter()
        jobs = [(v, world, rules, plan and tables[v, plan[0]][2][plan[1]]) for v, world, rules, plan in plays]
        played = pool.run(_play, jobs, lambda job: pulls(job[0]))
        say(f"played {len(jobs)} ways in {time.perf_counter() - began:.0f} s")
        accuracy = pool.run(_accuracy, study.scored, pulls)
    cooldowns = {name: _compared(study, name, wanted, played) for name in names}
    for name in names:
        cooldowns[name].update(_learned(study, name, tables, fitted))
    return dict(
        level=study.char["LEVEL"], trials=study.trials, seed=study.seed, fights=study.fights,
        visits=[_visit(study, v) for v in study.scored], trained=[_visit(study, u) for u in needed],
        accuracy=[accuracy[i] for i in range(len(study.scored))], cooldowns=cooldowns,
        kits=_compared(study, None, wanted, played), missing=[n for n in cs.ORDER if n not in study.spends])


def _visit(study, v):
    visit = study.visits[v]
    return dict(name=visit.name, level=visit.level, pulls=len(visit.pulls), kinds=Counter(map(kind, visit.pulls)),
                healer=sum(p.encounter.healer is not None for p in visit.pulls),
                fights=sum(bool(seen.get("fight")) for seen in visit.logged),
                earlier=len(study.earlier(v)), minutes=(visit.end - visit.start) / 60,
                seconds=sum(p.seconds for p in visit.pulls),
                logged_uses=[[name, kind(p)] for p in visit.pulls for _, name, *_ in p.recorded if name in cs.ORDER])


def _compared(study, name, wanted, played):
    """One cooldown, or the kits for None: for each way its means by visit, and against the habit the mean over visits
    with its standard error (run_trials.paired, with visits in the place of trials). One visit has no error and decides
    nothing."""
    ways = list(dict.fromkeys(way for v in study.scored for (u, n, way) in wanted if (u, n) == (v, name)))
    found = {way: [played[wanted[v, name, way]] if (v, name, way) in wanted else None for v in study.scored]
             for way in ways}

    def totals(result):
        """A visit's means with its uses of this cooldown, or of all for the kits."""
        return {**result[0], "uses": sum(n for (used, _), n in result[2].items() if name in (None, used))}
    out = {}
    for way, results in found.items():
        # A visit without an earlier one has no fitted rule and leaves the comparison.
        both = [i for i, result in enumerate(results) if result]
        rows = [dict(played={k: [totals(found[k][i]) for i in both] for k in {way, "habit", "never"} & set(ways)})]
        uses = Counter()
        for i in both:
            uses.update(results[i][2])

        def change(measure):
            mean, error = run_trials.paired(rows, [1.0], way, "habit", measure)
            return mean, error if len(both) > 1 else None

        def beats(one, other):
            return way != "habit" and len(both) > 1 and run_trials.verdict(rows, [1.0], one, other)[0]
        out[way] = dict(
            visits=len(both), by_visit=[result and totals(result) for result in results],
            change={m: change(m) for m in (*MEASURES, "uses")}, better=beats(way, "habit"), worse=beats("habit", way),
            uses=[[*key, n] for key, n in sorted(uses.items())],
            dice=[_dice_error(result[1], found["habit"][i][1]) if result else None for i, result in enumerate(results)])
        if "never" in ways:
            out[way]["saved"] = -run_trials.paired(rows, [1.0], way, "never", "survival")[0]
    return dict(ways=out)


def _learned(study, name, tables, fitted):
    """The rules fitted for each scored visit and for the next one, and what the fitted limits save over not using the
    cooldown when the single uses of the scored visit's own table are added up."""
    spend = study.spends[name]

    def limits(ways):
        return {way: dict(limits=rule.limits, bands=cs.bands(spend.signal, rule.banding)) for way, rule in ways.items()}
    added = [float(tables[v, name][1]["attackers"][cl.row_of(spend, fitted[v][name]["fitted"].limits, "attackers"), :, 0]
                   .mean()) if fitted[v][name] else None for v in study.scored]
    return dict(signal=spend.signal, cooldown=spend.cooldown, stock=spend.stock, world=study.world(name), added=added,
                limits=[limits(fitted[v][name]) for v in study.scored], next=limits(fitted[None][name]))


def _dice_error(mine, habit):
    """The standard error of a visit's survival cost against the habit that comes from the dice."""
    n = len(mine["survival"])
    d = [a - b for a, b in zip(mine["survival"], habit["survival"], strict=True)]
    return statistics.stdev(d) / n ** 0.5 if n > 1 else None


# ----- inputs -----

def read(work, sv, workers=1, logs=None):
    """(every visit of the logs, oldest first, the template). Raises fpl_common.Stop with the reason when it can't."""
    _, template, _ = cv.inputs(work, sv)
    paths = logs or cv.logs(work, sv)
    if not paths:
        raise fpl_common.Stop(f"no combat log for any session of the dungeon history in {work}")
    jobs = [(work, sv, str(path)) for path in paths]
    if workers > 1 and len(jobs) > 1:
        with ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn")) as pool:
            found = list(pool.map(cv.read_log, jobs))
    else:
        found = list(map(cv.read_log, jobs))
    return sorted((v for visits in found for v in visits), key=lambda v: v.start), template


def study_of(visits, spends, orders, char, trials, *, last=None, seed=0, fights=False):
    """The Study of these visits: those with a healer. The ones near the character's level score, or the `last` of them.
    Raises fpl_common.Stop when none does."""
    kept = [cs.with_cooldowns(v, spends) for v in visits if v.pulls and cv.grouped(v)]
    scored = [i for i, v in enumerate(kept) if cv.near(v, char["LEVEL"])]
    if not scored:
        raise fpl_common.Stop(f"none of the {len(visits)} recorded visits has a healer, at least {cv.LEAST_PULLS} pulls "
                              f"and enemies near level {char['LEVEL']}")
    return Study(kept, scored[-last:] if last else scored, orders, spends, char, trials, seed, fights)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work", type=Path, default=run_predictions.WORK, help="history, export and rotation folder")
    parser.add_argument("--sv", type=Path, help="the save (default: the copy in the work folder, else the game's)")
    parser.add_argument("--log", type=Path, action="append", help="read this combat log alone (repeat for more)")
    parser.add_argument("--trials", type=int, default=16, help="plays of each visit with each rule")
    parser.add_argument("--last", type=int, help="try the rules on this many of the newest visits")
    parser.add_argument("--only", action="append", choices=cs.ORDER, help="compare this cooldown alone (repeatable)")
    parser.add_argument("--fights", action="store_true", help="let enemies die from damage for every cooldown")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--workers", type=int, default=sim_pool.workers(), help="default FPL_SIM_WORKERS")
    parser.add_argument("--out", type=Path, help="write the Markdown report here instead of printing it")
    parser.add_argument("--json", type=Path, help="also write every number as JSON")
    args = parser.parse_args(argv)
    if min(args.trials, args.workers, args.last or 1) < 1:
        parser.error("--trials, --workers and --last must be positive")

    def say(text):
        print(text, file=sys.stderr, flush=True)
    try:
        saved = args.work / "save-copy" / "ForeverProtLogger.lua"
        sv = args.sv or (saved if saved.is_file() else fpl_common.load_constants()["paths"]["saved_variables"])
        began = time.perf_counter()
        visits, template = read(str(args.work), str(sv), args.workers, args.log)
        say(f"read {len(visits)} visits in {time.perf_counter() - began:.0f} s")
        spends = cs.available(template.base.snap)
        names = [n for n in cs.ORDER if n in spends and n in (args.only or cs.ORDER)]
        if not names:
            raise fpl_common.Stop(f"the newest snapshot does not show {' or '.join(args.only or cs.ORDER)}")
        orders = run_trials.installed(carried_runs.rotation_input(args.work))
        study = study_of(visits, spends, orders, template.base.char, args.trials, last=args.last, seed=args.seed,
                         fights=args.fights)
        doc = evaluate(study, names, args.workers, say)
        doc["uncalibrated"] = [n for n in CALIBRATIONS if not (run_predictions.WORK / n).is_file()]
        text = cooldown_report.report(doc)
        if args.json:
            write_atomic(args.json, json.dumps(doc, allow_nan=False, indent=1) + "\n")
        if args.out:
            write_atomic(args.out, text)
        else:
            sys.stdout.reconfigure(encoding="utf-8")
            print(text, end="")
    except (fpl_common.Stop, OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
