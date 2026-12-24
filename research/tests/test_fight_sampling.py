import unittest

import numpy as np

from research import fight_sampling


class Spreads(unittest.TestCase):
    def test_what_both_variants_share_leaves_the_comparison(self):
        """Both variants meet the same large swings of cost from run to run, so only their own differences count."""
        rng = np.random.default_rng(1)
        shared, own = rng.normal(100, 20, (3, 400)), rng.normal(0, 1, (3, 400))
        data = np.zeros((2, 3, 400, 6))
        data[..., 3] = 10.
        data[0, ..., 0], data[1, ..., 0] = shared, 0.9 * shared + own
        data[..., 1] = 50.
        change, variance = fight_sampling.spreads(data, np.array([2., 1., 1.]), 0.)["survival cost"]
        self.assertAlmostEqual(change[0], -.1, delta=.002)
        # weights 1/2, 1/4, 1/4: 0.375 of one pull's variance, which is (0.1 x 20) squared and 1 squared
        self.assertAlmostEqual(variance[0], .375 * 5 / 100 ** 2, delta=2e-5)

    def test_threat_is_net_of_mana_and_of_the_time_it_took(self):
        data = np.zeros((2, 1, 2, 6))
        data[0, ..., :4] = 1., 1000., 100., 10.          # cost, threat, mana, seconds
        data[1, ..., :4] = 1., 1400., 100., 12.
        change, variance = fight_sampling.spreads(data, np.ones(1), 2.)["net threat"]
        # 800 net threat in 10 s; two more seconds are worth 160 of the 400 gained
        self.assertAlmostEqual(change[0], 240 / 800)
        self.assertEqual(variance[0], 0)


class Names(unittest.TestCase):
    def test_an_order_is_named_by_what_differs(self):
        base = (("a", "b", "c"), True)
        self.assertEqual(fight_sampling.order_name((("a", "c"), True), base), "without b")
        self.assertEqual(fight_sampling.order_name((("a", "c", "b"), False), base), "moved: a > c > b, keeps no mana")


if __name__ == "__main__":
    unittest.main()
