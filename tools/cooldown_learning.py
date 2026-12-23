"""What one use of a long cooldown is worth at each moment of a recorded visit, and the rules and plans that
cooldown_planner.py makes from it.

A Table plays one visit without the cooldown and notes when each limit a rule could have was first passed. For each of
those moments it plays that pull again on the same dice with one use there. The difference is what the use was worth.
learn() finds the limits that earned the most on earlier visits. A use there starts the cooldown, so a limit pays only
when the value of a use now covers the later uses it blocks. hindsight() picks the best uses of a visit from its own
table, which nobody can do in play.
"""
import bisect
import itertools
import math
from dataclasses import dataclass

import numpy as np

from pipeline.pull_bands import LEVEL_SCALE
from tools import cooldown_spends as cs

NEVER = np.iinfo(np.int32).max
# Attackers that stand for each band of pull_bands.PACKS.
_OF_BAND = (1, 2, 5)


def _us(seconds):
    # Whole microseconds, so that a use exactly at the end of a recharge counts as ready everywhere.
    return round(seconds * 1_000_000)


@dataclass
class Table:
    """One cooldown on one visit. times: microseconds into the pull of a use at the moment each level of its signal had
    held for the reaction time, by [trial, pull, band of attackers, level]. NEVER where that didn't happen or the use
    could not go out. gains: what that use changed in its pull, by the same four and (survival cost saved, threat added,
    damage added). at: each pull's start in epoch microseconds. boss: whether the pull has one."""
    spend: cs.Spend
    times: np.ndarray
    gains: np.ndarray
    at: np.ndarray
    boss: np.ndarray


def build(visit, orders, rules, spends, name, trials, seed=0):
    """The Table of `name`, with the other cooldowns spent by `rules`."""
    what = spends[name]
    others = [r for r in rules if r.name != name]
    shape = trials, len(visit.pulls), len(cs.bands(what.signal, "attackers")), len(what.levels)
    times, gains = np.full(shape, NEVER, np.int32), np.zeros((*shape, 3), np.float32)
    for k in range(trials):
        carry = None
        for i, pull in enumerate(visit.pulls):
            start, dice = cs.opening(visit, i, carry), cs.seed_of(visit, k, i, seed)
            watch = cs.policy(pull, i, orders, others, spends, watch=what)
            without, carry = cs.play_pull(pull, start, watch, dice)
            tried = {}
            for (band, j), t in watch.first.items():
                if t not in tried:
                    plan = cs.Planned(name, {i: (t,)})
                    tried[t], _ = cs.play_pull(pull, start, cs.policy(pull, i, orders, [*others, plan], spends), dice)
                used = next((u for u in tried[t].uses if u[1] == name), None)
                if used:
                    times[k, i, band, j] = _us(used[0])
                    gains[k, i, band, j] = (without.cost - tried[t].cost, tried[t].threat - without.threat,
                                            tried[t].dealt - without.dealt)
    return Table(what, times, gains, np.array([_us(p.at) for p in visit.pulls]),
                 np.array([bool(p.boss) for p in visit.pulls]))


def candidates(spend, banding):
    """Every set of limits a rule can have, one row each with a level's number for each band. The number after the last
    level means never."""
    return np.array(list(itertools.product(range(len(spend.levels) + 1), repeat=len(cs.bands(spend.signal, banding)))))


def limits_of(spend, row):
    return tuple(spend.levels[j] if j < len(spend.levels) else None for j in row)


def _by_band(table, banding):
    """The table's times and gains by the bands of `banding`, with a last level that never comes."""
    trials, pulls, sources, levels = table.times.shape
    width = len(cs.bands(table.spend.signal, banding))
    times = np.full((trials, pulls, width, levels + 1), NEVER, np.int32)
    gains = np.zeros((*times.shape, 3), np.float32)
    for i in range(pulls):
        for source in range(sources):
            to = cs.band_index(table.spend.signal, banding, _OF_BAND[source], bool(table.boss[i]))
            sooner = table.times[:, i, source] < times[:, i, to, :levels]
            times[:, i, to, :levels][sooner] = table.times[:, i, source][sooner]
            gains[:, i, to, :levels][sooner] = table.gains[:, i, source][sooner]
    return times, gains


def earn(table, rows, banding, recharge=True):
    """What each row of limits earns over the visit, by [row, trial, measure], and its uses by [row, trial]. A rule
    spends at the first of its limits to be passed in a pull unless the last use is still recharging or the stock is
    used up. A cooldown that comes back in the middle of a pull waits for the next one here, though not in play.
    recharge=False counts every pull's use, as if none blocked another."""
    times, gains = _by_band(table, banding)
    trials = np.arange(len(times))[:, None]
    earned = np.zeros((len(rows), len(times), 3))
    uses = np.zeros((len(rows), len(times)), np.int32)
    ready = np.full((len(times), len(rows)), np.iinfo(np.int64).min)
    cooldown = _us(table.spend.cooldown)
    stock = NEVER if table.spend.stock is None else table.spend.stock
    for i, at in enumerate(table.at):
        if (times[:, i] == NEVER).all():
            continue
        moments = np.stack([times[:, i, b][:, rows[:, b]] for b in range(rows.shape[1])])    # [band, trial, row]
        band = moments.argmin(axis=0)
        first = np.take_along_axis(moments, band[None], axis=0)[0]
        when = at + first.astype(np.int64)
        goes = first < NEVER
        if recharge:
            goes &= (when >= ready) & (uses.T < stock)
        ready = np.where(goes, when + cooldown, ready)
        gain = gains[trials, i, band, rows[np.arange(len(rows))[None], band]]
        earned += np.where(goes[..., None], gain, 0).transpose(1, 0, 2)
        uses += goes.T
    return earned, uses


def _tied(values):
    """The rows whose mean over trials is within two paired standard errors of the highest."""
    best = values[values.mean(axis=1).argmax()]
    behind = best - values
    error = behind.std(axis=1, ddof=1) / math.sqrt(values.shape[1]) if values.shape[1] > 1 else 0.0
    return np.flatnonzero(behind.mean(axis=1) <= 2 * error + 1e-9)


def choose(earned):
    """The best row of earn() by the owner's objective and the tie rule the orders use (run_trials.verdict): of the rows
    tied for the most survival cost saved, those tied for the most threat, then the most damage. Rows that earned
    exactly the same differ only in limits that no earlier visit passed. The first of them has the highest such
    limit, so a danger that is new still spends."""
    kept = np.arange(len(earned))
    for measure in (0, 1):
        kept = kept[_tied(earned[kept, :, measure])]
    return int(kept[earned[kept, :, 2].mean(axis=1).argmax()])


def weight(level, trained):
    """How much a visit at level `trained` counts for one at `level`, as rotation_cumulative.weigh."""
    return math.exp(-max(0, level - trained) / LEVEL_SCALE)


def learn(prior, level, spend, banding):
    """The limits that earned the most on earlier visits, for a character at `level`. prior: (level, earned by
    candidates()) of each. None without an earlier visit."""
    if not prior:
        return None
    total = sum(weight(level, trained) * earned for trained, earned in prior)
    return limits_of(spend, candidates(spend, banding)[choose(total)])


def best_uses(steps, cooldown, stock=None):
    """The (when, gain, ...) steps, in order of time, that earn the most together, each at least a cooldown after the
    one before and no more than `stock` of them."""
    times = [s[0] for s in steps]
    ready = [bisect.bisect_left(times, t + cooldown, i + 1) for i, t in enumerate(times)]
    most = 0
    i = 0
    while i < len(steps):       # the most uses that fit into these steps
        most, i = most + 1, ready[i]
    most = most if stock is None else min(most, stock)
    # best[uses left][step]: the most that this step and the ones after it can earn
    best = [[0.0] * (len(steps) + 1)]
    for _ in range(most):
        row, fewer = [0.0] * (len(steps) + 1), best[-1]
        for i in reversed(range(len(steps))):
            row[i] = max(row[i + 1], steps[i][1] + fewer[ready[i]])
        best.append(row)
    out, i = [], 0
    while most and i < len(steps):
        if best[most][i] > best[most][i + 1]:
            out.append(steps[i])
            most, i = most - 1, ready[i]
        else:
            i += 1
    return out


def hindsight(table, trial):
    """The plan of this trial's uses that saved the most survival cost in its own table."""
    steps = {}
    for i, band, j in zip(*np.nonzero(table.times[trial] < NEVER)):
        t = int(table.times[trial, i, band, j])
        steps[int(table.at[i]) + t, float(table.gains[trial, i, band, j, 0])] = int(i), t / 1_000_000
    plan = {}
    for step in best_uses([(*k, *v) for k, v in sorted(steps.items())], _us(table.spend.cooldown), table.spend.stock):
        plan[step[2]] = (*plan.get(step[2], ()), step[3])
    return cs.Planned(table.spend.name, plan)
