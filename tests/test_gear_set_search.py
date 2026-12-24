"""Inventory constraints and ranking for complete encounter loadouts."""
import unittest
from unittest.mock import patch

from test_encounter_scores import item, measured_items
from test_model_modes import inputs_file, m
from pipeline.generated import lua
from model.encounter_scores import encounter_inputs, score_profile
from model import gear_sets as gs


def option(index, slot, **fields):
    return dict(i=index, slot=slot, item=dict(item_id=index + 100, **fields))


def indices(plan):
    return tuple(o["i"] for o in plan)


# These cases pin incoming damage close to what absorbs and healing cover. Touch of the Grave's heal is left out
# (as for a character without the racial) so each case tests its own mechanism; tests/test_touch_heal.py covers it.
_no_grave = None


def setUpModule():
    global _no_grave
    _no_grave = patch.dict(m.ASSUMPTIONS, GRAVE=False)
    _no_grave.start()


def tearDownModule():
    _no_grave.stop()


class EquipmentLimits(unittest.TestCase):
    def test_one_change_per_slot_and_per_copy(self):
        self.assertFalse(gs.legal([option(0, 11), option(1, 11)], {}))
        self.assertFalse(gs.legal([option(0, 13), option(0, 14)], {}))

    def test_worn_unique_limit_wins_over_incomplete_bag_tooltip(self):
        worn = {11: dict(item_id=100, equip_limit=dict(group=None, count=1))}
        self.assertFalse(gs.legal([option(0, 12, equip_limit=False)], worn))
        self.assertTrue(gs.legal([option(0, 11, equip_limit=False)], worn))

    def test_shared_limit_counts_kept_and_replaced_pieces(self):
        limit = dict(group="family", count=2)
        worn = {15: dict(item_id=55, equip_limit=limit)}
        pair = [option(0, 13, equip_limit=limit), option(1, 14, equip_limit=limit)]
        self.assertFalse(gs.legal(pair, worn))
        self.assertTrue(gs.legal([*pair, option(2, 15)], worn))
        pair[0]["item"]["equip_limit"] = dict(group="family", count=1)
        self.assertFalse(gs.legal([*pair, option(2, 15)], worn))

    def test_limited_search_can_exchange_unique_groups_in_either_order(self):
        data = inputs_file()
        a, b = (dict(group=name, count=1) for name in ("a", "b"))
        cape, mantle = "INVTYPE_CLOAK", "INVTYPE_SHOULDER"
        worn = [dict(item("Old back", cape, 15, item_id=1), equip_limit=a),
                dict(item("Old shoulders", mantle, 3, item_id=2), equip_limit=b)]
        bags = [dict(item("Back", cape, item_id=3, Stamina=10), equip_limit=b),
                dict(item("Shoulders", mantle, item_id=4, Stamina=10), equip_limit=a)]
        for order in (bags, bags[::-1]):
            data["items"].update(equipped=worn, bags=order)
            with patch.object(gs, "EXACT_LIMIT", 1):
                plan = score_profile(m, data, {}, [(0.8, 35)], sets_only=True)
            self.assertFalse(plan["exact"])
            self.assertEqual(plan["tested"], 1)
            self.assertCountEqual(plan["slots"], [15, 3])

    def test_limited_search_can_free_a_unique_group_in_either_order(self):
        data = inputs_file()
        limit = dict(group="shared", count=1)
        cape, mantle = "INVTYPE_CLOAK", "INVTYPE_SHOULDER"
        worn = [item("Old back", cape, 15, item_id=10, Stamina=6),
                dict(item("Old shoulders", mantle, 3, item_id=11, Stamina=6), equip_limit=limit)]
        bags = [dict(item("Back", cape, item_id=12, Stamina=30), equip_limit=limit),
                item("Shoulders", mantle, item_id=13, Stamina=5)]
        for order in (bags, bags[::-1]):
            data["items"].update(equipped=worn, bags=order)
            exact = score_profile(m, data, {}, [(0.8, 35)], sets_only=True)
            with patch.object(gs, "EXACT_LIMIT", 1):
                plan = score_profile(m, data, {}, [(0.8, 35)], sets_only=True)
            self.assertFalse(plan["exact"])
            self.assertEqual(plan["tested"], 2)
            self.assertCountEqual(plan["slots"], [15, 3])
            self.assertAlmostEqual(plan["delta"], exact["delta"])

    def test_paired_slots_reach_set_threshold_before_pruning(self):
        for loc, slots in (("INVTYPE_FINGER", [11, 12]), ("INVTYPE_TRINKET", [13, 14])):
            with self.subTest(loc=loc):
                data = inputs_file()
                data["items"]["slots"][loc] = slots
                candidates = [item("Single", loc, item_id=1, Stamina=10)]
                for i in (2, 3):
                    candidates.append(dict(item(f"Piece {i}", loc, item_id=i, Stamina=1), set_id=77,
                                           set_lines=[dict(text="(2) Set: Stamina", stats={"Stamina": 30})]))
                data["items"]["bags"] = candidates
                expected = score_profile(m, data, {}, [(0.8, 35)], sets_only=True)
                with patch.object(gs, "EXACT_LIMIT", 1), patch.object(gs, "BEAM_PER_GOAL", 1):
                    plan = score_profile(m, data, {}, [(0.8, 35)], sets_only=True)
                self.assertEqual(plan["slots"], slots)
                self.assertAlmostEqual(plan["delta"], expected["delta"])
                self.assertIn("Piece 2", " ".join(plan["lines"]))
                self.assertIn("Piece 3", " ".join(plan["lines"]))


class CandidateRanking(unittest.TestCase):
    def limited(self, inventory, metrics, width=1):
        def evaluate(plans):
            return [(p, metrics(indices(p))) for p in plans]
        with patch.object(gs, "EXACT_LIMIT", 1), patch.object(gs, "BEAM_PER_GOAL", width):
            rows, exact = gs.search(inventory, {}, evaluate, 1)
        self.assertFalse(exact)
        return {indices(p) for p, _ in rows}

    def test_mana_keeps_a_feasible_plan_at_the_threat_floor(self):
        def metrics(ids):
            return [dict(mana=90, threat=-1.01, survival=2), dict(mana=60, threat=-1.000000000000004, survival=-2),
                    dict(mana=0, threat=10, survival=-3), dict(mana=10, threat=0, survival=0)][ids[0]]
        plans = self.limited([option(i, 15) for i in range(3)] + [option(3, 3)], metrics)
        self.assertIn((1, 3), plans)
        self.assertIn((2, 3), plans)

    def test_mana_requires_both_margins_and_a_survival_comparison(self):
        for threat, survival, ok in [(-1, -2, True), (-1.01, 5, False), (5, -2.01, False), (1, 1, True)]:
            self.assertEqual(gs.meets_floor("mana", dict(threat=threat, survival=survival)), ok)
        self.assertFalse(gs.meets_floor("mana", dict(threat=0)))
        self.assertFalse(gs.meets_floor("mana", dict(threat=-.1, survival=-1, measured=True)))
        self.assertTrue(gs.meets_floor("damage", dict(threat=-20, survival=-30)))

    def test_final_mana_choice_rejects_loss_of_full_coverage(self):
        data = inputs_file()
        data["items"]["bags"] = [item("Lose coverage", "INVTYPE_CLOAK", Stamina=1)]

        def model(*, swaps=None, **kwargs):
            return dict(swaps={k: dict(threat=100, mana_left=100 if v else 0, net_dtps=1 if v else 0, dps=100)
                               for k, v in swaps.items()})

        with patch.object(m, "model", model):
            plan = score_profile(m, data, {}, [(.8, 35)], sets_only=True)
        self.assertEqual(plan["objectives"]["mana"]["slots"], [])

    def test_final_mana_choice_accepts_exactly_99_percent_of_threat(self):
        data = inputs_file()
        data["items"]["bags"] = [item("At floor", "INVTYPE_CLOAK", Stamina=1),
                                 item("Below floor", "INVTYPE_CLOAK", item_id=2, Stamina=2)]

        def model(*, swaps=None, **kwargs):
            def result(stats):
                n = stats.get("Stamina", 0)
                return dict(threat=[100, 99, 98.999][n], mana_left=n * 100, net_dtps=0, dps=100)
            return dict(swaps={k: result(stats) for k, stats in swaps.items()})

        with patch.object(m, "model", model):
            plan = score_profile(m, data, {}, [(0.8, 35)], sets_only=True)
        self.assertIn("At floor", " ".join(plan["objectives"]["mana"]["lines"]))

    def test_tied_partial_plans_use_inventory_index_before_traversal_order(self):
        plans = self.limited([option(1, 15), option(0, 15), option(2, 3)], lambda _: dict(damage=1))
        self.assertIn((0, 2), plans)

    def test_partial_survival_plan_with_covered_pull_survives_pruning(self):
        def metrics(ids):
            return dict(survival=-5, covered_pulls=1) if ids[0] == 1 else dict(survival=50)

        plans = self.limited([option(0, 15), option(1, 15), option(2, 3)], metrics)
        self.assertIn((1, 2), plans)

    def test_mirrored_pairs_do_not_consume_both_places(self):
        inventory = [option(i, slot) for i in range(3) for slot in (11, 12)] + [option(3, 3)]

        def metrics(ids):
            return dict(damage=sum(10 - i for i in ids))

        plans = self.limited(inventory, metrics, width=2)
        self.assertIn((0, 1, 3), plans)
        self.assertIn((0, 2, 3), plans)

    def test_large_pairs_still_prune_before_evaluating_every_combination(self):
        inventory = [option(i, slot) for i in range(20) for slot in (11, 12)]
        plans = self.limited(inventory, lambda ids: dict(damage=sum(ids)))
        self.assertEqual(sum(len(plan) == 2 for plan in plans), 19)
        self.assertIn((19, 18), plans)
        self.assertNotIn((19, 19), plans)


class MeasuredRanking(unittest.TestCase):
    def setUp(self):
        self.data = measured_items(inputs_file())
        self.items = self.data["items"]
        self.items["slots"]["INVTYPE_TRINKET"] = [13]
        self.items["bags"] = [dict(item("Heal", "INVTYPE_TRINKET", item_id=2),
                                   link="item:2", use_effect=dict(cooldown_s=1, heal=1000)),
                              item("Stamina", "INVTYPE_TRINKET", item_id=3, Stamina=20)]
        self.data["_compare_copies"] = True

    def score(self):
        return score_profile(m, self.data, {}, [(.8, 16)], sets_only=True)

    def test_measured_mana_compares_survival_cost_instead_of_raw_stamina(self):
        import math
        table = self.data["_event_weights"]
        table["outcomes"]["Use healing per pull"] = [0, 0, 0, -.014]
        self.items["bags"][0]["stats"] = {"Stamina": -44}
        # Losing 34 Stamina equivalents at the measured rate increases survival cost by exactly 2%.
        table["stamina_log_cost"] = 100 * math.log1p(.02) / 34
        self.assertEqual(self.score()["objectives"]["mana"]["slots"], [13])
        table["stamina_log_cost"] *= 1.001
        rejected = self.score()
        self.assertEqual(rejected["objectives"]["mana"]["slots"], [])
        self.assertNotIn("mana", rejected["selected"])
        self.assertFalse(any(r["goal"] == "mana" for r in rejected["copies"]))

    def test_simulator_measures_the_entire_set_including_healing(self):
        from pipeline import score_tables
        plan = self.score()
        self.assertEqual(plan["objectives"]["survival"]["survival"], 20)
        self.data["_event_weights"]["survival"]["Use healing per pull"] = .03
        plan = self.score()
        choice = plan["objectives"]["survival"]
        self.assertEqual(choice["survival"], 30)
        self.assertNotIn("survival_pct", choice)
        self.assertIn("Heal", " ".join(choice["lines"]))
        self.assertIn("survival +30.00 Stamina equivalents", " ".join(choice["lines"]))
        entry, = score_tables.selected_loadouts([dict(label="Pack", gear=plan)]).values()
        self.assertIn("survival +30.00 Stamina equivalents", entry["details"][0])
        self.assertTrue(any(row.get("measured") for row in plan["copies"] if row["goal"] == "survival"))

    def test_partial_measurements_repeat_the_whole_search_on_the_same_basis(self):
        table = self.data.pop("_event_weights")
        baseline = self.score()
        self.data["_event_weights"] = table
        for field in ("survival", "outcomes", "threat"):
            saved = table[field].pop("Use healing per pull")
            self.assertEqual(self.score(), baseline)
            table[field]["Use healing per pull"] = saved

    def test_losing_the_block_heal_keeps_the_measured_values(self):
        """Spares for two Krol'dok slots can take off the four-piece bonus, which has no trial. Item tooltips price that
        part with the rate model, and so do the sets, instead of scoring every set with it."""
        from model import model_modes as mm
        line = dict(text="(2) Set: Blocking heals you.", effect="Krol'dok Resolve healing", stats={})
        self.items["equipped"] = [dict(item(f"Krol'dok {i}", loc, slot, item_id=slot), set_id=77, set_name="Krol'dok",
                                       set_lines=[line])
                                  for i, (loc, slot) in enumerate((("INVTYPE_CLOAK", 15), ("INVTYPE_SHOULDER", 3)))]
        self.items["bags"] = [item("Cape", "INVTYPE_CLOAK", item_id=5, Stamina=30),
                              item("Mantle", "INVTYPE_SHOULDER", item_id=6, Stamina=4)]
        fight = {"KROLDOK_HEAL_PER_BLOCK": 5}
        plan = score_profile(m, self.data, fight, [(.8, 16)], sets_only=True)
        inputs = encounter_inputs(m, dict(self.data, _event_weights=None), fight)
        lost = mm.swap_values(m, inputs, [(.8, 16)], {0: {gs.RESOLVE: -5}}, general=False)[0]
        self.assertLess(lost, 0)
        self.assertEqual(plan["slots"], [15, 3])
        self.assertAlmostEqual(plan["delta"], 34 + lost)
        self.assertAlmostEqual(plan["objectives"]["survival"]["survival"], 34 + lost)
        self.assertEqual(plan["threat_pct"], 0)
        for choice in plan["objectives"].values():
            self.assertNotIn("time to death", " ".join(choice["lines"]))

    def test_missing_weapon_or_stat_in_late_search_restarts_pruning(self):
        self.items["bank"] = [item("Back", "INVTYPE_CLOAK", item_id=4, Agility=10)]
        with patch.object(gs, "EXACT_LIMIT", 1), patch.object(gs, "BEAM_PER_GOAL", 1):
            actual = self.score()
            self.data.pop("_event_weights")
            self.assertEqual(actual, self.score())


class SurvivalRanking(unittest.TestCase):
    def test_retained_heal_combines_with_second_trinket(self):
        base = m.model(T_PULL=16, START_MANA=.8, swaps_only=True, swaps={0: {}})["swaps"][0]
        damage = 16 * base["net_dtps"]
        for worn, extra in ((.9, .15), (.97, .05)):
            data = inputs_file()
            data["items"]["slots"]["INVTYPE_TRINKET"] = [13, 14]
            limit = dict(group="one", count=1)
            data["items"].update(equipped=[dict(item("Worn", "INVTYPE_TRINKET", 13, item_id=1),
                                                use_effect=dict(cooldown_s=1, heal=damage * worn))],
                                 bags=[dict(item("Small heal", "INVTYPE_TRINKET", item_id=2), equip_limit=limit,
                                            use_effect=dict(cooldown_s=1, heal=damage * extra)),
                                       dict(item("Stamina", "INVTYPE_TRINKET", item_id=3, Stamina=80),
                                            equip_limit=limit)])
            plan = score_profile(m, data, {}, [(.8, 16)], sets_only=True)
            choice = plan["objectives"]["survival"]
            self.assertIn("Small heal", " ".join(choice["lines"]))
            self.assertEqual(choice["covered_pulls"], 1)

    def score(self, heals, lengths):
        data = inputs_file()
        data["items"]["slots"]["INVTYPE_TRINKET"] = [13, 14]
        limit = dict(group="test", count=1)
        trinkets = [dict(item("Stamina", "INVTYPE_TRINKET", Stamina=20), equip_limit=limit)]
        for i, heal in enumerate(heals, 2):
            trinkets.append(dict(item(f"Heal {i}", "INVTYPE_TRINKET", item_id=i), equip_limit=limit,
                                 use_effect=dict(cooldown_s=1, heal=heal)))
        data["items"]["bags"] = trinkets
        return score_profile(m, data, {}, [(0.8, t) for t in lengths], sets_only=True)

    def test_zero_net_damage_outranks_finite_survival_without_infinite_scores(self):
        base = m.model(T_PULL=16, START_MANA=0.8, swaps_only=True, swaps={0: {}})["swaps"][0]
        plan = self.score([16 * base["net_dtps"]], [16])
        choice = plan["objectives"]["survival"]
        self.assertIn("Heal 2", " ".join(choice["lines"]))
        self.assertIn("Stamina (bags)", " ".join(plan["objectives"]["balanced"]["lines"]))
        self.assertEqual(choice["covered_pulls"], 1)
        self.assertNotIn("survival_pct", choice)
        self.assertNotIn("remaining_survival_pct", choice)
        self.assertIn("No net damage on the modeled pull", lua(plan))

    def test_mixed_pulls_use_finite_time_to_death_to_break_coverage_tie(self):
        plan = self.score([1000, 1500], [10, 40])
        choice = plan["objectives"]["survival"]
        self.assertIn("Heal 3", " ".join(choice["lines"]))
        self.assertIn("No net damage on 1 of 2 modeled pulls", lua(plan))
        self.assertNotIn("survival_pct", choice)
        base = m.model(T_PULL=40, START_MANA=0.8, swaps_only=True, swaps={0: {}})["swaps"][0]
        expected = 100 * (base["net_dtps"] / (base["net_dtps"] - 1500 / 40) - 1)
        self.assertAlmostEqual(choice["remaining_survival_pct"], expected)

    def test_coverage_count_precedes_finite_percent_in_limited_search(self):
        with patch.object(gs, "EXACT_LIMIT", 1), patch.object(gs, "BEAM_PER_GOAL", 1):
            plan = self.score([2800, 3000], [10, 40])
        choice = plan["objectives"]["survival"]
        self.assertEqual(choice["covered_pulls"], 2)
        self.assertIn("Heal 3", " ".join(choice["lines"]))


class EquippedUseEffects(unittest.TestCase):
    def setUp(self):
        self.data = inputs_file()
        self.items = self.data["items"]
        self.items["slots"]["INVTYPE_TRINKET"] = [13, 14]

    def trinket(self, slot, heal, mana=0, cooldown=1):
        return dict(item("Worn" if slot else "New", "INVTYPE_TRINKET", slot, item_id=slot or 20),
                    equip_limit=dict(group="shared", count=1),
                    use_effect=dict(cooldown_s=cooldown, heal=heal, mana=mana))

    def score(self, length):
        return score_profile(m, self.data, {"PULL_INTERVAL": 60}, [(0.8, length)], sets_only=True)

    def test_replacing_healing_trinket_can_cover_damage(self):
        self.items.update(equipped=[self.trinket(13, 800)], bags=[self.trinket(None, 1300)])
        plan = self.score(16)
        self.assertEqual(plan["tested"], 1)
        self.assertEqual(plan["objectives"]["survival"]["covered_pulls"], 1)
        self.assertEqual(plan["objectives"]["balanced"]["slots"], [])

    def test_replacement_uses_absolute_healing_and_mana_on_each_side(self):
        self.items.update(equipped=[self.trinket(13, 160, 376, 120)], bags=[self.trinket(None, 160, 376)])
        swaps = {"worn": {"Use healing per pull": 80, "Use mana per pull": 188},
                 "new": {"Use healing per pull": 160, "Use mana per pull": 376}}
        swaps["stamina"] = dict(swaps["worn"], Stamina=10)
        rows = m.model(T_PULL=40, START_MANA=0.8, swaps_only=True, swaps=swaps)["swaps"]
        before, after = rows["worn"], rows["new"]
        choice = self.score(40)["objectives"]["mana"]
        self.assertEqual(choice["slots"], [13])
        self.assertAlmostEqual(choice["survival_pct"], 100 * (before["net_dtps"] / after["net_dtps"] - 1))
        self.assertAlmostEqual(choice["threat_pct"], 100 * (after["threat"] / before["threat"] - 1))
        weight = (rows["stamina"]["ln_ttd"] - before["ln_ttd"]) / 10
        value = (after["ln_ttd"] - before["ln_ttd"] + m.ASSUMPTIONS["LAM"] * choice["threat_pct"]) / weight
        self.assertAlmostEqual(choice["delta"], value)
        self.assertIn(f"ending mana {after['mana_left'] - before['mana_left']:+.0f}", " ".join(choice["lines"]))

    def test_unchanged_trinkets_contribute_once_each_to_an_armor_swap(self):
        retained = self.trinket(14, 600, cooldown=120)
        retained["equip_limit"] = False
        self.items.update(equipped=[self.trinket(13, 200), retained],
                          bags=[item("Armor", "INVTYPE_CLOAK", Armor=200)])
        rows = m.model(T_PULL=16, START_MANA=0.8, swaps_only=True, swaps={
            0: {"Use healing per pull": 500}, 1: {"Use healing per pull": 500, "Armor": 200}})["swaps"]
        expected = 100 * (rows[0]["net_dtps"] / rows[1]["net_dtps"] - 1)
        choice = self.score(16)["objectives"]["survival"]
        self.assertAlmostEqual(choice["survival_pct"], expected)
        self.assertEqual(choice["lines"].count("Use effect averaged over pulls"), 1)

    def test_roundoff_at_full_healing_counts_as_covered_for_either_loadout(self):
        length = 14.309
        base = m.model(T_PULL=length, START_MANA=0.8, swaps_only=True, swaps={0: {}})["swaps"][0]
        heal = base["net_dtps"] * length
        self.items["bags"] = [self.trinket(None, heal)]
        self.assertEqual(self.score(length)["objectives"]["survival"]["covered_pulls"], 1)
        self.items.update(equipped=[self.trinket(13, heal)], bags=[item("Back", "INVTYPE_CLOAK", Stamina=10)])
        objectives = self.score(length)["objectives"]
        self.assertNotIn("balanced", objectives)
        self.assertNotIn("survival", objectives)
        self.assertIn("damage", objectives)


class PartialSetRecords(unittest.TestCase):
    def test_incomplete_duplicate_cannot_erase_a_scored_bonus_in_either_order(self):
        data = inputs_file()
        cloak, shoulders = "INVTYPE_CLOAK", "INVTYPE_SHOULDER"
        data["items"]["equipped"] = [item("Old back", cloak, 15, item_id=1, Stamina=6),
                                     item("Old mantle", shoulders, 3, item_id=2, Stamina=6)]
        bonus = "(2) Set: +14 Stamina."
        full = dict(item("Back", cloak, item_id=3, Stamina=5), set_id=77,
                    set_lines=[dict(text=bonus, stats={"Stamina": 14})])
        partial = dict(item("Mantle", shoulders, item_id=4, Stamina=5), set_id=77,
                       set_lines=[dict(text=bonus, stats={})])
        expected = m.model(T_PULL=35, START_MANA=0.8, swaps={0: {"Stamina": 12}})["swaps"][0]["value"]
        for order in ([full, partial], [partial, full]):
            data["items"]["bags"] = order
            plan = score_profile(m, data, {}, [(0.8, 35)], sets_only=True)
            self.assertCountEqual(plan["slots"], [15, 3])
            self.assertAlmostEqual(plan["delta"], expected)
            self.assertEqual(sum(bonus in line for line in plan["lines"]), 1)

    def test_active_line_can_supply_stats_for_a_known_threshold(self):
        old = dict(set_id=77, set_lines=[dict(text="(2) Set: +14 Stamina.")])
        summary = dict(set_id=77, pieces=2, active_lines=[dict(text="Set: +14 Stamina.", stats={"Stamina": 14})])
        stats, notes = gs.set_delta({15: old}, [dict(old=old, item={})], {"items": {"sets": [summary]}}, {})
        self.assertEqual(stats, {"Stamina": -14})
        self.assertEqual(notes, ["Lose 77 (2) Set: +14 Stamina."])

    def test_repeated_effect_at_distinct_thresholds_counts_each_once(self):
        text = "Set: +10 Armor and +2 Stamina."
        full = dict(Armor=10, Stamina=2)
        lines = [dict(text=text, pieces=2, stats=full), dict(text=text, pieces=2, stats=dict(Armor=10)),
                 dict(text=text, pieces=3, stats=full), dict(text=text, stats=full)]
        new = dict(set_id=77, set_lines=lines)
        changes = [dict(old=None, item=new), dict(old=None, item=dict(set_id=77))]
        stats, notes = gs.set_delta({15: dict(set_id=77)}, changes, {"items": {}}, {})
        self.assertEqual(stats, {"Armor": 20, "Stamina": 4})
        self.assertEqual(len(notes), 2)
