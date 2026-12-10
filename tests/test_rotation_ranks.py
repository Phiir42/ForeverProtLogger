"""Tests of pipeline/rotation_ranks.py: Consecration rank estimates from the current tooltips and their spell power
coefficients."""

import sys
import unittest
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "pipeline"), str(root / "model")]
from rotation_ranks import consecration_ranks
from rotation_search import Action, GROUND, RotationRules


def snapshot(level, sp, amounts):
    ranks = []
    for rank, spell_id, mana, extra, added in zip((1, 2, 3), (26573, 20116, 20922),
                                                 (122, 212, 288), (16, 24, 48), amounts, strict=True):
        text = (f"Consecrates the land beneath the Paladin, doing {extra} Holy damage over 8 sec to enemies who enter "
                f"the area. The first 4 enemies who enter the area will take an additional {added} damage over 8 sec.")
        ranks.append(dict(name=GROUND, rank=f"Rank {rank}", spell_id=spell_id, desc=text,
                          cost=[dict(name="MANA", cost=mana)], base_cd=[8000, 1500]))
    return dict(header=dict(level=level), stats={"GetSpellBonusDamage": [0, sp]}, spellbook=dict(spells=ranks))


class ConsecrationRanksTest(unittest.TestCase):
    def setUp(self):
        self.rules = RotationRules(400, {GROUND: Action(288, 8)},
                                   consecration_primary_threat_per_tick=50, consecration_extra_threat_per_tick=15,
                                   consecration_crusader_threat_per_tick=9)
        self.reference = snapshot(48, 67, (55, 79, 111))
        self.history = [snapshot(47, 67, (55, 79, 111)), snapshot(47, 83, (60, 84, 116))]
        self.low = f"{GROUND} (Rank 1)"

    def test_rank_uses_current_tooltip_ratio_and_within_level_coefficient(self):
        ranked, evidence = consecration_ranks(self.reference, self.rules, history=self.history)
        self.assertEqual(set(ranked), {self.low, f"{GROUND} (Rank 2)"})
        low = ranked[self.low]
        self.assertEqual((low.cost, low.cooldown, low.gcd, low.family), (122, 8, 1.5, GROUND))
        self.assertAlmostEqual(low.ground_primary_threat_per_tick, 50 * 71 / 159)
        self.assertAlmostEqual(low.ground_extra_threat_per_tick, 15 / 3)
        self.assertAlmostEqual(low.ground_crusader_threat_per_tick, 9)
        self.assertEqual(evidence[self.low]["coefficient"]["level"], 47)
        self.assertEqual(evidence[self.low]["coefficient"]["rounding_range"], [0.03125, 0.046875])

    def test_missing_or_conflicting_reference_slopes_are_not_transferred_silently(self):
        ranked, evidence = consecration_ranks(self.reference, self.rules, history=self.history[:1])
        self.assertEqual(ranked[self.low].ground_crusader_threat_per_tick, 0)
        self.assertIsNone(evidence[self.low]["coefficient"])
        self.assertIn("omitted", evidence[self.low]["crusader_note"])
        ranked, evidence = consecration_ranks(self.reference, self.rules, history=self.history[:1], spell_power=83)
        self.assertFalse(ranked)
        self.assertIn("No comparable damage", evidence[self.low]["reason"])

    def test_replay_different_spell_power_adjusts_all_rank_tooltip_estimates(self):
        ranked, _ = consecration_ranks(self.reference, self.rules, history=self.history, spell_power=83)
        self.assertAlmostEqual(ranked[self.low].ground_primary_threat_per_tick, 50 * 76 / 164)
