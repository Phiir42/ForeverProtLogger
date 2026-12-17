"""Tests of item lines that hold only under a condition on you (model/conditions.py, pipeline/condition_shares.py)."""
import unittest

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import condition_shares as cs
from model import conditions
from pipeline import fpl_common
from model import item_effects as ie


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

    def test_bloodclot_counts_only_verified_ticks_on_you_in_level_weighted_pulls(self):
        rows = [dict(t0=0, t1=10, weight=.25, band="Single boss"),
                dict(t0=20, t1=30, weight=1, band="Single boss")]
        effects = [dict(effect("Rend", 2, 8), spell_id=12054, ticks=[(3, 100), (10, 400)]),
                   dict(effect("Grievous Garrote", 20, 23), spell_id=1271761, ticks=[(3, 50)]),
                   dict(effect("Rend", 22, 30, False), spell_id=12054, ticks=[(2, 100)]),
                   dict(effect("Rend", 22, 30), spell_id=999999, ticks=[(2, 100)]),
                   dict(effect("Tendon Rip", 23, 30), spell_id=3604, ticks=[])]
        measured = cs.summary(rows, effects)
        self.assertEqual(measured["bands"]["bleed"]["Single boss"], 4.5 / 12.5)
        self.assertEqual(measured["bleed_dps"]["Single boss"], 75 / 12.5)
        conditions.load(measured)
        line = ie.parse("Equip: Reduces the hit chance of Bleed effects against you by 10%.")
        self.assertAlmostEqual(ie.stats_for(line, {"boss": True})["Use healing per s"], .6)
        self.assertFalse(ie.stats_for(line, {"boss": False}).get("Use healing per s"))

    def test_nothing_measured_counts_nothing(self):
        conditions.load({})
        line = ie.parse("Equip: +38 Strength while you have a Bleed on you")
        self.assertEqual(ie.stats_for(line, ie.rates({"CHAR": {}, "FIGHT": {}, "ASSUMPTIONS": {}})), {})


if __name__ == "__main__":
    unittest.main()
