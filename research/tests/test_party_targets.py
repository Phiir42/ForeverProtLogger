"""Whom an enemy attacks next, how hard, and what a changed target can alter."""
from collections import Counter
from dataclasses import replace
import random
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from test_party_sim import CertainTargets, fight
from research import party_battle, party_targets
from research.party_battle import Action, Policy, Unit, simulate

PLAYERS = ("tank", "priest", "mage", "rogue")


def spans(threat, current, players=PLAYERS, hit=False, judged=False):
    return party_targets.spans(Counter(threat), current, players, "tank", "priest", hit, judged)


def share(result, key):
    low, high = result[key]
    return high - low


class Chances(unittest.TestCase):
    """The measured chance of each player to take an enemy's next swing."""

    def test_the_parts_cover_every_roll_once(self):
        rng = random.Random(1)
        for _ in range(300):
            threat = {key: rng.choice((0, 5, 80, 9000)) * rng.random() for key in PLAYERS}
            result = spans(threat, rng.choice(PLAYERS), hit=rng.random() < .5, judged=rng.random() < .3)
            ordered = sorted(result.values())
            self.assertEqual((ordered[0][0], ordered[-1][1], len(ordered)), (0, 1, len(PLAYERS)))
            for (_, end), (begin, _) in zip(ordered, ordered[1:]):
                self.assertEqual(end, begin)
            self.assertTrue(all(low < high for low, high in ordered))
            for _ in range(5):
                self.assertIn(party_targets.pick(result, rng.random()), PLAYERS)

    def test_the_chances_match_the_measured_turns(self):
        # Turns in the development logs by threat over the current target's (parser validation).
        for current, key, ratio, low, high in (
                ("tank", "mage", .1, 0, .002), ("tank", "mage", 1.05, .06, .13), ("tank", "mage", 1.6, .2, .45),
                ("tank", "mage", 3, .6, .9), ("tank", "priest", 1.05, .01, .03), ("tank", "priest", 3, .04, .16),
                ("mage", "rogue", 1.05, .02, .05), ("mage", "tank", 1.05, .02, .05), ("mage", "tank", .2, 0, .02)):
            with self.subTest(current=current, key=key, ratio=ratio):
                threat = {current: 980, key: 1000 * ratio - 20}
                self.assertTrue(low <= share(spans(threat, current, (current, key)), key) <= high)

    def test_a_hit_helps_only_the_tank_and_a_judgement_nearly_always_works(self):
        threat = dict(tank=900, priest=300, mage=1000, rogue=200)
        plain, hit = spans(threat, "mage"), spans(threat, "mage", hit=True)
        self.assertGreater(share(hit, "tank"), 4 * share(plain, "tank"))
        for key in ("priest", "mage", "rogue"):
            self.assertLess(share(hit, key), share(plain, key))
        self.assertEqual(share(spans(threat, "mage", judged=True), "tank"), party_targets.JUDGED)
        # An enemy already on the tank stays at least as surely.
        self.assertLess(share(spans(threat, "tank"), "tank"), party_targets.JUDGED)
        self.assertEqual(share(spans(threat, "tank", judged=True), "tank"), party_targets.JUDGED)
        sure = dict(tank=9000, priest=0, mage=0, rogue=0)
        self.assertEqual(spans(sure, "tank", judged=True), spans(sure, "tank"))

    def test_more_tank_threat_wins_rolls_and_loses_none(self):
        for current in PLAYERS:
            before = spans(dict(tank=50, priest=300, mage=1000, rogue=1500), current)
            after = spans(dict(tank=5000, priest=300, mage=1000, rogue=1500), current)
            self.assertLess(before["tank"][1], after["tank"][1])
            self.assertEqual((before["tank"][0], after["tank"][0]), (0, 0))

    def test_a_recorded_choice_narrows_the_roll_to_that_player(self):
        rng = random.Random(2)
        for _ in range(200):
            threat = {key: rng.choice((0, 5, 80, 9000)) * rng.random() for key in PLAYERS}
            result = spans(threat, rng.choice(PLAYERS), hit=rng.random() < .5, judged=rng.random() < .3)
            for real in PLAYERS:
                for value in (0, .3, 1 - 2 ** -53):
                    self.assertEqual(party_targets.pick(result, party_targets.narrow(result, real, value)), real)

    def test_rolls_depend_on_the_seed_the_enemy_and_the_time_alone(self):
        rolls = [party_targets.roll(0, enemy, t) for enemy in range(20) for t in range(50)]
        self.assertEqual(rolls, [party_targets.roll(0, enemy, t) for enemy in range(20) for t in range(50)])
        self.assertNotEqual(rolls[0], party_targets.roll(1, 0, 0))
        self.assertNotIn(party_targets.roll(0, 0, 0, 1), (rolls[0], party_targets.roll(0, 0, 0, 2)))
        self.assertTrue(all(0 <= r < 1 for r in rolls))
        self.assertAlmostEqual(sum(rolls) / len(rolls), .5, delta=.03)


class Swings(unittest.TestCase):
    """The rule inside a trial. Totals over many rolls replace one fixed outcome."""

    def off_tank(self, *events, seeds=400):
        units = [tuple(Unit(key, 9000, 9000) for key in keys) for keys in (("tank", "priest", "mage"), "ab")]
        big = replace(fight(*events, mana=0), members=units[0], enemies=units[1])
        return sum(simulate(big, Policy(seed=k))["off_tank_swings"] for k in range(seeds)) / seeds

    def test_the_first_target_comes_from_the_log_whatever_the_threat(self):
        self.assertEqual(self.off_tank(Action(0, "spell", "mage", "a", 500), Action(1, "swing", "a", "tank", 1)), 0)

    def test_a_teammate_with_three_times_the_threat_usually_takes_the_enemy(self):
        opening = Action(0, "swing", "a", "tank", 1), Action(1, "spell", "tank", "a", 100)
        for amount, low, high in ((50, 0, .05), (340, .6, .9)):
            rate = self.off_tank(*opening, Action(1, "spell", "mage", "a", amount), Action(2, "swing", "a", "tank", 1))
            self.assertTrue(low <= rate <= high, (amount, rate))

    def test_an_enemy_returns_after_a_hit_and_nearly_always_after_a_judgement(self):
        opening = Action(0, "spell", "mage", "a", 100), Action(0, "swing", "a", "mage", 1)
        end = Action(2, "swing", "a", "mage", 1)
        nothing, hit, judged = (self.off_tank(*opening, *extra, end) - 1 for extra in (
            (), (Action(1, "swing", "tank", "a", 100),), (Action(1, "spell", "tank", "a", 1, taunt=True),)))
        self.assertGreater(nothing, .95)
        self.assertTrue(.7 < hit < .9, hit)
        self.assertLess(judged, .05)

    def test_a_judgement_gives_the_tank_the_highest_threat(self):
        judged = (Action(0, "spell", "mage", "a", 900), Action(0, "swing", "a", "mage", 1),
                  Action(1, "spell", "tank", "a", 1, taunt=True), Action(2, "swing", "a", "mage", 1),
                  *(Action(3 + i, "swing", "a", "tank", 1) for i in range(4)))
        # Without the match 900 against 1 threat would lose it at once.
        self.assertLess(self.off_tank(*judged), 2.2)

    def test_only_a_hit_since_the_last_swing_counts(self):
        events = [Action(0, "spell", "mage", "a", 10), Action(0, "swing", "a", "mage", 1),
                  Action(.5, "swing", "tank", "a", 6), Action(1, "swing", "a", "mage", 1),
                  Action(2, "swing", "a", "mage", 1)]
        battle = party_battle._Battle(fight(*events, mana=0), Policy())
        seen = []
        original = party_targets.spans

        def spy(*args):
            seen.append(args[-2:])
            return original(*args)
        with mock.patch.object(party_targets, "spans", spy):
            battle.run()
        self.assertEqual(seen, [(True, False), (False, False)])

    def test_a_dead_target_passes_the_enemy_to_the_highest_threat(self):
        pull = fight(Action(0, "spell", "tank", "a", 10), Action(0, "spell", "mage", "a", 15),
                     Action(1, "swing", "a", "tank", 100), Action(2, "swing", "a", "tank", 1), mana=0)
        self.assertGreater(simulate(pull)["members"][2]["taken"], 0)

    def test_an_unrelated_wake_changes_nothing(self):
        events = [Action(0, "spell", "tank", "a", 10), Action(0, "spell", "mage", "a", 12)]
        events += [Action(1 + i, "swing", "a", "tank", 1) for i in range(9)]
        for seed in range(20):
            for policy in (Policy(seed=seed), Policy(seed=seed, rescue=True)):
                base = simulate(fight(*events), policy)
                self.assertEqual(simulate(fight(*events, Action(2.5, "free", "mage", "a", 0)), policy), base)


class SwingSize(CertainTargets):
    """The same enemy kind hurts the tank least. A swing at a different player changes its damage."""

    def land(self, recorded, puller, amount=10):
        pull = fight(Action(0, "swing", "a", recorded, 0), Action(0, "spell", puller, "a", 50),
                     Action(1, "swing", "a", recorded, amount), mana=0)
        return [round(m["taken"], 6) for m in simulate(pull)["members"]]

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
        pull = replace(fight(Action(0, "swing", "a", "tank", 0), Action(0, "spell", "priest", "a", 50),
                             Action(1, "swing", "a", "tank", 10)), healer=None, mana=None, pool=None, profile=None)
        self.assertEqual(simulate(pull)["members"][1]["taken"], 19)

    def test_extra_swings_estimate_from_damage_at_one_player(self):
        # Two recorded swings of equal size at the tank's scale, 10 at the tank and 19 at the mage.
        events = (Action(0, "spell", "tank", "a", 20), Action(1, "swing", "a", "tank", 10),
                  Action(3, "swing", "a", "mage", 19), Action(3.5, "swing", "tank", "b", 100),
                  Action(3.6, "spell", "tank", "a", 10))
        result = simulate(replace(fight(*events, mana=0), kills=(3.6, 3.5), seconds=3.6))
        self.assertGreater(result["extra_swings"], 0)
        self.assertAlmostEqual(result["members"][0]["taken"], 10 * min(2 + result["extra_swings"], 10))


if __name__ == "__main__":
    unittest.main()
