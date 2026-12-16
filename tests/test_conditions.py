"""Tests of item lines that hold only under a condition on you (model/conditions.py, pipeline/condition_shares.py)."""
import unittest

import checkout_paths  # noqa: F401  (pipeline/ and model/ on the import path)
import condition_shares as cs
import conditions
import fpl_common
import item_effects as ie


def effect(name, t, end, on_me=True):
    return dict(name=name, t=t, end=end, on_me=on_me)


class Measure(unittest.TestCase):
    def test_shares_are_the_seconds_under_the_condition_inside_each_band_s_pulls(self):
        rows = [dict(t0=0.0, t1=10.0, band="1 attacker"), dict(t0=100.0, t1=120.0, band="2-4 attackers"),
                dict(t0=200.0, t1=230.0, band="2-4 attackers")]
        effects = [effect("Rend", 2.0, 6.0), effect("Rend", 4.0, 8.0),       # overlapping: 6 s, not 8
                   effect("Rend", 95.0, 105.0),                              # 5 s inside the pull
                   effect("Rend", 210.0, 215.0, on_me=False),                # on someone else
                   effect("Bash", 205.0, 207.0), effect("Curse of Tongues", 0.0, 10.0)]
        bands, seconds, names = cs.measure(rows, effects)
        self.assertAlmostEqual(bands["bleed"]["1 attacker"], 0.6)
        self.assertAlmostEqual(bands["bleed"]["2-4 attackers"], 5 / 50)
        self.assertAlmostEqual(bands["stun"]["2-4 attackers"], 2 / 50)
        self.assertEqual(seconds, {"1 attacker": 10.0, "2-4 attackers": 50.0})
        self.assertEqual(dict(names)["Curse of Tongues"], 10.0)


class Value(unittest.TestCase):
    def tearDown(self):
        fpl_common.load_conditions()

    def test_a_conditional_line_counts_at_its_band_s_share(self):
        conditions.load({"bands": {"bleed": {"1 attacker": 0.1, "2-4 attackers": 0.3}, "stun": {"Single boss": 0.05}}})
        bleed = ie.parse("Equip: Increases Strength by 38 while affected by a Bleed.")
        self.assertEqual((bleed[0]["stats"], bleed[0]["condition"]), ({"Strength": 38.0}, "bleed"))
        r = dict(ie.rates({"CHAR": {"HP": 4000}, "FIGHT": {"N_MOBS": 3}, "ASSUMPTIONS": {}}), boss=False)
        self.assertAlmostEqual(ie.stats_for(bleed, r)["Strength"], 38 * 0.3)
        # a band without measured pulls takes the mean of the others
        self.assertAlmostEqual(ie.stats_for(bleed, dict(r, boss=True))["Strength"], 38 * 0.2)
        stun = ie.parse("Set: The Ironweave hardens under duress, reducing damage taken while Stunned by 15%.")
        self.assertAlmostEqual(ie.stats_for(stun, dict(r, boss=True))["Incoming damage (%)"], -15 * 0.05)

    def test_nothing_measured_counts_nothing(self):
        conditions.load({})
        line = ie.parse("Equip: +38 Strength while you have a Bleed on you")
        self.assertEqual(ie.stats_for(line, ie.rates({"CHAR": {}, "FIGHT": {}, "ASSUMPTIONS": {}})), {})


if __name__ == "__main__":
    unittest.main()
