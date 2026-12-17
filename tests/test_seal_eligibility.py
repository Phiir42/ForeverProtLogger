"""Only a judged seal can replace Fury in diagnostic and live comparisons."""
from dataclasses import replace
import unittest

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from pipeline import seal_planner as sp
from pipeline import seal_events as se
from test_seal_planner import play, sheet

FIGHT = dict(MOB_LVL=50, MOB_ARMOR=3000, MOB_RAW_HIT=300, MOB_SPEED=2)


class SealEligibility(unittest.TestCase):
    def test_unaffordable_wisdom_does_not_win_for_spending_less_mana(self):
        base = sheet()
        base = replace(base, spells={**base.spells, ps.WISDOM: ps.Spell(cost=2000)})
        best, rows = sp.comparison(base, FIGHT, 10, 25)
        self.assertEqual(best, "Fury")
        self.assertEqual(rows["Wisdom"]["reason"], "seal not cast")
        self.assertEqual(rows["Hold"]["reason"], "seal not cast")

    def test_fury_judgement_before_the_switch_does_not_count(self):
        self.assertFalse(se.judged([(0, ps.FURY), (0, ps.JUDGE), (1.5, ps.WISDOM)], ps.WISDOM, 30))
        late = play("Late", seconds=20, up=True, cooldown=22)
        self.assertEqual(late.casts[0], (0, ps.WISDOM))
        self.assertFalse(se.judged(late.casts, ps.WISDOM, 30))

    def test_ready_judgement_after_late_switch_is_eligible(self):
        late = play("Late", seconds=20, up=True, cooldown=8)
        self.assertIn((8, ps.JUDGE), late.casts)
        self.assertTrue(se.judged(late.casts, ps.WISDOM, 30))

    def test_expired_seal_cannot_claim_a_later_fury_judgement(self):
        for opening in (ps.WISDOM, ps.CRUSADER):
            casts = [(0, opening), (3, ps.FURY), (4, ps.JUDGE)]
            self.assertFalse(se.judged(casts, opening, 3))

    def test_seal_must_still_be_active_at_judgement(self):
        casts = [(0, ps.WISDOM), (3, ps.JUDGE)]
        self.assertFalse(se.judged(casts, ps.WISDOM, 3))
        self.assertTrue(se.judged(casts, ps.WISDOM, 3.1))

    def test_swift_counts_when_judgement_is_unaffordable(self):
        base = sheet()
        base = replace(base, spells={**base.spells, ps.JUDGE: ps.Spell(cost=500, cooldown=8, gcd=0),
                                     ps.SWIFT: ps.Spell(cost=0, cooldown=60, gcd=0)})
        result = play("Hold", base=base)
        self.assertIn((0, ps.SWIFT), result.casts)
        self.assertTrue(se.judged(result.casts, ps.WISDOM, 30))

    def test_gear_table_marks_incomplete_wisdom_comparisons(self):
        row = dict(name="Equipped", plan="Fury", tps=10, incomplete="seal not judged")
        self.assertIn("| Equipped | Fury | 10.0 | seal not judged | — | — | — | — | — |", sp.gear_lines([row]))

    def test_gear_table_distinguishes_gross_retained_and_ending_mana(self):
        row = dict(name="Equipped", plan="Fury", tps=10, wisdom_tps=9, mana=100, kept=75, end=20, casts=[2, 1])
        self.assertIn("| Equipped | Fury | 10.0 | 9.0 | 100 | 75 | 20 | 2 | 1 |", sp.gear_lines([row]))
