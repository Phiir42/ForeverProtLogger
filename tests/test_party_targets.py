"""Whom an enemy attacks, how hard, and what a changed melee target can alter."""
from dataclasses import replace
import unittest

import checkout_paths  # noqa: F401
from test_party_sim import fight
from tools import party_battle
from tools.party_battle import Action, Policy, simulate


def taken(result):
    return [round(m["taken"], 6) for m in result["members"]]


class Holding(unittest.TestCase):
    """The current target keeps an enemy until another player's threat passes it by the measured ratio."""

    def swings(self, *amounts, opening="tank"):
        """Each amount is damage by the tank, then the mage, before one enemy swing at the opening target."""
        events = []
        for i, (tank, mage) in enumerate(amounts):
            events += [Action(i, "spell", "tank", "a", tank), Action(i, "spell", "mage", "a", mage),
                       Action(i + .5, "swing", "a", opening, 1)]
        result = simulate(replace(fight(*events, mana=0), enemies=(party_battle.Unit("a", 1000, 1000),)))
        return [m["taken"] > 0 for m in result["members"]], result["off_tank_swings"]

    def test_a_teammate_needs_a_fifth_more_threat_to_pull_an_enemy(self):
        level = 1.2 / .9  # Mage damage for a threat ratio of 1.2 at 0.9 threat per damage.
        self.assertEqual(self.swings((10, 0), (0, 10 * level - .01))[1], 0)
        self.assertEqual(self.swings((10, 0), (0, 10 * level + .01))[1], 1)

    def test_the_tank_needs_a_fifth_more_threat_to_win_it_back(self):
        # The mage has 20 x 0.9 = 18 threat. Winning takes more than 21.6.
        self.assertEqual(self.swings((0, 20), (21.5, 0), opening="mage")[1], 2)
        self.assertEqual(self.swings((0, 20), (21.7, 0), opening="mage")[1], 1)

    def test_a_teammates_heal_earns_a_quarter_of_its_effect(self):
        for tank_threat, off in ((8.2, 1), (8.4, 0)):  # 40 HP x 0.25 = 10, against 1.2 x the tank's.
            pull = fight(Action(0, "spell", "tank", "a", tank_threat), Action(1, "spell", "a", "tank", 40),
                         Action(2, "heal", "mage", "tank", 60), Action(3, "swing", "a", "tank", 1), mana=0)
            self.assertEqual(simulate(pull)["off_tank_swings"], off)
        mine = replace(pull, events=(Action(0, "spell", "mage", "a", 20), Action(1, "spell", "a", "tank", 44),
                                     Action(2, "heal", "tank", "tank", 44, rates=(.5, .5)),
                                     Action(3, "swing", "a", "mage", 1)))
        self.assertEqual(simulate(mine)["off_tank_swings"], 0)

    def test_the_first_target_holds_without_threat_and_death_passes_it_on(self):
        self.assertEqual(self.swings((0, 0))[1], 0)
        pull = fight(Action(0, "spell", "tank", "a", 10), Action(0, "spell", "mage", "a", 5),
                     Action(1, "swing", "a", "tank", 100), Action(2, "swing", "a", "tank", 1), mana=0)
        self.assertGreater(taken(simulate(pull))[2], 0)

    def test_an_unrelated_wake_changes_no_target(self):
        events = (Action(0, "spell", "tank", "a", 10), Action(1, "spell", "mage", "a", 12),
                  Action(2, "swing", "a", "tank", 5), Action(3, "spell", "mage", "a", 5),
                  Action(4, "swing", "a", "tank", 5))
        base = simulate(fight(*events))
        self.assertEqual(simulate(fight(*events, Action(2.5, "free", "mage", "a", 0))), base)
        self.assertEqual(base["off_tank_swings"], 1)


class SwingSize(unittest.TestCase):
    """The same enemy kind hurts the tank least. A swing at a different player changes its damage."""

    def land(self, recorded, puller, amount=10):
        pull = fight(Action(0, "spell", puller, "a", 50), Action(1, "swing", "a", recorded, amount), mana=0)
        return taken(simulate(pull))

    def test_a_swing_at_its_recorded_target_keeps_its_logged_damage(self):
        for i, who in enumerate(("tank", "priest", "mage")):
            self.assertEqual(self.land(who, who)[i], 10)

    def test_a_moved_swing_takes_the_measured_ratio(self):
        self.assertEqual(self.land("mage", "tank", 19)[0], 10)
        self.assertEqual(self.land("priest", "tank", 28)[0], 10)
        self.assertEqual(self.land("tank", "mage")[2], 19)
        self.assertEqual(self.land("tank", "priest")[1], 28)
        self.assertEqual(self.land("priest", "mage", 28)[2], 19)
        self.assertEqual(sum(self.land("tank", "mage", 0)), 0)

    def test_without_an_identified_healer_the_ratio_for_teammates_applies(self):
        pull = replace(fight(Action(0, "spell", "priest", "a", 50), Action(1, "swing", "a", "tank", 10)),
                       healer=None, mana=None, pool=None, profile=None)
        self.assertEqual(taken(simulate(pull))[1], 19)

    def test_extra_swings_estimate_from_damage_at_one_player(self):
        # Two recorded swings of equal size at the tank's scale, 10 at the tank and 19 at the mage.
        events = (Action(0, "spell", "tank", "a", 20), Action(1, "swing", "a", "tank", 10),
                  Action(3, "swing", "a", "mage", 19), Action(3.5, "swing", "tank", "b", 100),
                  Action(3.6, "spell", "tank", "a", 10))
        pull = replace(fight(*events, mana=0), kills=(3.6, 3.5), seconds=3.6)
        result = simulate(pull)
        self.assertGreater(result["extra_swings"], 0)
        # Both recorded swings and every extra one land on the tank for 10.
        self.assertEqual(taken(result), [round(10 * min(2 + result["extra_swings"], 10), 6), *taken(result)[1:]])

    def test_a_lost_threat_estimate_never_creates_damage(self):
        for policy in (Policy(), Policy(rescue=True)):
            self.assertEqual(sum(taken(simulate(fight(Action(0, "swing", "a", "mage", 0)), policy))), 0)


if __name__ == "__main__":
    unittest.main()
