"""Speed, Sustain and Survival plans chosen from event-simulator rows (live_encounters.objective_choice)."""

import unittest

import checkout_paths  # noqa: F401  (pipeline/ and model/ on the import path)
import live_encounters as le
import rotation_data as rd


def row(order, reserve=False, seconds=30.0, spend=1000.0, survival=0.5, se=0.01):
    return dict(priority=tuple(order), reserve=reserve, seconds=seconds, spend=spend, taken=4000.0, threat=500.0,
                survival=survival, survival_se=se)


class ObjectiveChoice(unittest.TestCase):
    def test_ties_keep_the_bands_order(self):
        band = row(("Holy Shield", "Seal of Fury"), seconds=30.0, spend=1000.0)
        other = row(("Seal of Fury", "Holy Shield"), seconds=29.5, spend=990.0)
        picks = le.objective_choice([band, other])
        self.assertIs(picks["speed"], band)
        self.assertIs(picks["sustain"], band)
        self.assertIs(picks["survival"], band)

    def test_sustain_takes_much_cheaper_order_within_pace(self):
        band = row(("Holy Shield", "Consecration"), seconds=30.0, spend=1200.0)
        cheap = row(("Holy Shield",), seconds=31.0, spend=500.0)
        slow = row(("Seal of Fury",), seconds=40.0, spend=100.0)
        picks = le.objective_choice([band, cheap, slow])
        self.assertIs(picks["speed"], band)
        self.assertIs(picks["sustain"], cheap)

    def test_unsafe_order_is_not_speed_or_sustain(self):
        band = row(("Holy Shield",), seconds=30.0, spend=1000.0, survival=0.5)
        risky = row(("Consecration",), seconds=20.0, spend=200.0, survival=0.9)
        picks = le.objective_choice([band, risky])
        self.assertIs(picks["speed"], band)
        self.assertIs(picks["sustain"], band)

    def test_survival_plays_with_the_shield_reserve(self):
        plain = row(("Holy Shield", "Consecration"), survival=0.50)
        held = row(("Holy Shield", "Consecration"), reserve=True, survival=0.40)
        picks = le.objective_choice([plain, held])
        self.assertIs(picks["survival"], held)
        self.assertIs(picks["speed"], plain)

    def test_plan_entry_splits_the_rank_limit(self):
        plan = le.plan_entry(row(("Judgement", "Holy Shield", "Consecration (Rank 2)", "Consecration (Rank 1)")))
        self.assertEqual(plan["priority"], ["Judgement", "Holy Shield", "Consecration"])
        self.assertEqual(plan["ground_rank"], 2)
        self.assertEqual((plan["seconds"], plan["spend"]), (30.0, 1000.0))


class EventBandPlans(unittest.TestCase):
    def test_rate_model_stays_without_history_or_for_boss_or_faults(self):
        band = dict(choice=dict(priority=["Holy Shield"], reserve=False), faults=[])
        self.assertIsNone(rd.event_band_plans(None, {}, "2-4 attackers", band, {}, None, 0))
        self.assertIsNone(rd.event_band_plans(None, {"s": {}}, "Single boss", band, {}, None, 0))
        self.assertIsNone(rd.event_band_plans(None, {"s": {}}, "5+ attackers", dict(band, faults=["x"]), {}, None, 0))
        self.assertIsNone(rd.event_band_plans(None, {"s": {}}, "5+ attackers", None, {}, None, 0))

    def test_report_lists_each_objective(self):
        plan = dict(priority=["Judgement", "Holy Shield", "Seal of Fury"], seconds=31.0, spend=500.0, survival=0.8)
        text = rd.event_plan_report(dict(event_plans={"5+ attackers": dict(
            plans=dict(speed=plan, sustain=plan, survival=dict(plan, survival=None)), pulls=10, shapes=4, orders=6)}))
        self.assertIn("| Speed | Holy Shield > Seal of Fury | 31.0 | 500 | 0.800 |", text)
        self.assertIn("| Survival | Holy Shield > Seal of Fury | 31.0 | 500 | Unknown |", text)
        self.assertEqual(rd.event_plan_report({}), "")


if __name__ == "__main__":
    unittest.main()
