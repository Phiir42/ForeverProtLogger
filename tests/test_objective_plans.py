"""Speed, Sustain and Survival plans chosen from event-simulator rows (live_encounters.objective_choice)."""

import unittest
from unittest import mock

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import live_encounters as le
from pipeline import rotation_data as rd


def row(order, reserve=False, seconds=30.0, spend=1000.0, survival=0.5, se=0.01):
    return dict(priority=tuple(order), reserve=reserve, seconds=seconds, spend=spend, taken=4000.0, threat=500.0,
                survival=survival, survival_se=se)


class ObjectiveChoice(unittest.TestCase):
    def test_matched_costs_remove_shared_hit_variation(self):
        # Both plans see the same large swings. The second costs an extra 4% of healer mana every time.
        a = dict(row(("Holy Shield",), survival=.5, se=.2), paired_costs=[(1., [.1, .9])])
        b = dict(row(("Holy Strike",), survival=.54, se=.2), paired_costs=[(1., [.14, .94])])
        self.assertAlmostEqual(le.survival_difference_se(a, b), 0.)
        self.assertEqual(le.safe_rows([b, a]), [a])
        self.assertAlmostEqual(le.survival_difference_se(row(()), row(())), 2 ** .5 * .01)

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
    def test_fixed_duration_fallback_without_history(self):
        from types import SimpleNamespace
        from test_pull_sim import setup
        from pipeline import event_objectives as eo
        ch = SimpleNamespace(char={"LEVEL": 52}, fight=dict(MOB_LVL=52, MOB_SPEED=2, MOB_RAW_HIT=160))
        with mock.patch.object(le.replay, "event_setup", return_value=setup()):
            out = eo.event_band_plans(ch, [], "2-4 attackers", None, 0., 0., 3, 20)
        self.assertTrue(out["fixed"])
        self.assertEqual(out["pulls"], 0)
        self.assertEqual(set(out["plans"]), {"speed", "sustain", "survival"})
        self.assertEqual(set(out["openings"]), {25, 50, 75})

    def test_full_mana_is_independent_of_recorded_start(self):
        from dataclasses import replace
        from pipeline import event_objectives as eo
        from test_rank_limits import example, GROUND, MID, LOW
        base, enc, start = example()
        cases = [(1., (base, enc, replace(start, mana=25)))]
        result = eo.trial_plans(cases, [((GROUND, MID, LOW), False)], 0., 0., fixed=True)
        self.assertEqual(result["plans"]["speed"]["spend"], 120)
        self.assertEqual(result["openings"][25]["speed"]["spend"], 30)
        self.assertEqual(cases[0][1][2].mana, 25)
        full = eo.trial_plans(cases, [((GROUND, MID, LOW), False)], 0., 0., fixed=True, openings=False)
        self.assertEqual((full["plans"], full["openings"]), (result["plans"], {}))

    def test_reserve_uses_the_bigger_of_next_pull_and_shield_cost(self):
        from pipeline import event_objectives as eo
        from test_rank_limits import example, GROUND, MID, LOW
        from dataclasses import replace
        from model import pull_sim as ps
        base, enc, start = example(100, 6)
        base = replace(base, spells={**base.spells, ps.SHIELD: ps.Spell(cost=45, cooldown=10)})
        for remaining, expected in ((5, MID), (5.01, GROUND)):
            result, = ps.simulate(base, enc, replace(start, cooldowns={ps.SHIELD: remaining}),
                                  eo.PlanPolicy((GROUND, MID, LOW), 10), runs=1, seed=0)
            self.assertEqual(result.casts[0][1], expected)

    def test_report_lists_each_objective(self):
        plan = dict(priority=["Judgement", "Holy Shield", "Seal of Fury"], seconds=31.0, spend=500.0, survival=0.8)
        text = rd.event_plan_report(dict(event_plans={"5+ attackers": dict(
            plans=dict(speed=plan, sustain=plan, survival=dict(plan, survival=None)), pulls=10, shapes=4, orders=6)}))
        self.assertIn("| Speed | Judgement > Holy Shield > Seal of Fury | 31.0 | 500 | 0.800 |", text)
        self.assertIn("| Survival | Judgement > Holy Shield > Seal of Fury | 31.0 | 500 | Unknown |", text)
        self.assertEqual(rd.event_plan_report({}), "")


if __name__ == "__main__":
    unittest.main()
