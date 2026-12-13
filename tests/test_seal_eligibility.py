"""A winning seal strategy must have judged the seal it proposes."""
from dataclasses import replace
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
import seal_planner as sp
from rotation_search import Action, CRUSADER, FURY, WISDOM, RotationRules, replay


class SealEligibility(unittest.TestCase):
    def setUp(self):
        self.rules = RotationRules(1000, {
            FURY: Action(20), WISDOM: Action(10),
            "Judgement": Action(15, 8, False, threat=50),
            "Holy Strike": Action(100, 5, threat=300)},
            fury_threat_per_second=5, wisdom_mana_per_second=30, judged_mana_per_second=4)

    def grid(self, rules, seconds):
        with patch.object(sp, "BANDS", (25,)), patch.object(sp, "SECONDS", (seconds,)):
            plan = sp.grid(rules, {}, 1, flat=rules)
            return plan["rows"][0], "\n".join(sp.describe(plan))

    def test_unaffordable_seal_cannot_win_by_spending_mana_on_strikes(self):
        actions = {**self.rules.actions, WISDOM: Action(260), "Judgement": Action(50, 8, False, threat=50)}
        rules = replace(self.rules, actions=actions)
        best, results = sp.compare(rules, 10, 25)
        self.assertEqual(results["Wisdom"].casts, ((0, "Holy Strike"), (5, "Holy Strike")))
        self.assertGreater(results["Wisdom"].threat, results["Fury"].threat)
        self.assertGreater(results["Wisdom"].mana_remaining, results["Fury"].mana_remaining)
        self.assertEqual(best, "Fury")
        row, text = self.grid(rules, 10)
        self.assertEqual(row["best"], "Fury")
        self.assertIn("seal not cast", text)

    def test_fury_judgement_before_late_switch_does_not_count_for_wisdom(self):
        rules = replace(self.rules, actions={**self.rules.actions, "Judgement": Action(15, 40, False, threat=50)})
        best, results = sp.compare(rules, 20, 25)
        late = results["Late"]
        self.assertEqual(late.casts[:3], ((0, FURY), (0, "Judgement"), (1.5, WISDOM)))
        self.assertGreater(late.threat, results["Hold"].threat)
        self.assertGreater(late.mana_remaining, results["Fury"].mana_remaining)
        self.assertEqual(best, "Hold")
        row, text = self.grid(rules, 20)
        self.assertEqual(row["incomplete"]["Late"], "seal not judged")
        self.assertIn("seal not judged", text)

    def test_ready_judgement_after_late_switch_allows_a_win(self):
        best, results = sp.compare(self.rules, 20, 25)
        self.assertEqual(best, "Late")
        late = results["Late"]
        self.assertEqual(late.casts[:3], ((0, FURY), (0, "Judgement"), (1.5, WISDOM)))
        self.assertIn((8, "Judgement"), late.casts)
        self.assertEqual(late, replay(self.rules, 20, 250, late.casts))

    def test_expired_seal_cannot_claim_a_later_fury_judgement(self):
        rules = replace(self.rules, wisdom_duration=3, crusader_seal_duration=3,
                        actions={**self.rules.actions, CRUSADER: Action(10),
                                 "Judgement": Action(15, 8, False, legal_windows=((4, 20),))})
        row, _ = self.grid(rules, 10)
        for plan in ("Wisdom", "Hold", "Crusader"):
            with self.subTest(plan=plan):
                casts = sp.simulate(rules, 10, 25, plan).casts
                self.assertIn((3, FURY), casts)
                self.assertIn((4, "Judgement"), casts)
                self.assertEqual(row["incomplete"][plan], "seal not judged")
        self.assertIsNone(sp.opener(rules, 10))

    def test_seal_must_still_be_active_when_judgement_finishes(self):
        actions = {**self.rules.actions, "Judgement": Action(15, 8, False, cast_time=3)}
        for duration, incomplete in ((3, True), (3.1, False)):
            with self.subTest(duration=duration):
                rules = replace(self.rules, actions=actions, wisdom_duration=duration)
                row, _ = self.grid(rules, 10)
                self.assertEqual("Wisdom" in row["incomplete"], incomplete)

    def test_swift_judgement_counts_when_normal_judgement_is_unaffordable(self):
        actions = {**self.rules.actions, FURY: Action(120), "Judgement": Action(500, 8, False),
                   "Swift Judgement": Action(0, 60, False, threat=50)}
        rules = replace(self.rules, actions=actions)
        best, results = sp.compare(rules, 10, 25)
        self.assertEqual(best, "Hold")
        self.assertEqual(results[best].casts[:2], ((0, WISDOM), (0, "Swift Judgement")))

    def test_gear_table_marks_incomplete_wisdom_comparisons(self):
        row = dict(name="Equipped", plan="Fury", tps=10, incomplete="seal not judged")
        self.assertIn("| Equipped | Fury | 10.0 | seal not judged | — | — | — | — | — |", sp.gear_lines([row]))

    def test_gear_table_distinguishes_gross_retained_and_ending_mana(self):
        row = dict(name="Equipped", plan="Fury", tps=10, wisdom_tps=9, mana=100, kept=75, end=20, casts=[2, 1])
        self.assertIn("| Equipped | Fury | 10.0 | 9.0 | 100 | 75 | 20 | 2 | 1 |", sp.gear_lines([row]))
