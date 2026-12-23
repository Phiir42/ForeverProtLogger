"""What mana is worth to the rest of a dungeon run, and the plan and the drinking line that follow from it.

A Table holds one recorded pull played with every plan of tools/mana_plans.py from every level of opening mana
(LEVELS): what each play cost, and the mana the next recorded pull then opened with. The tables have two uses.

learn() reads the tables of earlier runs. It knows a coming pull only by its kind (KINDS), as you do before it
starts, and takes what followed such pulls in those runs as what may follow this one. The mana you open a pull with
is then worth the expected survival cost, threat and damage of the rest of the run. That depends on how you play on,
so the values and the choices are found together: policy iteration on a finite Markov chain that ends with the run.

foresee() knows every pull still to come and works backward from the last one. Nobody can play it. It bounds what
choosing among the same plans can gain.

Both choose a plan by the rule that chooses the installed orders (live_encounters.select): survival within its tie
margin, then threat, then damage. The installed orders price mana at one constant threat per point. Here the value of
the mana a plan leaves takes that price's place. Waiting to drink costs time, which the owner's objective gives no
weight, so a price in healer pools a second is an argument and the callers report a range of them.
"""
import bisect
import statistics
from collections import defaultdict
from dataclasses import dataclass, field

from pipeline import live_encounters as le
from pipeline.survival_cost import LOWEST_RATE, TAKEN_RATE

# Shares of maximum mana a pull is played from. A judgement: closer together where the replays' survival cost still
# changes with mana (under 30%), wider above, where it is nearly flat and threat rises steadily.
LEVELS = (0.0, 0.1, 0.2, 0.3, 0.45, 0.65, 1.0)
KINDS = ("1 enemy", "2-4 enemies", "5+ enemies", "boss")
# Seconds after the first enemy reaches you in which another counts as part of the pack you saw before the pull. A
# judgement. In 220 recorded pulls of 8 runs, 94 grew to a larger kind after 3 s and 79 after 5 s: packs that join
# later, which nobody can count on when the pull starts.
ARRIVED_S = 5.0
PASSES = 20             # policy iteration settles in 3 to 6 passes; the limit only ends a cycle between tied plans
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
    at no cost in time. fill: seconds of drinking for a whole bar. opened: the recorded opening share."""
    kind: int
    opened: float
    plays: dict
    same: dict = field(default_factory=dict)
    free: float = 0.0
    fill: float = 0.0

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
    """One plan played from one level over the pulls of one state: its mean cost, threat and damage, the costs per
    pull and die for the paired error, and the share of its plays that open the next pull at each (state, level)."""
    cost: float
    threat: float
    dealt: float
    costs: list
    onward: dict

    def ahead(self, value):
        """The rest of the run after this pull: [cost, threat, damage, seconds waited]."""
        out = [0.0, 0.0, 0.0, 0.0]
        for node, share in self.onward.items():
            for part, amount in enumerate(value[node]):
                out[part] += share * amount
        return out


def cell(entries, plan, level, free):
    """The Cell of [(weight, Table, next state, next Table)], the last two None at the end of a run. free: whether
    you drink while standing still between pulls."""
    total = sum(entry[0] for entry in entries)
    sums, costs, onward = [0.0, 0.0, 0.0], [], defaultdict(float)
    for weight, table, state, after in entries:
        plays = table.play(plan)[level]
        share = weight / (total * len(plays))
        costs.append((weight, [p[COST] for p in plays]))
        for *amounts, left in plays:
            for part, amount in enumerate(amounts):
                sums[part] += share * amount
            if left is not None and after is not None:
                for j, mix in between(left + (after.free if free else 0.0)):
                    onward[state, j] += share * mix
    return Cell(*sums, costs, dict(onward))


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


def options(cells, value, price):
    """One live_encounters row per plan of {plan: Cell}, the incumbent first. What follows the pull counts as the
    difference from the incumbent's, so the tie margins keep the size of one pull. Waiting later costs `price`
    healer pools a second."""
    incumbent = next(iter(cells.values())).ahead(value)
    out = []
    for plan, c in cells.items():
        later = [a - b for a, b in zip(c.ahead(value), incumbent, strict=True)]
        out.append(dict(plan=plan, survival=c.cost + later[COST] + price * later[WAIT], paired_costs=c.costs,
                        value=c.threat + later[THREAT], dps=c.dealt + later[DEALT]))
    return out


def least_cost(rows):
    return min(rows, key=lambda r: r["survival"])


def most_threat(rows):
    return max(rows, key=lambda r: r["value"])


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


def settle(cells, picked, lines, fill):
    """{(state, level): [cost, threat, damage, seconds waited]} for the rest of a run that opens a pull of that state
    at that level and plays on by `picked` (a plan per state and level) and `lines` (a level index per state).
    Every recorded run ends, so some plays from every state lead to the end and the equations have one solution."""
    nodes = [(state, j) for state in cells for j in range(len(LEVELS))]
    place = {node: k for k, node in enumerate(nodes)}
    rows = []
    for state, j in nodes:
        at = max(j, lines[state])
        c = cells[state][picked[state][at]][at]
        row = [0.0] * len(nodes)
        row[place[state, j]] = 1.0
        for node, share in c.onward.items():
            row[place[node]] -= share
        rows.append([*row, c.cost, c.threat, c.dealt, (LEVELS[at] - LEVELS[j]) * fill[state]])
    return dict(zip(nodes, solve(rows), strict=True))


def entries_by_kind(visits):
    """{kind: [(weight, Table, next kind, next Table)]} of [(weight, a run's tables in order)]."""
    out = defaultdict(list)
    for weight, tables in visits:
        for table, after in zip(tables, (*tables[1:], None)):
            out[table.kind].append((weight, table, None if after is None else after.kind, after))
    return dict(sorted(out.items()))


def learn(visits, plans, free=False, price=None, pick=le.select):
    """(Choice by kind, {(kind, level index): [cost, threat, damage, seconds waited]} of the rest of a run that
    follows it) from [(weight, tables of an earlier run)]. plans: the plans to choose from, the incumbent first.
    price: healer pools a second of waiting, or None for a player who never makes the group wait."""
    entries = entries_by_kind(visits)
    every = range(len(LEVELS))
    cells = {kind: {plan: [cell(rows, plan, j, free) for j in every] for plan in plans}
             for kind, rows in entries.items()}
    fill = {kind: sum(w * t.fill for w, t, *_ in rows) / sum(w for w, *_ in rows) for kind, rows in entries.items()}
    picked = {kind: [plans[0]] * len(LEVELS) for kind in cells}
    lines = dict.fromkeys(cells, 0)
    value, seen = settle(cells, picked, lines, fill), []
    for _ in range(PASSES if cells else 0):
        seen.append((picked, lines))
        picked, lines = {}, {}
        for kind, by_plan in cells.items():
            rows = [options({plan: levels[j] for plan, levels in by_plan.items()}, value, price or 0.0)
                    for j in every]
            picked[kind] = [pick(r)["plan"] for r in rows]
            lines[kind] = 0 if price is None else _line(
                [_total(by_plan[picked[kind][j]][j], value, price) for j in every], fill[kind], price)
        value = settle(cells, picked, lines, fill)
        if (picked, lines) in seen:
            break
    return Choice(plans[0], picked, {kind: LEVELS[j] for kind, j in lines.items()}), value


def _total(c, value, price):
    later = c.ahead(value)
    return c.cost + later[COST] + price * later[WAIT]


def foresee(tables, plans, free=False, price=None, pick=le.select):
    """(Choice by position in the run, the value of the run from its first pull's recorded opening) when every pull
    and what each plan does in it are known. The value sums the parts where the run starts again after a break. It is
    measured on the plays that chose the plans, so it overstates what the choice gains: play the Choice on other dice
    for the rest."""
    value, picked, lines, total = {}, {}, {}, [0.0, 0.0, 0.0, 0.0]
    for i in reversed(range(len(tables))):
        table, after = tables[i], tables[i + 1] if i + 1 < len(tables) else None
        by_plan = {plan: [cell([(1.0, table, i + 1, after)], plan, j, free) for j in range(len(LEVELS))]
                   for plan in plans}
        picked[i] = [pick(options({plan: levels[j] for plan, levels in by_plan.items()}, value, price or 0.0))["plan"]
                     for j in range(len(LEVELS))]
        chosen = [by_plan[plan][j] for j, plan in enumerate(picked[i])]
        line = 0 if price is None else _line([_total(c, value, price) for c in chosen], table.fill, price)
        lines[i] = LEVELS[line]
        for j in range(len(LEVELS)):
            c = chosen[max(j, line)]
            rest = c.ahead(value)
            value[i, j] = [c.cost + rest[COST], c.threat + rest[THREAT], c.dealt + rest[DEALT],
                           rest[WAIT] + max(0.0, LEVELS[line] - LEVELS[j]) * table.fill]
        if i == 0 or tables[i - 1].play(plans[0])[0][0][-1] is None:
            for j, mix in between(table.opened):
                total = [a + mix * b for a, b in zip(total, value[i, j], strict=True)]
    return Choice(plans[0], picked, lines), total


def mana_worth(value, kinds, spans=((0.0, 0.2), (0.2, 0.45), (0.45, 1.0))):
    """{kind: per span of opening mana, (survival cost saved, threat gained) per full bar of extra mana} from
    learn's values, for the spans between two LEVELS."""
    out = {}
    for kind in kinds:
        rows = []
        for low, high in spans:
            a, b = (value[kind, LEVELS.index(x)] for x in (low, high))
            rows.append(((a[COST] - b[COST]) / (high - low), (b[THREAT] - a[THREAT]) / (high - low)))
        out[kind] = rows
    return out


def shares(visits, kinds=KINDS):
    """{kind: weighted share of the pulls that follow another pull} of the earlier runs: what may come next."""
    counts = defaultdict(float)
    for weight, tables in visits:
        for table in tables[1:]:
            counts[table.kind] += weight
    total = sum(counts.values())
    return {k: counts[k] / total for k in range(len(kinds)) if counts[k]} if total else {}


def median_open(tables):
    return statistics.median(t.opened for t in tables) if tables else None
