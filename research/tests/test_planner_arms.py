"""One run played whole under every way of spending mana and drinking (research/planner_arms.py), on made-up runs: one
plan without drinking is the advice of the earlier studies, mana is conserved from pull to pull, equal decisions give
equal trials, the parts of the survival cost add up, and what a run learns comes from the runs that ended before it
alone."""
import functools
import itertools
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from unittest import mock

import checkout_paths  # noqa: F401
import test_mana_plans as tmp
import test_run_mana as trm

from model import pull_sim as ps
from pipeline import mana_strategies as ms
from pipeline import run_mana as rm
from pipeline import run_trials as rt
from research import mana_plans as mp
from research import mana_value as mv
from research import planner_arms as pa

TRIALS, DICE = 3, 2
MANY, FEW = [0] * 6, [0]
TOP = 900.0
HEALER = ps.Healer(start_deficit=(0.25,), size=(0.30,), cast=2.0, heal_mana=0.1)


def run(arrivals, day="2026-12-18", top=TOP, still=None, level=50, boss=(), gap=20, casts=trm.CASTS, drunk=()):
    """A made-up run: one pull of 14 s per list of arrival times, `gap` seconds apart, opened at a tenth less mana
    each time so that the log's openings differ."""
    cases, at = [], datetime.fromisoformat(f"{day}T19:40:00")
    for i, arrive in enumerate(arrivals):
        c = tmp.case(arrive, mana=top, seconds=14)
        setup = replace(c.setup, char=dict(c.setup.char, LEVEL=level, MANA=top))
        cases.append(replace(c, setup=setup, when=(at + timedelta(seconds=i * (14 + gap))).isoformat(), casts=casts,
                             runs=TRIALS, start=replace(c.start, mana=top * (1 - 0.1 * i))))
    return pa.Run("Maraudon", day, cases, [trm.link(c) for c in cases], [i in boss for i in range(len(cases))],
                  still or [None] * len(cases), 0.4, list(drunk))


def healed(r, swing=300.0):
    """The run with a healer, enemies that hit for `swing`, and another player whose threat passes yours at times."""
    rival = ps.PartyDamage(tuple(range(1, 15)), tuple(60.0 * t for t in range(1, 15)), 60.0, 0.0)
    return replace(r, cases=[replace(c, encounter=replace(c.encounter, healer=HEALER, mobs=tuple(
        replace(m, swing=swing, rival=rival) for m in c.encounter.mobs))) for c in r.cases])


def chain_of(r):
    return pa.RunChain(r.cases, r.links, r.still)


def play(r, choose, sit=None, plans=(mp.JOINED, mp.SWITCHES, *mp.PLANS)):
    chain = chain_of(r)
    menu = {i: {p: plan for p, plan in m.items() if p in plans} for i, m in pa.menus(r, tmp.orders(), {}).items()}
    base = chain.play()
    return pa.play(chain, base, menu, choose, sit), base, chain


def always(plan):
    return lambda i, share: plan


def flat(played):
    return [[(o.open, o.wait, o.measures) for o in row] for row in played]


def plain(played):
    """What run_mana.Chain.play gives: a play without the parts of its survival cost."""
    return [[replace(o, measures={k: v for k, v in o.measures.items() if k not in pa.PARTS}) for o in row]
            for row in played]


def visit(tables, end, level=50, fair=True):
    return pa.Visit(end, level, fair, tables)


def biased(kinds, best):
    """Tables of a run in which one plan is far better than every other in every pull."""
    def rows(plan):
        good = plan == best
        return [[(0.1 if good else 5.0, 1000.0 if good else 1.0, 1.0, share)] * DICE for share in mv.LEVELS]
    out = [mv.Table(kind=k, opened=1.0, plays={p: rows(p) for p in mp.PLANS}, fill=10.0, top=TOP) for k in kinds]
    last = {p: [[(*die[:3], None) for die in dice] for dice in levels] for p, levels in out[-1].plays.items()}
    return [*out[:-1], replace(out[-1], plays=last)]


class Baseline(unittest.TestCase):
    def test_one_plan_and_no_drinking_is_the_advice_of_the_earlier_studies(self):
        r = run([MANY, FEW, [0, 0, 6], MANY])
        played, _, _ = play(r, always(mp.JOINED), plans=(mp.JOINED,))
        study = ms.play_strategies(rm.Chain(r.cases, r.links), tmp.orders(), r.reaction,
                                   ((ms.YOURS, "yours", None, None), (ms.BASE, "advice", None, None)))
        self.assertEqual(rm.totals(played, r.cases), study[ms.BASE])

    def test_your_casts_are_the_recorded_run(self):
        """Without a chain to follow, a play is its own reference, as run_mana.Chain.play's is."""
        r = run([MANY, FEW, [0, 0, 6], MANY])
        self.assertEqual(plain(pa.play(chain_of(r), None, {}, None)), rm.Chain(r.cases, r.links).play())

    def test_a_pull_you_took_no_part_in_keeps_your_casts(self):
        r = run([MANY, MANY])
        r.cases[1] = replace(r.cases[1], casts=[])
        self.assertEqual(sorted(pa.menus(r, tmp.orders(), {})), [0])
        tables = pa.tables(r, chain_of(r), pa.menus(r, tmp.orders(), {}), DICE)
        self.assertEqual(list(tables[1].plays), [mp.PANEL])
        self.assertEqual(tables[1].play(mp.HOLD), tables[1].play(mp.PANEL))


class Parts(unittest.TestCase):
    """The survival cost of a pull as the healer's mana, your lowest health, the melee on others and deaths."""

    def totals(self, r):
        chain = chain_of(r)
        base = pa.play(chain, None, {}, None)
        menu = pa.menus(r, tmp.orders(), {})
        return [pa.totals(played, chain) for played in (base, pa.play(chain, base, menu, always(mp.PANEL)))]

    def test_they_add_up_to_the_survival_cost(self):
        for swing, dies in ((300.0, False), (3000.0, True)):
            for found in self.totals(healed(run([MANY, FEW, MANY]), swing)):
                for t in found:
                    self.assertAlmostEqual(sum(t[part] for part in pa.PARTS), t["survival"])
                    self.assertAlmostEqual(t["healer"] + t["health"] + t["others"], t["rest"])
                    # A swing kept off another player lands on you for 36% as much (facts loose.moved).
                    self.assertAlmostEqual(t["net"], t["survival"] - 0.36 * t["others"])
                    self.assertGreater(min(t["healer"], t["health"], t["others"]), 0)
                    self.assertAlmostEqual(t["death"], 2.0 * t["deaths"])
                    self.assertEqual(t["deaths"] > 0, dies)
                    self.assertAlmostEqual(t["cost"], t["survival"])

    def test_pulls_without_a_healer_count_in_the_cost_of_all_pulls_alone(self):
        r = healed(run([MANY, FEW, MANY]))
        r.cases[2] = replace(r.cases[2], encounter=replace(r.cases[2].encounter, healer=None))
        chain = chain_of(r)
        base = pa.play(chain, None, {}, None)
        for t, row in zip(pa.totals(base, chain), base):
            self.assertAlmostEqual(sum(t[part] for part in pa.PARTS), t["survival"])
            rest = mv.pull_cost(row[2].measures, r.cases[2].setup.char["HP"])
            self.assertGreater(rest, 0)
            self.assertAlmostEqual(t["cost"], t["survival"] + rest)
        for found in self.totals(run([MANY, FEW])):
            self.assertEqual({t[part] for t in found for part in (*pa.PARTS, "survival")}, {None})


class Mana(unittest.TestCase):
    """What a pull opens with is what the pull before left, the gap's regeneration and what you drank."""

    def check(self, r, sit):
        played, base, chain = play(r, always(mp.PANEL), sit)
        waited = 0
        for row, own in zip(played, base):
            for i, o in enumerate(row):
                if i in chain.first:
                    self.assertEqual((o.open, o.wait), (r.cases[i].start.mana, 0.0))
                    continue
                kept = r.cases[i].start.mana + chain.gap(i, row[i - 1].carry) - chain.gap(i, own[i - 1].carry)
                sat = (r.still[i] or 0.0) if sit and sit.free else 0.0
                mana = min(TOP, min(TOP, max(0.0, kept)) + sat * chain.rate(i))
                line = sit.lines[i] * TOP if sit else 0.0
                self.assertAlmostEqual(o.open, max(mana, line))
                self.assertAlmostEqual(o.open, mana + o.wait * chain.rate(i))
                waited += o.wait > 0
        return waited

    def test_nothing_is_made_or_lost_between_pulls(self):
        arrivals = [MANY, MANY, FEW, MANY, MANY]
        still = [None, 3.0, None, 6.0, 0.0]
        self.assertEqual(self.check(run(arrivals, still=still), None), 0)
        self.assertEqual(self.check(run(arrivals, still=still), pa.Sit(True, (0.0,) * 5)), 0)
        self.assertGreater(self.check(run(arrivals, still=still), pa.Sit(True, (0.6,) * 5)), 0)
        self.assertGreater(self.check(run(arrivals, still=still), pa.Sit(False, (0.0, 0.2, 0.9, 1.0, 0.5))), 0)

    def test_standing_still_fills_at_most_the_bar(self):
        r = run([MANY, MANY, MANY], still=[None, 1000.0, 2.0])
        chain = chain_of(r)
        self.assertEqual([chain.rest(i) for i in range(2)], [0.0, 1.0])
        self.assertAlmostEqual(chain.rest(2), 2.0 * chain.rate(2) / TOP)
        played, _, _ = play(r, always(mp.PANEL), pa.Sit(True, (0.0,) * 3))
        self.assertEqual({row[1].open for row in played}, {TOP})

    def test_a_break_ends_what_a_pull_leaves(self):
        r = run([MANY, MANY], gap=2 * 3600)
        self.assertEqual([chain_of(r).follows(i) for i in range(2)], [False, False])
        self.assertEqual(chain_of(run([MANY, MANY], still=[None, 9.0], gap=2 * 3600)).rest(1), 0.0)


class Pairing(unittest.TestCase):
    def test_equal_decisions_give_equal_trials(self):
        r = run([MANY, FEW, MANY])
        same = flat(play(r, always(mp.PANEL))[0])
        self.assertEqual(same, flat(play(r, lambda i, share: mp.PANEL if share > 0.5 else mp.PANEL)[0]))
        self.assertEqual(same, flat(play(r, always(mp.PANEL), pa.Sit(True, (0.0,) * 3))[0]))

    def test_a_later_change_leaves_the_earlier_pulls_alone(self):
        r = run([MANY, MANY, MANY], top=3000.0)     # enough for Consecration in every pull
        same = flat(play(r, always(mp.PANEL))[0])
        changed = flat(play(r, lambda i, share: mp.HOLD if i == 1 else mp.PANEL)[0])
        for a, b in zip(same, changed, strict=True):
            self.assertEqual(a[0], b[0])
            self.assertNotEqual(a[1], b[1])
            self.assertLess(a[2][0], b[2][0])      # the mana that Consecration did not cost


class Reuse(unittest.TestCase):
    """An arm uses the plays of the arms before it. It must get what run_mana.Chain.play gives."""

    def setUp(self):
        self.run = run([MANY, FEW, [0, 0, 6], MANY, MANY], top=1500.0, still=[None, 3.0, None, 6.0, 0.0])
        self.run.cases[2] = replace(self.run.cases[2], casts=[])       # you took no part in it
        self.chain = chain_of(self.run)
        self.menu = pa.menus(self.run, tmp.orders(), {})
        self.base = self.chain.play()

    def test_every_arm_equals_the_chain_played_afresh(self):
        lines = (None, pa.Sit(True, (0.0,) * 5), pa.Sit(True, (0.6,) * 5), pa.Sit(False, (0.0, 0.2, 0.9, 1.0, 0.5)))
        for sit in (*lines, *lines):
            for plan in (mp.JOINED, mp.SWITCHES, *mp.PLANS):
                policies = {i: mp.Planned(plans, functools.partial(always(plan), i)) for i, plans in self.menu.items()}
                fresh = rm.Chain.play(chain_of(self.run), policies=policies, drink=sit, anchor=self.base)
                self.assertEqual(plain(pa.play(self.chain, self.base, self.menu, always(plan), sit)), fresh)

    def test_asked_at_each_cast_a_plan_follows_the_mana_you_have_then(self):
        """Pull 0 changes its plan as the bar empties, and the others hold theirs."""
        asked = set()

        def choose(i, share):
            asked.add((i, share))
            return mp.HOLD if i or share < 0.9 else mp.PANEL
        policies = {i: mp.Planned(plans, functools.partial(choose, i), True) for i, plans in self.menu.items()}
        fresh = rm.Chain.play(chain_of(self.run), policies=policies, anchor=self.base)
        asked.clear()
        again = pa.play(self.chain, self.base, self.menu, choose, again=True)
        self.assertEqual(plain(again), fresh)
        self.assertGreater(len({share for i, share in asked if i == 0}), TRIALS)
        self.assertEqual({i for i, _ in asked}, set(self.menu))
        once = pa.play(self.chain, self.base, self.menu, choose)
        for a, b in zip(flat(again), flat(once)):
            self.assertNotEqual(a[0], b[0])

    def test_a_play_is_made_once(self):
        made = []
        real = ps.Pull.run
        with mock.patch.object(ps.Pull, "run", lambda sim: made.append(1) or real(sim)):
            first = pa.play(self.chain, self.base, self.menu, always(mp.HOLD))
            self.assertEqual(len(made), 5 * TRIALS)
            self.assertEqual(pa.play(self.chain, self.base, self.menu, always(mp.HOLD)), first)
            self.assertEqual(len(made), 5 * TRIALS)
            # Asked at each cast, a pull can follow several plans, so what it did under one says nothing. The pull you
            # took no part in has your casts either way.
            pa.play(self.chain, self.base, self.menu, always(mp.HOLD), again=True)
            self.assertEqual(len(made), 9 * TRIALS)

    def test_your_casts_and_a_policy_without_a_name_are_not_mixed_up(self):
        for _ in range(2):
            yours = self.chain.pull(0, 0, 900.0)
            unnamed = self.chain.pull(0, 0, 900.0, mp.Planned(self.menu[0], lambda share: mp.HOLD, True), None)
            self.assertNotEqual(yours.measures, unnamed.measures)

    def test_the_plan_follows_from_the_mana_the_pull_opens_with(self):
        asked = []

        def choose(i, share):
            asked.append((i, share))
            return mp.PANEL
        played = pa.play(self.chain, self.base, self.menu, choose)
        self.assertEqual(asked, [(i, row[i].open / 1500.0) for row in played for i in sorted(self.menu)])


class Tables(unittest.TestCase):
    def setUp(self):
        self.run = run([MANY, [0, 0, 9, 9, 9], FEW], still=[None, 4.0, None], boss=(2,))
        self.chain = chain_of(self.run)
        self.menu = pa.menus(self.run, tmp.orders(), {})
        self.tables = pa.tables(self.run, self.chain, self.menu, DICE)

    def test_every_plan_is_played_from_every_level(self):
        self.assertEqual([t.kind for t in self.tables], [2, 1, 3])
        for i, t in enumerate(self.tables):
            for plan in mp.PLANS:
                self.assertEqual([len(dice) for dice in t.play(plan)], [DICE] * len(mv.LEVELS))
            self.assertEqual((t.opened, t.top), (self.run.cases[i].start.mana / TOP, TOP))
            self.assertAlmostEqual(t.fill, TOP / self.chain.rate(i))
        self.assertAlmostEqual(self.tables[1].free, 4.0 / self.tables[1].fill)
        self.assertEqual({die[-1] for dice in self.tables[-1].play(mp.HOLD) for die in dice}, {None})
        self.assertNotIn(None, {die[-1] for dice in self.tables[0].play(mp.HOLD) for die in dice})

    def test_a_table_is_the_pull_played_from_that_mana(self):
        """The plays from half a bar are those of a run opened at half a bar, on the tables' own dice."""
        i, level = 1, mv.LEVELS.index(0.4)
        case = self.run.cases[i]
        half = replace(case, start=replace(case.start, mana=0.4 * TOP), runs=DICE,
                       seed=case.seed + pa.TABLE_SEED + DICE * i)
        alone = rm.Chain([half], [self.run.links[i]], self.chain.outside)
        for plan in (mp.PANEL, "Consecration from 2"):
            played = alone.play(policies={0: mp.Planned(self.menu[i], functools.partial(always(plan), 0))})
            self.assertEqual([row[0].measures["threat"] for row in played],
                             [die[mv.THREAT] for die in self.tables[i].play(plan)[level]])

    def test_a_play_leaves_what_the_next_pull_opens_with(self):
        """The recorded opening and what this play left more than your casts did, of the next pull's own maximum."""
        r = run([MANY, MANY, FEW])
        setup = r.cases[1].setup
        r.cases[1] = replace(r.cases[1], setup=replace(setup, char=dict(setup.char, MANA=1.5 * TOP)))
        chain, menu = chain_of(r), pa.menus(r, tmp.orders(), {})
        found = pa.tables(r, chain, menu, DICE)
        own = [replace(c, runs=DICE, seed=c.seed + pa.TABLE_SEED + DICE * i) for i, c in enumerate(r.cases)]
        reference = rm.Chain(own, r.links, chain.outside).play()
        for j, plan in ((0, mp.PANEL), (3, mp.HOLD), (len(mv.LEVELS) - 1, mp.PANEL)):
            lifted = [replace(own[0], start=replace(own[0].start, mana=mv.LEVELS[j] * TOP)), *own[1:]]
            played = rm.Chain(lifted, r.links, chain.outside).play(
                policies={0: mp.Planned(menu[0], functools.partial(always(plan), 0))}, anchor=reference)
            opened = [row[1].open / (1.5 * TOP) for row in played]
            self.assertEqual([die[-1] for die in found[0].play(plan)[j]], opened)
            self.assertNotIn(own[1].start.mana / (1.5 * TOP), opened)

    def test_the_tables_share_no_dice_with_the_trials(self):
        more = replace(self.run, cases=[replace(c, runs=TRIALS + 4) for c in self.run.cases])
        self.assertEqual(pa.tables(more, chain_of(more), self.menu, DICE), self.tables)
        used = {c.seed + pa.TABLE_SEED + DICE * i + k for i, c in enumerate(self.run.cases) for k in range(DICE)}
        self.assertEqual(len(used), DICE * len(self.run.cases))
        self.assertGreater(min(used), max(c.seed for c in self.run.cases) + 1000)


class Learning(unittest.TestCase):
    """A run learns from the runs that ended before it, and from nothing else."""

    def setUp(self):
        self.run = run([MANY, [0, 0, 0], MANY])
        self.menu = pa.menus(self.run, tmp.orders(), {})
        self.own = pa.tables(self.run, chain_of(self.run), self.menu, DICE)

    def arms(self, *visits, own=None):
        return pa.arms(self.run, chain_of(self.run), self.menu, own or self.own, visits)

    def test_a_first_run_plays_the_advice_and_still_drinks(self):
        found = self.arms()
        self.assertEqual(found.past, [])
        for name in (pa.LEARNED, pa.recast(pa.LEARNED), *pa.BLIND):
            self.assertEqual(found.totals[name], found.totals[mp.PANEL], name)
        for name, line in itertools.product(pa.BLIND, (0.0, pa.EXAMPLE)):
            self.assertEqual(found.totals[pa.way(name, line)], found.totals[pa.drinking(line)])
        self.assertEqual(found.totals[pa.recast(pa.learned(pa.EXAMPLE))], found.totals[pa.drinking(pa.EXAMPLE)])
        for line in pa.LINES:
            self.assertEqual(found.totals[pa.learned(line)], found.totals[pa.drinking(line)])
        self.assertGreater(rm.mean_of(found.totals[pa.learned(1.0)], "wait"), 0)
        for price in pa.PRICES:     # nothing says what a second is worth, so nobody waits
            self.assertEqual(found.totals[pa.priced(price)], found.totals[pa.FREE])

    def test_the_future_changes_nothing(self):
        start, end = self.run.start, self.run.end
        past = visit(biased([2, 1, 2], "Consecration from 2"), start - 60)
        found = self.arms(past)
        self.assertEqual(found.chosen[pa.LEARNED]["pulls"], {"Consecration from 2": 3.0})
        self.assertEqual(found.totals[pa.recast(pa.LEARNED)], found.totals["Consecration from 2"])
        for name in pa.BLIND:
            self.assertEqual(found.totals[name], found.totals["Consecration from 2"])
            self.assertEqual(found.chosen[name]["pulls"], {"Consecration from 2": 3.0})
        poison = biased([2, 1, 2, 0, 3], mp.HOLD)
        later = self.arms(past, visit(poison, end + 86400), visit(poison, end), visit(poison, start + 1),
                          visit(poison, start))
        self.assertEqual((found.totals, found.chosen), (later.totals, later.chosen))

    def test_a_plan_counts_only_where_it_can_change_the_play(self):
        """Against one enemy that is alone to the end, no plan adds a Consecration."""
        self.run = run([MANY, FEW, FEW])
        self.menu = pa.menus(self.run, tmp.orders(), {})
        self.own = pa.tables(self.run, chain_of(self.run), self.menu, DICE)
        found = self.arms(visit(biased([2, 0, 0], "Consecration from 2"), self.run.start - 60))
        for name in (pa.LEARNED, *pa.BLIND):
            self.assertEqual(found.chosen[name]["pulls"], {"Consecration from 2": 1.0, mp.PANEL: 2.0})
        self.assertEqual(found.chosen[pa.SINGLE]["default"], "Consecration from 2")

    def test_only_hindsight_reads_the_runs_own_tables(self):
        past = visit(biased([2, 1, 2], "Consecration from 2"), self.run.start - 60)
        found, poisoned = self.arms(past), self.arms(past, own=biased([2, 1, 2], mp.HOLD))
        known = {*pa.HINDSIGHT, *(pa.foreseen(p) for p in pa.PRICES)}
        for name, totals in found.totals.items():
            if name not in known:
                self.assertEqual(totals, poisoned.totals[name], name)
        self.assertEqual(poisoned.totals["hindsight: most threat"], poisoned.totals[mp.HOLD])
        # What it gains on the dice that chose it: 4.9 pools less and 999 threat more in each of three pulls.
        for name in pa.HINDSIGHT:
            cost, threat = poisoned.seen[name]
            self.assertAlmostEqual(cost, 3 * (0.1 - 5.0))
            self.assertAlmostEqual(threat, 3 * (1000.0 - 1.0))

    def test_a_line_worth_its_price_is_waited_for(self):
        """Each pull costs a healer pool less from a full bar than from an empty one. Filling it takes 10 s, which
        every price makes cheaper than that, so the line is a full bar whether you know the run or learned it."""
        def rows(last):
            return [[(2.0 - share, 1000.0, 1.0, None if last else 0.0)] * DICE for share in mv.LEVELS]
        tables = [mv.Table(kind=t.kind, opened=t.opened, plays={p: rows(i == 2) for p in mp.PLANS}, fill=10.0, top=TOP)
                  for i, t in enumerate(self.own)]
        found = self.arms(visit(tables, self.run.start - 60), own=tables)
        self.assertGreater(rm.mean_of(found.totals[pa.drinking(1.0)], "waits"), 0)
        for price in pa.PRICES:
            self.assertEqual(found.totals[pa.foreseen(price)], found.totals[pa.drinking(1.0)])
            self.assertEqual(found.totals[pa.priced(price)], found.totals[pa.drinking(1.0)])

    def test_a_visit_counts_when_it_is_in_reach_of_your_level(self):
        tables, end = biased([1], mp.HOLD), self.run.start - 60
        kept = pa.earlier(self.run, [visit(tables, end), visit(tables, end, level=50 - rt.MAX_LEVELS_BELOW),
                                     visit(tables, end, level=49 - rt.MAX_LEVELS_BELOW),
                                     visit(tables, end, fair=False)])
        self.assertEqual([w for w, _ in kept],
                         rt.weights([dict(level=50), dict(level=50 - rt.MAX_LEVELS_BELOW)], 50))

    def test_the_next_run_learns_from_every_run(self):
        visits = [visit(biased([2, 1], mp.HOLD), 5.0), visit(biased([2, 0], mp.HOLD), 9e9)]
        ahead = pa.next_run(visits, 50)
        self.assertEqual(sorted(ahead[pa.LEARNED]["plans"]), sorted((mv.KINDS[0], mv.KINDS[1], mv.KINDS[2])))
        self.assertEqual(set(ahead[pa.learned(0.4)]["plans"][mv.KINDS[1]]), {mp.HOLD})
        self.assertEqual(set(ahead), {pa.LEARNED, *(pa.learned(x) for x in pa.LINES),
                                      *(pa.way(name, line) for name in pa.BLIND for line in pa.DRINKS),
                                      *(pa.priced(p) for p in pa.PRICES)})
        self.assertEqual(ahead[pa.SINGLE]["default"], mp.HOLD)
        self.assertEqual(ahead[pa.KIND]["plans"], dict.fromkeys(ahead[pa.LEARNED]["plans"], [mp.HOLD] * len(mv.LEVELS)))

    def test_a_point_of_mana_is_worth_what_it_adds(self):
        """One pull whose threat is twice the mana it opens with, and whose cost falls by a pool over the bar."""
        def rows(plan):
            return [[(2.0 - share, 2 * TOP * share, 1.0, None)] * DICE for share in mv.LEVELS]
        table = mv.Table(kind=1, opened=1.0, plays={p: rows(p) for p in mp.PLANS}, fill=10.0, top=TOP)
        worth = pa.worth([visit([table], 5.0)], 50)
        self.assertEqual(list(worth), [mv.KINDS[1]])
        for threat, pools in worth[mv.KINDS[1]]:
            self.assertAlmostEqual(threat, 2.0)
            self.assertAlmostEqual(pools, 1000 / TOP)


if __name__ == "__main__":
    unittest.main()
