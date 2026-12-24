import unittest

import numpy as np

from research import value_plans


class Values(unittest.TestCase):
    def test_a_stat_value_is_a_log_change_per_point(self):
        n = value_plans.N
        data = np.zeros((n + 1, 2, 1, 6))
        data[:, 0, 0, :4] = 10., 100., 0., 10.          # cost, threat, mana, seconds
        data[:, 1, 0, :4] = 30., 300., 0., 10.
        data[1, :, 0, 0] *= np.exp(-.1)                 # Stamina, a step of 10 points
        data[2, :, 0, 1] *= 1.5                         # Armor, a step of 100 points
        survival, threat = value_plans.sums(data, np.array([.5, .5]), 0., .5)
        self.assertAlmostEqual(survival[0], 1.)
        self.assertAlmostEqual(threat[1], 50 / 100 / .5)

    def test_every_plan_finds_the_value_when_nothing_varies(self):
        n = value_plans.N
        data = np.ones((n + 1, 30, 80, 6))
        data[1, ..., 0] = np.exp(-.2)
        data[2, ..., 1] = 1.1
        for name, got in value_plans.plans(data, np.full(30, 1 / 30), 0., 1., 40, 32, 3).items():
            self.assertTrue(np.allclose(got[:, 0, 0], 1), name)
            self.assertTrue(np.allclose(got[:, 1, 1], .1 / 2), name)


if __name__ == "__main__":
    unittest.main()
