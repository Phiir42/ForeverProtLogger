"""Redoubt in the swing simulator: by default every melee swing at you can proc it, as the logs show."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "model"))
import forever_prot_weights_model as m  # noqa: E402


class Redoubt(unittest.TestCase):
    def sim(self, **tal):
        t = dict(m.TALENTS, **tal)
        # miss 5%, dodge 15%, parry 15%, crit 5%, block 10%: a third of the swings avoided
        return m.simulate(0.05, 0.15, 0.15, 0.05, 0.10, 3, 2.0, t)

    def test_avoided_swings_also_proc_redoubt(self):
        landed, every = self.sim(REDOUBT_ANY_SWING=False), self.sim(REDOUBT_ANY_SWING=True)
        self.assertGreater(every["red_up"], landed["red_up"])
        self.assertGreater(every["blk"], landed["blk"])
        self.assertEqual(self.sim()["red_up"], every["red_up"])     # the default is the logged behaviour

    def test_no_redoubt_no_difference(self):
        self.assertEqual(self.sim(REDOUBT=0.0, REDOUBT_ANY_SWING=True),
                         self.sim(REDOUBT=0.0, REDOUBT_ANY_SWING=False))


if __name__ == "__main__":
    unittest.main()
