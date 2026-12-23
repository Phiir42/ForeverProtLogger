"""Where a choice changes between the tested settings and how sure that point is (research/flip_points.py), on made-up
trials whose answer is known."""
import math
import random
from statistics import NormalDist
import unittest

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from pipeline import live_encounters as le
from pipeline import rotation_cumulative as history
from research import flip_points as fp

STEPS = (.4, .7, 1., 1.5, 2.5)
TODAY = STEPS.index(1.)
# aura_pick keeps the second row when the first costs more than TAKEN_TOLERANCE of the second's cost past it.
BOUNDARY = 1 - 1 / (1 + history.TAKEN_TOLERANCE)
# Standard normal errors at even steps of probability, one per draw, and those at the ends of the interval.
NEAR = .002     # how close the halving search comes to a value between 15 and 25
NORMAL = [NormalDist().inv_cdf((i + .5) / fp.DRAWS) for i in range(fp.DRAWS)]
LOW, HIGH = NORMAL[round(fp.OUTSIDE * fp.DRAWS)], NORMAL[-1 - round(fp.OUTSIDE * fp.DRAWS)]


def errors(se, what):
    """One error of size `se` per draw, in an order of its own."""
    drawn = [se * x for x in NORMAL]
    random.Random(what).shuffle(drawn)
    return tuple(drawn)


def row(survival=1., value=400., dps=150., **kw):
    return dict(dict(survival=survival, value=value, dps=dps, effect_se=0., taken=100., lowest=.7, lowest_se=.01), **kw)


def rows(*made, cost_se=.002, value_se=1., dps_se=1., rule=le.aura_pick):
    """Measured rows whose first option has no error, so that every other one's own error is the paired one."""
    def paired(se):
        return tuple(tuple(0. if i == j else se for j in range(len(made))) for i in range(len(made)))

    def drawn(se, what):
        return tuple(errors(se if i else 0., (what, i).__repr__()) for i in range(len(made)))
    return fp.Rows(rule, tuple(made), paired(cost_se), paired(value_se), drawn(cost_se, "cost"),
                   drawn(value_se, "value"), drawn(dps_se, "dps"), runs=4)


def two(lead, threat=0., damage=0., effect_se=0., **kw):
    """Retribution, then Devotion with `lead` less survival cost and `threat` and `damage` more, as shares."""
    return rows(row(), row(1 - lead, 400 * (1 + threat), 150 * (1 + damage), effect_se=effect_se), **kw)


def settings(result, steps=STEPS):
    return [fp.Setting(x, 10 * x, result(x)) for x in steps]


class Leads(unittest.TestCase):
    def test_a_flip_known_in_closed_form(self):
        """Devotion's lead falls by 4 points per unit, so it crosses the tie boundary at 1 + (6% - boundary) / 4%."""
        found, = fp.flips(settings(lambda x: two(.06 - .04 * (x - 1))), TODAY)
        at = 1 + (.06 - BOUNDARY) / .04
        self.assertAlmostEqual(found.value, 10 * at, delta=NEAR)
        self.assertAlmostEqual(found.low, 10 * (at + LOW * .002 / .04), delta=NEAR)
        self.assertAlmostEqual(found.high, 10 * (at + HIGH * .002 / .04), delta=NEAR)
        self.assertEqual((found.up, found.to, found.why, found.share), (True, 0, fp.TIE, 1.))

    def test_the_boundary_is_two_errors_where_those_exceed_the_tolerance(self):
        """safe_rows ties rows within two standard errors, here 6%, so the lead has to pass that instead."""
        made = settings(lambda x: two(.11 - .05 * (x - 1), cost_se=.03))
        found, = fp.flips(made, TODAY)
        self.assertAlmostEqual(found.value, 20., delta=NEAR)
        self.assertAlmostEqual(found.low, 10 * (1 + (.11 + LOW * .03 - 2 * .03) / .05), delta=NEAR)
        self.assertLess(found.low, 10.)         # past today's value, where 11% is within its error of 6%
        self.assertEqual(found.high, math.inf)  # and some draws keep Devotion past the tested range
        self.assertLess(found.share, 1.)
        self.assertLess(made[TODAY].result.sure(), 1 - fp.OUTSIDE)      # said of today, not of a change below it

    def test_no_flip_in_the_tested_range(self):
        made = settings(lambda x: two(.06))
        self.assertEqual(fp.flips(made, TODAY), [])
        self.assertEqual([s.result.sure() for s in made], [1.] * 5)

    def test_a_change_that_only_the_error_allows_is_no_flip(self):
        found, = fp.flips(settings(lambda x: two(.06 - .026 * (x - 1))), TODAY)
        self.assertIsNone(found.value)
        self.assertIsNone(found.to)
        self.assertEqual(found.high, math.inf)
        self.assertAlmostEqual(found.low, 10 * (1 + (.06 + LOW * .002 - BOUNDARY) / .026), delta=NEAR)

    def test_a_tie_stays_a_tie(self):
        """Equal options: the first one wins by its place in the rule at every setting, which is no lead."""
        made = settings(lambda x: two(0.))
        self.assertEqual(fp.flips(made, TODAY), [])
        for s in made:
            self.assertEqual(s.result.pick(), 0)
            self.assertEqual(s.result.reasons(), [None, fp.TIE])

    def test_changes_on_both_sides_of_today(self):
        """A lead that peaks today and falls off either way."""
        low, high = fp.flips(settings(lambda x: two(.06 - .08 * abs(x - 1))), TODAY)
        self.assertEqual((low.up, high.up), (False, True))
        self.assertAlmostEqual(low.value, 10 * (1 - (.06 - BOUNDARY) / .08), delta=NEAR)
        self.assertAlmostEqual(high.value, 10 * (1 + (.06 - BOUNDARY) / .08), delta=NEAR)
        for f in (low, high):
            self.assertLess(f.low, f.value)
            self.assertLess(f.value, f.high)

    def test_a_choice_that_changes_back_gives_both_changes(self):
        """Retribution wins between two values, and the settings on either side of them keep Devotion."""
        lead = {.4: .06, .7: .06, 1.: .06, 1.5: 0., 2.5: .06}
        made = settings(lambda x: two(lead[x]))
        first, second = fp.flips(made, TODAY)
        self.assertEqual([(f.up, f.to, f.why) for f in (first, second)],
                         [(True, 0, fp.TIE), (True, 1, fp.SURVIVAL)])
        self.assertAlmostEqual(first.value, 10 * (1 + .5 * (.06 - BOUNDARY) / .06), delta=NEAR)
        self.assertAlmostEqual(second.value, 10 * (1.5 + BOUNDARY / .06), delta=NEAR)
        self.assertAlmostEqual(second.low, 10 * (1.5 + (BOUNDARY - HIGH * .002) / .06), delta=NEAR)
        self.assertAlmostEqual(second.high, 10 * (1.5 + (BOUNDARY - LOW * .002) / .06), delta=NEAR)
        self.assertEqual(len(fp.next_steps(made)), 2)

    def test_a_change_that_hardly_any_redraw_repeats_has_no_interval(self):
        """The installed order is 7.98% behind at one value, just within the 8%, and 12% behind elsewhere."""
        gap = {.4: .12, .7: .12, 1.: .12, 1.5: .0798, 2.5: .12}
        made = settings(lambda x: rows(row(1 + gap[x]), row(1., dps=180.), cost_se=.0398, rule=le.select))
        for f in fp.flips(made, TODAY):
            self.assertLess(f.share, .05)
            self.assertEqual(f.low, f.high)
            self.assertTrue(math.isinf(f.low))

    def test_threat_decides_between_options_tied_on_survival(self):
        """Devotion becomes the pick where its net threat passes Retribution's by the 8% tolerance."""
        found, = fp.flips(settings(lambda x: two(0., threat=.1 * (x - 1))), TODAY)
        at = 1 + (1 / (1 - le.TOLERANCE) - 1) / .1
        self.assertAlmostEqual(found.value, 10 * at, delta=NEAR)
        self.assertAlmostEqual(found.low, 10 * (at + LOW / 400 / .1), delta=NEAR)
        self.assertEqual((found.to, found.why), (1, fp.THREAT))

    def test_damage_decides_last(self):
        found, = fp.flips(settings(lambda x: two(0., damage=.1 * (x - 1))), TODAY)
        at = 1 + (1 / (1 - le.TOLERANCE) - 1) / .1
        self.assertEqual((found.to, found.why), (1, fp.DAMAGE))
        self.assertAlmostEqual(found.value, 10 * at, delta=NEAR)
        self.assertAlmostEqual(found.low, 10 * (at + LOW / 150 / .1), delta=NEAR)
        self.assertAlmostEqual(found.high, 10 * (at + HIGH / 150 / .1), delta=NEAR)

    def test_the_error_of_an_auras_effects_on_the_group_widens_the_flip(self):
        def width(effect_se):
            found, = fp.flips(settings(lambda x: two(.06 - .04 * (x - 1), effect_se=effect_se)), TODAY)
            self.assertAlmostEqual(found.value, 10 * (1 + (.06 - BOUNDARY) / .04), delta=NEAR)
            return found.high - found.low
        # The effects' errors are drawn at random, 200 of them, so their spread is known to about 15%.
        self.assertAlmostEqual(width(.005) / width(0.), math.hypot(.002, .005) / .002, delta=.45)

    def test_the_lead_a_reader_sees(self):
        lead = two(.05, threat=-.07, damage=-.06, effect_se=.004).leads(1)[0]
        self.assertAlmostEqual(lead["survival"], .05)
        self.assertAlmostEqual(lead["survival_se"], .002)
        self.assertAlmostEqual(lead["effect_se"], .004)
        self.assertAlmostEqual(lead["threat"], -.07)
        self.assertAlmostEqual(lead["threat_se"], 1 / 400)
        self.assertAlmostEqual(lead["damage"], -.06)
        self.assertIsNone(two(.05).leads(1)[1])
        self.assertAlmostEqual(two(.05).leads(0)[1]["survival"], 1 - 1 / .95)

    def test_without_a_healer_the_lead_is_lowest_health_and_damage_taken(self):
        made = fp.Rows(le.aura_pick, (row(None, lowest=.40), row(None, lowest=.45, taken=90.)),
                       ((0., 0.), (0., 0.)), ((0., 1.), (1., 0.)))
        self.assertEqual(made.pick(), 1)
        self.assertEqual(made.reasons(), [fp.SURVIVAL, None])
        self.assertIsNone(made.sure())
        lead = made.leads(1)[0]
        self.assertAlmostEqual(lead["lowest"], .05)
        self.assertAlmostEqual(lead["lowest_se"], math.hypot(.01, .01))
        self.assertAlmostEqual(lead["taken"], .1)
        self.assertNotIn("survival", lead)


class Orders(unittest.TestCase):
    """select() keeps the installed order, which comes first, on every tie."""

    def test_a_rival_has_to_win_by_more_than_the_tolerance(self):
        def made(x):
            return rows(row(), row(1 - .02 * (x - 1), value=400 + 100 * (x - 1)), row(1.1), rule=le.select)
        found, = fp.flips(settings(made), TODAY)
        self.assertEqual((found.to, found.why), (1, fp.THREAT))
        self.assertAlmostEqual(found.value, 10 * (1 + 4 * (1 / (1 - le.TOLERANCE) - 1)), delta=NEAR)
        self.assertEqual(made(1.).reasons(), [None, fp.TIE, fp.SURVIVAL])

    def test_an_installed_order_behind_on_survival_alone_stays(self):
        """survival_only_reversal: 5% more cost with the same threat is inside the measured replay error of 8%."""
        made = rows(row(1.05), row(1.), rule=le.select)
        self.assertEqual(made.pick(), 0)
        self.assertEqual(made.reasons(), [None, fp.HELD])

    def test_the_rival_that_gets_there_first_is_named(self):
        def made(x):
            return rows(row(), row(value=400 - 60 * (x - 1)), row(value=400 + 90 * (x - 1)), rule=le.select)
        up = next(f for f in fp.flips(settings(made), TODAY) if f.up)
        self.assertEqual(up.to, 2)


def check(gain, cost=0., weight=2., noise=(-1., 1.) * 4):
    """A prepull_check whose eight blocks lie around a mean gain and cost."""
    made = row(value=20., seconds=30., threat=25.)
    return dict(gains=[gain + n for n in noise], costs=[cost + .001 * n for n in noise], weight=weight, pulls=9,
                runs=32, fury=made, crusader=made)


class Seals(unittest.TestCase):
    SE = math.sqrt(8 / 7 / 8)       # of the blocks' mean

    def test_crusader_needs_a_gain_past_two_errors(self):
        found, = fp.flips(settings(lambda x: fp.Checks((check(6 - 4 * (x - 1), cost=-.01),))), TODAY)
        at = 1 + (6 - 2 * self.SE) / 4
        self.assertEqual((found.to, found.why), (0, fp.TIE))
        self.assertAlmostEqual(found.value, 10 * at, delta=NEAR)
        # DRAWS draws give the ends of the interval to a fifth of a standard error; three of those here.
        self.assertAlmostEqual(found.low, 10 * (at - 1.96 * self.SE / 4), delta=10 * .6 * self.SE / 4)
        self.assertAlmostEqual(min(25., found.high), min(25., 10 * (at + 1.96 * self.SE / 4)),
                               delta=10 * .6 * self.SE / 4)

    def test_bands_are_pooled_by_weight(self):
        """The bands' gains are 4 with a weight of 1 and -2 with a weight of 3."""
        both = fp.Checks((check(4., weight=1.), check(-2., weight=3.)))
        self.assertEqual(both.pick(), 0)
        self.assertEqual(both.reasons(), [None, fp.TIE])
        self.assertEqual(fp.Checks((check(4., weight=3.), check(-2., weight=1.))).pick(), 1)

    def test_a_seal_that_costs_survival_loses_on_it(self):
        made = fp.Checks((check(6., cost=.01),))
        self.assertEqual(made.pick(), 0)
        self.assertEqual(made.reasons(), [None, fp.SURVIVAL])
        self.assertEqual(fp.Checks((check(-6.),)).reasons(), [None, fp.THREAT])
        self.assertEqual(fp.Checks((check(6., cost=-.01),)).reasons(), [fp.THREAT, None])

    def test_the_gain_is_a_share_of_the_pulls_net_threat(self):
        lead = fp.Checks((check(6., cost=-.01),)).leads(1)[0]
        self.assertAlmostEqual(lead["threat"], 6 / 600)
        self.assertAlmostEqual(lead["threat_se"], self.SE / 600)
        self.assertAlmostEqual(lead["survival"], .01)
        other = fp.Checks((check(6., cost=-.01),)).leads(0)[1]
        self.assertAlmostEqual(other["threat"], -6 / 606)

    def test_a_seal_shows_its_lead_in_damage(self):
        made = check(6.)
        made = dict(made, fury=dict(made["fury"], dps=100.), crusader=dict(made["crusader"], dps=104.))
        self.assertAlmostEqual(fp.Checks((made,)).leads(1)[0]["damage"], .04)
        self.assertAlmostEqual(fp.Checks((made,)).leads(0)[1]["damage"], -4 / 104)

    def test_without_a_healer_the_seals_cost_is_damage_taken(self):
        made = check(6., cost=-20.)
        for seal in ("fury", "crusader"):
            made[seal] = dict(made[seal], survival=None, taken=1000.)
        lead = fp.Checks((made,)).leads(1)[0]
        self.assertAlmostEqual(lead["taken"], .02)
        self.assertAlmostEqual(lead["taken_se"], .001 * self.SE / 1000)
        self.assertNotIn("survival", lead)


class Search(unittest.TestCase):
    def test_the_next_trial_goes_where_the_choice_seems_to_change(self):
        made = settings(lambda x: two(.06 - .04 * (x - 1)))
        x, = fp.next_steps(made)
        self.assertAlmostEqual(x, 1 + (.06 - BOUNDARY) / .04, delta=NEAR / 10)

    def test_a_crossing_beside_a_tested_setting_moves_inward(self):
        made = settings(lambda x: two(.06 - .02695 * (x - 1)))
        self.assertGreater(fp.flips(made, TODAY)[0].value, 24.9)
        self.assertAlmostEqual(fp.next_steps(made)[0], 1.5 + fp.INSIDE[1])

    def test_nothing_to_add_without_a_flip(self):
        self.assertEqual(fp.next_steps(settings(lambda x: two(.06))), [])
        self.assertEqual(fp.next_steps(settings(lambda x: two(.06 - .026 * (x - 1)))), [])

    def test_the_interval_holds_the_true_flip_as_often_as_it_says(self):
        """Noisy trials of a lead that crosses the boundary at 2. Each setting's error is shared by a common part, as
        between paired settings, and a part of its own."""
        held = found = 0
        for seed in range(80):
            rng = random.Random(seed)
            shared = rng.gauss(0, 1)

            def made(x):
                own = .8 * shared + .6 * rng.gauss(0, 1)
                return two(BOUNDARY + .04 * (2 - x) + .002 * own)
            flip = next((f for f in fp.flips(settings(made), TODAY) if f.up and f.value is not None), None)
            if flip is None:
                continue
            found += 1
            held += flip.low <= 20 <= flip.high
        self.assertGreater(found, 76)
        self.assertGreater(held / found, .92)


class Draws(unittest.TestCase):
    def test_reweighted_runs_spread_as_the_paired_errors(self):
        """Two options on the same 30 pulls and 8 runs share most of their rolls: the difference of their draws has the
        paired standard error, far below the two errors added."""
        rng = random.Random(4)
        first = [[rng.gauss(1, .3) for _ in range(8)] for _ in range(30)]
        second = [[x - .02 + rng.gauss(0, .03) for x in runs] for runs in first]
        a, b = fp.deviations([first, second])
        spread = math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)) / fp.DRAWS)
        paired = math.sqrt(sum(8 * _variance([x - y for x, y in zip(p, q)]) for p, q in zip(first, second)))
        self.assertAlmostEqual(spread / paired, 1, delta=.15)
        alone = math.sqrt(sum(x * x for x in a) / fp.DRAWS)
        self.assertGreater(alone, 5 * spread)

    def test_more_runs_keep_the_draws_of_the_earlier_ones(self):
        """A setting with more trials reweights its first runs as the others do, so that settings stay paired."""
        runs = [[1., 2., 0., 1.], [3., 1., 2., 2.]]
        longer = [r + [sum(r) / 4] * 4 for r in runs]          # further runs at the mean carry no weight
        a, = fp.deviations([runs])
        b, = fp.deviations([longer])
        ratio = b[0] / a[0]
        for x, y in zip(a, b):
            self.assertAlmostEqual(y, x * ratio)

    def test_other_pulls_get_weights_of_their_own(self):
        """The errors of two bands add up as independent ones. With the same weights they would add up in full."""
        rng = random.Random(9)
        runs = [[rng.gauss(1, .3) for _ in range(8)] for _ in range(30)]
        first, again, other = (fp.deviations([runs], group)[0] for group in ("a", "a", "b"))
        self.assertEqual(first, again)
        together, alone = (math.sqrt(sum(x * x for x in v)) for v in ([x + y for x, y in zip(first, other)], first))
        self.assertAlmostEqual(together / alone, math.sqrt(2), delta=.25)

    def test_the_interval_leaves_out_the_same_share_at_each_end(self):
        values = list(range(fp.DRAWS))
        random.Random(2).shuffle(values)
        low, high = fp.interval(values)
        self.assertEqual((low, high), (5, fp.DRAWS - 6))
        self.assertEqual(sum(low <= v <= high for v in values), .95 * fp.DRAWS)


def _variance(values):
    mean = sum(values) / len(values)
    return sum((v - mean) ** 2 for v in values) / (len(values) - 1)


class Blend(unittest.TestCase):
    def test_only_numbers_move(self):
        a = dict(survival=1., priority=("x",), reserve=True, none=None, costs=[0., 2.])
        b = dict(survival=2., priority=("x",), reserve=True, none=None, costs=[1., 4.])
        self.assertEqual(fp.blend(a, b, .5),
                         dict(survival=1.5, priority=("x",), reserve=True, none=None, costs=[.5, 3.]))
        self.assertEqual(ps.FURY, fp.Checks.options[0])


if __name__ == "__main__":
    unittest.main()
