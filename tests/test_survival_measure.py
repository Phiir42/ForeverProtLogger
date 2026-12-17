"""The rate model's survival measure switch."""
import unittest

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import forever_prot_weights_model as m
from model import model_modes


class SurvivalMeasure(unittest.TestCase):
    def test_danger_is_the_default(self):
        self.assertEqual(m.ASSUMPTIONS["SURVIVAL_MEASURE"], "danger")

    def test_health_scales_survival_only(self):
        log = m.model(SURVIVAL_MEASURE="log")
        health = m.model(SURVIVAL_MEASURE="health")
        scale = health["survival_scale"]
        self.assertEqual(log["survival_scale"], 1.0)
        expected = min(1.0, log["info"]["net_dtps"] * m.ASSUMPTIONS["T_PULL"] / m.CHAR["HP"])
        self.assertAlmostEqual(scale, expected)
        self.assertLess(scale, 1.0)
        for name in ("Stamina", "Dodge (1%)", "Spell power"):
            self.assertAlmostEqual(health["eff"][name][0], scale * log["eff"][name][0])
            self.assertEqual(health["eff"][name][1], log["eff"][name][1])
        # survival stats keep their ratios to Stamina; threat stats gain by 1 / scale
        self.assertAlmostEqual(health["w_surv"]["Dodge (1%)"], log["w_surv"]["Dodge (1%)"])
        self.assertAlmostEqual(health["w_thr"]["Spell power"], log["w_thr"]["Spell power"] / scale)

    def test_danger_scales_by_damage_before_mitigation(self):
        log = m.model(SURVIVAL_MEASURE="log")
        danger = m.model(SURVIVAL_MEASURE="danger")
        info = log["info"]
        self.assertGreater(info["raw_dtps"], info["net_dtps"])
        expected = min(1.0, info["raw_dtps"] * m.ASSUMPTIONS["T_PULL"] / m.CHAR["HP"])
        self.assertAlmostEqual(danger["survival_scale"], expected)
        # more armor lowers damage taken but not the danger of the enemies
        armored = m.model(c=dict(m.CHAR, ARMOR=m.CHAR["ARMOR"] * 2), SURVIVAL_MEASURE="danger")
        self.assertAlmostEqual(armored["info"]["raw_dtps"], info["raw_dtps"])
        self.assertLess(armored["info"]["net_dtps"], info["net_dtps"])

    def test_swap_values_use_the_same_scale(self):
        d = dict(CHAR=m.CHAR, FIGHT=m.FIGHT, TALENTS=m.TALENTS, ASSUMPTIONS=dict(m.ASSUMPTIONS,
            SURVIVAL_MEASURE="health"))
        char = dict(m.CHAR, HP=m.CHAR["HP"] + 100)
        direct = model_modes.swap_values(m, d, None, {"s": {"Stamina": 100
            / (m.ASSUMPTIONS["HP_PER_STA"] * m.ASSUMPTIONS["KINGS"])}}, general=False)
        sheet = model_modes.swap_values(m, d, None, {"c": {}}, {"c": char}, general=False)
        self.assertAlmostEqual(direct["s"], sheet["c"], places=3)


if __name__ == "__main__":
    unittest.main()
