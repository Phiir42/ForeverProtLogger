import unittest

import test_fpl_export
from test_model_modes import inputs_file, m
import checkout_paths  # noqa: F401  (pipeline/ and model/ on the import path)
from encounter_scores import outcomes_at_level, score_profile


def item(name, location, slot=None, *, item_id=1, unscored=None, **stats):
    return dict(name=name, item_id=item_id, equip_loc=location, slot=slot, usable=True,
                stats=stats, enchant={}, unscored=unscored or [])


class EncounterScores(unittest.TestCase):
    def test_isolated_encounter_uses_its_stats_and_pull_samples(self):
        data = inputs_file()
        items = data["items"]
        old = item("Worn", "INVTYPE_CLOAK", 15, item_id=101)
        candidate = item("Spell cape", "INVTYPE_CLOAK", item_id=102, **{"Spell power": 10})
        items.update(equipped=[old], bags=[candidate])
        pulls = [(0.2, 17.0), (0.9, 49.0)]
        profile = dict(N_MOBS=6, MOB_SPEED=3.2)
        result = score_profile(m, data, profile, pulls)
        expected = [m.model(**profile, START_MANA=mana, T_PULL=length, swaps={"swap": {"Spell power": 10}})
                    for mana, length in pulls]
        row, = result["rows"]
        self.assertIs(row["item"], candidate)
        self.assertIs(row["equipped"], old)
        self.assertAlmostEqual(row["delta"], sum(run["swaps"]["swap"]["value"] for run in expected) / len(pulls))
        self.assertAlmostEqual(result["weights"]["Spell power"],
                               sum(run["weights"]["Spell power"] for run in expected) / len(pulls))
        boss = score_profile(m, data, dict(N_MOBS=1, MOB_SPEED=3.2), pulls)
        self.assertNotAlmostEqual(row["delta"], boss["rows"][0]["delta"])

    def test_dual_slots_retain_both_scores_and_show_unmodeled_effects(self):
        data = inputs_file()
        items = data["items"]
        items["equipped"] = [item("Worn ring", "INVTYPE_FINGER", 11, item_id=103, Stamina=15)]
        ring = item("Bank ring", "INVTYPE_FINGER", item_id=104, Stamina=10, unscored=["Use: Heal"])
        items["bank"] = [ring]
        scores = score_profile(m, data, {"N_MOBS": 1}, [])
        by_slot = {row["slot"]: row for row in scores["rows"]}
        self.assertLess(by_slot[11]["delta"], 0)
        self.assertGreater(by_slot[12]["delta"], 0)
        self.assertIsNone(by_slot[12]["equipped"])
        self.assertEqual(by_slot[11]["where"], "bank")
        self.assertIn("Item effects outside score", by_slot[11]["caveats"])

    def test_known_set_loss_and_unknown_effects_are_kept_in_encounter_score(self):
        data = inputs_file()
        items = data["items"]
        items["equipped"] = [dict(item("Old shoulders", "INVTYPE_SHOULDER", 3, item_id=3), set_id=30)]
        items["bags"] = [item("New shoulders", "INVTYPE_SHOULDER", item_id=4, Stamina=1)]
        items["slots"]["INVTYPE_SHOULDER"] = [3]
        items["sets"] = [dict(set_id=30, name="Set", pieces=2, active=["Set: +50 Armor.", "Set: Grants a proc."],
                              active_lines=[dict(text="Set: +50 Armor.", pieces=2, stats={"Armor": 50}),
                                            dict(text="Set: Grants a proc.", pieces=2)])]
        scores = score_profile(m, data, {"N_MOBS": 1}, [(0.8, 35)])
        row, = scores["rows"]
        self.assertIn("Lost set effect outside score", row["caveats"])
        expected = m.model(N_MOBS=1, START_MANA=0.8, T_PULL=35, swaps={"swap": {"Stamina": 1, "Armor": -50}})
        self.assertAlmostEqual(row["delta"], expected["swaps"]["swap"]["value"])

    def test_duplicate_items_and_shared_limits_use_the_tooltip_evidence(self):
        def ring(item_id, slot, line=None):
            tooltip = [{"l": "Ring"}, {"l": "Finger"}]
            if line:
                tooltip.append({"l": line})
            return test_fpl_export.fe.item_record(
                dict(name="Ring", slot=slot, item_id=item_id, equip_loc="INVTYPE_FINGER",
                     tooltip=tooltip, **{"class": "Armor", "subclass": "Miscellaneous"}),
                test_fpl_export.CONSTS, {}, 48)

        data = inputs_file()
        data["items"].update(equipped=[ring(101, 11)], bags=[ring(101, None)])
        self.assertEqual({row["slot"] for row in score_profile(m, data, {"N_MOBS": 1}, [])["rows"]}, {11, 12})
        data["items"].update(equipped=[ring(101, 11)], bags=[ring(101, None, "Unique-Equipped")])
        self.assertEqual({row["slot"] for row in score_profile(m, data, {"N_MOBS": 1}, [])["rows"]}, {11})
        data["items"].update(equipped=[ring(101, 11, "Unique-Equipped: Test Set (1)")],
                             bags=[ring(102, None, "Unique-Equipped: Test Set (1)")])
        self.assertEqual({row["slot"] for row in score_profile(m, data, {"N_MOBS": 1}, [])["rows"]}, {11})
        for records in ("equipped", "bags"):
            data["items"][records][0].pop("equip_limit")
            data["items"][records][0]["item_id"] = 101
        self.assertEqual({row["slot"] for row in score_profile(m, data, {"N_MOBS": 1}, [])["rows"]}, {11})

    def test_plain_replacement_applies_only_crossed_set_effects(self):
        data = inputs_file()
        items = data["items"]
        old = dict(item("Old shoulders", "INVTYPE_SHOULDER", 3, Stamina=10), set_id=2135,
                   enchant={"Spell power": 5}, unscored=["Use: Test effect"])
        pieces = [
            dict(text="Set: +50 Armor.", pieces=2, stats={"Armor": 50}),
            dict(text="Set: Resolve healing.", pieces=4, effect="Krol'dok Resolve healing"),
            dict(text="Set: Grants Stamina stacks.", pieces=5),
        ]
        worn = dict(set_id=2135, name="Set", pieces=5,
                    active=[piece["text"] for piece in pieces], active_lines=pieces)
        items.update(equipped=[old], sets=[worn])
        pulls = [(0.5, 40.0)]
        profile = dict(N_MOBS=3, KROLDOK_HEAL_PER_BLOCK=15)
        result = score_profile(m, data, profile, pulls)
        self.assertEqual(result["rows"], [])
        self.assertEqual(items["bags"], [])
        self.assertEqual(result["replacements"], {
            3: dict(delta=0, caveats=["Lost set effect outside score", "Item effects outside score"])
        })

        worn.update(pieces=4, active=[piece["text"] for piece in pieces[:2]], active_lines=pieces[:2])
        result = score_profile(m, data, profile, pulls)
        expected = m.model(**profile, START_MANA=0.5, T_PULL=40,
                           swaps={"swap": {"Krol'dok Resolve healing": -15}})
        replacement = result["replacements"][3]
        self.assertAlmostEqual(replacement["delta"], expected["swaps"]["swap"]["value"])
        self.assertEqual(replacement["caveats"], ["Item effects outside score"])

    def test_plain_replacement_accounts_for_lost_hit_as_a_full_swap(self):
        data = inputs_file()
        ring = item("Hit ring", "INVTYPE_FINGER", 12, Stamina=10, **{"Hit (1%)": 1.0})
        data["items"]["equipped"] = [ring]
        result = score_profile(m, data, {"N_MOBS": 1}, [])
        expected = m.model(N_MOBS=1, swaps={"x": {"Hit (1%)": -1}})["swaps"]["x"]["value"]
        self.assertEqual(result["rows"], [])
        self.assertAlmostEqual(result["replacements"][12]["delta"], expected)
        self.assertIn("Hit loss assumes no spare melee hit", result["replacements"][12]["caveats"])


class WornValues(unittest.TestCase):
    def test_a_worn_item_is_worth_what_taking_it_off_loses(self):
        data = inputs_file()
        items = data["items"]
        cloak = item("Cloak", "INVTYPE_CLOAK", 15, item_id=201, Stamina=8, Armor=30)
        shield = item("Shield", "INVTYPE_SHIELD", 17, item_id=202, Stamina=5)
        shirt = item("Shirt", "INVTYPE_BODY", 4, item_id=203)
        items.update(equipped=[cloak, shield, shirt], bags=[])
        pulls = [(0.5, 30.0)]
        worn = score_profile(m, data, {"N_MOBS": 3}, pulls)["worn"]
        self.assertEqual(set(worn), {15, 17})
        run = m.model(N_MOBS=3, START_MANA=0.5, T_PULL=30.0, swaps={"off": {"Stamina": -8, "Armor": -30}})
        self.assertAlmostEqual(worn[15]["value"], -run["swaps"]["off"]["value"])
        self.assertGreater(worn[15]["value"], 0)
        self.assertEqual(worn[15]["caveats"], [])
        self.assertIn("Shield block chance and Holy Shield not counted", worn[17]["caveats"])

    def test_worn_values_mirror_the_swap_to_an_empty_item(self):
        data = inputs_file()
        items = data["items"]
        cloak = item("Cloak", "INVTYPE_CLOAK", 15, item_id=211, **{"Spell power": 20})
        shield = dict(item("Shield", "INVTYPE_SHIELD", 17, item_id=212, Armor=500), mithril_spike=False)
        items.update(equipped=[cloak, shield], bags=[item("Bare", "INVTYPE_CLOAK", item_id=213)])
        items["slots"]["INVTYPE_CLOAK"] = [15]
        result = score_profile(m, data, {"N_MOBS": 3}, [(0.5, 30.0)])
        row, = result["rows"]
        self.assertAlmostEqual(result["worn"][15]["value"], -row["delta"], places=6)

    def test_aura_values_drop_the_spike_of_an_unspiked_shield(self):
        def ret(spiked):
            data = inputs_file()
            shield = dict(item("Shield", "INVTYPE_SHIELD", 17, item_id=212, Armor=500), mithril_spike=spiked)
            data["items"].update(equipped=[shield], bags=[])
            return score_profile(m, data, {"N_MOBS": 3}, [(0.5, 30.0)])["auras"]["Retribution Aura"]
        # Without spike damage the rest of your threat is smaller, so Retribution Aura adds a larger share.
        self.assertGreater(ret(False), ret(True))

    def test_aura_values_do_not_depend_on_your_running_devotion_aura(self):
        def auras(kept):
            data = inputs_file()
            data["items"].update(equipped=[], bags=[])
            data["buffs"] = {"kept": kept, "removed": []}
            if kept:
                data["CHAR"]["buff_independent"]["ARMOR"]["value"] += 505
            return score_profile(m, data, {"N_MOBS": 3}, [(0.5, 30.0)])["auras"]
        devotion = [dict(name="Devotion Aura", mine=True, kind="self", effects={"armor": 505})]
        for key, value in auras([]).items():
            self.assertAlmostEqual(auras(devotion)[key], value, places=9)

    def test_resistance_aura_values_are_against_no_aura(self):
        def auras(kept, fire, logged=None):
            data = inputs_file()
            data["items"].update(equipped=[], bags=[])
            data["buffs"] = {"kept": kept, "removed": []}
            data["CHAR"]["buff_independent"]["RES_FIRE"] = {"value": fire}
            data["FIGHT"]["MAG_FIRE"] = {"value": 0.5}
            data["FIGHT"]["LOG_RES_FIRE"] = {"value": logged}
            return score_profile(m, data, {"N_MOBS": 3}, [(0.5, 30.0)])["auras"]
        aura = [dict(name="Fire Resistance Aura", mine=True, kind="self", effects={"resist_fire": 30})]
        # running the aura is the same as having no resistance while the logged hits passed 30 points
        with_aura, bare = auras(aura, 30), auras([], 0, logged=30)
        self.assertGreater(bare["Fire resistance +30"], 0)
        for key, value in bare.items():
            self.assertAlmostEqual(with_aura[key], value, places=9)
        # an unreadable resistance (0) with the aura up: the aura's points don't push it below 0
        self.assertAlmostEqual(auras(aura, 0)["Fire resistance +30"], auras([], 0, logged=0)["Fire resistance +30"])
        # an export from before your own aura's points were recorded gives no aura values
        self.assertIsNone(auras([dict(aura[0], effects={})], 30))

    def test_an_aura_value_the_model_cannot_compute_leaves_the_gear_scores(self):
        import model_modes
        from unittest import mock
        from encounter_scores import aura_values
        def fail(*args, **kwargs):
            raise m.SurvivalRateError("absorbs cover the damage")
        data = inputs_file()
        inputs = model_modes.merged(m, data, "buff_independent")[0]
        with mock.patch.object(model_modes, "swap_values", fail):
            self.assertIsNone(aura_values(m, data, inputs, [(0.5, 30.0)]))

    def test_a_worn_set_piece_counts_the_bonus_it_holds_up(self):
        data = inputs_file()
        items = data["items"]
        items["equipped"] = [dict(item("Set shoulders", "INVTYPE_SHOULDER", 3, item_id=3, Stamina=4), set_id=30)]
        items["bags"] = []
        items["sets"] = [dict(set_id=30, name="Set", pieces=2, active=["Set: +50 Armor."],
                              active_lines=[dict(text="Set: +50 Armor.", pieces=2, stats={"Armor": 50})])]
        worn = score_profile(m, data, {"N_MOBS": 1}, [(0.8, 35)])["worn"]
        run = m.model(N_MOBS=1, START_MANA=0.8, T_PULL=35, swaps={"off": {"Stamina": -4, "Armor": -50}})
        self.assertAlmostEqual(worn[3]["value"], -run["swaps"]["off"]["value"])


class ReviewFixes(unittest.TestCase):
    def test_a_candidate_that_covers_all_damage_keeps_the_encounter(self):
        data = inputs_file()
        items = data["items"]
        items["equipped"] = [item("Worn cloak", "INVTYPE_CLOAK", 15, item_id=201, Stamina=5)]
        wall = item("Wall", "INVTYPE_CLOAK", item_id=202, Armor=100000, **{"Block value": 3000})
        cape = item("Cape", "INVTYPE_CLOAK", item_id=203, Stamina=10)
        items["bags"] = [wall, cape]
        rows = {row["item"]["name"]: row for row in score_profile(m, data, {"N_MOBS": 1}, [(0.8, 35)])["rows"]}
        self.assertIn("Covers almost all damage taken", rows["Wall"]["caveats"])
        self.assertGreater(rows["Wall"]["delta"], rows["Cape"]["delta"])
        self.assertGreater(rows["Cape"]["delta"], 0)
        self.assertNotIn("Covers almost all damage taken", rows["Cape"]["caveats"])

    def test_an_encounter_above_the_pooled_level_prices_hit_against_its_enemies(self):
        data = inputs_file()
        items = data["items"]
        items["equipped"] = [item("Worn cloak", "INVTYPE_CLOAK", 15, item_id=211, Stamina=5)]
        items["bags"] = [item("Hit cape", "INVTYPE_CLOAK", item_id=212, Stamina=5, **{"Hit (1%)": 1})]
        pooled = round(m.FIGHT["MOB_LVL"])
        low = score_profile(m, data, {"N_MOBS": 1, "MOB_LVL": pooled - 3}, [])["rows"][0]["delta"]
        high = score_profile(m, data, {"N_MOBS": 1, "MOB_LVL": pooled + 3}, [])["rows"][0]["delta"]
        self.assertGreater(high, low)

    def test_formula_outcomes_are_not_moved_again(self):
        data = inputs_file()
        data["items"]["equipped"] = [item("Worn cloak", "INVTYPE_CLOAK", 15, item_id=221, Stamina=5)]
        data["items"]["bags"] = [item("Hit cape", "INVTYPE_CLOAK", item_id=222, Stamina=5, **{"Hit (1%)": 1})]
        for key in ("OWN_MISS", "MOB_DODGE", "MOB_PARRY", "JUDGE_MISS", "CONS_MISS"):
            data["ASSUMPTIONS"][key] = dict(data["ASSUMPTIONS"][key], source="formula")
        level = round(m.FIGHT["MOB_LVL"]) + 3
        scored = score_profile(m, data, {"N_MOBS": 1, "MOB_LVL": level}, [])["rows"][0]["delta"]
        plain = m.model(N_MOBS=1, MOB_LVL=level, swaps={"s": {"Hit (1%)": 1}})["swaps"]["s"]["value"]
        self.assertAlmostEqual(scored, plain)

    def test_a_level_between_two_moves_the_table_part_way(self):
        data = inputs_file()
        inputs = {"CHAR": dict(m.CHAR), "FIGHT": dict(m.FIGHT, MOB_LVL=44), "ASSUMPTIONS": dict(m.ASSUMPTIONS)}
        half, whole = outcomes_at_level(inputs, 44.5), outcomes_at_level(inputs, 45)
        for key, value in half.items():
            self.assertAlmostEqual(value - inputs["ASSUMPTIONS"][key], (whole[key] - inputs["ASSUMPTIONS"][key]) / 2)
        self.assertNotEqual(half["CONS_MISS"], inputs["ASSUMPTIONS"]["CONS_MISS"])

    def test_a_swap_that_lets_nothing_through_is_still_scored(self):
        r = m.model(N_MOBS=1, PHYS_SHARE=1.0, swaps={"wall": {"Block (1%)": 100, "Block value": 3000}})
        self.assertTrue(r["swaps"]["wall"]["saturated"])
        self.assertGreater(r["swaps"]["wall"]["value"], 0)

    def test_a_weapon_whose_absorbs_cover_the_damage_is_scored(self):
        import model_modes
        d = model_modes.merged(m, inputs_file(), "buff_independent")[0]
        d["FIGHT"].update(N_MOBS=1, MOB_RAW_HIT=200)
        fast = dict(d["CHAR"], SPEED=0.5)
        with self.assertRaises(m.SurvivalRateError):
            m.model(c=fast, f=d["FIGHT"], t=d["TALENTS"], a=d["ASSUMPTIONS"])
        vals = model_modes.swap_values(m, d, [], {"w": {}}, {"w": fast}, general=False)
        self.assertIsInstance(vals["w"], model_modes.Saturated)
