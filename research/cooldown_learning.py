"""What one use of a long cooldown is worth at each moment of a recorded visit, and the rules and plans that
cooldown_planner.py makes from it.

A Table plays one visit without the cooldown and notes when each limit a rule could have was first passed. For each of
those moments it plays that pull again on the same dice with one use there. The difference is what the use was worth.
A use can also move another cooldown, as when Forbearance after Divine Shield keeps Templar's Bulwark for a later pull.
Then the pulls after it are played again too, until every other long cooldown stands within MOVED seconds of where it
would have.
The mana a use costs is not followed further. 99 mana less at the start of a pull changed a visit's survival cost by
0.001 pools (six visits of 5 to 19 December 2026, 24 trials each, at most 0.02 either way) and its threat by -470.

Two rules come from the tables of earlier visits. learn() finds the limits that earned the most. A use there starts the
cooldown, so a limit pays only when a use now covers the later uses it blocks. priced() estimates the two sides apart
and spends where a use now is worth at least the best one expected within the next recharge.

Two plans come from the visit's own table, which nobody has in play. route() knows what each pull will bring on
average. hindsight() also knows the dice.
"""
import bisect
import itertools
import math
from dataclasses import dataclass

import numpy as np

from pipeline.pull_bands import LEVEL_SCALE
from research import cooldown_spends as cs

ps = cs.ps
NEVER = np.iinfo(np.int32).max
# Attackers that stand for each band of pull_bands.PACKS.
_OF_BAND = (1, 2, 5)
# A use counts as moving another cooldown when it moves it by more than this many seconds. Most uses move the habit's
# next Templar's Bulwark by a second or two, which later pulls hardly notice (a judgement).
MOVED = 5.0


def _us(seconds):
    # Whole microseconds, so that a use exactly at the end of a recharge counts as ready everywhere.
    return round(seconds * 1_000_000)


@dataclass
class Table:
    """One cooldown on one visit. times: microseconds into the pull of a use at the moment each level of its signal had
    held for the reaction time, by [trial, pull, band of attackers, level]. NEVER where that didn't happen or the use
    could not go out. gains: what that use changed, by the same four and (survival cost saved, threat added, damage
    added). at: each pull's start in epoch microseconds. boss: whether the pull has one."""
    spend: cs.Spend
    times: np.ndarray
    gains: np.ndarray
    at: np.ndarray
    boss: np.ndarray


def _moved(start, plain, pull, index, others, spends):
    """Whether a cooldown that one of the other rules still needs ends at another time in one opening of the pull than
    in the other, by more than MOVED seconds. Potions share theirs, so a potion can move the next one of the other kind.
    Forbearance counts where one of the other rules can cast a spell that it blocks."""
    keys = {spends[r.name].key or r.name for r in others if r.name in spends
            and (not isinstance(r, cs.Planned) or any(i >= index for i, _ in r.uses))}
    one, two = ({k: t for k, t in s.cooldowns.items() if k in keys} for s in (start, plain))
    if any(isinstance(r, cs.Rule) and r.name in ps.FORBEARANCE_SPELLS
           and r.where in (None, "boss" if pull.boss else "trash") for r in others):
        one["Forbearance"], two["Forbearance"] = start.forbearance_left, plain.forbearance_left
    return any(abs(one.get(k, 0.0) - two.get(k, 0.0)) > MOVED for k in one.keys() | two.keys())


def _change(without, used):
    return np.array((without.cost - used.cost, used.threat - without.threat, used.dealt - without.dealt))


def build(visit, orders, rules, spends, name, trials, seed=0):
    """The Table of `name`, with the other cooldowns spent by `rules`."""
    what = spends[name]
    others = [r for r in rules if r.name != name]
    shape = trials, len(visit.pulls), len(cs.bands(what.signal, "attackers")), len(what.levels)
    times, gains = np.full(shape, NEVER, np.int32), np.zeros((*shape, 3), np.float32)

    def play(k, i, start, rules, **kw):
        planner = cs.policy(visit.pulls[i], i, orders, rules, spends, **kw)
        return *cs.play_pull(visit.pulls[i], start, planner, cs.seed_of(visit, k, i, seed)), planner
    for k in range(trials):
        carry, plain = None, []         # plain: each pull's Start, Outcome and first moments without the cooldown
        for i in range(len(visit.pulls)):
            start = cs.opening(visit, i, carry)
            without, carry, watch = play(k, i, start, others, watch=what)
            plain.append((start, without, watch.first))
        for i, (start, without, first) in enumerate(plain):
            tried = {}
            for (band, j), t in first.items():
                if t not in tried:
                    used, carry, _ = play(k, i, start, [*others, cs.Planned(name, ((i, t),))])
                    gain = _change(without, used)
                    for q in range(i + 1, len(plain)):
                        later = cs.opening(visit, q, carry)
                        if not _moved(later, plain[q][0], visit.pulls[q], q, others, spends):
                            break
                        moved, carry, _ = play(k, q, later, others)
                        gain += _change(plain[q][1], moved)
                    tried[t] = next((_us(u[0]) for u in used.uses if u[1] == name), None), gain
                if tried[t][0] is not None:
                    times[k, i, band, j], gains[k, i, band, j] = tried[t]
    return Table(what, times, gains, np.array([_us(p.at) for p in visit.pulls]),
                 np.array([bool(p.boss) for p in visit.pulls]))


def candidates(spend, banding):
    """Every set of limits a rule can have, one row each with a level's number for each band. The number after the last
    level means never."""
    return np.array(list(itertools.product(range(len(spend.levels) + 1), repeat=len(cs.bands(spend.signal, banding)))))


def limits_of(spend, row):
    return tuple(spend.levels[j] if j < len(spend.levels) else None for j in row)


def row_of(spend, limits, banding):
    """The number of the candidates() row with these limits."""
    levels = (*spend.levels, None)
    at = 0
    for limit in limits:
        at = at * len(levels) + levels.index(limit)
    return at


def _moments(table, banding, trials=slice(None)):
    """For each pull its noted moments in order of time, as (when, band in `banding`, level, gains) by [trial, moment],
    or None without one. A trial with fewer moments than another ends with the level -1, which passes no limit."""
    out = []
    for i, at in enumerate(table.at):
        times = table.times[trials, i]
        count, bands, levels = times.shape
        flat = times.reshape(count, -1)
        seen = flat < NEVER
        most = int(seen.sum(axis=1).max(initial=0))
        if not most:
            out.append(None)
            continue
        order = flat.argsort(axis=1, kind="stable")[:, :most]
        to = np.array([cs.band_index(table.spend.signal, banding, _OF_BAND[b], bool(table.boss[i])) for b in range(bands)])
        out.append((at + np.take_along_axis(flat, order, axis=1).astype(np.int64), to[order // levels],
                    np.where(np.take_along_axis(seen, order, axis=1), order % levels, -1),
                    np.take_along_axis(table.gains[trials, i].reshape(count, -1, 3), order[..., None], axis=1)))
    return out


def _spend(moments, limits, ready, left):
    """What rules with these rows of limits do in one pull from `ready` on, all by [trial, row]: (gains, when the
    cooldown was last used or -1, uses). A rule spends at the first moment that is at or past the limit of its band. A
    cooldown that returns in the middle of a pull waits for the next noted moment, a little longer than in play."""
    when, band, level, gains = moments
    passed = level[:, :, None] >= limits.T[band]
    open_ = passed & (when[:, :, None] >= ready[:, None, :]) & (left[:, None, :] > 0)
    pick = open_.argmax(axis=1)
    goes = np.take_along_axis(open_, pick[:, None], axis=1)[:, 0]
    trial = np.arange(len(when))[:, None]
    return np.where(goes[..., None], gains[trial, pick], 0.0), np.where(goes, when[trial, pick], -1), goes


def _run(pulls, limits_by_pull, cooldown, state):
    """Rules through several pulls from `state` = (ready, uses left), each by [trial, row]: (gains, uses, the state
    after them). limits_by_pull gives the rows of limits for each pull."""
    ready, left = state
    total, uses = np.zeros((*ready.shape, 3)), np.zeros(ready.shape, np.int64)
    for moments, limits in zip(pulls, limits_by_pull, strict=True):
        while moments is not None:
            gains, when, goes = _spend(moments, limits, ready, left)
            if not goes.any():
                break
            total += gains
            uses += goes
            ready, left = np.where(goes, when + cooldown, ready), left - goes
    return total, uses, (ready, left)


def _fresh(spend, trials, rows):
    """Everything ready at the start of a visit."""
    left = NEVER if spend.stock is None else spend.stock
    return np.full((trials, rows), np.iinfo(np.int64).min), np.full((trials, rows), left, np.int64)


def earn(table, rows, banding):
    """What each row of limits earns over the visit, by [row, trial, measure], and its uses by [row, trial]. The gains
    of single uses are added up, at least a recharge apart and no more of them than the stock."""
    pulls = _moments(table, banding)
    total, uses, _ = _run(pulls, [rows] * len(pulls), _us(table.spend.cooldown),
                          _fresh(table.spend, len(table.times), len(rows)))
    return total.transpose(1, 0, 2), uses.T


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


def learn(prior, level, spend, banding, same=False):
    """The limits that earned the most on earlier visits, for a character at `level`. prior: (level, earned by
    candidates()) of each. same: one limit for every band. None without an earlier visit."""
    if not prior:
        return None
    rows = candidates(spend, banding)
    allowed = np.flatnonzero((rows == rows[:, :1]).all(axis=1)) if same else np.arange(len(rows))
    total = sum(weight(level, trained) * earned[allowed] for trained, earned in prior)
    return limits_of(spend, rows[allowed[choose(total)]])


def _worth(prior, level, shape):
    """The mean survival cost that a use saved at each (band, level) of earlier visits, NaN where none came."""
    total, count = np.zeros(shape), np.zeros(shape)
    for trained, table in prior:
        seen = table.times < NEVER
        w = weight(level, trained) / len(table.times)
        total += w * np.where(seen, table.gains[..., 0], 0).sum(axis=(0, 1))
        count += w * seen.sum(axis=(0, 1))
    return np.divide(total, count, out=np.full(shape, np.nan), where=count > 0)


def priced(prior, level, spend):
    """The limits, by band of attackers, from which a use is worth at least the best one expected within the next
    recharge, for a character at `level`. prior: (level, Table) of each earlier visit. None without one.

    Both sides are means over earlier visits. The best later use is the one whose expected worth was highest, which a
    player could pick, and not the one that turned out best."""
    if not prior:
        return None
    shape = prior[0][1].times.shape[2:]
    worth = _worth(prior, level, shape)
    later, count = np.zeros(shape), np.zeros(shape)
    cooldown = _us(spend.cooldown)
    for trained, table in prior:
        w = weight(level, trained) / len(table.times)
        for times in table.times:
            found = np.argwhere(times < NEVER)
            when = table.at[found[:, 0]] + times[tuple(found.T)]
            order = np.argsort(when, kind="stable")
            found, when = found[order], when[order]
            value = worth[found[:, 1], found[:, 2]]
            first = np.searchsorted(when, when, side="right")
            last = np.searchsorted(when, when + cooldown)
            for (_, band, j), a, b in zip(found, first, last):
                later[band, j] += w * max(0.0, value[a:b].max(initial=0.0))
                count[band, j] += w
    later = np.divide(later, count, out=np.zeros(shape), where=count > 0)
    pays = np.nan_to_num(worth, nan=-1.0) >= np.maximum(later, 1e-12)
    return tuple(spend.levels[row.argmax()] if row.any() else None for row in pays)


def route(table, trials):
    """{pull: limit}, one limit for all bands, that saved the most survival cost over these trials together.

    It starts with each pull's own best limit and changes one pull at a time until no change helps. A better plan that
    needs two changes at once can be missed, so the plan is a lower bound of what knowing the route is worth."""
    pulls = _moments(table, "attackers", trials)
    levels, bands = len(table.spend.levels), table.times.shape[2]
    every = np.repeat(np.arange(levels + 1)[:, None], bands, axis=1)
    cooldown, count = _us(table.spend.cooldown), int(np.arange(len(table.times))[trials].size)

    def saved(ups, rows, state):
        total, _, after = _run(ups, rows, cooldown, state)
        return total[..., 0].mean(axis=0), after
    picks = [int(saved([m], [every], _fresh(table.spend, count, levels + 1))[0].argmax()) for m in pulls]
    for _ in pulls:
        before = list(picks)
        state = _fresh(table.spend, count, 1)
        for i, moments in enumerate(pulls):
            if moments is None:
                continue
            wide = tuple(np.repeat(part, levels + 1, axis=1) for part in state)
            mean, _ = saved(pulls[i:], [every, *(np.repeat(every[j:j + 1], levels + 1, axis=0) for j in picks[i + 1:])],
                            wide)
            if mean.max() > mean[picks[i]] + 1e-9:
                picks[i] = int(mean.argmax())
            _, state = saved([moments], [every[picks[i]:picks[i] + 1]], state)
        if picks == before:
            break
    return {i: table.spend.levels[j] for i, j in enumerate(picks) if j < levels}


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
    """(The uses of this trial that add up to the most survival cost saved in its own table, that sum). Several uses
    together can earn less than the sum, because each was valued alone."""
    steps = {}
    for i, band, j in zip(*np.nonzero(table.times[trial] < NEVER)):
        t = int(table.times[trial, i, band, j])
        steps[int(table.at[i]) + t, float(table.gains[trial, i, band, j, 0])] = int(i), t / 1_000_000
    best = best_uses([(*k, *v) for k, v in sorted(steps.items())], _us(table.spend.cooldown), table.spend.stock)
    return cs.Planned(table.spend.name, tuple((i, t) for _, _, i, t in best)), sum(gain for _, gain, *_ in best)
