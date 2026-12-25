"""Compare the optimizer with independent whole-loadout model runs."""
import math
import unittest

from test_encounter_scores import item
from test_model_modes import inputs_file, m
from model.encounter_scores import score_profile
from model import item_effects
from model import model_modes as mm


class GearSets(unittest.TestCase):
    pulls = [(0.8, 35), (0.4, 18)]

    def setUp(self):
        self.data = inputs_file()
        self.items = self.data["items"]
        self.items["equipped"] = [item("Old back", "INVTYPE_CLOAK", 15, item_id=10, Stamina=6),
                                  item("Old shoulders", "INVTYPE_SHOULDER", 3, item_id=11, Stamina=6)]
        self.back = item("Cape", "INVTYPE_CLOAK", item_id=12, Stamina=5)
        self.shoulders = item("Mantle", "INVTYPE_SHOULDER", item_id=13, Stamina=5)
        self.items.update(bags=[self.back], bank=[self.shoulders])

    def score(self):
        return score_profile(m, self.data, {}, self.pulls)["gear"]

    def test_review_excludes_both_ring_positions_but_keeps_the_other_copy(self):
        self.items["slots"]["INVTYPE_FINGER"] = [11, 12]
        ring = item("Ring", "INVTYPE_FINGER", item_id=80, Stamina=10)
        ring.update(bag=0, bag_slot=1, equip_limit={"group": "Ring", "count": 1})
        self.items["bags"] = [ring]
        self.assertNotIn("copies", self.score())
        self.data["_compare_copies"] = True
        only = next(r for r in self.score()["copies"] if r["goal"] == "balanced")
        self.assertGreater(only["best"], 0)
        self.assertEqual((only["fallback"], only["swaps"]), (0, 0))
        self.items["bank"].append(dict(ring, bag_slot=2))
        tied = next(r for r in self.score()["copies"] if r["goal"] == "balanced")
        self.assertEqual((tied["source"], tied["slot"]), ("bags", 1))
        self.assertEqual((tied["fallback"], tied["swaps"]), (tied["best"], 1))

    def test_three_pieces_unlock_a_set_when_all_pairs_lose(self):
        self.items["slots"]["INVTYPE_FEET"] = [8]
        self.items["equipped"].append(item("Old boots", "INVTYPE_FEET", 8, item_id=15, Stamina=6))
        self.items["bank"].append(item("Boots", "INVTYPE_FEET", item_id=16, Stamina=5))
        for candidate in [*self.items["bags"], *self.items["bank"]]:
            candidate.update(link=f"item:{candidate['item_id']}", set_id=77, set_name="Test", set_lines=[
                dict(text="(3) Set: Stamina", stats={"Stamina": 20})])
        plan = self.score()
        self.assertTrue(plan["exact"])
        self.assertEqual(plan["tested"], 7)
        self.assertEqual(plan["slots"], [15, 3, 8])
        self.assertEqual(plan["objectives"]["survival"]["slots"], plan["slots"])
        self.assertEqual(plan["objectives"]["damage"]["slots"], [])
        self.assertEqual(sum("Gain Test" in line for line in plan["lines"]), 1)
        from pipeline import score_tables as scores
        uses = scores.selected_loadouts([dict(label="Boss", gear=plan)])
        self.assertEqual(set(uses), {scores.item_key(f"item:{i}") for i in (12, 13, 16)})
        self.assertIn("balanced", uses[scores.item_key("item:13")]["summary"])
        self.assertIn("Boss, survival set (3 swaps)", uses[scores.item_key("item:12")]["details"][1])
        self.assertNotIn("selected", plan)
        self.data["_compare_copies"] = True
        rows = [r for r in self.score()["copies"] if r["goal"] == "balanced"]
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(r["fallback"] == 0 and r["best"] == plan["delta"] for r in rows))

    def test_smelting_pants_never_enter_combat_sets(self):
        self.items["slots"]["INVTYPE_LEGS"] = [7]
        pants = item("Smelting Pants", "INVTYPE_LEGS", item_id=5199, Stamina=80, Spirit=5)
        self.items.update(bags=[], bank=[pants])
        for measured in (False, True):
            if measured:
                from test_encounter_scores import measured_items
                measured_items(self.data)
            for sets_only in (False, True):
                result = score_profile(m, self.data, {}, self.pulls, sets_only=sets_only)
                gear = result if sets_only else result["gear"]
                self.assertEqual(gear["tested"], 0)
                self.assertFalse(gear["selected"])
                if not sets_only:
                    self.assertFalse(result["rows"])
        pants["item_id"] = 51990
        self.assertEqual(self.score()["slots"], [7])

    def test_small_mana_changes_retain_the_sign(self):
        from model import gear_sets
        self.assertEqual([gear_sets.mana_change(n) for n in [0, .001, -.001, .2, -1.4, 100]],
                         ["unchanged", "up by less than 0.1", "down by less than 0.1", "+0.2", "-1.4", "+100"])

    def test_limited_search_keeps_full_sets_and_reports_the_limit(self):
        from unittest.mock import patch
        for r in (self.back, self.shoulders):
            r["stats"] = {"Stamina": 20}
        with patch("model.gear_sets.EXACT_LIMIT", 1):
            plan = self.score()
        self.assertFalse(plan["exact"])
        self.assertEqual(plan["slots"], [15, 3])

    def test_limited_search_reaches_a_set_that_loses_until_its_last_piece(self):
        from unittest.mock import patch
        self.items["slots"].update(INVTYPE_FEET=[8], INVTYPE_NECK=[2])
        self.items["equipped"].append(item("Old boots", "INVTYPE_FEET", 8, item_id=15, Stamina=6))
        boots = item("Boots", "INVTYPE_FEET", item_id=16, Stamina=5)
        for candidate in (self.back, self.shoulders, boots):
            candidate.update(set_id=77, set_name="Test", set_lines=[
                dict(text="(3) Set: Stamina", stats={"Stamina": 20})])
        self.items.update(bags=[item("Necklace", "INVTYPE_NECK", item_id=17, Stamina=3), self.back],
                          bank=[self.shoulders, boots])
        with patch("model.gear_sets.EXACT_LIMIT", 1), patch("model.gear_sets.BEAM_PER_GOAL", 1):
            plan = self.score()
        self.assertFalse(plan["exact"])
        self.assertEqual(plan["slots"], [2, 15, 3, 8])

    def test_mana_fallback_respects_the_threat_floor(self):
        from unittest.mock import patch

        def search(options, *args):
            return [((o,), dict(mana=gain, threat=threat, damage=0, survival=0, balanced=0))
                    for o, gain, threat in zip(options, (30, 25, 15), (0, -1.01, -1))], False

        self.items["bank"].append(dict(self.back, name="Third cape"))
        self.data["_compare_copies"] = True
        with patch("model.gear_sets.search", search):
            plan = self.score()
        self.assertFalse(plan["exact"])
        row, = plan["copies"]
        self.assertEqual((row["goal"], row["best"], row["fallback"]), ("mana", 30, 15))

    def test_nonfinite_survival_still_compares_damage(self):
        self.back["stats"] = {"Spell power": 30}
        plan = score_profile(m, self.data, {"ABSORB_EFF": 100, "PHYS_SHARE": 1},
                             self.pulls, sets_only=True)
        self.assertNotIn("balanced", plan["objectives"])
        self.assertNotIn("survival", plan["objectives"])
        self.assertEqual(plan["objectives"]["damage"]["slots"], [15])
        self.assertEqual(plan["objectives"]["threat"]["slots"], [15])

    def test_pair_gains_set_once_even_when_both_singles_lose(self):
        for candidate in (self.back, self.shoulders):
            candidate.update(set_id=77, set_name="Test", set_lines=[
                dict(text="(2) Set: Stamina", stats={"Stamina": 14}),
                dict(text="(2) Set: Proc")])
        plan = self.score()
        self.assertEqual(plan["tested"], 3)
        self.assertEqual(plan["slots"], [15, 3])
        self.assertIn("Gain Test (2) Set: Proc (outside score)", plan["lines"])
        self.assertIn("Mantle (bank)", " ".join(plan["lines"]))
        expected, ttd = [], []
        d = mm.merged(m, self.data, "buff_independent")[0]
        for start, length in self.pulls:
            base = m.model(c=d["CHAR"], f=d["FIGHT"], t=d["TALENTS"], a=d["ASSUMPTIONS"],
                           START_MANA=start, T_PULL=length, swaps={"pair": {"Stamina": 12}})
            pair = base["swaps"]["pair"]
            expected.append(pair["value"])
            ttd.append(100 * math.expm1((pair["ln_ttd"] - base["ln_ttd"]) / 100))
        self.assertAlmostEqual(plan["delta"], sum(expected) / 2)
        self.assertAlmostEqual(plan["survival_pct"], sum(ttd) / 2)

    def test_pair_loses_two_thresholds(self):
        for old in self.items["equipped"]:
            old.update(set_id=77, set_name="Test", set_lines=[
                dict(text="(1) Set: Stamina", stats={"Stamina": 2}),
                dict(text="(2) Set: Armor", stats={"Armor": 10})])
        for r in (self.back, self.shoulders):
            r["stats"]["Stamina"] = 25
        plan = self.score()
        self.assertEqual(len([line for line in plan["lines"] if line.startswith("Lose Test")]), 2)
        d = mm.merged(m, self.data, "buff_independent")[0]
        self.assertAlmostEqual(plan["delta"], mm.swap_values(
            m, d, self.pulls, {0: {"Stamina": 36, "Armor": -10}}, general=False)[0])

    def test_unique_group_can_move_between_slots(self):
        limit = dict(group="shared", count=1)
        self.items["equipped"][1]["equip_limit"] = limit
        self.back.update(equip_limit=limit, stats={"Stamina": 30})
        plan = self.score()
        self.assertEqual(plan["tested"], 2)
        self.assertEqual(plan["slots"], [15, 3])
        self.shoulders["equip_limit"] = limit
        self.assertEqual(self.score()["slots"], [])

    def test_one_ring_cannot_fill_both_slots_and_hypothetical_loot_is_excluded(self):
        ring = item("Ring", "INVTYPE_FINGER", item_id=42, Stamina=10)
        self.items.update(bags=[ring, dict(self.back, _hypothetical=True, stats={"Stamina": 100})], bank=[])
        plan = self.score()
        self.assertEqual(plan["tested"], 2)
        self.assertEqual(plan["slots"], [11])
        ring["equip_limit"] = False
        self.items["bank"].append(dict(ring))
        self.assertEqual(self.score()["slots"], [11, 12])

    def test_a_set_states_the_long_cooldown_uses_it_counts_on(self):
        text = ("Use: Creates a cloud of poison in a 0 yard radius around the caster. Enemies inside the cloud suffer "
                "140 Nature damage every 2 sec.  Lasts for 20 sec. (10 Min Cooldown)")
        self.items["slots"]["INVTYPE_TRINKET"] = [13, 14]
        essence = dict(item("Essence", "INVTYPE_TRINKET", item_id=90), effects=item_effects.parse(text))
        self.items.update(bags=[essence], bank=[])

        def lines(band, mobs):
            gear = score_profile(m, self.data, {"USE_BAND": band, "N_MOBS": mobs}, self.pulls)["gear"]
            return [line for line in gear["lines"] if line.startswith("Counts on using")]
        line, = lines("5+", 4)
        self.assertRegex(line, r"^Counts on using Essence in about 1 in 5 of these pulls, on 4 enemies for all 20 s\. "
                               r"The use is worth \d+\.\d Stamina equivalents$")
        # The policy spends no use on a single enemy, so nothing there counts on one.
        self.assertEqual(lines("1", 1), [])
        # Worn and kept, the set's score still counts on it.
        self.items["equipped"].append(dict(essence, slot=13))
        self.items["bags"] = [self.back]
        self.assertEqual(lines("5+", 4), [line])

    def test_a_weapon_swap_counts_the_enchant_it_loses(self):
        def enchanted(record, key, text):
            return dict(record, link=f"item:{record['item_id']}:{key}", unscored=[text], effects=item_effects.parse(text))
        old = dict(item("Sword", "INVTYPE_WEAPONMAINHAND", 16, item_id=70), weapon=dict(min=40, max=60, speed=2))
        axe = dict(old, item_id=71, name="Axe", slot=None, weapon=dict(min=85, max=105, speed=2.2), link="item:71:0")
        self.items["equipped"].append(enchanted(old, 803, "Enchanted: Fiery Weapon"))
        self.items["bags"] = []

        def score(new):
            self.items["bank"] = [new]
            return self.score()
        bare, same = score(axe), score(enchanted(axe, 803, "Enchanted: Fiery Weapon"))
        self.assertIn("Counts losing Fiery Weapon on Sword", bare["lines"])
        self.assertNotIn("Fiery Weapon", " ".join(same["lines"]))
        self.assertGreater(same["delta"], bare["delta"] + 1)
        self.assertIn("Counts losing Fiery Weapon on Sword and gaining Crusader on Axe",
                      score(enchanted(axe, 1900, "Enchanted: Crusader"))["lines"])
        # An enchant that adds weapon damage has no stat change to count.
        self.assertIn("Not counted: you lose Fiery Weapon on Sword and gain Weapon Damage +4 on Axe",
                      score(enchanted(axe, 805, "Enchanted: Weapon Damage +4"))["lines"])
        # A slightly better weapon stays in the bags until it has the enchant too.
        axe["weapon"] = dict(min=44, max=64, speed=2)
        self.assertEqual(score(axe)["slots"], [])
        self.assertEqual(score(enchanted(axe, 803, "Enchanted: Fiery Weapon"))["slots"], [16])

    def test_weapon_and_armor_use_the_new_weapon_sheet(self):
        old = dict(item("Sword", "INVTYPE_WEAPONMAINHAND", 16, item_id=70),
                   weapon=dict(min=40, max=60, speed=2))
        new = dict(old, item_id=71, name="Axe", weapon=dict(min=65, max=85, speed=2.2))
        self.items["equipped"].append(old)
        self.items["bank"] = [new]
        self.back.update(stats={"Stamina": 13}, enchant={"Agility": 8})   # the enchant stays out of the swap
        plan = self.score()
        d = mm.merged(m, self.data, "buff_independent")[0]
        char = mm.weapon_char(d["CHAR"], old["weapon"], new["weapon"])
        self.assertEqual(plan["slots"], [15, 16])
        self.assertGreater(plan["threat_pct"], 0)
        self.assertAlmostEqual(plan["delta"], mm.swap_values(
            m, d, self.pulls, {0: {"Stamina": 7}}, {0: char}, general=False)[0])
