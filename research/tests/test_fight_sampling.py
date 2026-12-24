"""research/fight_sampling.py: which sample of pulls and runs its errors describe."""
import unittest

import numpy as np

from research import fight_sampling as study


class Errors(unittest.TestCase):
    def fights(self, between, within, pulls=40, runs=30):
        """Every step saves its own share of the cost. The share differs between pulls and between runs."""
        rng = np.random.default_rng(3)
        saved = 1 + between * rng.standard_normal((pulls, 1)) + within * rng.standard_normal((pulls, runs))
        data = np.ones((len(study.STEPS) + 1, pulls, runs, len(study.FIELDS)))
        for k in range(1, len(data)):
            data[k, ..., 0] -= .01 * k * (saved if k > 1 else 1)
        return data

    def typical(self, data, pulls, runs):
        return study.errors(data, np.ones(data.shape[1]), 0., pulls, runs, np.random.default_rng(1), 300)[0]

    def test_more_runs_do_not_help_where_the_pulls_differ(self):
        data = self.fights(between=.5, within=.1)
        few, many = self.typical(data, 10, 10), self.typical(data, 10, 100)
        self.assertGreater(many, .8 * few)
        self.assertLess(self.typical(data, None, 3), .4 * many)

    def test_only_the_number_of_fights_counts_where_the_pulls_are_alike(self):
        data = self.fights(between=0., within=.5)
        self.assertAlmostEqual(self.typical(data, 10, 12) / self.typical(data, None, 3), 1, delta=.25)

    def test_a_systematic_sample_follows_the_weights(self):
        chosen = study.systematic(np.array([3., 1.]), 8, np.random.default_rng(1))
        self.assertEqual(np.bincount(chosen).tolist(), [6, 2])


if __name__ == "__main__":
    unittest.main()
