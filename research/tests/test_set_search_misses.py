"""research/set_search_misses.py: its dynamic program against trying every plan of a small bag."""
import random
import unittest

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import gear_sets
from research import set_search_misses as study


class ExactProgram(unittest.TestCase):
    def test_it_finds_the_best_of_all_plans(self):
        for seed in range(12):
            for wears_set in (False, True):
                options, bonuses = study.make_bag(random.Random(seed), 5, 1, (5, 15), wears_set)
                slots = {}
                for o in options:
                    slots.setdefault(o["slot"], []).append(o)
                plans = [p for p in gear_sets.combinations(slots.values()) if gear_sets.legal(p, {})]
                best = max(0., *(study.plan_values(p, bonuses)[0] for p in plans))
                self.assertAlmostEqual(study.exact_best(options, bonuses), best)


if __name__ == "__main__":
    unittest.main()
