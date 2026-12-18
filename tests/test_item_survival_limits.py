"""An item can cover the remaining damage on just one pull or in just one slot."""
import json
import unittest
from unittest.mock import patch

from test_encounter_scores import item
from test_model_modes import inputs_file, m
from model.encounter_scores import score_profile


# These cases pin incoming damage close to what absorbs and healing cover. Touch of the Grave's heal is left out
# (as for a character without the racial) so each case tests its own mechanism; tests/test_touch_heal.py covers it.
_no_grave = None


def setUpModule():
    global _no_grave
    _no_grave = patch.dict(m.ASSUMPTIONS, GRAVE=False)
    _no_grave.start()


def tearDownModule():
    _no_grave.stop()


class ItemSurvivalLimits(unittest.TestCase):
    def setUp(self):
        self.data = inputs_file()
        self.items = self.data["items"]
        self.fight = dict(N_MOBS=1, MOB_RAW_HIT=150)
        self.pulls = [(0.8, 10)]

    def profile(self):
        result = score_profile(m, self.data, self.fight, self.pulls)
        json.dumps(result, allow_nan=False)
        return result

    def test_zero_net_damage_in_one_ring_slot_keeps_the_other_slot(self):
        worn = item("Worn", "INVTYPE_FINGER", 11, item_id=1, **{"Spell power": 40})
        ring = item("New", "INVTYPE_FINGER", item_id=2, **{"Spell power": 50})
        self.items.update(equipped=[worn], bank=[ring])
        outcomes = m.model(**self.fight, START_MANA=0.8, T_PULL=10, swaps_only=True, threat_only=True,
                           swaps={11: {"Spell power": 10}, 12: {"Spell power": 50}})["swaps"]
        self.assertGreater(outcomes[11]["net_dtps"], 0)
        self.assertEqual(outcomes[12]["net_dtps"], 0)
        result = self.profile()
        row, = result["rows"]
        self.assertIs(row["item"], ring)
        self.assertIs(row["equipped"], worn)
        self.assertEqual((row["slot"], row["where"]), (11, "bank"))
        expected = m.model(**self.fight, START_MANA=0.8, T_PULL=10, swaps={11: {"Spell power": 10}})
        self.assertAlmostEqual(row["delta"], expected["swaps"][11]["value"])
        self.assertEqual(result["gear"]["objectives"]["balanced"]["slots"], [11])
        self.assertEqual(result["gear"]["objectives"]["damage"]["slots"], [12])
        self.assertEqual(result["gear"]["objectives"]["survival"]["slots"], [12])

    def test_healing_covers_only_the_short_pull(self):
        self.fight = dict(N_MOBS=1)
        self.pulls = [(0.8, 40), (0.8, 5)]
        self.items["slots"]["INVTYPE_TRINKET"] = [13, 14]
        heal = dict(item("Heal", "INVTYPE_TRINKET", item_id=2), use_effect=dict(heal=120, cooldown_s=60))
        self.items["bags"] = [item("Cape", "INVTYPE_CLOAK", item_id=3, Stamina=8)]
        expected = self.profile()
        self.items["bags"].append(heal)
        result = self.profile()
        for key in ("rows", "weights", "auras"):
            self.assertEqual(result[key], expected[key])
        self.assertEqual(result["gear"], score_profile(m, self.data, self.fight, self.pulls, sets_only=True))
        self.pulls = self.pulls[:1]
        self.assertEqual({r["slot"] for r in self.profile()["rows"]}, {13, 14, 15})

    def test_full_weapon_swap_is_finite_even_when_speed_alone_covers_the_damage(self):
        old = dict(item("Old", "INVTYPE_WEAPONMAINHAND", 16, item_id=1, **{"Spell power": 40}),
                   weapon=dict(min=25, max=47, speed=1.9))
        fast = dict(item("Fast", "INVTYPE_WEAPONMAINHAND", item_id=2), weapon=dict(min=23, max=40, speed=1.6))
        self.items.update(equipped=[old], bags=[fast])
        # Under "danger" this short pull against one weak enemy counts little survival and the swap's threat
        # change decides; "log" keeps the case where the swap's survival gain makes it the upgrade.
        self.data["ASSUMPTIONS"]["SURVIVAL_MEASURE"] = dict(value="log", source="test")
        result = self.profile()
        row, = result["rows"]
        self.assertEqual(result["gear"]["slots"], [16])
        self.assertAlmostEqual(row["delta"], result["gear"]["delta"])

    def test_unavailable_spare_hit_estimate_keeps_the_actual_swap(self):
        # From 148.2 to 149.2 a hit, the spare spell power covers the incoming damage and the swap that also loses
        # 1% hit does not.
        self.fight.update(MOB_RAW_HIT=148.7, OWN_MISS=0, JUDGE_MISS=0, CONS_MISS=0)
        old = item("Hit cape", "INVTYPE_CLOAK", 15, item_id=1, **{"Hit (1%)": 1})
        new = item("Spell cape", "INVTYPE_CLOAK", item_id=2, **{"Spell power": 36})
        self.items.update(equipped=[old], bags=[new])
        with self.assertRaises(m.SurvivalRateError):
            m.model(**self.fight, START_MANA=0.8, T_PULL=10, swaps={"spare": new["stats"]})
        row, = self.profile()["rows"]
        self.assertIn("Hit loss assumes no spare hit", row["caveats"])
        expected = m.model(**self.fight, START_MANA=0.8, T_PULL=10,
                           swaps={15: {"Spell power": 36, "Hit (1%)": -1}})
        self.assertAlmostEqual(row["delta"], expected["swaps"][15]["value"])

    def test_removing_a_speed_penalty_can_make_both_worn_and_replacement_values_unavailable(self):
        self.fight["MOVE_FRAC"] = 0.5
        slow = item("Slow cape", "INVTYPE_CLOAK", 15, item_id=3,
                    unscored=["Equip: Movement speed reduced by 25%.", "Equip: Swim speed increased by 10%."])
        ring = item("Ring", "INVTYPE_FINGER", 11, item_id=1, Stamina=5, **{"Hit (1%)": 1})
        self.items.update(equipped=[slow, ring])
        result = self.profile()
        self.assertEqual(set(result["worn"]), {11})
        self.assertEqual(set(result["replacements"]), {11})
        self.assertGreater(result["worn"][11]["value"], 0)
        self.assertLess(result["replacements"][11]["delta"], 0)

    def test_unavailable_weapon_removal_omits_its_slaying_scenario(self):
        self.fight.update(MOB_RAW_HIT=145, MOVE_FRAC=0.8)
        sword = item("Sword", "INVTYPE_WEAPONMAINHAND", 16, item_id=1,
                     unscored=["Enchanted: Beastslaying +6", "Equip: Movement speed reduced by 25%."])
        sword["weapon"] = dict(min=25, max=47, speed=1.9)
        self.items["equipped"] = [sword]
        self.assertEqual(self.profile()["worn"], {})

    def test_other_item_errors_still_propagate(self):
        self.items["bags"] = [item("Unknown", "INVTYPE_CLOAK", **{"Unknown stat": 5})]
        with self.assertRaisesRegex(ValueError, "unknown stat"):
            self.profile()

    def test_covered_baseline_still_requires_the_sets_only_fallback(self):
        self.items["bags"] = [item("Cape", "INVTYPE_CLOAK", Stamina=5)]
        self.fight["ABSORB_EFF"] = 100
        with self.assertRaises(m.SurvivalRateError):
            self.profile()
        plan = score_profile(m, self.data, self.fight, self.pulls, sets_only=True)
        self.assertNotIn("balanced", plan["objectives"])
