"""What mana is worth to the rest of a dungeon run, and the plan and the drinking line that follow from it.

A Table holds one recorded pull played with every plan of research/mana_plans.py from every level of opening mana
(LEVELS): what each play cost, and the mana the next recorded pull then opened with. The tables have two uses.

Past reads the tables of earlier runs. It knows a coming pull only by its kind (KINDS), as you do before it starts,
and takes what followed such pulls in those runs as what may follow this one. The mana you open a pull with is then
worth the expected survival cost, threat and damage of the rest of the run. That depends on how you play on, so the
values and the choices are found together: policy iteration on a finite Markov chain that ends with the run.

foresee() knows every pull still to come and works backward from the last one. Nobody can play it. It bounds what
choosing among the same plans can gain.

Both choose a plan by the rules that choose the installed orders on recorded pulls (owners_rule): survival, then
threat, then damage. The installed orders price mana at one constant threat per point. Here the value of the mana a
plan leaves takes that price's place. Waiting to drink costs time, which the owner's objective gives no weight, so a
price in healer pools a second is an argument and the callers report a range of them.
"""
import bisect
import math
from collections import defaultdict
from dataclasses import dataclass, field
from functools import cached_property

from pipeline import live_encounters as le
from pipeline import mana_strategies as ms
from pipeline.survival_cost import LOWEST_RATE, TAKEN_RATE

# Shares of maximum mana a pull is played from: an empty bar, the lines of the drinking study and 80%, where threat
# still rises with mana. The values between two of them are interpolated.
LEVELS = tuple(sorted({0.0, *ms.LINES, 0.8}))
KINDS = ("1 enemy", "2-4 enemies", "5+ enemies", "boss")
# Seconds after the first enemy reaches you in which another counts as part of the pack you saw before the pull. A
# judgement. In 220 recorded pulls of 8 runs, 94 grew to a larger kind after 3 s and 79 after 5 s: packs that join
# later, which nobody can count on when the pull starts.
ARRIVED_S = 5.0
PASSES = 20             # policy iteration settles in 2 to 6 passes; the limit only ends a cycle between tied plans
COST, THREAT, DEALT, WAIT = range(4)    # the parts of a value: healer pools, threat, damage, seconds waited


def kind_of(encounter, boss):
    """The position in KINDS of a pull as you see it before it starts."""
    if boss:
        return KINDS.index("boss")
    first = min(m.arrive for m in encounter.mobs)
    seen = sum(m.arrive <= first + ARRIVED_S for m in encounter.mobs)
    return 0 if seen <= 1 else 1 if seen <= 4 else 2


def pull_cost(measures, hp):
    """A pull's survival cost in healer pools from run_mana.measure's values. Without a modeled healer it is
    run_trials.pull_cost's stand-in: damage taken and lowest health at the healer's rates."""
    if measures["survival"] is not None:
        return measures["survival"]
    lowest = 1.0 if measures["lowest"] is None else measures["lowest"]
    return TAKEN_RATE * measures["taken"] / hp + LOWEST_RATE * (1 - lowest)


@dataclass(frozen=True)
class Table:
    """One pull of a run. plays: {plan: per level, per die, (survival cost, threat, damage dealt, the share of maximum
    mana the next pull opens with, None when nothing it could carry mana to follows)}. same: {plan: the plan whose
    play it repeats}. free: the share of maximum mana that drinking while you stood still before this pull restores
    at no cost in time. fill: seconds of drinking for a whole bar. opened: the recorded opening share. top: maximum
    mana."""
    kind: int
    opened: float
    plays: dict
    same: dict = field(default_factory=dict)
    free: float = 0.0
    fill: float = 0.0
    top: float = 0.0

    def play(self, plan):
        return self.plays[self.same.get(plan, plan)]


def between(share):
    """((level index, weight), ...): a share of maximum mana as a mix of the levels on either side of it."""
    share = min(1.0, max(0.0, share))
    low = bisect.bisect_right(LEVELS, share) - 1
    if low >= len(LEVELS) - 1 or share == LEVELS[low]:
        return ((low, 1.0),)
    part = (share - LEVELS[low]) / (LEVELS[low + 1] - LEVELS[low])
    return ((low, 1 - part), (low + 1, part))


def nearest(share):
    """The level index closest to a share of maximum mana, the lower of two equally close."""
    return min(range(len(LEVELS)), key=lambda j: abs(LEVELS[j] - share))


@dataclass
class Cell:
    """One plan played from one level over the pulls of one state. units: (weight, survival cost, threat, damage,
    ((state, level index), share) of what it leads to) per pull, or per die where the state is one known pull: the
    trials a paired error is taken over. dice: (weight, [survival cost per die]) per pull, for select's error."""
    units: list
    dice: list

    @cached_property
    def mean(self):
        """[cost, threat, damage] and {(state, level index): share} over the units."""
        total = sum(u[0] for u in self.units)
        sums, onward = [0.0, 0.0, 0.0], defaultdict(float)
        for weight, *amounts, leads in self.units:
            for part, amount in enumerate(amounts):
                sums[part] += weight * amount / total
            for node, share in leads:
                onward[node] += weight * share / total
        return sums, dict(onward)

    def whole(self, value, price):
        """[(weight, cost, threat, damage)] per unit with the rest of the run after it. Waiting later costs `price`
        healer pools a second."""
        out = []
        for weight, cost, threat, dealt, leads in self.units:
            for node, share in leads:
                c, t, d, w = value[node]
                cost, threat, dealt = cost + share * (c + price * w), threat + share * t, dealt + share * d
            out.append((weight, cost, threat, dealt))
        return out


def _unit(weight, plays, state, after, free):
    sums, onward = [0.0, 0.0, 0.0], defaultdict(float)
    for *amounts, left in plays:
        for part, amount in enumerate(amounts):
            sums[part] += amount / len(plays)
        if left is not None and after is not None:
            for j, mix in between(left + (after.free if free else 0.0)):
                onward[state, j] += mix / len(plays)
    return (weight, *sums, tuple(onward.items()))


def cell(entries, plan, level, free):
    """The Cell of [(weight, Table, next state, next Table)], the last two None at the end of a run. free: whether
    you drink while standing still between pulls."""
    plays = [(weight, table.play(plan)[level], state, after) for weight, table, state, after in entries]
    split = plays if len(plays) > 1 else [(w, [die], state, after) for w, dice, state, after in plays for die in dice]
    return Cell([_unit(*p, free) for p in split], [(weight, [p[COST] for p in dice]) for weight, dice, *_ in plays])


@dataclass(frozen=True)
class Choice:
    """The plan for each level of mana and the line to drink up to (a share of maximum mana, 0 for no waiting) in
    each state. A state it was not given plays `default` and doesn't wait."""
    default: str
    plans: dict = field(default_factory=dict)
    lines: dict = field(default_factory=dict)

    def plan(self, state, share):
        chosen = self.plans.get(state)
        return chosen[nearest(share)] if chosen else self.default

    def line(self, state):
        return self.lines.get(state, 0.0)


def _weighted(rows, part):
    return sum(r[0] * r[part] for r in rows) / sum(r[0] for r in rows)


def options(cells, value, price):
    """One live_encounters row per plan of {plan: Cell}, the incumbent first, with its units for owners_rule. What
    follows the pull counts as the difference from the incumbent's, so the tie margins keep the size of one pull."""
    out, later = [], None
    for plan, c in cells.items():
        whole = c.whole(value, price)
        amounts = [_weighted(whole, part) for part in (1, 2, 3)]
        if later is None:
            later = [a - b for a, b in zip(amounts, c.mean[0], strict=True)]
        cost, threat, dealt = (a - b for a, b in zip(amounts, later, strict=True))
        out.append(dict(plan=plan, survival=cost, paired_costs=c.dice, value=threat, dps=dealt, units=whole))
    return out


def least_cost(rows):
    return min(rows, key=lambda r: r["survival"])


def most_threat(rows):
    return max(rows, key=lambda r: r["value"])


def paired(row, base, part):
    """Weighted mean and standard error of row less base over their units, which are the same pulls or dice. The error
    is infinite with one unit."""
    weights = [u[0] for u in row["units"]]
    gaps = [a[part] - b[part] for a, b in zip(row["units"], base["units"], strict=True)]
    total, n = sum(weights), len(gaps)
    mean = sum(w * g for w, g in zip(weights, gaps)) / total
    if n < 2:
        return mean, math.inf
    return mean, math.sqrt(sum((w * (g - mean)) ** 2 for w, g in zip(weights, gaps)) * n / (n - 1)) / total


def select(rows):
    """live_encounters.select where damage can be under zero, as options' is when a plan costs the later pulls more than
    it deals now. The margin is then TOLERANCE of the damage's size, as select takes it for threat. A share of the
    amount itself, right for damage over zero, would leave out even the most."""
    tied = le.tied(rows)
    if not tied:        # the incumbent stays
        return rows[0]
    most = max(r["dps"] for r in tied)
    return next(r for r in tied if r["dps"] >= most - abs(most) * le.TOLERANCE)


def _lead(row, base):
    """((whether row is safer, by how much if so, its threat gain), whether it replaces base) by the rule of
    live_encounters.recorded_tiebreak for recorded pulls. A challenger replaces the pick when its survival cost is
    lower by more than two paired standard errors, or not higher by more than two and its threat is higher by more
    than two. Of several, the lowest survival cost wins, then the most threat."""
    cost, cost_se = paired(row, base, 1)
    gain, gain_se = paired(row, base, 2)
    safer = cost < -2 * cost_se
    return ((safer, -cost if safer else 0.0, gain),
            safer or (cost <= 2 * cost_se and gain > 2 * gain_se and gain > 0))


def owners_rule(rows):
    """The plan the owner's rules pick: live_encounters.select, then _lead's among the plans it leaves tied."""
    pick = select(rows)
    winners = []
    for i, r in enumerate(le.tied(rows)):
        if r is not pick:
            lead, wins = _lead(r, pick)
            if wins:
                winners.append((*lead, -i, r))
    return max(winners, key=lambda w: w[:4])[-1] if winners else pick


def _line(totals, fill, price):
    """The level index worth waiting for from any lower one: where the rest of the run's cost plus the price of
    drinking from an empty bar is least. The first of equal ones, so the wait is the shortest."""
    return min(range(len(LEVELS)), key=lambda j: (totals[j] + price * fill * LEVELS[j], j))


def solve(matrix):
    """x of A x = B for rows [A | B] by elimination with row exchanges. B can have several columns."""
    rows = [list(row) for row in matrix]
    n = len(rows)
    for k in range(n):
        best = max(range(k, n), key=lambda i: abs(rows[i][k]))
        rows[k], rows[best] = rows[best], rows[k]
        pivot = rows[k][k]
        rows[k] = [x / pivot for x in rows[k]]
        for i in range(n):
            factor = rows[i][k]
            if i != k and factor:
                rows[i] = [x - factor * y for x, y in zip(rows[i], rows[k], strict=True)]
    return [row[n:] for row in rows]


def visited(cells, picked, lines, starts):
    """{(state, level index): how often a pull of that state is played from that level} in runs that open as `starts`
    ({(state, level index): weight}) and play on as settle says."""
    nodes = [(state, j) for state in cells for j in range(len(LEVELS))]
    place = {node: k for k, node in enumerate(nodes)}
    rows = [[0.0] * len(nodes) + [starts.get(node, 0.0)] for node in nodes]
    for state, j in nodes:
        here, at = place[state, j], max(j, lines[state])
        rows[here][here] += 1.0
        for node, share in cells[state][picked[state][at]][at].mean[1].items():
            rows[place[node]][here] -= share
    out = defaultdict(float)
    for (state, j), (often,) in zip(nodes, solve(rows), strict=True):
        out[state, max(j, lines[state])] += often
    return out


def settle(cells, picked, lines, fill):
    """{(state, level): [cost, threat, damage, seconds waited]} for the rest of a run that opens a pull of that state
    at that level and plays on by `picked` (a plan per state and level) and `lines` (a level index per state).
    Every recorded run ends, so some plays from every state lead to the end and the equations have one solution."""
    nodes = [(state, j) for state in cells for j in range(len(LEVELS))]
    place = {node: k for k, node in enumerate(nodes)}
    rows = []
    for state, j in nodes:
        at = max(j, lines[state])
        amounts, onward = cells[state][picked[state][at]][at].mean
        row = [0.0] * len(nodes)
        row[place[state, j]] = 1.0
        for node, share in onward.items():
            row[place[node]] -= share
        rows.append([*row, *amounts, (LEVELS[at] - LEVELS[j]) * fill[state]])
    return dict(zip(nodes, solve(rows), strict=True))


class Past:
    """The pulls of earlier runs by kind: [(weight, a run's tables in order)]. plans: the plans to choose from, the
    incumbent first. free: whether you drink while standing still between pulls."""

    def __init__(self, visits, plans, free=False):
        entries, self.starts = defaultdict(list), defaultdict(float)
        for weight, tables in visits:
            for table, after in zip(tables, (*tables[1:], None)):
                entries[table.kind].append((weight, table, None if after is None else after.kind, after))
            for before, table in zip((None, *tables), tables):
                if before is None or before.play(plans[0])[0][0][-1] is None:
                    for j, mix in between(table.opened):
                        self.starts[table.kind, j] += weight * mix
        self.plans, self.entries = plans, dict(sorted(entries.items()))
        self.cells = {kind: {plan: [cell(rows, plan, j, free) for j in range(len(LEVELS))] for plan in plans}
                      for kind, rows in self.entries.items()}
        self.fill = {kind: _weighted([(w, t.fill) for w, t, *_ in rows], 1) for kind, rows in self.entries.items()}

    def learn(self, price=None, line=0.0, plans=None, pick=owners_rule):
        """(Choice by kind, {(kind, level index): [cost, threat, damage, seconds waited]} of the rest of a run that
        follows it). price: healer pools a second of waiting, which sets a line for each kind. Without one you wait
        up to `line` (one of LEVELS) before every pull. plans: fewer than Past's, the incumbent first."""
        plans, every = plans or self.plans, range(len(LEVELS))
        cells = {kind: {plan: by_plan[plan] for plan in plans} for kind, by_plan in self.cells.items()}
        picked = {kind: [plans[0]] * len(LEVELS) for kind in cells}
        lines = dict.fromkeys(cells, LEVELS.index(line))
        value, seen = settle(cells, picked, lines, self.fill), []
        for _ in range(PASSES if cells else 0):
            seen.append((picked, lines))
            picked, lines = {}, dict(lines)
            for kind, by_plan in cells.items():
                picked[kind] = [_picked(by_plan, j, value, price, pick) for j in every]
                if price is not None:
                    totals = [_weighted(by_plan[picked[kind][j]][j].whole(value, price), 1) for j in every]
                    lines[kind] = _line(totals, self.fill[kind], price)
            value = settle(cells, picked, lines, self.fill)
            if (picked, lines) in seen:
                break
        return Choice(plans[0], picked, {kind: LEVELS[j] for kind, j in lines.items()}), value

    def learn_blind(self, line=0.0, by_kind=True, pick=owners_rule):
        """The Choice of one plan per kind, the same at every level of mana, or of one plan for every pull. Every
        candidate is played through the earlier runs whole, so what it costs the pulls after it counts. One kind's
        plan changes at a time, first where that helps most, until none does. You wait up to `line` before every
        pull."""
        chosen, seen = dict.fromkeys(self.cells, self.plans[0]), []
        lines = dict.fromkeys(self.cells, LEVELS.index(line))
        if not by_kind:
            return Choice(pick(self._rows(tuple(self.cells), chosen, lines))["plan"] if chosen else self.plans[0])
        while chosen not in seen and len(seen) < PASSES:
            seen.append(chosen)
            better = []
            for kind in self.cells:
                rows = self._rows((kind,), chosen, lines)
                now, best = next(r for r in rows if r["plan"] == chosen[kind]), pick(rows)
                if best is not now:
                    better.append((_lead(best, now)[0], -kind, best["plan"]))
            if better:
                _, kind, plan = max(better)
                chosen = {**chosen, -kind: plan}
        return Choice(self.plans[0], {kind: [plan] * len(LEVELS) for kind, plan in chosen.items()})

    def _rows(self, kinds, chosen, lines):
        """One live_encounters row per plan played on the pulls of `kinds` in chosen's ({kind: plan}) place, the
        incumbent first. Its units are every pull of the earlier runs. As in options, what the row costs the other
        pulls counts as the difference from the incumbent's, so the tie margins keep the size of one pull of `kinds`."""
        out, others = [], None
        for plan in self.plans:
            units, dice = self._played({**chosen, **dict.fromkeys(kinds, plan)}, lines)
            size = sum(u[0] for kind in kinds for u in units[kind])
            every = [u for kind in units for u in units[kind]]
            whole = [sum(u[0] * u[part] for u in every) / size for part in (1, 2, 3)]
            if others is None:
                own = [sum(u[0] * u[part] for kind in kinds for u in units[kind]) / size for part in (1, 2, 3)]
                others = [a - b for a, b in zip(whole, own, strict=True)]
            cost, threat, dealt = (a - b for a, b in zip(whole, others, strict=True))
            scale = sum(w for w, _ in dice) / size      # select divides by every pull's weight
            out.append(dict(plan=plan, survival=cost, value=threat, dps=dealt, units=every,
                            paired_costs=[(w, [scale * c for c in costs]) for w, costs in dice]))
        return out

    def _played(self, chosen, lines):
        """({kind: Cell.units without what follows}, Cell.dice of every pull) of the earlier runs under one plan per
        kind. A pull counts at each level as often as playing `chosen` opens its kind there."""
        often = visited(self.cells, {kind: [plan] * len(LEVELS) for kind, plan in chosen.items()}, lines, self.starts)
        units, dice = {}, []
        for kind, plan in chosen.items():
            share = [often[kind, j] for j in range(len(LEVELS))]
            total, levels = sum(share), self.cells[kind][plan]
            weight = total / sum(u[0] for u in levels[0].units)     # the units of a kind's only pull are its dice
            units[kind] = [(weight * same[0][0], *(sum(s * u[part] for s, u in zip(share, same)) / total
                                                   for part in (1, 2, 3)))
                           for same in zip(*(c.units for c in levels), strict=True)]
            dice += [(same[0][0], [sum(s * cost for s, cost in zip(share, costs)) / total
                                   for costs in zip(*(d for _, d in same), strict=True)])
                     for same in zip(*(c.dice for c in levels), strict=True)]
        return units, dice


def _picked(by_plan, level, value, price, pick):
    if len(by_plan) == 1:
        return next(iter(by_plan))
    return pick(options({plan: levels[level] for plan, levels in by_plan.items()}, value, price or 0.0))["plan"]


def foresee(tables, plans, free=False, price=None, line=0.0, pick=owners_rule):
    """(Choice by position in the run, the value of the run from its first pull's recorded opening) when every pull
    and what each plan does in it are known. The value sums the parts where the run starts again after a break. It is
    measured on the plays that chose the plans, so it overstates what the choice gains: play the Choice on other dice
    for the rest."""
    value, picked, lines, total = {}, {}, {}, [0.0, 0.0, 0.0, 0.0]
    for i in reversed(range(len(tables))):
        table, after = tables[i], tables[i + 1] if i + 1 < len(tables) else None
        by_plan = {plan: [cell([(1.0, table, i + 1, after)], plan, j, free) for j in range(len(LEVELS))]
                   for plan in plans}
        picked[i] = [_picked(by_plan, j, value, price, pick) for j in range(len(LEVELS))]
        rest = [by_plan[plan][j].whole(value, 0.0) for j, plan in enumerate(picked[i])]
        waits = [sum(share * value[node][WAIT] for node, share in by_plan[plan][j].mean[1].items())
                 for j, plan in enumerate(picked[i])]
        at = LEVELS.index(line) if price is None else _line(
            [_weighted(r, 1) + price * w for r, w in zip(rest, waits)], table.fill, price)
        lines[i] = LEVELS[at]
        for j in range(len(LEVELS)):
            k = max(j, at)
            value[i, j] = [*(_weighted(rest[k], part) for part in (1, 2, 3)),
                           waits[k] + (LEVELS[k] - LEVELS[j]) * table.fill]
        if i == 0 or tables[i - 1].play(plans[0])[0][0][-1] is None:
            for j, mix in between(table.opened):
                total = [a + mix * b for a, b in zip(total, value[i, j], strict=True)]
    return Choice(plans[0], picked, lines), total
