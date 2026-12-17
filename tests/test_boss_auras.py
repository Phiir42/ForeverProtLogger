"""pipeline/boss_auras.py: a resistance aura's factor and the shares of a boss's spell schools, and the resistance
cut in boss_spells.timeline."""
import random
import unittest

import checkout_paths  # noqa: F401
from pipeline import boss_auras as ba
from pipeline import boss_spells as bs
from test_boss_spells import DATA


class ResistTest(unittest.TestCase):
    def test_factor_is_the_ratio_of_classic_averages(self):
        # 60 resistance against a level 53 caster: 0.75 x 60 / 265 resisted on average.
        self.assertAlmostEqual(ba.resist_factor(0, 60, 53), 1 - 0.75 * 60 / 265)
        self.assertAlmostEqual(ba.resist_factor(10, 45, 50), (1 - 0.75 * 55 / 250) / (1 - 0.75 * 10 / 250))

    def test_shares_leave_out_the_physical_school(self):
        self.assertEqual(ba.school_shares(900, 45, 40.0, DATA), {4: 1.0})
        self.assertEqual(ba.school_shares(1, 45, 40.0, DATA), {})

    def test_timeline_resist_cuts_only_its_school_and_keeps_the_casts(self):
        plain = bs.timeline(900, 45, 40.0, 300, random.Random(3), DATA)
        cut = bs.timeline(900, 45, 40.0, 300, random.Random(3), DATA, resist={4: 0.5})
        self.assertEqual([t for t, _ in plain[0]], [t for t, _ in cut[0]])
        self.assertEqual([a / 2 for _, a in plain[0]], [a for _, a in cut[0]])
        self.assertEqual(plain[1], cut[1])


if __name__ == "__main__":
    unittest.main()
