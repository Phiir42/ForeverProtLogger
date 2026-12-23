"""What a use is worth, the learned limits and the plan in hindsight (research/cooldown_learning.py)."""
import itertools
import math
import random
import unittest
from dataclasses import replace

import numpy as np

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline.pull_bands import LEVEL_SCALE
from test_cooldown_spends import ORDERS, SPENDS, pull, visit
from research import cooldown_learning as cl, cooldown_spends as cs

ps = cs.ps
LONG = replace(SPENDS[ps.BULWARK], cooldown=100.0)
NEVER = len(cs.SHARES)
CUE = cs.SHARES.index(0.7)


def table(pulls, spend=LONG, trials=1):
    """A Table from {(band, level number): (second, survival, threat, damage)} per pull, 60 seconds apart, the same in
    every trial. A pull given as (True, {...}) has a boss."""
    pulls = [p if isinstance(p, tuple) else (False, p) for p in pulls]
    shape = trials, len(pulls), len(cs.bands(spend.signal, "attackers")), len(spend.levels)
    times, gains = np.full(shape, cl.NEVER, np.int32), np.zeros((*shape, 3), np.float32)
    for i, (_, moments) in enumerate(pulls):
        for (band, j), (second, *gain) in moments.items():
            times[:, i, band, j] = round(second * 1e6)
            gains[:, i, band, j] = (*gain, 0.0, 0.0)[:3]
    return cl.Table(spend, times, gains, np.array([60_000_000 * i for i in range(len(pulls))]),
                    np.array([boss for boss, _ in pulls]))


def moment(band, second, *gain, down_to=NEVER):
    """The same moment for every limit from the first down to one number: health fell past all of them at once."""
    return {(band, j): (second, *gain) for j in range(down_to)}


def legal(steps, cooldown, stock):
    """Every set of steps a cooldown apart with at most `stock` of them."""
    for n in range(len(steps) + 1 if stock is None else min(stock, len(steps)) + 1):
        for chosen in itertools.combinations(steps, n):
            if all(b[0] - a[0] >= cooldown for a, b in zip(chosen, chosen[1:])):
                yield chosen


class Plans(unittest.TestCase):
    def test_best_uses_is_the_best_of_every_legal_plan(self):
        rng = random.Random(5)
        for _ in range(300):
            steps = sorted((rng.randrange(40), rng.choice((-1.0, 0.0, 1.0, 2.0, 3.5, 7.0)), k) for k in range(8))
            cooldown, stock = rng.choice((1, 5, 10, 25, 100)), rng.choice((None, 0, 1, 2, 3))
            got = cl.best_uses(steps, cooldown, stock)
            self.assertIn(tuple(got), set(legal(steps, cooldown, stock)))
            self.assertEqual(sum(s[1] for s in got),
                             max(sum(s[1] for s in plan) for plan in legal(steps, cooldown, stock)))

    def test_a_use_exactly_at_the_end_of_the_recharge_is_legal(self):
        self.assertEqual(len(cl.best_uses([(200_000, 1.0), (10_200_000, 2.0)], 10_000_000)), 2)
        self.assertEqual(len(cl.best_uses([(200_001, 1.0), (10_200_000, 2.0)], 10_000_000)), 1)
        self.assertEqual(cl.best_uses([], 10), [])

    def test_the_plan_of_a_made_up_visit_is_the_best_there_is(self):
        """Every legal plan is played through the whole visit. The one made from the table costs the least."""
        spends = {ps.BULWARK: replace(SPENDS[ps.BULWARK], cooldown=100.0)}
        # The second pull is the dangerous one. Spending on the first leaves nothing for it.
        v = cs.with_cooldowns(visit(*(pull(at, swing=swing, seconds=12.0, spread=0.0) for at, swing in
                                      ((0.0, 350.0), (60.0, 1100.0), (180.0, 500.0), (330.0, 150.0)))), spends)
        made = cl.build(v, ORDERS, (), spends, ps.BULWARK, 3)
        for k in range(3):
            moments = sorted({(int(made.at[i]) + int(made.times[k, i, b, j]), i, int(made.times[k, i, b, j]) / 1e6)
                              for i, b, j in np.argwhere(made.times[k] < cl.NEVER)})
            costs = {}
            for plan in legal(moments, 100_000_000, None):
                rule = cs.Planned(ps.BULWARK, tuple((i, t) for _, i, t in plan))
                played = cs.play(v, ORDERS, [rule], spends, k)
                self.assertEqual(sum(len(o.uses) for o in played), len(plan))
                costs[tuple(i for _, i, _ in plan), tuple(t for *_, t in plan)] = sum(o.cost for o in played)
            chosen, added = cl.hindsight(made, k)
            got = sum(o.cost for o in cs.play(v, ORDERS, [chosen], spends, k))
            self.assertAlmostEqual(added, sum(float(made.gains[k, i, b, j, 0]) for i, t in chosen.uses for b, j in
                                              [np.argwhere(made.times[k, i] == round(t * 1e6))[0]]))
            self.assertAlmostEqual(got, min(costs.values()), places=5)
            pulls = {i for i, _ in chosen.uses}
            self.assertIn(1, pulls)
            self.assertNotIn(0, pulls)
            self.assertLess(got, costs[(), ()])


class Tables(unittest.TestCase):
    def test_a_gain_is_the_difference_a_use_there_makes_to_its_pull(self):
        spends = {ps.BULWARK: SPENDS[ps.BULWARK]}
        v = visit(pull(0.0, swing=700.0, seconds=12.0), pull(400.0, swing=700.0, n=1, seconds=12.0))
        made = cl.build(v, ORDERS, (), spends, ps.BULWARK, 2, seed=9)
        for k in range(2):
            never = cs.play(v, ORDERS, (), spends, k, seed=9)
            for limit, j in ((2.0, 0), (0.7, CUE)):
                rule = cs.Rule(ps.BULWARK, (None, limit, None))
                spent = cs.play(v, ORDERS, [rule], spends, k, seed=9)
                second, gain = made.times[k, 0, 1, j], made.gains[k, 0, 1, j]
                self.assertEqual(second, round(spent[0].uses[0][0] * 1e6))
                np.testing.assert_allclose(gain, (never[0].cost - spent[0].cost, spent[0].threat - never[0].threat,
                                                  spent[0].dealt - never[0].dealt), rtol=1e-4, atol=1e-3)
        # One attacker falls in the first band only, three in the second only.
        self.assertTrue((made.times[:, 0, 1, 0] < cl.NEVER).all() and (made.times[:, 1, 0, 0] < cl.NEVER).all())
        self.assertTrue((made.times[:, 0, [0, 2]] == cl.NEVER).all() and (made.times[:, 1, 1:] == cl.NEVER).all())

    def test_a_use_that_keeps_another_cooldown_for_a_later_pull_is_worth_that_too(self):
        # Without Divine Shield, Bulwark goes out in the first pull and is missing in the second, harder one. With it,
        # Forbearance holds Bulwark back.
        v = visit(pull(0.0, swing=700.0, seconds=12.0), pull(45.0, swing=900.0, seconds=20.0))
        spends = {n: SPENDS[n] for n in (ps.BULWARK, ps.DIVINE_SHIELD)}
        cue = [cs.ladder()[ps.BULWARK]]
        made = cl.build(v, ORDERS, cue, spends, ps.DIVINE_SHIELD, 3)
        for k in range(3):
            plan = cs.Planned(ps.DIVINE_SHIELD, ((0, made.times[k, 0, 1, 0] / 1e6),))
            plain, used = (cs.play(v, ORDERS, rules, spends, k) for rules in (cue, [*cue, plan]))
            self.assertEqual([[u[1] for u in o.uses] for o in plain], [[ps.BULWARK], []])
            self.assertEqual([[u[1] for u in o.uses] for o in used], [[ps.DIVINE_SHIELD], [ps.BULWARK]])
            saved = [a.cost - b.cost for a, b in zip(plain, used)]
            self.assertAlmostEqual(made.gains[k, 0, 1, 0, 0], sum(saved), places=5)
            self.assertGreater(saved[1], 0.1)

    def worth_in_play(self, v, name, others, made, k):
        """What the first use noted in pull 0 changes over the whole visit, by playing it through with and without."""
        plan = cs.Planned(name, ((0, made.times[k, 0, 1, 0] / 1e6),))
        spends = {n: SPENDS[n] for n in {r.name for r in others} | {name}}
        plain, used = (cs.play(v, ORDERS, rules, spends, k) for rules in (others, [*others, plan]))
        return ([a.cost - b.cost for a, b in zip(plain, used)], [b.threat - a.threat for a, b in zip(plain, used)],
                [[[u[1] for u in o.uses] for o in played] for played in (plain, used)])

    def test_a_use_is_charged_for_the_spell_that_its_forbearance_blocks_in_a_later_pull(self):
        # Templar's Bulwark is ready in the second pull either way. Only Forbearance from the first pull stops it.
        v = visit(pull(0.0, swing=60.0, seconds=12.0), pull(14.0, swing=900.0, seconds=20.0))
        cue = [cs.ladder()[ps.BULWARK]]
        made = cl.build(v, ORDERS, cue, {n: SPENDS[n] for n in (ps.BULWARK, ps.DIVINE_SHIELD)}, ps.DIVINE_SHIELD, 3)
        for k in range(3):
            saved, threat, uses = self.worth_in_play(v, ps.DIVINE_SHIELD, cue, made, k)
            self.assertEqual(uses, [[[], [ps.BULWARK]], [[ps.DIVINE_SHIELD], []]])
            self.assertLess(saved[1], -0.1)
            np.testing.assert_allclose(made.gains[k, 0, 1, 0, :2], (sum(saved), sum(threat)), rtol=1e-4, atol=1e-3)

    def test_a_potion_is_charged_for_the_later_one_that_its_cooldown_blocks(self):
        # The habit drinks a mana potion in the second pull, inside the two minutes that the potions share.
        v = visit(pull(0.0, swing=500.0, seconds=12.0, mana=300.0), pull(40.0, swing=500.0, seconds=30.0),
                  pull(200.0, swing=500.0, seconds=12.0))
        habit = [cs.Planned(cs.MANA_POTION, ((1, 2.0),))]
        made = cl.build(v, ORDERS, habit, {n: SPENDS[n] for n in (cs.HEALING_POTION, cs.MANA_POTION)}, cs.HEALING_POTION, 2)
        for k in range(2):
            saved, threat, uses = self.worth_in_play(v, cs.HEALING_POTION, habit, made, k)
            self.assertEqual(uses, [[[], [cs.MANA_POTION], []], [[cs.HEALING_POTION], [], []]])
            self.assertLess(threat[1], -100.0)
            # The third pull starts with other mana, which the table leaves out (cooldown_learning's docstring).
            np.testing.assert_allclose(made.gains[k, 0, 1, 0, :2], (sum(saved[:2]), sum(threat[:2])), rtol=1e-4, atol=1e-3)

    def test_a_use_that_cannot_go_out_is_no_moment(self):
        blocked = pull(0.0, swing=700.0, seconds=12.0)
        blocked = replace(blocked, start=replace(blocked.start, forbearance_left=30.0))
        made = cl.build(visit(blocked), ORDERS, (), {ps.BULWARK: SPENDS[ps.BULWARK]}, ps.BULWARK, 1)
        self.assertTrue((made.times == cl.NEVER).all())

    def test_the_other_cooldowns_keep_their_rules(self):
        spends = {n: SPENDS[n] for n in (ps.BULWARK, cs.HEALING_POTION)}
        v = visit(pull(0.0, swing=900.0, seconds=20.0))
        alone = cl.build(v, ORDERS, (), spends, cs.HEALING_POTION, 1)
        beside = cl.build(v, ORDERS, [cs.Rule(ps.BULWARK, (2.0,) * 3)], spends, cs.HEALING_POTION, 1)
        self.assertGreater(beside.times[0, 0, 1, 1], alone.times[0, 0, 1, 1] + 2e6)


class Earning(unittest.TestCase):
    rows = cl.candidates(LONG, "attackers")

    def row(self, *levels):
        return int(np.flatnonzero((self.rows == levels).all(axis=1))[0])

    def test_every_combination_of_limits_is_a_candidate(self):
        self.assertEqual(self.rows.shape, ((len(cs.SHARES) + 1) ** 3, 3))
        for banding in ("attackers", "boss"):
            for spend in (LONG, SPENDS[cs.CLOUD]):
                rows = cl.candidates(spend, banding)
                for number in (0, 5, len(rows) - 1):
                    self.assertEqual(cl.row_of(spend, cl.limits_of(spend, rows[number]), banding), number)
        self.assertEqual(cl.limits_of(LONG, self.rows[self.row(0, CUE, NEVER)]), (2.0, 0.7, None))
        self.assertEqual(len(cl.candidates(SPENDS[cs.CLOUD], "attackers")), len(cs.COUNTS) + 1)
        self.assertEqual(len(cl.candidates(SPENDS[cs.CLOUD], "boss")), (len(cs.COUNTS) + 1) ** 2)

    def test_a_use_blocks_the_ones_inside_its_recharge(self):
        # 60 seconds from pull to pull and a recharge of 100: a use blocks the next pull.
        made = table([{(0, 0): (1, 1.0)}, {(0, 0): (1, 5.0)}, {(0, 0): (1, 2.0)}, {(0, 0): (1, 3.0)}])
        earned, uses = cl.earn(made, self.rows, "attackers")
        self.assertEqual(earned[self.row(0, 0, 0), 0, 0], 1.0 + 2.0)
        self.assertEqual(uses[self.row(0, 0, 0), 0], 2)
        self.assertEqual(earned[self.row(NEVER, NEVER, NEVER), 0, 0], 0.0)
        # A recharge that ends exactly at a moment allows it.
        exact = replace(LONG, cooldown=120.0)
        self.assertEqual(cl.earn(table([{(0, 0): (1, 1.0)}, {}, {(0, 0): (1, 2.0)}], exact), self.rows, "attackers")
                         [0][self.row(0, 0, 0), 0, 0], 3.0)

    def test_a_cooldown_that_returns_during_a_pull_waits_for_the_next_moment_past_the_limit(self):
        # Used at 1 s, ready again at 101 s, which is 41 s into the second pull.
        late = {(1, 1): (5, 7.0), (1, 3): (45, 2.0), (1, 6): (50, 3.0)}
        earned, uses = cl.earn(table([{(1, 1): (1, 1.0)}, late]), self.rows, "attackers")
        for limit, gain, count in ((1, 1.0 + 2.0, 2), (0, 1.0 + 2.0, 2), (2, 2.0, 1), (6, 3.0, 1), (7, 0.0, 0)):
            row = self.row(NEVER, limit, NEVER)
            self.assertEqual((earned[row, 0, 0], uses[row, 0]), (gain, count))

    def test_a_long_pull_can_hold_two_uses(self):
        earned, uses = cl.earn(table([{(1, 1): (1, 1.0), (1, 2): (60, 9.0), (1, 4): (101, 2.0)}]), self.rows, "attackers")
        self.assertEqual((earned[self.row(0, 0, 0), 0, 0], uses[self.row(0, 0, 0), 0]), (3.0, 2))

    def test_a_stock_runs_out(self):
        spend = replace(LONG, cooldown=1.0, stock=2)
        earned, uses = cl.earn(table([{(0, 0): (1, 1.0)}] * 4, spend), self.rows, "attackers")
        self.assertEqual((earned[self.row(0, 0, 0), 0, 0], uses[self.row(0, 0, 0), 0]), (2.0, 2))

    def test_the_first_limit_to_be_passed_spends(self):
        made = table([{(1, 0): (2, 1.0), (1, 3): (6, 4.0), (2, 0): (4, 2.0)}])
        earned, _ = cl.earn(made, self.rows, "attackers")
        for levels, gain in (((0, 0, 0), 1.0), ((0, 3, 0), 2.0), ((0, 3, NEVER), 4.0), ((0, NEVER, NEVER), 0.0)):
            self.assertEqual(earned[self.row(*levels), 0, 0], gain)

    def test_boss_bands_take_the_first_moment_of_a_boss_pull(self):
        made = table([(True, {(1, 0): (2, 1.0), (0, 0): (5, 9.0)}), {}, {(1, 0): (2, 3.0)}, {}, {(2, 0): (2, 6.0)}])
        earned, _ = cl.earn(made, self.rows, "boss")
        for levels, gain in (((0, NEVER, NEVER), 1.0), ((NEVER, 0, NEVER), 3.0), ((NEVER, NEVER, 0), 6.0)):
            self.assertEqual(earned[self.row(*levels), 0, 0], gain)
        cloud = cl.Table(SPENDS[cs.CLOUD], np.array([[[[7] * 6]], [[[7] * 6]]], np.int32).transpose(1, 0, 2, 3),
                         np.ones((1, 2, 1, 6, 3), np.float32), np.array([0, 10 ** 10]), np.array([True, False]))
        rows = cl.candidates(SPENDS[cs.CLOUD], "boss")
        earned, uses = cl.earn(cloud, rows, "boss")
        self.assertEqual({tuple(r): int(u) for r, u in zip(rows, uses[:, 0]) if set(r) <= {0, 6}},
                         {(0, 0): 2, (0, 6): 1, (6, 0): 1, (6, 6): 0})


class Learning(unittest.TestCase):
    rows = cl.candidates(LONG, "attackers")

    def learn(self, *pulls, level=50, trained=50):
        earned, _ = cl.earn(table(list(pulls), trials=3), self.rows, "attackers")
        return cl.learn([(trained, earned)], level, LONG, "attackers")

    def test_a_use_goes_to_the_dangerous_pull_when_the_first_would_block_it(self):
        # Three attackers make a mild pull and five a dangerous one 60 seconds later.
        mild, bad = moment(1, 1, 1.0, -5.0), moment(2, 1, 4.0, -5.0)
        limits = self.learn(mild, bad, {}, mild, bad)
        self.assertEqual(limits[1:], (None, 2.0))
        # With time to recharge between them, both are worth a use.
        self.assertEqual(self.learn(mild, {}, bad, {}, mild)[1:], (2.0, 2.0))

    def test_one_limit_for_every_pull_is_the_best_of_the_rules_with_equal_limits(self):
        # Two to four attackers pay most at the second limit and five or more at the third or fourth. Against one
        # attacker the first three limits cost survival, and no limit after them was passed.
        pulls = [{(1, 0): (1, 1.0), (1, 1): (2, 5.0), (1, 3): (4, 4.0)}, {}, {(2, 1): (1, 1.0), (2, 3): (3, 9.0)}, {},
                 {(0, 0): (1, -3.0), (0, 1): (2, -3.0), (0, 2): (3, -3.0)}, {}]
        earned, _ = cl.earn(table(pulls, trials=2), self.rows, "attackers")
        prior = [(50, earned)]
        self.assertEqual(cl.learn(prior, 50, LONG, "attackers"), (cs.SHARES[3], cs.SHARES[1], cs.SHARES[2]))
        self.assertEqual(cl.learn(prior, 50, LONG, "attackers", same=True), (cs.SHARES[3],) * 3)
        self.assertIsNone(cl.learn([], 50, LONG, "attackers", same=True))
        # Never spending is a rule with equal limits too.
        costly, _ = cl.earn(table([{(1, 0): (1, -1.0), (1, 8): (2, -2.0)}]), self.rows, "attackers")
        self.assertEqual(cl.learn([(50, costly)], 50, LONG, "attackers", same=True), (None,) * 3)

    def test_a_limit_waits_for_the_moment_that_is_worth_more(self):
        pulls = [{(1, j): (1 + j, gain) for j, gain in enumerate((1.0, 1.5, 6.0, 2.0, 1.0))}, {}] * 3
        self.assertEqual(self.learn(*pulls)[1], cs.SHARES[2])

    def test_a_use_that_costs_survival_never_goes_out(self):
        bad = moment(1, 1, -0.5, 900.0)
        self.assertIsNone(self.learn(bad, {}, bad)[1])

    def test_a_danger_no_earlier_visit_saw_still_spends(self):
        # Health passed six of the limits at worst, and no use on the way there paid.
        seen = moment(1, 1, -0.5, down_to=6)
        self.assertEqual(self.learn(seen, {}, seen)[1], cs.SHARES[6])

    def test_without_an_earlier_visit_there_is_nothing_to_learn(self):
        self.assertIsNone(cl.learn([], 50, LONG, "attackers"))

    def test_a_visit_at_a_lower_level_counts_less(self):
        self.assertEqual(cl.weight(50, 50), 1.0)
        self.assertEqual(cl.weight(50, 53), 1.0)
        self.assertAlmostEqual(cl.weight(50, 50 - LEVEL_SCALE), math.exp(-1))
        # The second to the sixth limit all spend at the second moment. The highest of them stands for all.
        near, far = {(1, 0): (1, 1.0), (1, 5): (3, 2.0)}, {(1, 0): (1, 3.0), (1, 5): (3, 0.5)}
        earned = [cl.earn(table([p], trials=2), self.rows, "attackers")[0] for p in (near, far)]
        # Alone the second visit prefers the first moment. From 16 levels below it can't outweigh the first.
        self.assertEqual(cl.learn([(50, earned[1])], 50, LONG, "attackers")[1], 2.0)
        self.assertEqual(cl.learn([(50, earned[0]), (34, earned[1])], 50, LONG, "attackers")[1], cs.SHARES[1])
        self.assertEqual(cl.learn([(50, earned[0]), (50, earned[1])], 50, LONG, "attackers")[1], 2.0)


class Choosing(unittest.TestCase):
    def rows(self, *means, noise=0.0):
        rng = random.Random(1)
        shared = [rng.gauss(0, 5) for _ in range(20)]
        return np.array([[[m[0] + shared[k] + noise * rng.gauss(0, 1), *m[1:]] for k in range(20)] for m in means])

    def test_survival_then_threat_then_damage(self):
        self.assertEqual(cl.choose(self.rows((1, 9, 9), (3, 1, 1), (2, 9, 9))), 1)
        self.assertEqual(cl.choose(self.rows((3, 1, 9), (3, 4, 1), (1, 9, 9))), 1)
        self.assertEqual(cl.choose(self.rows((3, 4, 1), (3, 4, 5), (3, 1, 9))), 1)

    def test_a_difference_inside_two_paired_errors_is_a_tie(self):
        # The dice every row shares move the totals by 5. Only the noise between two rows makes them equal.
        self.assertEqual(cl.choose(self.rows((3.0, 1, 0), (2.9, 9, 0))), 0)
        self.assertEqual(cl.choose(self.rows((3.0, 1, 0), (2.9, 9, 0), noise=1.0)), 1)

    def test_one_trial_has_no_error_and_no_tie(self):
        self.assertEqual(cl.choose(self.rows((3.0, 1, 0), (2.9, 9, 0))[:, :1]), 0)


if __name__ == "__main__":
    unittest.main()
