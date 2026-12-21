"""Mana carried through a whole run (pipeline/run_mana.py): the anchored chain of your casts is the one-pull replay, a
change carries only its own mana difference to later pulls, the bar's limits, run breaks, drinking, the reuse of
unchanged pulls, the absolute carry against the gap model, and the whole-run effect of a change."""
import math
import unittest
from dataclasses import dataclass, field

import checkout_paths  # noqa: F401
import test_pull_sim as tps

from model import pull_rules
from model import pull_sim as ps
from pipeline import carried_runs as cr
from pipeline import run_mana as rm


@dataclass
class Case:
    """The parts of a ReplayCase the chain reads."""
    setup: object
    encounter: object
    start: object
    casts: list
    when: str
    zone: str = "Maraudon"
    runs: int = 3
    seed: int = 7
    trace: dict = field(default_factory=dict)

    def unmodeled_casts(self, spells):
        return [c for c in self.casts if c[1] not in (ps.GROUND, ps.SHIELD, ps.STRIKE, ps.FURY, ps.JUDGE)]


def regen_setup():
    return tps.setup(char=dict(MP5=10.0, SPI=100), values=dict(MANA_SPRING=0.0, REGEN_BASE=5.0, SPI_REGEN=0.1))


def case(when, mana, casts, seconds=12, seed=7):
    s = regen_setup()
    return Case(setup=s, encounter=ps.Encounter(mobs=tps.mobs(1, swing=0.0), max_seconds=seconds),
                start=ps.Start(mana=mana, seal=None), casts=casts, when=when, seed=seed,
                trace=dict(length=float(seconds)))


def link(c, mana_end=None):
    return rm.Link(at=cr.epoch(c.when), zone=c.zone, seconds=c.trace["length"], setup=c.setup,
                   mana_start=c.start.mana, mana_end=mana_end)


def chain(cases, outside=(0.0, 0.0)):
    return rm.Chain(cases, [link(c) for c in cases], outside)


CASTS = [(1.0, ps.STRIKE, None), (4.0, ps.FURY, None), (7.0, ps.STRIKE, None)]


class ChainTest(unittest.TestCase):
    def setUp(self):
        self.cases = [case("2026-12-18T19:40:00", 600.0, CASTS), case("2026-12-18T19:40:30", 400.0, CASTS),
                      case("2026-12-18T19:41:00", 300.0, CASTS)]
        self.chain = chain(self.cases)

    def test_the_anchored_chain_of_your_casts_is_the_one_pull_replay(self):
        played = self.chain.play()
        for k, row in enumerate(played):
            for c, opened in zip(self.cases, row):
                self.assertEqual(opened.open, c.start.mana)
                single = ps.Pull(c.setup, c.encounter, c.start, None,
                                 ps.afford_casts(c.casts, c.setup, c.encounter.max_seconds), c.seed + k).run()
                self.assertEqual(opened.measures["threat"], single.threat)
                self.assertEqual(opened.carry.mana, single.mana_end)

    def test_a_change_carries_only_its_own_mana_difference(self):
        base = self.chain.play()
        # Consecration (288 mana) at 2.5 s in the first pull: the second opens lower by what the gap leaves of it.
        edited = sorted(CASTS + [(2.5, ps.GROUND, None)])
        played = self.chain.play(casts={0: edited}, base=base, anchor=base)
        for row, brow in zip(played, base):
            spent = brow[0].carry.mana - row[0].carry.mana
            self.assertGreater(spent, 0)
            expected = self.cases[1].start.mana + self.chain.gap(1, row[0].carry) - self.chain.gap(1, brow[0].carry)
            self.assertAlmostEqual(row[1].open, max(0.0, expected))
            self.assertLess(row[1].open, self.cases[1].start.mana)

    def test_unrelated_reuse_leaves_every_result_unchanged(self):
        """A chain replayed with the base's pulls reused gives the results of a chain replayed from scratch."""
        base = self.chain.play()
        edited = sorted(CASTS + [(2.5, ps.GROUND, None)])
        reused = self.chain.play(casts={0: edited}, base=base, anchor=base)
        fresh = self.chain.play(casts={0: edited}, anchor=base)
        for a, b in zip(reused, fresh):
            self.assertEqual([o.measures for o in a], [o.measures for o in b])
            self.assertEqual([o.open for o in a], [o.open for o in b])
        same = self.chain.play(base=base, anchor=base)
        self.assertTrue(all(x is y for a, b in zip(same, base) for x, y in zip(a, b)))

    def test_a_pull_is_reused_only_at_the_same_opening(self):
        """Half a mana can decide whether a cast is affordable, so a base pull whose opening differs at all is replayed
        (review of PR 460)."""
        base = self.chain.play()
        moved = [[rm.Opened(o.open + 0.5, o.wait, o.measures, o.carry, o.by_source) for o in row] for row in base]
        again = self.chain.play(base=moved)
        self.assertFalse(any(x is y for a, b in zip(again, moved) for x, y in zip(a, b)))

    def test_kept_mana_stops_at_a_full_bar_and_a_shortfall_at_empty(self):
        top = self.cases[0].setup.char["MANA"]
        full = [case("2026-12-18T19:40:00", top, []), case("2026-12-18T19:40:20", top - 10, [])]
        c = chain(full)
        base = c.play()
        kept = c.play(casts={0: []}, anchor=base)
        self.assertLessEqual(max(row[1].open for row in kept), top)
        empty = [case("2026-12-18T19:40:00", 400.0, []), case("2026-12-18T19:40:13", 20.0, CASTS)]
        c = chain(empty)
        base = c.play()
        spend = c.play(casts={0: [(1.0, ps.GROUND, None)]}, anchor=base)
        self.assertEqual(min(row[1].open for row in spend), 0.0)

    def test_a_break_or_another_dungeon_opens_at_the_recorded_mana(self):
        later = case("2026-12-18T21:00:00", 350.0, CASTS)
        other = case("2026-12-18T21:00:30", 450.0, CASTS)
        other.zone = "Zul'Farrak"
        cases = self.cases + [later, other]
        c = chain(cases)
        self.assertEqual(c.first, {0, 3, 4})
        played = c.play(absolute=True)
        self.assertEqual({row[3].open for row in played}, {350.0})
        self.assertEqual({row[4].open for row in played}, {450.0})

    def test_the_absolute_carry_follows_the_gap_model(self):
        played = self.chain.play(absolute=True)
        for row in played:
            c, prev = self.cases[1], row[0].carry
            expected = cr.gap_mana(c.setup, prev.mana, prev.ended, prev.spent, (), cr.epoch(c.when))
            self.assertAlmostEqual(row[1].open, expected)
        every, spirit = pull_rules.regen(self.cases[0].setup)
        self.assertGreater(every + spirit, 0)

    def test_drinking_tops_a_low_opening_up_to_the_reserve_and_counts_the_wait(self):
        base = self.chain.play()
        top = self.cases[2].setup.char["MANA"]
        drunk = self.chain.play(drink=(0.4, 0.05), anchor=base)
        for row in drunk:
            self.assertEqual(row[0].wait, 0.0)                       # a run's first pull opens as recorded
            self.assertGreaterEqual(row[2].open, 0.4 * top - 1e-9)
            short = 0.4 * top - 300.0
            self.assertGreater(row[2].wait, 0.0)
            self.assertLessEqual(row[2].wait, short / (0.05 * top) + 1e-9)
        t = rm.totals(drunk, self.cases)
        self.assertTrue(all(x["time"] >= x["wait"] + sum(c.trace["length"] for c in self.cases) - 1e-9 for x in t))


class DrinkTest(unittest.TestCase):
    """run_mana.Drink: drinking in the recorded gap between pulls costs no time, only the rest is waited for, and
    the rate is the best drink the pull's level can use."""

    def setUp(self):
        self.cases = [trm_case for trm_case in (
            case("2026-12-18T19:40:00", 600.0, CASTS), case("2026-12-18T19:40:30", 400.0, CASTS),
            case("2026-12-18T19:41:00", 300.0, CASTS))]
        self.chain = chain(self.cases)
        self.base = self.chain.play()
        self.top = self.cases[2].setup.char["MANA"]

    def test_the_pair_form_is_a_drink_with_no_downtime(self):
        pair = self.chain.play(drink=(0.4, 0.05), anchor=self.base)
        same = self.chain.play(drink=rm.Drink(0.4, 0.05), anchor=self.base)
        self.assertEqual([[(o.open, o.wait) for o in row] for row in pair],
                         [[(o.open, o.wait) for o in row] for row in same])

    def test_drinking_in_the_gap_costs_no_time_and_only_the_rest_is_waited(self):
        rate = 0.01 * self.top
        none = self.chain.play(drink=rm.Drink(0.4, 0.01), anchor=self.base)
        half = self.chain.play(drink=rm.Drink(0.4, 0.01, downtime=0.5), anchor=self.base)
        full = self.chain.play(drink=rm.Drink(1.0, 0.01, downtime=1.0), anchor=self.base)
        for n, h, f, b in zip(none, half, full, self.base):
            gap = 30.0 - 12.0                                       # pulls 30 s apart, each 12 s long
            # pull 1 follows the run's first pull, which opens as recorded in every chain
            self.assertAlmostEqual(h[1].wait, max(0.0, n[1].wait - 0.5 * gap), places=6)
            self.assertAlmostEqual(f[1].wait, max(0.0, (self.top - b[1].open - gap * rate) / rate), places=6)
            self.assertEqual(f[0].wait, 0.0)
            self.assertGreater(h[1].wait, 0.0)
            self.assertGreater(f[1].wait, 0.0)

    def test_a_pull_that_ends_early_drinks_only_in_the_recorded_gap(self):
        # A death ends the simulated pull before its recorded end; the gap to drink in is still the recorded one.
        prev = self.chain.links[0]
        early = cr.Carry(mana=0.0, ended=prev.at + 1.0, spent=prev.at + 1.0)
        on_time = cr.Carry(mana=0.0, ended=prev.at + prev.seconds, spent=prev.at + 1.0)
        drink = rm.Drink(1.0, 0.01, downtime=1.0)
        self.assertEqual(self.chain.opening(1, early, early, drink)[1], self.chain.opening(1, on_time, on_time, drink)[1])

    def test_no_drinking_above_the_line_even_with_downtime(self):
        played = self.chain.play(drink=rm.Drink(0.01, 0.05, downtime=1.0), anchor=self.base)
        self.assertEqual([[o.open for o in row] for row in played], [[o.open for o in row] for row in self.base])

    def test_the_rate_is_the_best_drink_the_level_can_use(self):
        drinks = ((25, 1344.0, 30.0), (45, 2934.0, 30.0), (55, 4200.0, 30.0))
        setup = tps.setup(char=dict(LEVEL=50, MANA=3000.0))
        self.assertAlmostEqual(rm.Drink(0.2, drinks=drinks).rate(setup), 2934.0 / 30.0)
        self.assertAlmostEqual(rm.Drink(0.2, drinks=drinks).rate(tps.setup(char=dict(LEVEL=20, MANA=900.0))),
                               rm.DRINK * 900.0)


class EffectTest(unittest.TestCase):
    def test_the_whole_run_effect_counts_later_pulls_and_their_openings(self):
        cases = [case("2026-12-18T19:40:00", 600.0, CASTS), case("2026-12-18T19:40:20", 330.0, CASTS),
                 case("2026-12-18T19:40:40", 330.0, CASTS)]
        c = chain(cases)
        base = c.play()
        edited = sorted(CASTS + [(2.5, ps.GROUND, None)])
        played = c.play(casts={0: edited}, base=base, anchor=base)
        out = rm.effect(played, base, cases, {0})
        self.assertGreaterEqual(out["later"], 1)
        self.assertEqual(out["pulls"], out["later"] + 1)
        self.assertGreater(out["effect"]["skipped"], 0)           # later pulls lose casts the mana can't pay for
        self.assertGreater(out["drink_s"], 0)
        unchanged = rm.effect(base, base, cases, {0})
        self.assertEqual((unchanged["pulls"], unchanged["effect"]["threat"]), (0, 0.0))

    def test_lowest_health_sums_the_later_pulls_at_the_scale_of_its_own(self):
        """The whole run's lowest-health change is the summed change over the touched pulls divided by the pulls the
        change was made in, so later pulls add to it rather than dilute it (review of PR 460)."""
        cases = [case("2026-12-18T19:40:00", 600.0, CASTS), case("2026-12-18T19:40:20", 330.0, CASTS)]
        cases = [Case(**{**c.__dict__, "encounter": ps.Encounter(mobs=tps.mobs(1), max_seconds=12),
                         "start": ps.Start(mana=c.start.mana, seal=None, health=c.setup.char["HP"] * 0.8)})
                 for c in cases]
        c = chain(cases)
        base = c.play()
        played = c.play(casts={0: sorted(CASTS + [(2.5, ps.GROUND, None)])}, base=base, anchor=base)
        out = rm.effect(played, base, cases, {0})
        sums = [sum(r[i].measures["lowest"] - b[i].measures["lowest"] for i in range(2)) for r, b in zip(played, base)]
        self.assertAlmostEqual(out["effect"]["lowest"], sum(sums) / len(sums), places=4)

    def test_an_own_pull_the_change_leaves_alone_still_counts_in_the_divisor(self):
        """The pull-level figure averages over all the pattern's pulls; the run figure divides by the same count."""
        cases = [case("2026-12-18T19:40:00", 600.0, CASTS), case("2026-12-18T19:40:20", 330.0, CASTS),
                 case("2026-12-18T21:00:00", 600.0, CASTS)]          # after a break: nothing carries into it
        cases = [Case(**{**c.__dict__, "encounter": ps.Encounter(mobs=tps.mobs(1), max_seconds=12),
                         "start": ps.Start(mana=c.start.mana, seal=None, health=c.setup.char["HP"] * 0.8)})
                 for c in cases]
        c = chain(cases)
        base = c.play()
        played = c.play(casts={0: sorted(CASTS + [(2.5, ps.GROUND, None)])}, base=base, anchor=base)
        one = rm.effect(played, base, cases, {0})["effect"]["lowest"]
        two = rm.effect(played, base, cases, {0, 2})["effect"]["lowest"]
        self.assertAlmostEqual(two, one / 2, places=4)

    def test_the_outside_fit_skips_gaps_into_a_new_run(self):
        """A gap into a run's first pull is not one the carry crosses, so it doesn't feed the fitted outside gains."""
        a = case("2026-12-18T19:40:00", 300.0, [])
        b = case("2026-12-18T19:40:20", 900.0, [])          # another dungeon 8 s after the first pull ended
        b.zone = "Zul'Farrak"
        links = [link(a, mana_end=300.0), link(b)]
        self.assertGreater(cr.fit_outside(links, cr.gap_check(links))[0], 0.0)
        self.assertEqual(rm.Chain([a, b], links).outside, (0.0, 0.0))

    def test_a_drink_carries_forward_to_the_next_opening(self):
        """Drinking the first short opening up to the reserve leaves that mana for the next pull, so a second opening
        at the same shortfall needs no more drinking (Codex review of PR 460: the sum of opening shortfalls counted
        one deficit twice)."""
        cases = [case("2026-12-18T19:40:00", 900.0, []), case("2026-12-18T19:40:13", 200.0, []),
                 case("2026-12-18T19:40:26", 200.0, [])]
        top = cases[0].setup.char["MANA"]
        row = [rm.Opened(open=o, wait=0.0, measures={}, carry=None) for o in (900.0, 200.0, 200.0)]
        need = (rm.RESERVE * top - 200.0) / (rm.DRINK * top)
        self.assertAlmostEqual(rm._drink_need(row, cases, first={0}), need)
        cases.append(case("2026-12-18T19:40:39", 200.0, []))
        row.append(rm.Opened(open=200.0, wait=0.0, measures={}, carry=None))
        # a run that starts at pull 2 opens as recorded without a drink, and nothing carries past it into pull 3
        self.assertAlmostEqual(rm._drink_need(row, cases, first={0, 2}), 2 * need)

    def test_survival_stays_unavailable_without_a_modeled_healer(self):
        """A run whose pulls carry no survival measure reports None, not a cost of zero (Codex review of PR 460)."""
        cases = [case("2026-12-18T19:40:00", 600.0, CASTS)]
        m = dict(taken=0.0, threat=0.0, dealt=0.0, skipped=0, delayed=0, survival=None, died=False, seconds=12.0,
                 lowest=None)
        row = [rm.Opened(open=600.0, wait=0.0, measures=m, carry=None)]
        self.assertIsNone(rm.totals([row], cases)[0]["survival"])
        self.assertEqual(rm.paired(rm.totals([row], cases), rm.totals([row], cases), "survival"), (None, None))

    def test_paired_noise_and_missing_measures(self):
        a = [dict(x=1.0), dict(x=3.0)]
        b = [dict(x=0.0), dict(x=0.0)]
        mean, se = rm.paired(a, b, "x")
        self.assertEqual(mean, 2.0)
        self.assertAlmostEqual(se, 2 * math.sqrt(2.0) / math.sqrt(2))
        self.assertEqual(rm.paired([dict(x=None)], [dict(x=1.0)], "x"), (None, None))


if __name__ == "__main__":
    unittest.main()
