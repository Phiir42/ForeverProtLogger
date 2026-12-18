import unittest

import test_fpl_export
from test_model_modes import inputs_file, m
import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import item_lines
from model.encounter_scores import score_profile


def item(name, location, slot=None, *, item_id=1, unscored=None, **stats):
    return dict(name=name, item_id=item_id, equip_loc=location, slot=slot, usable=True,
                stats=stats, enchant={}, unscored=unscored or [])


def measured_items(data):
    """Synthetic trial responses per unit, with a 100 TPS and DPS reference."""
    survival = {"Stamina": 1, "Armor": .04, "Use healing per pull": .01, "Use mana per pull": 0,
                "Spell power": 0, "spells": 0, "swings": 0}
    outcomes = {k: [0, 0, 0, 0] for k in survival}
    outcomes.update({"Use mana per pull": [0, 0, 0, -1], "Spell power": [2, 1, 0, 0]})
    data["_event_weights"] = dict(survival=survival, threat=dict.fromkeys(survival, 0), outcomes=outcomes,
                                  reference=dict(threat=100, dps=100))
    return data


class EncounterScores(unittest.TestCase):
    def test_blessings_require_an_unbuffed_reference(self):
        from model.encounter_scores import blessing_effects
        choices = {"Test": (1, {"Spell power": 5})}
        self.assertEqual(blessing_effects(m, measured_items(inputs_file()), {}, [(.8, 30)], choices), {})

    def test_missing_measurements_keep_learned_choices(self):
        from model.encounter_scores import aura_effects, blessing_effects
        learned = {"Devotion": (1032, "Armor", 505), "Ret": (10300, "Retribution Aura", 1)}
        choices = {"off": (None, {}), "Might": (1, {"Attack power": 83})}
        for data in (inputs_file(), measured_items(inputs_file())):
            rows = aura_effects(m, data, {}, [(.8, 30)], learned)
            self.assertEqual(set(rows), set(learned))
            self.assertGreater(rows["Ret"]["threat"], 0)
            blessings = blessing_effects(m, data, {}, [(.8, 30)], choices, {"Might": 50})
            self.assertGreater(blessings["Might"]["threat"], 0)
            self.assertIn("fresh", blessings["Might"])

    def test_proc_overheal_only_applies_without_measurements(self):
        from model import item_effects, event_weights
        proc = item_effects._heal({"amount": 10}, {"types": {}}, 1)
        rows = m.model(swaps={"proc": proc, "regen": {"Use healing per s": 6}})["swaps"]
        self.assertAlmostEqual(rows["proc"]["value"], rows["regen"]["value"])
        d = dict(CHAR={}, FIGHT={}, ASSUMPTIONS={},
                 event_weights={"outcomes": {"Use healing per s": [0, 0, -1, 0]}})
        self.assertEqual(event_weights.outcomes(m, d, {"proc": proc})["proc"][2], -10)

    def test_fresh_blessings_pay_before_spending_and_share_an_absolute_balance(self):
        from model.encounter_scores import blessing_effects
        data = measured_items(inputs_file())
        data["_event_weights"]["outcomes"].update({"Intellect": [0, 0, 0, -15], "Attack power": [2, 1, 0, 0],
                                                  "MP5": [0, 0, 0, -3]})
        choices = {"off": (None, {}), "Kings": (1, {"Intellect": 10}), "Might": (2, {"Attack power": 83})}
        costs = {"Kings": 70, "Might": 62}
        result = blessing_effects(m, data, {}, [(1, 1)], choices, costs)
        self.assertAlmostEqual(result["Might"]["fresh"]["sustain"], -62)
        self.assertAlmostEqual(result["Kings"]["sustain"] - result["Kings"]["fresh"]["sustain"],
                               70)
        for samples, prices in [([(1, 1), (0, 4)], costs), ([(1, 1)], {"Might": 62})]:
            rows = blessing_effects(m, data, {}, samples, choices, prices)
            self.assertTrue(all("fresh" not in row for row in rows.values()))

    def test_blessing_deltas_remove_kings_and_external_stats(self):
        from pipeline.score_tables import blessing_swaps
        snap = dict(stats=dict(UnitStat=[[100, 121]] * 5), spellbook=dict(spells=[
            dict(name="Blessing of Kings", spell_id=20217, desc="Increases total stats by 10%"),
            dict(name="Blessing of Might", spell_id=19837, desc="Melee attack power by 83"),
            dict(name="Blessing of Wisdom", spell_id=19853, desc="Restores 30 mana every 5 seconds")]))
        data = dict(buffs=dict(summary=dict(stat_mult_now=1.1),
                               removed=[dict(effects=dict(all_stats=10))],
                               kept=[dict(name="Blessing of Kings", effects=dict(stat_mult=1.1))]))
        choices = blessing_swaps(snap, data)
        self.assertAlmostEqual(choices["off"][1]["Strength"], -10)
        self.assertAlmostEqual(choices["Blessing of Kings"][1]["Intellect"], 0)
        self.assertEqual(choices["Blessing of Might"][1]["Attack power"], 83)
        self.assertEqual(choices["Blessing of Wisdom"][1]["MP5"], 30)
        data["buffs"]["kept"] = [dict(name="Blessing of Wisdom", effects={})]
        self.assertEqual(blessing_swaps(snap, data), {})
        data["buffs"]["kept"][0]["effects"]["mp5"] = 30
        self.assertEqual(blessing_swaps(snap, data)["Blessing of Wisdom"][1]["MP5"], 0)
        snap["stats"]["UnitStat"] = []
        self.assertEqual(blessing_swaps(snap, data), {})

    def test_blessings_use_the_band_measurement(self):
        from model.encounter_scores import blessing_effects
        data = measured_items(inputs_file())
        data["_event_weights"]["outcomes"].update({"Intellect": [0, 0, 0, -15], "Attack power": [2, 1, 0, 0],
                                                  "MP5": [0, 0, 0, -3]})
        choices = {"off": (None, {}), "Might": (19837, {"Attack power": 83}), "Wisdom": (19853, {"MP5": 30})}
        pulls = [(.2, 60), (1, 12)]
        results = blessing_effects(m, data, {}, pulls, choices)
        self.assertEqual(results["Might"]["speed"], 83)
        self.assertEqual(results["Might"]["threat"], 166)
        self.assertEqual(results["Wisdom"]["sustain"], 90)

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

    def test_each_row_carries_the_margin_of_its_stat_changes(self):
        from model.encounter_scores import DEFAULT_WEIGHT_ERROR, WEIGHT_ERROR, score_margin, weight_errors
        errors = weight_errors({"Stamina": 1.0, "Armor": 0.1, "Agility": 2.0, "Fire resistance": 0.0})
        self.assertEqual(errors, {"Armor": round(0.1 * WEIGHT_ERROR["Armor"], 4),
                                  "Agility": 2.0 * DEFAULT_WEIGHT_ERROR})
        self.assertAlmostEqual(score_margin(errors, {"Stamina": 30, "Armor": 100}),
                               round(10 * WEIGHT_ERROR["Armor"], 2))
        self.assertAlmostEqual(score_margin({}, {"Stamina": 5}, weapon=10), round(10 * WEIGHT_ERROR["Attack power"], 2))
        data = inputs_file()
        items = data["items"]
        items.update(equipped=[item("Worn", "INVTYPE_CLOAK", 15, item_id=101, Stamina=5)],
                     bags=[item("Armored cape", "INVTYPE_CLOAK", item_id=102, Stamina=5, Armor=60)])
        result = score_profile(m, data, dict(N_MOBS=2, MOB_SPEED=2.0), [(0.8, 30.0)])
        row, = result["rows"]
        self.assertAlmostEqual(row["margin"], round(60 * result["weight_errors"]["Armor"], 2), places=2)
        self.assertLess(row["margin"], abs(row["delta"]))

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
        self.assertIn("Unrecognized effect: Heal", by_slot[11]["caveats"])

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
            return test_fpl_export.fpl_items.item_record(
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
            3: dict(delta=0, survival=0, margin=0, caveats=["Lost set effect outside score",
                "Unrecognized effect, lost: Test effect"])
        })

        worn.update(pieces=4, active=[piece["text"] for piece in pieces[:2]], active_lines=pieces[:2])
        result = score_profile(m, data, profile, pulls)
        expected = m.model(**profile, START_MANA=0.5, T_PULL=40,
                           swaps={"swap": {"Krol'dok Resolve healing": -15}})
        replacement = result["replacements"][3]
        self.assertAlmostEqual(replacement["delta"], expected["swaps"]["swap"]["value"])
        self.assertAlmostEqual(replacement["survival"], expected["swaps"]["swap"]["survival"])
        self.assertEqual(replacement["caveats"], ["Unrecognized effect, lost: Test effect"])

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
    def test_unavailable_hypothetical_rank_keeps_other_aura_values(self):
        from unittest.mock import patch
        from model import model_modes
        from model.encounter_scores import aura_values
        data = inputs_file()
        inputs = model_modes.merged(m, data, "buff_independent")[0]
        def values(model, off, pulls, swaps, general):
            if "Nature resistance +90" in swaps:
                raise m.SurvivalRateError("covered")
            return {key: 1 for key in swaps}
        with patch.object(model_modes, "swap_values", values):
            scores = aura_values(m, data, inputs, [(1, 30)])
        self.assertNotIn("Nature resistance +90", scores)
        self.assertEqual(scores["Devotion Aura +505"], 1)
        self.assertEqual(scores["Retribution Aura"], 1)

    def test_learned_ranks_report_damage_and_prevention_independently(self):
        from model.encounter_scores import aura_effects
        data = measured_items(inputs_file())
        data["_event_weights"]["outcomes"].update({"Armor": [0, 0, -.01, 0], "Retribution Aura": [3, 2, 0, 0]})
        learned = {"Devotion Aura": (1032, "Armor", 505), "Retribution Aura": (10300, "Retribution Aura", 1)}
        effects = aura_effects(m, data, {"N_MOBS": 3}, [(.5, 30), (.8, 20)], learned)
        self.assertGreater(effects["Devotion Aura"]["survival"], 0)
        self.assertEqual(effects["Devotion Aura"]["threat"], 0)
        self.assertGreater(effects["Retribution Aura"]["threat"], effects["Retribution Aura"]["speed"])
        self.assertEqual(effects["Retribution Aura"]["spell_id"], 10300)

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
        from model import model_modes
        from unittest import mock
        from model.encounter_scores import aura_values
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


class WornEffects(unittest.TestCase):
    def test_a_weapon_counts_against_bare_hands_and_slaying_on_its_own(self):
        def scored(weapon):
            data = inputs_file()
            sword = item("Sword", "INVTYPE_WEAPONMAINHAND", 16, item_id=105,
                         unscored=["Enchanted: Beastslaying +6"], **{"Spell power": 48})
            if weapon:
                sword["weapon"] = dict(min=25, max=47, speed=1.9)
            data["items"].update(equipped=[sword], bags=[])
            return score_profile(m, data, dict(N_MOBS=3), [(0.5, 30.0)])
        with_weapon, stats_only = scored(True), scored(False)
        worn, plain = with_weapon["worn"][16], stats_only["worn"][16]
        self.assertGreater(worn["value"], plain["value"])    # damage and speed add to the spell power
        self.assertIn("Damage and speed counted against bare hands", worn["caveats"])
        self.assertNotIn("scenarios", worn)                  # the slaying enchant is valued apart from the sword
        self.assertFalse(any(c.startswith("Not counted") for c in worn["caveats"]))
        self.assertIn("Weapon damage and speed not counted", plain["caveats"])
        enchant = with_weapon["enchants"]["Beastslaying +6"]
        (scenario,) = enchant["scenarios"]
        self.assertEqual(scenario["label"], "vs beasts")
        self.assertGreater(scenario["value"], 0)
        self.assertAlmostEqual(enchant["value"], 0, places=6)
        self.assertIn("Counts only against beasts: not scored",
                      stats_only["enchants"]["Beastslaying +6"]["caveats"])

    def test_stacking_stamina_averages_over_the_pull(self):
        self.assertAlmostEqual(m.mean_stacks(20, rate=0.25), 2.5)
        self.assertAlmostEqual(m.mean_stacks(200, rate=0.25), 20 - 400 / 100)
        short = m.model(T_PULL=20, swaps={"s": {"Stacking Stamina": 1}, "t": {"Stamina": 0.23 * 20 / 2}})
        self.assertAlmostEqual(short["swaps"]["s"]["value"], short["swaps"]["t"]["value"])

    def test_fixed_stacks_cancel_on_set_loss_and_match_plain_stamina_on_gain(self):
        for count in (0, 20):
            params = dict(m.ASSUMPTIONS, FIXED_STACKS=count)
            gain = m.model(a=params, swaps={"bonus": {"Stacking Stamina": 1}, "flat": {"Stamina": count}})
            self.assertAlmostEqual(gain["swaps"]["bonus"]["value"], gain["swaps"]["flat"]["value"])
            loss = m.model(a=dict(params, STACKING_STA=1), swaps={"off": {"Stacking Stamina": -1}})
            self.assertAlmostEqual(loss["swaps"]["off"]["ln_ttd"], gain["ln_ttd"])

    def test_the_krol_dok_stacking_bonus_is_scored(self):
        from model import model_modes
        line = dict(text="(5) Set: Taking damage has a high chance to increase your Stamina by 1 for 30 sec, "
                         "stacking up to 20 times.", pieces=5, stats={})
        self.assertEqual(model_modes.set_line_stats(line), {"Stacking Stamina": 1.0})

    def test_effects_outside_the_score_name_their_situation(self):
        from model import model_modes
        self.assertEqual(model_modes.effect_caveat("Equip: Movement speed reduced by 25%."),
                         "Land movement: Movement speed reduced by 25%")
        self.assertEqual(model_modes.effect_caveat("Equip: Swim speed increased by 33%.", lost=True),
                         "Underwater, lost: Swim speed increased by 33%")
        self.assertEqual(model_modes.effect_caveat("Equip: +5 Herbalism."), "Non-combat: +5 Herbalism")
        long = model_modes.effect_caveat("Equip: Chance on hit to do something rather long-winded.")
        self.assertTrue(long.startswith("Unrecognized effect: Chance on hit") and long.endswith("…"))
        self.assertLessEqual(len(long), len("Unrecognized effect: ") + 40)


    def test_worn_stacking_stamina_is_in_the_baseline(self):
        data = inputs_file()
        line = dict(text="(5) Set: Taking damage has a high chance to increase your Stamina by 1 for 30 sec, "
                         "stacking up to 20 times.", pieces=5, stats={}, active=True)
        piece = item("Piece", "INVTYPE_HEAD", 1, item_id=106, Stamina=10)
        piece.update(set_id=7, set_lines=[line])
        candidate = item("Plain helm", "INVTYPE_HEAD", item_id=107, Stamina=16)
        data["items"]["slots"]["INVTYPE_HEAD"] = [1]
        data["items"].update(equipped=[piece], bags=[candidate],
                             sets=[dict(set_id=7, name="Set", pieces=5, active=[line["text"]], active_lines=[line])])
        profile = score_profile(m, data, dict(N_MOBS=3), [(0.5, 30.0)])
        with_set = profile["worn"][1]
        fresh, capped = with_set["scenarios"]
        self.assertEqual([fresh["label"], capped["label"]], ["at 0 Stamina stacks", "at 20 Stamina stacks"])
        self.assertGreater(capped["value"], 0)
        self.assertLess(fresh["value"], 0)
        swap, = profile["rows"]
        self.assertGreater(swap["delta"] + swap["scenarios"][0]["value"], 0)
        self.assertLess(swap["delta"] + swap["scenarios"][1]["value"], 0)
        proxy = profile["replacements"][1]
        self.assertAlmostEqual(proxy["delta"] + proxy["scenarios"][0]["value"], 0)
        data["items"]["sets"] = []
        piece.pop("set_id")
        without = score_profile(m, data, dict(N_MOBS=3), [(0.5, 30.0)])["worn"][1]
        self.assertAlmostEqual(with_set["value"] + fresh["value"], without["value"])
        self.assertNotIn("scenarios", without)
        self.assertGreater(with_set["value"], without["value"])        # taking the piece off breaks the bonus

    def test_gear_mode_puts_worn_stacking_stamina_in_the_baseline(self):
        from model import model_modes
        data = inputs_file()
        line = dict(text="(5) Set: Taking damage has a high chance to increase your Stamina by 1 for 30 sec, "
                         "stacking up to 20 times.", pieces=5, stats={}, active=True)
        data["items"]["sets"] = [dict(set_id=7, name="Set", pieces=5, active=[line["text"]], active_lines=[line])]
        d, _, _ = model_modes.merged(m, data, "buff_independent")
        self.assertEqual(d["ASSUMPTIONS"]["STACKING_STA"], 1.0)
        self.assertEqual(model_modes.merged(m, data, "recorded")[0]["ASSUMPTIONS"]["STACKING_STA"], 0.0)
        data["items"]["sets"][0]["pieces"] = 4
        self.assertEqual(model_modes.merged(m, data, "buff_independent")[0]["ASSUMPTIONS"]["STACKING_STA"], 0.0)

    def test_bare_hands_have_no_holy_strike(self):
        from model import model_modes
        bare = model_modes.weapon_char(m.CHAR, dict(min=m.CHAR["W_MIN"], max=m.CHAR["W_MAX"], speed=m.CHAR["SPEED"]),
                                       model_modes.UNARMED)
        self.assertTrue(bare["UNARMED"])
        self.assertEqual(m.model(c=bare, T_PULL=30)["dmg"]["holy_strike"], 0.0)
        self.assertGreater(m.model(c=dict(bare, UNARMED=False), T_PULL=30)["dmg"]["holy_strike"], 0.0)

    def test_an_unarmed_run_that_fails_keeps_the_stats_only_value(self):
        from model import model_modes
        from unittest import mock
        data = inputs_file()
        sword = item("Sword", "INVTYPE_WEAPONMAINHAND", 16, item_id=105, unscored=["Enchanted: Beastslaying +6"],
                     **{"Spell power": 48})
        sword["weapon"] = dict(min=25, max=47, speed=1.9)
        data["items"].update(equipped=[sword], bags=[])
        real = model_modes.swap_values

        def failing(mod, inputs, pulls, swaps, chars=None, **kw):
            if chars and 16 in chars:       # only the bare-hands state fails
                raise m.SurvivalRateError("covered")
            return real(mod, inputs, pulls, swaps, chars, **kw)
        with mock.patch.object(model_modes, "swap_values", failing):
            result = score_profile(m, data, dict(N_MOBS=3), [(0.5, 30.0)])
        worn = result["worn"][16]
        self.assertIn("Weapon damage and speed not counted", worn["caveats"])
        (scenario,) = result["enchants"]["Beastslaying +6"]["scenarios"]   # doesn't need the bare-hands state
        self.assertGreater(scenario["value"], 0)
        self.assertGreater(worn["value"], 0)

    def test_swaps_only_gives_the_same_swapped_state(self):
        swap = {"s": {"Stamina": -20, "Spell power": 30}}
        full = m.model(T_PULL=30, swaps=swap)["swaps"]["s"]
        only = m.model(T_PULL=30, swaps=swap, swaps_only=True)
        self.assertEqual(set(only), {"swaps"})
        self.assertAlmostEqual(only["swaps"]["s"]["ln_ttd"], full["ln_ttd"])
        self.assertAlmostEqual(only["swaps"]["s"]["threat"], full["threat"])

    def test_no_weapon_value_from_default_weapon_numbers(self):
        data = inputs_file()
        for k in ("W_MIN", "W_MAX", "SPEED"):
            data["CHAR"]["buff_independent"][k] = None
        sword = item("Sword", "INVTYPE_WEAPONMAINHAND", 16, item_id=105, **{"Spell power": 48})
        sword["weapon"] = dict(min=25, max=47, speed=1.9)
        data["items"].update(equipped=[sword], bags=[])
        worn = score_profile(m, data, dict(N_MOBS=3), [(0.5, 30.0)])["worn"][16]
        self.assertIn("Weapon damage and speed not counted", worn["caveats"])

    def test_a_partly_read_enchant_names_the_part_left_out(self):
        from model import model_modes
        text = "Enchanted: +7 Stamina and Water Breathing"
        boots = item("Boots", "INVTYPE_FEET", 8, item_id=107, Stamina=15)
        boots.update(enchant_partial=[text], enchant={"Stamina": 7})
        self.assertEqual(model_modes.unscored_caveats(boots),
                         ["Underwater: part of +7 Stamina and Water Breathing"])
        self.assertEqual(model_modes.unscored_caveats(boots, boots), [])
        data = inputs_file()
        data["items"].update(equipped=[boots], bags=[])
        result = score_profile(m, data, dict(N_MOBS=3), [(0.5, 30.0)])
        self.assertEqual(result["worn"][8]["caveats"], [])
        enchant = result["enchants"]["+7 Stamina and Water Breathing"]
        self.assertIn("Underwater: part of +7 Stamina and Water Breathing", enchant["caveats"])
        run = m.model(N_MOBS=3, START_MANA=0.5, T_PULL=30, swaps={"off": {"Stamina": -7}})
        self.assertAlmostEqual(enchant["value"], -run["swaps"]["off"]["value"])

    def test_an_enchant_alone_needs_no_replacement_profile(self):
        from model import model_modes
        cape = item("Cape", "INVTYPE_CLOAK", 15, item_id=107, Stamina=15)
        cape["enchant_partial"] = ["Enchanted: +7 Stamina and Water Breathing"]
        new = item("New cape", "INVTYPE_CLOAK", item_id=108, Stamina=17)
        data = inputs_file()
        data["items"].update(equipped=[cape], bags=[new])
        result = score_profile(m, data, dict(N_MOBS=3), [(0.5, 30.0)])
        self.assertNotIn(15, result["replacements"])
        d, _, _ = model_modes.merged(m, data, "buff_independent")
        row, = model_modes.evaluate_gear(m, data, d, [(0.5, 30.0)], general=False)["rows"]
        self.assertIn("not counted, scored on their own: enchants (+7 Stamina and Water Breathing on Cape)",
                      row["notes"])
        self.assertFalse(any("Water Breathing" in c for c in row["caveats"]))


class Movement(unittest.TestCase):
    def test_movement_lines_parse(self):
        self.assertEqual(item_lines.movement_line("Equip: Movement speed reduced by 25%."),
                         {"Movement speed (%)": -25.0})
        self.assertEqual(item_lines.movement_line("Equip: Swim speed increased by 33%."), {"Swim speed (%)": 33.0})
        self.assertEqual(item_lines.movement_line("Enchanted: +5 Stamina and Minor Speed Increase"),
                         {"Movement speed (%)": 4.0})
        self.assertIsNone(item_lines.movement_line("Equip: Increases mount speed by 3%."))
        self.assertIsNone(item_lines.movement_line("Equip: +5 Herbalism."))

    def test_slower_movement_costs_swings(self):
        run = m.model(T_PULL=30, swaps={"slow": {"Movement speed (%)": -25}, "fast": {"Movement speed (%)": 25},
                                       "swim": {"Swim speed (%)": -25}})["swaps"]
        self.assertLess(run["slow"]["value"], 0)
        self.assertGreater(run["fast"]["value"], 0)
        self.assertAlmostEqual(run["swim"]["value"], run["slow"]["value"])
        self.assertLess(run["fast"]["value"], -run["slow"]["value"])  # 1/speed: slowing costs more than speeding gains

    def test_a_cloak_scores_land_movement_and_shows_its_swim_speed_underwater(self):
        data = inputs_file()
        old = item("Old cape", "INVTYPE_CLOAK", 15, item_id=101, Stamina=10)
        cape = item("Hermit cape", "INVTYPE_CLOAK", item_id=102, Stamina=10,
                    unscored=["Equip: Movement speed reduced by 25%.", "Equip: Swim speed increased by 33%."])
        data["items"].update(equipped=[old], bags=[cape])
        result = score_profile(m, data, dict(N_MOBS=3), [(0.5, 30.0)])
        row, = result["rows"]
        self.assertLess(row["delta"], 0)                              # slower on land
        (scenario,) = row["scenarios"]
        self.assertEqual(scenario["label"], "underwater (swim speed +33%)")
        self.assertGreater(scenario["value"], 0)
        self.assertFalse(any("speed" in c for c in row["caveats"]))  # scored, so no caveat
        data["items"].update(equipped=[dict(cape, slot=15)], bags=[])
        worn = score_profile(m, data, dict(N_MOBS=3), [(0.5, 30.0)])["worn"][15]
        (scenario,) = worn["scenarios"]
        self.assertGreater(scenario["value"], 0)                     # worth that much more in water

    def test_underwater_values_come_from_one_evaluation_in_water(self):
        from model import model_modes
        data = inputs_file()
        old = item("Old cape", "INVTYPE_CLOAK", 15, item_id=101, Stamina=10)
        cape = item("Hermit cape", "INVTYPE_CLOAK", item_id=102, Stamina=10,
                    unscored=["Equip: Movement speed reduced by 25%.", "Equip: Swim speed increased by 33%."])
        data["items"].update(equipped=[old], bags=[cape])
        pulls = [(0.5, 30.0)]
        row, = score_profile(m, data, dict(N_MOBS=3), pulls)["rows"]
        d, _, _ = model_modes.merged(m, data, "buff_independent")
        d["FIGHT"]["N_MOBS"] = 3
        both = model_modes.swap_values(m, model_modes.in_water(d, data), pulls,
                                       {"w": {"Movement speed (%)": -25, "Swim speed (%)": 33}}, general=False)["w"]
        self.assertAlmostEqual(row["delta"] + row["scenarios"][0]["value"], both)
        self.assertGreater(both, 0)      # in water the cape is the better one

    def test_speed_is_measured_against_what_you_wear(self):
        from model import model_modes
        data = inputs_file()
        cape = item("Hermit cape", "INVTYPE_CLOAK", 15, item_id=102,
                    unscored=["Equip: Movement speed reduced by 25%.", "Equip: Swim speed increased by 33%."])
        data["items"].update(equipped=[cape], bags=[])
        d, _, _ = model_modes.merged(m, data, "buff_independent")
        self.assertEqual(d["ASSUMPTIONS"]["MOVE_PCT"], 75.0)
        self.assertEqual(model_modes.in_water(d, data)["ASSUMPTIONS"]["MOVE_PCT"], 108.0)
        # a +33 point swim bonus taken off at 133% makes moving take 133/100 as long, not 100/67
        run = m.model(T_PULL=30, MOVE_PCT=133.0, swaps={"off": {"Swim speed (%)": -33}})
        ma = m.ASSUMPTIONS["MELEE_ACTIVE"] - m.ASSUMPTIONS["MOVE_FRAC"] * (133 / 100 - 1)
        same = m.model(T_PULL=30, MELEE_ACTIVE=ma, swaps={"x": {}})
        self.assertAlmostEqual(run["swaps"]["off"]["threat"], same["swaps"]["x"]["threat"])

    def test_a_timed_speed_effect_is_not_a_lasting_bonus(self):
        from model import model_modes
        self.assertIsNone(item_lines.movement_line("Use: Movement speed increased by 50% for 10 sec."))
        self.assertIsNone(item_lines.movement_line("Chance on hit: Run speed increased by 30% for 6 sec."))
        (note,) = model_modes.unscored_caveats(dict(unscored=["Use: Movement speed increased by 50% for 10 sec."]))
        self.assertTrue(note.startswith("Land movement: Movement speed increased by 50%"))

    def test_one_failed_water_evaluation_leaves_the_others(self):
        from model import model_modes
        from unittest import mock
        data = inputs_file()
        d, _, _ = model_modes.merged(m, data, "buff_independent")
        real = model_modes.swap_values

        def failing(mod, dd, pulls, swaps, chars=None, **kw):
            if "bad" in swaps:
                raise m.SurvivalRateError("covered")
            return real(mod, dd, pulls, swaps, chars, **kw)
        with mock.patch.object(model_modes, "swap_values", failing):
            got = model_modes.water_values(m, d, data, [(0.5, 30.0)], {"bad": {"Swim speed (%)": 10},
                                                                         "good": {"Swim speed (%)": 10}}, {})
        self.assertEqual(set(got), {"good"})

    def test_a_movement_swap_differs_in_water_when_you_wear_swim_speed(self):
        from model import model_modes
        data = inputs_file()
        cape = item("Hermit cape", "INVTYPE_CLOAK", 15, item_id=102, unscored=["Equip: Swim speed increased by 33%."])
        data["items"].update(equipped=[cape], bags=[])
        self.assertTrue(model_modes.differs_in_water({"Movement speed (%)": -8}, data))
        self.assertFalse(model_modes.differs_in_water({"Stamina": 5}, data))
        data["items"]["equipped"] = []
        self.assertFalse(model_modes.differs_in_water({"Movement speed (%)": -8}, data))
        self.assertEqual(model_modes.swim_label({}), "underwater")

    def test_faster_movement_never_swings_more_than_always(self):
        fast = m.model(T_PULL=30, MELEE_ACTIVE=1.0, swaps={"f": {"Movement speed (%)": 33}, "z": {}})["swaps"]
        self.assertAlmostEqual(fast["f"]["threat"], fast["z"]["threat"])

    def test_conditional_speed_lines_stay_unscored(self):
        for text in ("Equip: Mounted movement speed increased by 3%.",
                     "Equip: Movement speed increased by 15% while stealthed.",
                     "Equip: Run speed increased by 10% when below 20% health."):
            self.assertIsNone(item_lines.movement_line(text), text)
        self.assertEqual(item_lines.movement_line("Enchanted: Minor Speed Increase"), {"Movement speed (%)": 4.0})

    def test_measured_melee_above_one_is_kept_and_mount_speed_is_labeled(self):
        from model import model_modes
        run = m.model(T_PULL=30, MELEE_ACTIVE=1.25, swaps={"slow": {"Movement speed (%)": -25}, "z": {}})["swaps"]
        self.assertLess(run["slow"]["value"], 0)
        self.assertEqual(model_modes.effect_caveat("Equip: Mounted movement speed increased by 3%."),
                         "Mounted, not in combat: Mounted movement speed increased by 3%")
