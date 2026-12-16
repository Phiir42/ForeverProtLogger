"""Event simulation corrections in the rate model's item scores, and the survival measure switch."""
import unittest
from unittest import mock

import checkout_paths  # noqa: F401  (pipeline/ and model/ on the import path)
import encounter_scores
import forever_prot_weights_model as m
import gear_trials as gear_comparison
import model_modes


def run(**fight):
    return m.model(f=dict(m.FIGHT, **fight), swaps=dict(sp={"Spell power": 10},
        mixed={"Spell power": 10, "Stamina": 5}))


class Corrections(unittest.TestCase):
    def test_a_survival_correction_moves_only_that_stat(self):
        plain, fixed = run(), run(event_survival={"Spell power": 0.1})
        self.assertAlmostEqual(fixed["eff"]["Spell power"][0] - plain["eff"]["Spell power"][0], 0.1)
        for name in ("Stamina", "Dodge (1%)", "Block value"):
            self.assertEqual(fixed["eff"][name], plain["eff"][name])
        sv = plain["eff"]["Stamina"][0]
        self.assertAlmostEqual(fixed["swaps"]["sp"]["value"] - plain["swaps"]["sp"]["value"], 10 * 0.1 / sv)
        self.assertAlmostEqual(fixed["swaps"]["mixed"]["value"] - plain["swaps"]["mixed"]["value"], 10 * 0.1 / sv)

    def test_a_threat_correction_is_in_percent_per_point(self):
        plain, fixed = run(), run(event_threat={"Block value": -0.05})
        self.assertAlmostEqual(fixed["eff"]["Block value"][1] - plain["eff"]["Block value"][1], -0.05, places=6)
        self.assertEqual(fixed["eff"]["Block value"][0], plain["eff"]["Block value"][0])

    def test_encounter_inputs_carry_them(self):
        data = dict(CHAR={}, _event_survival={"Armor": 0.01}, _event_threat={})
        with mock.patch.object(model_modes, "merged", return_value=(dict(FIGHT={}, ASSUMPTIONS={}, TALENTS={}), 0, 0)):
            inputs = encounter_scores.encounter_inputs(m, data, {})
        self.assertEqual(inputs["FIGHT"]["event_survival"], {"Armor": 0.01})
        self.assertNotIn("event_threat", inputs["FIGHT"])     # an empty correction is left out

    def test_event_corrections_are_the_difference_per_point(self):
        rows = {"Spell power": (10, (0.25, 1.65, 1.4), (1.28, 1.64, 1.4)),
                "Block value": (10, (11.0, 0.0, 0.0), (8.1, -0.55, -0.5))}
        with mock.patch.object(gear_comparison, "compare", return_value=rows) as compare:
            survival, threat = gear_comparison.event_corrections("ch", "summary", "choice")
        self.assertEqual(compare.call_args.args[3:5], (gear_comparison.EVENT_RUNS, True))
        self.assertEqual(compare.call_args.kwargs["percent_step"], gear_comparison.PERCENT_STEP)
        self.assertAlmostEqual(survival["Spell power"], 0.103)
        self.assertAlmostEqual(survival["Block value"], -0.29)
        self.assertAlmostEqual(threat["Block value"], -0.055)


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
