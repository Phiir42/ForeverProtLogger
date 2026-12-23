"""One recorded dungeon run played whole under every way of spending mana and drinking that research/run_planner.py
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

from model import pull_sim as ps
from pipeline import carried_runs as cr
from pipeline import mana_strategies as ms
from pipeline import play_disagreements as pd
from pipeline import run_mana as rm
from pipeline import run_trials as rt
from pipeline import survival_cost as sc
from pipeline.aura_comparison import MOVED
from research import mana_plans as mp
from research import mana_value as mv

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

# The terms of the survival cost (survival_cost.survival_costs): the healer's mana, your lowest health, the melee on
# other players and your death.
PARTS = ("healer", "health", "others", "death")

FREE = "drinking while still"
LEARNED = "learned plans"
# The learned ways that ignore your mana, and whether each kind of pull has a plan of its own.
KIND, SINGLE = "one learned plan per kind of pull", "one learned plan for every pull"
BLIND = {KIND: True, SINGLE: False}
# The lines of the drinking study and none, each played with the panel's advice and with the learned plans.
LINES = (0.0, *ms.LINES)
# The line written out as the example, which the drinking study of 21 December 2026 led with. Not a recommendation.
EXAMPLE = 0.4
# How the ways that ignore your mana drink: not at all, while you stand still, and up to the example's line.
DRINKS = (None, 0.0, EXAMPLE)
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


def cost_parts(result, case):
    """{part: healer pools} of a pull's survival cost, each None without a modeled healer."""
    enc, hp = case.encounter, case.setup.char["HP"]
    if sc.survival_costs([result], enc, hp) is None:
        return dict.fromkeys(PARTS)
    loose = result.at_risk * sc.group_swing_rate(enc) * enc.loose_net - enc.aura_saved
    return dict(healer=result.healing.get("healer_mana", 0.0),
                health=sc.LOWEST_RATE * (1 - sc.lowest_share(result, hp)),
                others=sc.TAKEN_RATE * loose / hp, death=sc.DEATH_COST * (result.died_at is not None))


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
        """Pull i alone in trial k from an opening of `mana`: the run_mana.Opened of run_mana.Chain.play, whose
        measures hold the parts of the survival cost too. Your casts without a policy. plan: the name of what is
        played, or None when it has none. Nothing else decides what happens, so a play with a name is kept and given
        again: over half the plays of a run's arms are repeats."""
        key = i, k, mana, plan
        if key in self.made:
            return self.made[key]
        case, link = self.cases[i], self.links[i]
        own = case.casts if policy is None else case.unmodeled_casts(case.setup.spells)
        sim = ps.Pull(case.setup, case.encounter, replace(case.start, mana=mana), policy,
                      ps.afford_casts(own, case.setup, case.encounter.max_seconds), case.seed + k)
        result = sim.run()
        opened = rm.Opened(mana, 0.0, {**rm.measure(result, case), **cost_parts(result, case)},
                           cr.Carry(mana=result.mana_end, ended=link.at + result.seconds,
                                    spent=link.at + sim.last_spend), dict(result.threat_by_source))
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
    return {i: mp.policies(orders, case, run.reaction, run.boss[i], limits, (mp.JOINED, mp.SWITCHES, *mp.PLANS))
            for i, case in enumerate(run.cases) if pd.engaged(case)}


def _always(plan):
    return lambda i, share: plan


def play(chain, base, menu, choose, sit=None, again=False):
    """run_mana.Chain.play of a RunChain, anchored to your casts' chain `base`, with pull i on the plan that
    choose(i, opening share) names. again: ask at every decision in the pull, with the share you have then. Without
    a menu and a base it is your casts' own chain."""
    out = []
    for k in range(chain.trials):
        carry, row = None, []
        for i in range(len(chain.cases)):
            mana, wait = chain.opening(i, carry, base[k][i - 1].carry if base and i else carry, sit)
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
    """run_mana.totals with the pulls you made the group wait for, the parts of the survival cost, all of them but death
    (rest), and the cost of every pull, where mana_value.pull_cost stands in for the healer that some lack. net: the
    survival cost when a swing that your threat keeps off another player lands on you for MOVED of it. A recorded pull
    counts the swing at the other player in full and lets the enemy hit you all the same (Encounter.loose_net)."""
    out = []
    for t, row in zip(rm.totals(played, chain.cases), played, strict=True):
        known = [o.measures for o in row if o.measures["survival"] is not None]
        parts = {part: sum(m[part] for m in known) if known else None for part in PARTS}
        out.append(dict(t, **parts, rest=t["survival"] - parts["death"] if known else None,
                        net=t["survival"] - MOVED * parts["others"] if known else None,
                        waits=sum(o.wait > 0 for o in row),
                        cost=sum(mv.pull_cost(o.measures, c.setup.char["HP"]) for o, c in zip(row, chain.cases))))
    return out


def drinking(line):
    """The name of drinking while you stand still and then waiting until the pull opens at `line`."""
    return f"{FREE}, waiting to {line:.0%}" if line else FREE


def way(name, line=None):
    """The name of a learned way with how you drink: not at all without a line, else as drinking() says."""
    return name if line is None else f"{name}, {drinking(line)}"


def learned(line):
    return way(LEARNED, line)


def recast(name):
    return f"{name}, by the mana at each cast"


def priced(price):
    return f"{LEARNED} and lines at {price:g}"


def foreseen(price):
    return f"hindsight plans and lines at {price:g}"


class Arms:
    """The arms of one run as they are played. totals: {arm: per-trial totals}. seen: {hindsight arm: (survival cost
    of every pull, threat) its choice gains over the panel's advice on the dice that chose it}. chosen: {arm that
    learns: its plans and lines by kind, and the pulls a trial it plays each plan in}. A plan that can't change a
    pull's play counts there as the one it repeats."""

    def __init__(self, run, chain, menu, own, visits):
        self.chain, self.menu, self.own = chain, menu, own
        self.base = play(chain, None, {}, None)
        self.totals, self.seen, self.chosen = {ms.YOURS: totals(self.base, chain)}, {}, {}
        self.past = earlier(run, visits)

    def add(self, name, choose, line=None, lines=None, again=False):
        """Play choose(pull, opening share) -> plan. line: drink while still and wait to that share before every
        pull. lines: a line per pull instead. again: as play's. Returns the pulls a trial that got each plan."""
        sit = None if line is None and lines is None else Sit(True, tuple(lines or [line] * len(self.own)))
        used = Counter()

        def counted(i, share):
            plan = choose(i, share)
            used[self.menu[i][plan][1]] += 1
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

    def learn_blind(self, past, line):
        """The ways that ignore your mana, which the client hides from the addon."""
        for name, by_kind in BLIND.items():
            self.learn(way(name, line), past.learn_blind(line or 0.0, by_kind), line)

    def without_waiting(self):
        for plan in (mp.JOINED, mp.SWITCHES, *mp.PLANS):
            self.add(plan, _always(plan))
        plain = mv.foresee(self.own, (mp.PANEL,))[1]
        for name, pick in HINDSIGHT.items():
            choice, total = mv.foresee(self.own, mp.PLANS, pick=pick)
            self.seen[name] = total[mv.COST] - plain[mv.COST], total[mv.THREAT] - plain[mv.THREAT]
            self.add(name, choice.plan)
        past = mv.Past(self.past, mp.PLANS)
        choice, _ = past.learn()
        self.learn(LEARNED, choice)
        self.learn_at_each_cast(LEARNED, choice)
        self.learn_blind(past, None)

    def drinking(self):
        past = mv.Past(self.past, mp.PLANS, free=True)
        for line in LINES:
            self.add(drinking(line), _always(mp.PANEL), line)
            choice, _ = past.learn(line=line)
            self.learn(learned(line), choice, line)
            if line == EXAMPLE:
                self.learn_at_each_cast(learned(line), choice, line)
            if line in DRINKS:
                self.learn_blind(past, line)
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
    """A Choice by kind of pull as plain data: the plan at each of mana_value.LEVELS and the line, and the plan of a
    kind it doesn't know."""
    return dict(default=choice.default, plans={mv.KINDS[k]: list(plans) for k, plans in choice.plans.items()},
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
    plain, drink = mv.Past(past, mp.PLANS), mv.Past(past, mp.PLANS, free=True)
    return {LEARNED: shown(plain.learn()[0]),
            **{learned(line): shown(drink.learn(line=line)[0]) for line in LINES},
            **{way(name, line): shown((plain if line is None else drink).learn_blind(line or 0.0, by_kind))
               for line in DRINKS for name, by_kind in BLIND.items()},
            **{priced(price): shown(drink.learn(price=price)[0]) for price in PRICES}}
