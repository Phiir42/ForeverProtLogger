"""Party replays with a missed killing blow and a limited healer budget."""
from dataclasses import replace
import unittest

import checkout_paths  # noqa: F401
from test_party_sim import fight
from research.party_battle import Action, Policy, simulate
from research.party_healer import Cast
from research.party_ranks import Direct


class AffordableHealing(unittest.TestCase):
    def test_fixed_self_damage_precedes_heal_payment_and_outgoing_damage(self):
        pull = fight(Action(0, "spell", "a", "tank", 50), Action(2, "swing", "priest", "a", 80),
                     Action(2, "spell", None, "priest", 100), mana=20)
        result = simulate(pull)
        self.assertEqual((result["healer_spent"], result["members"][1]["dealt"]), (0, 0))
        self.assertEqual(result["members"][1]["taken"], 100)
        self.assertEqual(result["members"][0]["healed"], 0)

    def test_unrelated_wake_does_not_offer_a_new_healing_decision(self):
        pull = fight(Action(0, "spell", "a", "tank", 80), end=5, mana=10)
        base = replace(pull, ranks=(Direct(1, 10, 15, 1),))
        wake = Action(2, "free", "mage", "tank", 0)
        self.assertEqual(simulate(base), simulate(replace(base, events=base.events + (wake,))))

    def test_repeat_only_an_earlier_affordable_cast_with_its_own_size_and_time(self):
        pull = fight(Action(2, "spell", "a", "tank", 80), Action(3.1, "spell", "a", "tank", 25),
                     end=3.3, mana=10)
        earlier = Direct(1, 10, 12, 1)
        choice = replace(pull, ranks=(earlier,))
        model = simulate(choice)
        self.assertEqual((model["deaths"], model["healer_spent"], model["healer_left"]), (0, 10, 0))
        self.assertEqual(model["members"][0]["healed"], 12)
        self.assertEqual(model, simulate(choice, Policy(rescue=True)))
        wake = Action(2.25, "free", "mage", "tank", 0)
        self.assertEqual(model, simulate(replace(choice, events=choice.events + (wake,))))
        for invalid in (replace(earlier, available=2), replace(earlier, available=3), replace(earlier, cost=11)):
            self.assertEqual(simulate(replace(pull, ranks=(invalid,))), simulate(pull))
        full = replace(pull, mana=20)
        self.assertEqual(simulate(replace(full, ranks=(earlier,))), simulate(full))
        self.assertEqual(simulate(full)["deaths"], 1)

    def test_cheaper_heal_respects_global_cooldown_and_only_pays_if_it_lands(self):
        pull = fight(Action(2, "spell", "a", "tank", 80), end=4, mana=10)
        case = replace(pull, ranks=(Direct(1, 10, 15, 1),), casts=(Cast(3.25, 3.25, "a", 0),))
        self.assertEqual(simulate(case)["healer_cast_conflicts"], 1)
        for dst in ("tank", "priest"):
            dead = replace(case, events=pull.events + (Action(3, "spell", "b", dst, 100),))
            self.assertEqual(simulate(dead)["healer_spent"], 0)


class CombatAfterAMissedKill(unittest.TestCase):
    def test_count_a_rescue_only_if_it_changes_the_melee_choice(self):
        # The recorded target was b. Both plans finish the surviving a first.
        case = fight(Action(0, "spell", "mage", "a", 90), Action(.2, "swing", "a", "mage", 5),
                     Action(1, "spell", "priest", "a", 10, cast=0), Action(2, "swing", "tank", "b", 10),
                     Action(3, "spell", "mage", "b", 100), mana=0, end=3)
        case = replace(case, kills=(1, 3), casts=(Cast(1, 1, "a", 20),))
        self.assertEqual(simulate(case), simulate(case, Policy(rescue=True)))

    def test_redirect_existing_melee_only_after_the_original_killing_blow_fails(self):
        pull = fight(Action(0, "swing", "tank", "a", 90), Action(.1, "swing", "a", "tank", 5),
                     Action(.6, "swing", "a", "tank", 5), Action(1, "spell", "priest", "a", 10, cast=0),
                     Action(1, "swing", "tank", "b", 10), Action(1.1, "spell", "mage", "b", 10),
                     Action(2, "swing", "tank", "b", 10), Action(4, "spell", "mage", "b", 100),
                     mana=0, end=4)
        case = replace(pull, kills=(1, 4), casts=(Cast(1, 1, "a", 20),))
        model = simulate(case)
        self.assertEqual(model["kill_times"], [2, 4])
        self.assertEqual((model["extra_swings"], model["redirects"]), (2, 0))
        self.assertEqual([m["dealt"] for m in model["members"]], [110, 0, 90])
        self.assertEqual(model, simulate(case, Policy(rescue=True)))
        fixed = simulate(replace(case, kills=()))
        self.assertEqual(fixed["kill_times"], [None, 4])
        paid = simulate(replace(case, mana=20))
        self.assertEqual(paid["kill_times"], [1, 4])


if __name__ == "__main__":
    unittest.main()
