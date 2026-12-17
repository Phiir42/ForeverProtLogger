"""forever_prot_weights_model.simulate: the attack table's limits in the one-roll and two-roll tables."""
import unittest

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import forever_prot_weights_model as m

TAL = dict(HOLY_SHIELD=False, HS_BLOCK=0.0, REDOUBT=0.0, HS_INTERVAL=10.0, RECK_BLOCK=0.0, RECK_CRIT=0.0)


def table(avoid, crit, two):
    third = avoid / 3
    return m.simulate(third, third, third, crit, 0.05, 1, 2.0, dict(TAL, TWO_ROLL=two))


class AttackTable(unittest.TestCase):
    def test_two_roll_crits_past_the_avoidance_fall_off(self):
        out = table(0.9, 0.2, True)
        self.assertGreaterEqual(out["hit"], 0.0)
        self.assertAlmostEqual(out["crit"] + out["bcrit"], 0.1, places=9)

    def test_two_roll_below_the_limit_is_unchanged(self):
        out = table(0.3, 0.1, True)
        self.assertAlmostEqual(out["crit"] + out["bcrit"], 0.1, places=9)
        self.assertAlmostEqual(out["hit"] + out["blk"], 0.6, places=9)

    def test_a_full_table_is_an_error_in_both(self):
        with self.assertRaisesRegex(ValueError, "overflow"):
            table(1.0, 0.0, True)
        with self.assertRaisesRegex(ValueError, "overflow"):
            table(1.2, 0.0, False)


if __name__ == "__main__":
    unittest.main()
