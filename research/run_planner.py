"""Plan a dungeon run's mana: how hard to spend in each pull, and whether to drink before it and up to what line.

    python -m research.run_planner [--zones "Maraudon,..."] [--last N] [--trials 10] [--dice 8] [--out FILE] [--json FILE]

Replays every finished run of the dungeon history whole, with mana carried from pull to pull, under your casts, what
the rotation panel shows in a dungeon, plans learned from the runs that ended before it, and plans chosen with
hindsight, all on the same dice (research/planner_arms.py). Reads the combat logs, and from --work the save's copy, the
dungeon history, the newest export and RotationData.lua. Prints Markdown or writes it to --out. The JSON file holds each
run's totals per trial, and --from reads one back to print the report again. Both name runs by zone and date, so keep
them on the PC. Nothing here feeds the installed advice.
"""
import argparse
import contextlib
import functools
import json
import multiprocessing
import pickle
import re
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

from model import pull_rules
from pipeline import carried_runs as cr
from pipeline import combatlog_lines as cl
from pipeline import fpl_common, fpl_sv, lua_data, recovery, sim_pool
from pipeline import mana_strategies as ms
from pipeline import play_disagreements as pd
from pipeline import run_mana as rm
from pipeline import run_predictions as rp
from pipeline import run_trials as rt
from research import mana_plans as mp
from research import planner_arms as pa
from research import planner_report

TRIALS = ms.RUNS
# Seconds of standing in one place, between two of your casts, worth sitting down to drink for. A judgement: half of
# the standing time of 167 gaps in 5 runs lay in stretches of 10 s or more, and a shorter stop is often looting.
SIT_S = 5.0
SAME_PLACE = 0.5        # yards on each axis, as recovery.still_share
# The affiliation bits of a unit's flags that are yours (0x1), your party's (0x2) or your raid's (0x4), pets included
# (debuff_lines.py).
GROUP = 0x7


def fights(path, since, until):
    """[(first hit, last hit)] of every fight of anyone in your group between two times (epoch seconds): hits and
    misses between them and an enemy, each at most recovery.GAP_S after the one before."""
    found: list[list[float]] = []
    for e in cl.iter_events(path, dict(events=Counter(), bad_lines=0, unexpected_layout=Counter())):
        if e.ev not in cl.DAMAGE_EVENTS and e.ev not in cl.MISS_EVENTS:
            continue
        if not (cl.flag(e.src_flags) & GROUP and cl.is_hostile_npc(e.dst, e.dst_flags)
                or cl.flag(e.dst_flags) & GROUP and cl.is_hostile_npc(e.src, e.src_flags)):
            continue
        t = e.ts.timestamp()
        if t > until:
            break
        if t < since:
            continue
        if found and t - found[-1][1] <= recovery.GAP_S:
            found[-1][1] = t
        else:
            found.append([t, t])
    return [tuple(fight) for fight in found]


def _stops(gap, fought, since, until):
    """[(start, end)] of the stretches of SIT_S or more in one gap that you stood at one place without a cast of yours
    while nobody in your group fought, or None without two positions in it."""
    places = [r for r in gap.you if r.x is not None]
    pairs = [(a, b) for a, b in zip(places, places[1:]) if a.t < until and b.t > since]
    still: list[list[float]] = []
    for a, b in pairs:
        if abs(a.x - b.x) >= SAME_PLACE or abs(a.y - b.y) >= SAME_PLACE:
            continue
        if still and still[-1][1] == a.t:
            still[-1][1] = b.t
        else:
            still.append([a.t, b.t])
    busy = sorted([*((t, t) for t, *_ in gap.casts), *fought])
    out = []
    for low, high in still:
        low, high = max(low, since), min(high, until)
        for begin, end in [*busy, (high, high)]:
            if min(begin, high) - low >= SIT_S:
                out.append((low, min(begin, high)))
            low = max(low, end)
    return out if pairs else None


def _drank(gap, low, high, regen, best):
    """Seconds of a stop that a drink used, at `best` mana a second. Forever's log has no line for drinking, so a drink
    is mana that rose by more than recovery.DRINK_EXCESS a second beyond regeneration and logged gains between the
    readings that enclose the stop."""
    read = [r for r in gap.you if r.mana is not None]
    before, after = [r for r in read if r.t <= low], [r for r in read if r.t >= high]
    if not before or not after:
        return 0.0
    a, b = before[-1], after[0]
    every, spirit = regen
    spends = [t for t, _, cost in gap.casts if cost > 0]
    known = (recovery.regeneration(every + spirit, every, a.t, b.t, gap.last_spend, spends)
             + sum(mana for t, mana in gap.gain_times if a.t < t <= b.t)
             - sum(cost for t, _, cost in gap.casts if a.t < t < b.t))
    rise = b.before_cast - a.mana - known
    return min(high - low, rise / best) if rise > recovery.DRINK_EXCESS * (b.t - a.t) else 0.0


def standing(gaps, fought, since, until, regen, best):
    """(seconds you stood still between two pulls and could have drunk in, further seconds in which the log shows you
    drinking), or None when the log gives no two positions between them. Times are epoch seconds. gaps: recovery.scan
    of the run's log. fought: fights() of it. regen: pull_rules.regen's pair. best: mana a second of the best drink.

    Only stretches of SIT_S or more without a cast of yours count (_stops). Two readings at one place can hide a walk
    between them, so this can count too much, and too little where nothing gave your position."""
    free = drunk = 0.0
    read = False
    for gap in gaps:
        # A gap's readings reach recovery.EDGE_S into the fights on either side of it.
        stops = _stops(gap, fought, max(since, gap.end), min(until, gap.start))
        for low, high in stops or ():
            used = _drank(gap, low, high, regen, best)
            free, drunk = free + high - low - used, drunk + used
        read = read or stops is not None
    return (free, drunk) if read else None


def save_in(work, game):
    """The copy of the save `game` in the work folder, which the build made with the exports beside it
    (fpl_refresh), or `game` itself without one."""
    copy = Path(work) / "save-copy" / Path(game).name
    return copy if copy.is_file() else Path(game)


@functools.lru_cache(maxsize=1)
def _inputs(work, save):
    """(constants, replay template, installed orders, Sustain's rank limits, history sessions), once per process."""
    consts = fpl_common.load_constants()
    save = save or save_in(work, consts["paths"]["saved_variables"])
    template, _ = rp.template(consts, fpl_sv.load_sv(save), Path(work))
    table = Path(work) / "RotationData.lua"
    sessions = json.loads((Path(work) / "dungeon-history.json").read_text(encoding="utf-8"))["sessions"]
    limits = mp.rank_limits(lua_data.read_table(table, "FPLRotationData"))
    return consts, template, rt.installed(table), limits, sessions


def load(found, work, save, trials):
    """The Run of one run_predictions.finished_runs row, or the reason it can't be replayed."""
    consts, template, _, _, sessions = _inputs(work, save)
    log = rp.log_for(consts, found["session"])
    if log is None:
        return "no combat log"
    cases = pd.collect_cases(template, log, found["zone"], sessions, trials)
    if len(cases) < 2:
        return "fewer than two pulls to replay"
    plain = [c for c, _ in cases]
    guid = consts["character"]["guid"]
    links = rm.links(plain, cr.own_mana(log, guid))
    plain = [replace(c, seed=c.seed + pa.SEEDS * int(links[0].at)) for c in plain]
    gaps, fought = recovery.scan(log, guid), fights(log, links[0].at, links[-1].at)
    stood = [standing(gaps, fought, a.at + a.seconds, b.at, pull_rules.regen(b.setup), pa.drink_rate(b.setup))
             for a, b in zip(links, links[1:])]
    return pa.Run(found["zone"], found["session"][:10], plain, links, [band == rt.BOSS for _, band in cases],
                  [None, *(s and s[0] for s in stood)], pd.run_reaction(plain),
                  [0.0, *(s[1] if s else 0.0 for s in stood)])


def installed_price(work):
    """The threat the installed orders count for a point of unspent mana, from the build's own report, or None."""
    try:
        text = (Path(work) / "rotation-comparison.md").read_text(encoding="utf-8")
    except OSError:
        return None
    found = re.search(r"Unspent mana is valued at ([\d.]+) threat per mana", text)
    return float(found.group(1)) if found else None


def _paths(folder, k):
    return Path(folder) / f"run{k}.pkl", Path(folder) / f"visit{k}.pkl"


def prepare(job):
    """(k, None) once run k is loaded and its tables are played, both left in the work folder for the scoring
    processes, or (k, the reason it can't be)."""
    k, found, work, save, trials, dice, folder = job
    run = load(found, work, save, trials)
    if isinstance(run, str):
        return k, run
    _, _, orders, limits, _ = _inputs(work, save)
    chain = pa.RunChain(run.cases, run.links, run.still)
    visit = pa.Visit(run.end, run.level, rt.near(run.cases, run.level),
                     pa.tables(run, chain, pa.menus(run, orders, limits), dice))
    for path, thing in zip(_paths(folder, k), (run, visit)):
        path.write_bytes(pickle.dumps(thing))
    return k, None


def _visit(folder, k):
    return pickle.loads(_paths(folder, k)[1].read_bytes())


def score(job):
    """(k, the report's row of run k): every arm's totals. The arms that learn see the runs before it alone
    (planner_arms.earlier). worth is the value of mana from every run but this one, for that value's error."""
    k, others, level, work, save, folder = job
    _, _, orders, limits, _ = _inputs(work, save)
    run = pickle.loads(_paths(folder, k)[0].read_bytes())
    visits = [_visit(folder, other) for other in others]
    return k, row_of(run, _visit(folder, k), visits, orders, limits, level)


def row_of(run, own, visits, orders, limits, level):
    chain = pa.RunChain(run.cases, run.links, run.still)
    played = pa.arms(run, chain, pa.menus(run, orders, limits), own.tables, visits)
    return dict(zone=run.zone, session=run.day, pulls=len(run.cases), level=run.level, prior=len(played.past),
                healer=sum(c.encounter.healer is not None for c in run.cases), gaps=ms.gap_seconds(chain),
                still=[run.still[i] for i in range(1, len(run.cases)) if i not in chain.first],
                drunk=[run.drunk[i] for i in range(1, len(run.cases)) if i not in chain.first],
                worth=pa.worth(visits, level), seen=played.seen, chosen=played.chosen, played=played.totals)


@contextlib.contextmanager
def _mapper(workers):
    """map over worker processes, or in this one when there is a single worker."""
    if workers == 1:
        yield map
        return
    with ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        yield lambda work, jobs: (f.result() for f in [pool.submit(work, job) for job in jobs])


def study(runs, work, save, trials, dice, folder):
    """The report's data for run_predictions.finished_runs rows, oldest first. Each run's tables come before any
    run is scored, since a later run learns from them. What you would play now follows the level of the snapshot."""
    base = _inputs(work, save)[1].base
    level = base.char["LEVEL"]
    # The longest runs go first, so that none of them is left alone at the end.
    order = sorted(range(len(runs)), key=lambda k: -runs[k]["pulls"])
    with _mapper(sim_pool.workers()) as spread:
        reasons = {}
        for k, reason in spread(prepare, [(k, runs[k], work, save, trials, dice, folder) for k in order]):
            reasons[k] = reason
            print(f"tables {len(reasons)}/{len(runs)}", file=sys.stderr, flush=True)
        ready = [k for k in order if reasons[k] is None]
        visits = {k: _visit(folder, k) for k in ready}
        rows = {}
        for k, row in spread(score, [(k, [o for o in ready if o != k], level, work, save, folder) for k in ready]):
            rows[k] = row
            print(f"runs {len(rows)}/{len(ready)}", file=sys.stderr, flush=True)
    past = [visits[k] for k in sorted(visits)]
    return dict(trials=trials, dice=dice, price=installed_price(work),
                now=dict(snapshot=base.snap["id"], date=base.snap["date"], level=level),
                runs=[rows[k] for k in sorted(rows)],
                left_out=[dict(zone=runs[k]["zone"], session=runs[k]["session"][:10], reason=reasons[k])
                          for k in sorted(reasons) if reasons[k]],
                worth=pa.worth(past, level), next_run=pa.next_run(past, level))


def chosen_runs(sessions, zones=None, last=None):
    """The finished runs to replay, oldest first."""
    runs = [r for r in rp.finished_runs(sessions, time.time()) if not zones or r["zone"] in zones]
    runs.sort(key=lambda r: r["end"])
    return runs[-last:] if last else runs


def _count(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--zones", help="comma-separated dungeons (default: every one)")
    parser.add_argument("--last", type=_count, help="only the newest N runs; they learn from one another alone")
    parser.add_argument("--trials", type=_count, default=TRIALS, help="trials per pull and way of playing")
    parser.add_argument("--dice", type=_count, default=pa.DICE, help="trials per pull, plan and level in the tables")
    parser.add_argument("--work", type=Path, default=rp.WORK, help="history, export and rotation folder")
    parser.add_argument("--save", type=Path, help="SavedVariables file (default: the copy in the work folder's "
                        "save-copy, else the game's own from config/constants.yaml)")
    parser.add_argument("--out", type=Path, help="write the Markdown report here instead of printing it")
    parser.add_argument("--json", type=Path, help="also write each run's totals per trial")
    parser.add_argument("--from", type=Path, dest="source", help="report a file that --json wrote; replays nothing")
    args = parser.parse_args(argv)
    for path in (args.out, args.json):
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
    if args.source:
        found = json.loads(args.source.read_text(encoding="utf-8"))
    else:
        work, save = str(args.work), str(args.save) if args.save else None
        sessions = json.loads((args.work / "dungeon-history.json").read_text(encoding="utf-8"))["sessions"]
        runs = chosen_runs(sessions, set(args.zones.split(",")) if args.zones else None, args.last)
        with tempfile.TemporaryDirectory() as folder:
            found = study(runs, work, save, args.trials, args.dice, folder)
    if args.json:
        args.json.write_text(json.dumps(found), encoding="utf-8")
    text = planner_report.report(found)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
