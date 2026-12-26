"""What selling an owned item could cost, and the error of that difference: model/gear_regret.py."""
import copy
import math
import unittest

import checkout_paths  # noqa: F401
from test_encounter_scores import item, measured_items
from test_model_modes import inputs_file, m
from model import enchant_values, enchants, gear_regret, item_effects, model_modes
from model.encounter_scores import encounter_inputs, score_profile


def repeats(data, **values):
    """The data's stat values with some of them replaced, one set for each position of the given lists."""
    out = []
    for i in range(len(next(iter(values.values())))):
        weights = copy.deepcopy(data["_event_weights"])
        weights["survival"].update({name.replace("_", " "): made[i] for name, made in values.items()})
        out.append(weights)
    return out


class GearRegret(unittest.TestCase):
    pulls = [(0.8, 35)]

    def setUp(self):
        self.data = measured_items(inputs_file())
        self.items = self.data["items"]
        self.items["equipped"] = [item("Old back", "INVTYPE_CLOAK", 15, item_id=10, Stamina=10, Armor=100),
                                  item("Old shoulders", "INVTYPE_SHOULDER", 3, item_id=11, Stamina=6)]

    def gaps(self, bags, made):
        self.items.update(bags=bags, bank=[])
        inputs = encounter_inputs(m, self.data, {})
        inventory: list = []
        model_modes.evaluate_gear(m, self.data, inputs, self.pulls, general=False, inventory=inventory,
                                  options_only=True)
        return gear_regret.gaps(m, self.data, inputs, self.pulls, enchant_values.with_weapon_enchants(inventory, inputs),
                                dict(rolls=made))

    def test_what_two_items_share_adds_nothing_to_the_error(self):
        # Both cloaks have the same 100 armor, so an armor value that no repeat agrees on can't tell them apart.
        cape = item("Cape", "INVTYPE_CLOAK", item_id=12, Stamina=7, Armor=100)
        found = self.gaps([cape], repeats(self.data, Armor=[.01, .09, .04, .02]))[0]["balanced"]
        self.assertAlmostEqual(found["gap"], -3)
        self.assertAlmostEqual(found["se"], 0)
        bare = item("Bare cape", "INVTYPE_CLOAK", item_id=13, Stamina=7)
        self.assertGreater(self.gaps([bare], repeats(self.data, Armor=[.01, .09, .04, .02]))[0]["balanced"]["se"], 1)

    def test_the_best_of_the_spares_is_compared_with_worn_gear(self):
        # The fair cape is a loss because the good one stays. If each were judged with the other still owned, two equal
        # capes could both be sold.
        good = item("Good cape", "INVTYPE_CLOAK", item_id=12, Stamina=30, Armor=100)
        fair = item("Fair cape", "INVTYPE_CLOAK", item_id=13, Stamina=20, Armor=100)
        found = self.gaps([good, fair], repeats(self.data, Armor=[.04, .04]))
        self.assertAlmostEqual(found[0]["balanced"]["gap"], 20)
        self.assertAlmostEqual(found[1]["balanced"]["gap"], -10)
        # A spare for another slot stays in both sets.
        mantle = item("Mantle", "INVTYPE_SHOULDER", item_id=14, Stamina=8)
        found = self.gaps([good, fair, mantle], repeats(self.data, Armor=[.04, .04]))
        self.assertEqual([round(found[i]["balanced"]["gap"], 6) for i in range(3)], [20, -10, 2])

    def test_a_piece_counts_with_the_set_that_it_completes(self):
        cape = item("Cape", "INVTYPE_CLOAK", item_id=12, Stamina=5, Armor=100)
        mantle = item("Mantle", "INVTYPE_SHOULDER", item_id=13, Stamina=5)
        for piece in (cape, mantle):
            piece.update(link=f"item:{piece['item_id']}", set_id=77, set_name="Test", set_lines=[
                dict(text="(2) Set: Stamina", stats={"Stamina": 20})])
        found = self.gaps([cape, mantle], repeats(self.data, Armor=[.04, .04]))
        self.assertAlmostEqual(found[0]["survival"]["gap"], 14)
        self.assertAlmostEqual(found[1]["survival"]["gap"], 14)

    def test_an_effect_for_some_enemies_or_areas_is_also_priced_where_it_counts(self):
        for part, value in (("survival", .25), ("threat", 0), ("outcomes", [0, 0, 0, 0])):
            self.data["_event_weights"][part]["Attack power"] = value

        def cost(line, place="bags"):
            """{situation: what selling a cloak with the line could cost} in a swamp among beasts."""
            cape = item("Cape", "INVTYPE_CLOAK", item_id=12, Stamina=10, Armor=100)
            cape.update(link="item:12", effects=item_effects.parse(line))
            self.items.update({"bags": [], "bank": [], place: [cape]})
            self.data["_weight_repeats"] = dict(rolls=repeats(self.data, Attack_power=[.2, .3, .25]))
            result = score_profile(m, self.data, dict(ZONE="Wailing Caverns", TYPE_SHARES={"Beast": 1.0}), self.pulls)
            self.assertTrue(all(owned["name"] == "Cape" for owned, *_ in result["regret"]))
            return {situation: goals and goals["balanced"]["gap"] for _, situation, goals in result["regret"]}

        tripled = cost("Equip: +14 Attack Power. This effect is tripled in Forest and Grassland areas.")
        self.assertAlmostEqual(tripled[None], 14 * .25)
        self.assertAlmostEqual(tripled["area", "Forest and Grassland"], 3 * 14 * .25)
        slaying = cost("Equip: Increases Attack Power against Demons by 40.")
        self.assertAlmostEqual(slaying[None], 0)
        self.assertAlmostEqual(slaying["creature", "Demon"], 40 * .25)
        self.assertEqual(list(cost("Equip: +14 Attack Power.")), [None])
        # A bank item comes after the plain copies that stand for worn set pieces.
        self.items["equipped"][1]["set_id"] = 5
        slaying = cost("Equip: Increases Attack Power against Demons by 40.", "bank")
        self.assertAlmostEqual(slaying["creature", "Demon"], 40 * .25)

    def test_a_weapon_is_also_compared_with_the_worn_ones_enchant(self):
        """The new weapon is as good as the worn one, whose enchant would be lost."""
        def weapon(name, item_id, **kw):
            return dict(item(name, "INVTYPE_WEAPONMAINHAND", item_id=item_id, Stamina=5), link=f"item:{item_id}",
                        weapon=dict(min=50, max=90, speed=2.5), **kw)
        worn = dict(weapon("Old mace", 20), slot=16, enchant={"Stamina": 9})
        worn["enchant_part"] = enchants.enchant_part(worn)
        self.items["equipped"].append(worn)
        self.items.update(bags=[weapon("New mace", 21)], bank=[])
        flat = {axis: [(0, 0, 0), (1, 0, 0)] for axis in ("damage", "speed")}
        self.data["_event_weights"].update(weapon=flat, weapon_outcomes={
            axis: [(0, 0, 0, 0, 0), (1, 0, 0, 0, 0)] for axis in flat})
        self.data["_weight_repeats"] = dict(rolls=repeats(self.data, Armor=[.04, .04]))
        found = {situation: goals["survival"]["gap"]
                 for _, situation, goals in score_profile(m, self.data, {}, self.pulls)["regret"]}
        self.assertAlmostEqual(found[None], -9)
        self.assertAlmostEqual(found["enchant", worn["enchant_part"]["name"]], 0)

    def test_a_repeat_that_lost_a_value_makes_no_loss_certain(self):
        cape = item("Cape", "INVTYPE_CLOAK", item_id=12, Stamina=7)
        made = repeats(self.data, Armor=[.04, .04])
        del made[1]["survival"]["Armor"], made[1]["threat"]["Armor"], made[1]["outcomes"]["Armor"]
        self.assertEqual(self.gaps([cape], made)[0]["balanced"]["se"], math.inf)
        self.assertEqual(self.gaps([cape], [made[0], None])[0]["balanced"]["se"], math.inf)

    def test_two_copies_of_an_item_are_sold_together(self):
        pair = [item("Cape", "INVTYPE_CLOAK", item_id=12, Stamina=30, Armor=100) for _ in range(2)]
        for copied in pair:
            copied["link"] = "item:12"
        found = self.gaps(pair, repeats(self.data, Armor=[.04, .04]))
        self.assertEqual([found[i]["balanced"]["gap"] for i in (0, 1)], [20, 20])

    def test_an_item_without_a_simulated_value_leaves_the_others_theirs(self):
        cape = item("Cape", "INVTYPE_CLOAK", item_id=12, Stamina=30, Armor=100)
        odd = item("Odd shoulders", "INVTYPE_SHOULDER", item_id=13, Agility=5)
        found = self.gaps([cape, odd], repeats(self.data, Armor=[.04, .04]))
        self.assertEqual(list(found), [0])
        self.assertAlmostEqual(found[0]["balanced"]["gap"], 20)

    def test_without_simulated_values_there_is_nothing_to_say(self):
        del self.data["_event_weights"]
        self.assertEqual(self.gaps([item("Cape", "INVTYPE_CLOAK", item_id=12, Stamina=7)], []), {})


if __name__ == "__main__":
    unittest.main()
