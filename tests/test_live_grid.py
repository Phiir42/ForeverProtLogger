"""Single-target seal hints and the separate offline comparison table."""
from dataclasses import replace
from itertools import product
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
import seal_planner as sp
from rotation_search import Action, FURY, RotationRules, WISDOM


def outcome(best, extra=0):
    fury = SimpleNamespace(threat=100, mana_remaining=40, damage_taken=5)
    scores = {"Fury": fury}
    if best != "Fury":
        scores[best] = SimpleNamespace(threat=120, mana_remaining=40 + extra, damage_taken=5)
    return best, scores, {}


class LiveGrid(unittest.TestCase):
    def setUp(self):
        self.rules = RotationRules(1000, {FURY: Action(20), WISDOM: Action(30),
                                         "Judgement": Action(15, 8, False, threat=50)},
                                   judged_mana_per_second=4)

    def test_dense_live_grid_reuses_shared_cells_and_preserves_report_order(self):
        with patch.object(sp, "_compare", return_value=outcome("Fury")) as compare:
            plan = sp.grid(self.rules, {}, 2)
        report = list(product((False, True), (25, 50, 75, 100), (5, 10, 15, 20, 25, 30, 40, 50, 60, 90)))
        live = list(product((False, True), range(10, 101, 10), range(5, 71, 5)))
        for key, expected in (("rows", report), ("live_rows", live)):
            self.assertEqual([(r["up"], r["percent"], r["seconds"]) for r in plan[key]], expected)
            self.assertTrue(all(r["best"] == "Fury" and r["stable"] for r in plan[key]))
        self.assertEqual(compare.call_count, len(set(report + live)))
        self.assertIn("90s", "\n".join(sp.describe(plan)))
        self.assertNotIn("| 10% |", "\n".join(sp.describe(plan)))

    def small_grid(self, **kw):
        with patch.object(sp, "BANDS", (50,)), patch.object(sp, "SECONDS", (20,)), \
                patch.object(sp, "LIVE_BANDS", (50,)), patch.object(sp, "LIVE_SECONDS", (20,)):
            return sp.grid(self.rules, {}, 1, **kw)

    def test_live_margin_is_relative_to_fury_and_does_not_change_report(self):
        for best in ("Crusader", "Wisdom", "Hold", "Late"):
            for extra in (0, 9.99, 10, 11):
                with self.subTest(plan=best, extra=extra), patch.object(sp, "_compare", return_value=outcome(best, extra)):
                    plan = self.small_grid()
                    self.assertTrue(all(r["best"] == best and r["stable"] for r in plan["rows"]))
                    self.assertTrue(all(r["stable"] == (extra >= 10) for r in plan["live_rows"]))

    def test_live_wisdom_still_must_win_at_half_returns_and_with_flat_prior(self):
        flat = replace(self.rules, judged_mana_per_second=3)
        for loss in (2, 3, None):
            def compare(rules, seconds, percent, up):
                return outcome("Fury" if rules.judged_mana_per_second == loss else "Wisdom", 50)

            with self.subTest(loss=loss), patch.object(sp, "_compare", side_effect=compare):
                plan = self.small_grid(flat=flat)
                for key in ("rows", "live_rows"):
                    self.assertTrue(all(r["stable"] == (loss is None) for r in plan[key]))

    def test_unaffordable_wisdom_cannot_replace_fury(self):
        self.rules = replace(self.rules, actions={**self.rules.actions, WISDOM: Action(800)})
        plan = self.small_grid()
        self.assertTrue(all(r["best"] == "Fury" for r in plan["live_rows"]))
        self.assertTrue(all(r["incomplete"]["Wisdom"] == "seal not cast" for r in plan["rows"]))
