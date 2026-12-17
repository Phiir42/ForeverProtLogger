"""Resistance in the model: it scales the logged magic damage of its school by the change in the average resisted."""
import unittest

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import forever_prot_weights_model as m


class Resistance(unittest.TestCase):
    def test_elemental_swings_bypass_armor_and_cannot_pay_for_shield_casts(self):
        f = dict(m.FIGHT, swing_mix=dict(physical=0, damage={"NATURE": 1}), PHYS_SHARE=1)
        r = m.model(f=f, swaps={"resist": {"Nature resistance": 10}, "armor": {"Armor": 500}})
        self.assertEqual(r["info"]["blocks_per_s"], 0)
        self.assertEqual(r["info"]["hs_procs_per_s"], 0)
        self.assertEqual(r["swaps"]["armor"]["value"], 0)
        self.assertEqual(r["weights"]["Block value"], 0)
        self.assertGreater(r["swaps"]["resist"]["value"], 0)
        self.assertAlmostEqual(r["weights"]["Nature resistance"] * 10, r["swaps"]["resist"]["value"])

    def test_damage_mix_is_distinct_from_the_share_of_blockable_attempts(self):
        def run(physical, nature):
            f = dict(m.FIGHT, swing_mix=dict(physical=physical, damage={"NATURE": nature}))
            return m.model(f=f)["info"]
        weak, strong = run(.75, .1), run(.75, .4)
        self.assertEqual(weak["blocks_per_s"], strong["blocks_per_s"])
        self.assertGreater(strong["net_dtps"], weak["net_dtps"])
        self.assertLess(run(.25, .4)["blocks_per_s"], strong["blocks_per_s"])

    def test_armor_weight_stops_at_the_physical_mitigation_cap(self):
        r = m.model(c=dict(m.CHAR, ARMOR=100000), f=dict(m.FIGHT, PHYS_SHARE=.5))
        self.assertEqual(r["weights"]["Armor"], 0)

    def test_no_school_share_means_no_weight_and_no_effect(self):
        r = m.model(swaps={"cloak": {"Fire resistance": 10}})
        self.assertNotIn("Fire resistance", r["weights"])
        self.assertAlmostEqual(r["swaps"]["cloak"]["value"], 0.0)

    def test_resistance_cuts_its_schools_share_of_the_magic_damage(self):
        f = dict(m.FIGHT, PHYS_SHARE=0.6, MAG_FROST=0.5, MOB_LVL=48)
        c = dict(m.CHAR, RES_FROST=10)
        r0 = m.model(c=c, f=f)
        r1 = m.model(c=c, f=f, swaps={"x": {"Frost resistance": 30}})
        self.assertGreater(r0["weights"]["Frost resistance"], 0)
        self.assertNotIn("Fire resistance", r0["weights"])
        # magic damage x (1 - share x (1 - kept(40) / kept(10))), kept(R) = 1 - 0.75 R / 240
        info0 = r0["info"]
        kept = lambda res: 1 - m.resist_mean(res, 48)
        self.assertAlmostEqual(m.resist_mean(10, 48), 0.75 * 10 / 240)
        self.assertEqual(m.resist_mean(1000, 48), 0.75)
        self.assertGreater(r1["swaps"]["x"]["value"], 0)
        f_more = dict(f, MAG_FROST=1.0)
        r2 = m.model(c=c, f=f_more, swaps={"x": {"Frost resistance": 30}})
        self.assertGreater(r2["swaps"]["x"]["value"], r1["swaps"]["x"]["value"])
        self.assertLess(kept(40) / kept(10), 1)
        self.assertIn("net_dtps", info0)

    def test_damage_logged_in_older_gear_is_projected_to_todays_resistance(self):
        # 100 Fire damage taken at 0 resistance (level 40 mobs: 200 points cap the mean at 75%); now 100 resistance
        f = dict(m.FIGHT, PHYS_SHARE=0.5, MAG_FIRE=1.0, MOB_LVL=40, LOG_RES_FIRE=0)
        c = dict(m.CHAR, RES_FIRE=100)
        same = m.model(c=c, f=dict(f, LOG_RES_FIRE=None))
        older = m.model(c=c, f=f)
        ratio = (1 - m.resist_mean(100, 40)) / (1 - m.resist_mean(0, 40))
        self.assertAlmostEqual(ratio, 0.625)
        self.assertLess(older["info"]["net_dtps"], same["info"]["net_dtps"])
        # taking the 100 resistance off gives back the logged damage, not 1/0.625 of it
        off = m.model(c=c, f=f, swaps={"x": {"Fire resistance": -100}})
        self.assertLess(off["swaps"]["x"]["value"], 0)

    def test_the_weight_matches_a_swap_of_ten_points(self):
        f = dict(m.FIGHT, PHYS_SHARE=0.7, MAG_SHADOW=0.8)
        r = m.model(f=f, swaps={"x": {"Shadow resistance": 10}})
        self.assertAlmostEqual(r["swaps"]["x"]["value"], 10 * r["weights"]["Shadow resistance"], places=6)


if __name__ == "__main__":
    unittest.main()
