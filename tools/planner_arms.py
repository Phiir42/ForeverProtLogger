"""One recorded dungeon run played whole under every way of spending mana and drinking that tools/run_planner.py
compares: the tables of its pulls (mana_value.Table), and the arms, each the same pulls on the same dice.

An arm names a plan of mana_plans.py for each pull from the mana it opens with, and how you drink before it (Sit).
Mana carries from pull to pull through run_mana.Chain, anchored to the openings the log recorded.
"""
import functools
import math
import statistics
from collections import Counter
from dataclasses import dataclass, field, replace
from types import SimpleNamespace

from pipeline import mana_strategies as ms
from pipeline import play_disagreements as pd
from pipeline import run_mana as rm
from pipeline import run_trials as rt
from tools import mana_plans as mp
from tools import mana_value as mv

# Dice per pull, plan and level for the tables. A judgement: the difference of two plans in one pull has a standard
# deviation of 0.05 to 0.1 healer pools between dice, and the plans' true differences vary by 0.02 to 0.03 between
# pulls, so eight dice leave the noise at the size of what is looked for.
DICE = 8
# Trial k of a pull rolls the dice case.seed + k. run_planner.load gives a run's pulls the seed of its start in epoch
# seconds times SEEDS, so no two runs meet the same dice and their errors add up as those of independent samples. The
# tables' dice start TABLE_SEED later, so no choice has seen the dice it is scored on. Both leave room for more trials
# than any run has.
SEEDS, TABLE_SEED = 10_000_000, 1_000_000
# Healer pools a second of waiting, which sets a line for each kind of pull. No weight of the owner's: the range
# spans what a step from one fixed line to the next bought in the study of 21 December 2026, from 0.07 (to 10% of
# maximum) to 0.001 (to 100%).
PRICES = (0.02, 0.01, 0.005, 0.002, 0.001, 0.0005)

FREE = "drinking while still"
LEARNED = "learned plans"
# The lines of the drinking study and none, each played with the advice by enemies now and with the learned plans.
LINES = (0.0, *ms.LINES)
# The line written out as the example, which the drinking study of 21 December 2026 led with. Not a recommendation.
EXAMPLE = 0.4
HINDSIGHT = {"hindsight: least survival cost": mv.least_cost, "hindsight: most threat": mv.most_threat,
             "hindsight: the owner's rule": mv.owners_rule}


@dataclass
class Run:
    """One finished dungeon run ready to replay. boss: whether each pull is a boss's. still: seconds you stood still
    in the gap before each pull and could have drunk in (run_planner.standing), None where the log doesn't show it.
    drunk: further seconds there in which the log shows you drinking. The recorded opening holds that mana."""
    zone: str
    day: str
    cases: list
    links: list
    boss: list
    still: list
    reaction: float
    drunk: list = field(default_factory=list)

    def __post_init__(self):
        self.drunk = self.drunk or [0.0] * len(self.cases)

    @property
    def start(self):
        return self.links[0].at

    @property
    def end(self):
        return self.links[-1].at + self.links[-1].seconds

    @property
    def level(self):
        return statistics.median_low([c.setup.char["LEVEL"] for c in self.cases])


@dataclass
class Visit:
    """What a later run may learn from: when a run ended, its tables, and whether its enemies were in reach of the
    character's level (run_trials.near)."""
    end: float
    level: float
    fair: bool
    tables: list


def earlier(run, visits):
    """[(weight, tables)] of the visits a run can learn from: they ended before it started, at a level run_trials
    would keep beside it, weighted as run_trials.weights does."""
    kept = [v for v in visits if v.end < run.start and v.fair and v.level >= run.level - rt.MAX_LEVELS_BELOW]
    return list(zip(rt.weights([dict(level=v.level) for v in kept], run.level), [v.tables for v in kept]))


@dataclass(frozen=True)
class Sit:
    """How you drink before a run's pulls: through the seconds the group stood still anyway (free), then making it
    wait until pull i would open at lines[i] of maximum mana."""
    free: bool
    lines: tuple


def drink_rate(setup):
    """Mana a second of the best vendor drink of the sheet's level (facts mana.drink_rates)."""
    return rm.Drink(0.0, drinks=rm.VENDOR_DRINKS).rate(setup)


class RunChain(rm.Chain):
    """run_mana.Chain whose player can drink as Sit says, at drink_rate."""

    def __init__(self, cases, links, still=(), outside=None):
        super().__init__(cases, links, outside)
        self.still = list(still) or [None] * len(self.cases)
        self.made = {}

    def top(self, i):
        return self.cases[i].setup.char["MANA"]

    def rate(self, i):
        return drink_rate(self.cases[i].setup)

    def rest(self, i):
        """The share of maximum mana that drinking while you stood still before pull i restores beside what you drank
        there."""
        if i in self.first or not self.still[i]:
            return 0.0
        return min(1.0, self.rate(i) * self.still[i] / self.top(i))

    def follows(self, i):
        """Whether the pull after i opens with what i leaves."""
        return i + 1 < len(self.cases) and i + 1 not in self.first

    def opening(self, i, carry, ref, drink):
        if not isinstance(drink, Sit):
            return super().opening(i, carry, ref, drink)
        mana, _ = super().opening(i, carry, ref, None)
        if carry is None or i in self.first:
            return mana, 0.0
        top = self.top(i)
        if drink.free:
            mana = min(top, mana + self.rest(i) * top)
        line = drink.lines[i] * top
        return (mana, 0.0) if mana >= line else (line, (line - mana) / self.rate(i))

    def pull(self, i, k, mana, policy=None, plan=ms.YOURS):
        """Pull i alone in trial k from an opening of `mana`, as run_mana.Chain.play plays it: run_mana.Opened. Your
        casts without a policy. plan: the name of what is played, or None when it has none. Nothing else decides what
        happens, so a play with a name is kept and given again: over half the plays of a run's arms are repeats."""
        key = i, k, mana, plan
        if key in self.made:
            return self.made[key]
        case = self.cases[i]
        alone = replace(case, start=replace(case.start, mana=mana), seed=case.seed + k, runs=1)
        opened = rm.Chain([alone], [self.links[i]], self.outside).play(policies={0: policy} if policy else None)[0][0]
        if plan is not None:
            self.made[key] = opened
        return opened


class AtShare(rm.Chain):
    """A run whose every pull opens at one share of maximum mana, whatever the pull before left."""

    def __init__(self, cases, links, outside, share):
        super().__init__(cases, links, outside)
        self.share = share

    def opening(self, i, carry, ref, drink):
        return self.share * self.cases[i].setup.char["MANA"], 0.0


def menus(run, orders, limits):
    """{pull: {plan: (policy, the plan it repeats)}} of the pulls you took part in. The others keep your casts."""
    return {i: mp.policies(orders, case, run.reaction, run.boss[i], limits, (mp.INSTALLED, *mp.PLANS))
            for i, case in enumerate(run.cases) if pd.engaged(case)}


def _always(plan):
    return lambda i, share: plan


def play(chain, base, menu, choose, sit=None, again=False):
    """run_mana.Chain.play of a RunChain, anchored to your casts' chain `base`, with pull i on the plan that
    choose(i, opening share) names. again: ask at every decision in the pull, with the share you have then."""
    out = []
    for k, anchor in enumerate(base):
        carry, row = None, []
        for i in range(len(chain.cases)):
            mana, wait = chain.opening(i, carry, anchor[i - 1].carry if i else None, sit)
            policy, plan = None, ms.YOURS
            if i in menu and again:
                policy, plan = mp.Planned(menu[i], functools.partial(choose, i), True), None
            elif i in menu:
                named = choose(i, mana / chain.top(i))
                # Two plans that can't differ in this pull have one play.
                policy, plan = mp.Planned(menu[i], lambda share, named=named: named), menu[i][named][1]
            row.append(replace(chain.pull(i, k, mana, policy, plan), wait=wait))
            carry = row[-1].carry
        out.append(row)
    return out


def tables(run, chain, menu, dice=DICE, plans=mp.PLANS):
    """[mana_value.Table] of a run's pulls: every plan from every level, on dice of the tables' own."""
    cases = [replace(c, runs=dice, seed=c.seed + TABLE_SEED + dice * i) for i, c in enumerate(run.cases)]
    reference = rm.Chain(cases, chain.links, chain.outside).play()
    plays: list[dict] = [{} for _ in cases]
    for share in mv.LEVELS:
        level = AtShare(cases, chain.links, chain.outside, share)
        first = None
        for plan in plans:
            # A pull that repeats an earlier plan's play, or that you took no part in, is played under the first only.
            own = {i: mp.Planned(m, functools.partial(_always(plan), i)) for i, m in menu.items() if m[plan][1] == plan}
            played = level.play(policies=own, base=first)
            shown = range(len(cases)) if first is None else own
            first = first or played
            for i in shown:
                plays[i].setdefault(plan, []).append([_outcome(chain, i, row[i], ref[i])
                                                      for row, ref in zip(played, reference)])
    out = []
    for i, case in enumerate(cases):
        same = dict.fromkeys(plans[1:], plans[0])
        if i in menu:
            same = {p: menu[i][p][1] for p in plans if menu[i][p][1] != p}
        out.append(mv.Table(kind=mv.kind_of(case.encounter, run.boss[i]), opened=case.start.mana / chain.top(i),
                            plays=plays[i], same=same, free=chain.rest(i), fill=chain.top(i) / chain.rate(i),
                            top=chain.top(i)))
    return out


def _outcome(chain, i, opened, reference):
    """(survival cost, threat, damage, the share of maximum mana the next pull opens with) of one play."""
    m = opened.measures
    left = None
    if chain.follows(i):
        left = chain.opening(i + 1, opened.carry, reference.carry, None)[0] / chain.top(i + 1)
    return mv.pull_cost(m, chain.cases[i].setup.char["HP"]), m["threat"], m["dealt"], left


def totals(played, chain):
    """run_mana.totals with the pulls you made the group wait for."""
    return [dict(t, waits=sum(o.wait > 0 for o in row)) for t, row in zip(rm.totals(played, chain.cases), played)]


def drinking(line):
    """The name of drinking while you stand still and then waiting until the pull opens at `line`."""
    return f"{FREE}, waiting to {line:.0%}" if line else FREE


def learned(line):
    return f"{LEARNED}, {drinking(line)}"


def recast(name):
    return f"{name}, by the mana at each cast"


def priced(price):
    return f"{LEARNED} and lines at {price:g}"


def foreseen(price):
    return f"hindsight plans and lines at {price:g}"


class Arms:
    """The arms of one run as they are played. totals: {arm: per-trial totals}. seen: {hindsight arm: (survival cost,
    threat) its choice gains over the advice by enemies now on the dice that chose it}. chosen: {arm that learns:
    its plans and lines by kind, and the pulls a trial it plays each plan in}."""

    def __init__(self, run, chain, menu, own, visits):
        self.chain, self.menu, self.own = chain, menu, own
        self.base = chain.play()
        self.totals, self.seen, self.chosen = {ms.YOURS: totals(self.base, chain)}, {}, {}
        self.past = earlier(run, visits)

    def add(self, name, choose, line=None, lines=None, again=False):
        """Play choose(pull, opening share) -> plan. line: drink while still and wait to that share before every
        pull. lines: a line per pull instead. again: as play's. Returns the pulls a trial that got each plan."""
        sit = None if line is None and lines is None else Sit(True, tuple(lines or [line] * len(self.own)))
        used = Counter()

        def counted(i, share):
            plan = choose(i, share)
            used[plan] += 1
            return plan

        played = play(self.chain, self.base, self.menu, counted, sit, again)
        self.totals[name] = totals(played, self.chain)
        return {plan: count / len(played) for plan, count in used.items()}

    def learn(self, name, choice, line=None, own_lines=False):
        kinds = [t.kind for t in self.own]
        pulls = self.add(name, lambda i, share: choice.plan(kinds[i], share), line,
                         [choice.line(k) for k in kinds] if own_lines else None)
        self.chosen[name] = dict(shown(choice), pulls=pulls)

    def learn_at_each_cast(self, name, choice, line=None):
        """The form a cue could take in game: the client can draw one above a share of your mana without telling the
        addon the share, and it then follows the mana you have, not what the pull opened with."""
        kinds = [t.kind for t in self.own]
        self.add(recast(name), lambda i, share: choice.plan(kinds[i], share), line, again=True)

    def without_waiting(self):
        self.add(ms.BASE, _always(mp.INSTALLED))
        for plan in mp.PLANS:
            self.add(plan, _always(plan))
        plain = mv.foresee(self.own, (mp.BY_COUNT,))[1]
        for name, pick in HINDSIGHT.items():
            choice, total = mv.foresee(self.own, mp.PLANS, pick=pick)
            self.seen[name] = total[mv.COST] - plain[mv.COST], total[mv.THREAT] - plain[mv.THREAT]
            self.add(name, choice.plan)
        choice, _ = mv.Past(self.past, mp.PLANS).learn()
        self.learn(LEARNED, choice)
        self.learn_at_each_cast(LEARNED, choice)

    def drinking(self):
        past = mv.Past(self.past, mp.PLANS, free=True)
        for line in LINES:
            self.add(drinking(line), _always(mp.BY_COUNT), line)
            choice, _ = past.learn(line=line)
            self.learn(learned(line), choice, line)
            if line == EXAMPLE:
                self.learn_at_each_cast(learned(line), choice, line)
        for price in PRICES:
            self.learn(priced(price), past.learn(price=price)[0], own_lines=True)
            choice, _ = mv.foresee(self.own, mp.PLANS, free=True, price=price)
            self.add(foreseen(price), choice.plan, lines=[choice.line(i) for i in range(len(self.own))])


def arms(run, chain, menu, own, visits):
    """The Arms of one run. own: its tables, which only the hindsight arms choose by. visits: other runs' Visit."""
    out = Arms(run, chain, menu, own, visits)
    out.without_waiting()
    out.drinking()
    return out


def shown(choice):
    """A Choice by kind of pull as plain data: the plan at each of mana_value.LEVELS and the line."""
    return dict(plans={mv.KINDS[k]: list(plans) for k, plans in choice.plans.items()},
                lines={mv.KINDS[k]: line for k, line in choice.lines.items()})


def worth(visits, level):
    """{kind of pull: [(threat a point, healer pools a thousand points) of the mana between two of mana_value.LEVELS]}
    for the rest of a run that starts now at `level` and plays the plans learned from the visits, without drinking."""
    past = mv.Past(earlier(SimpleNamespace(start=math.inf, level=level), visits), mp.PLANS)
    _, value = past.learn()
    out = {}
    for kind, rows in past.entries.items():
        top = sum(w * t.top for w, t, *_ in rows) / sum(w for w, *_ in rows)
        out[mv.KINDS[kind]] = [
            ((value[kind, j + 1][mv.THREAT] - value[kind, j][mv.THREAT]) / (top * (high - low)),
             1000 * (value[kind, j][mv.COST] - value[kind, j + 1][mv.COST]) / (top * (high - low)))
            for j, (low, high) in enumerate(zip(mv.LEVELS, mv.LEVELS[1:]))]
    return out


def next_run(visits, level):
    """What a run that starts now at `level` would play, by how you drink: {arm: Choice as plain data}."""
    past = earlier(SimpleNamespace(start=math.inf, level=level), visits)
    drink = mv.Past(past, mp.PLANS, free=True)
    return {LEARNED: shown(mv.Past(past, mp.PLANS).learn()[0]),
            **{learned(line): shown(drink.learn(line=line)[0]) for line in LINES},
            **{priced(price): shown(drink.learn(price=price)[0]) for price in PRICES}}
