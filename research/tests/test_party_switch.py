"""Two trials on one recorded pull. They may differ only by the tank's changed targets and what follows from them."""
from dataclasses import replace
import random
import unittest

import checkout_paths  # noqa: F401
from model.pull_healer import Healer
from test_party_sim import CertainTargets, fight
from research.party_battle import Action, Policy, Unit, plans, simulate
from research.party_healer import Cast


FOLLOW = Policy(targets=True, heals=True)
HEALS = Healer((.1, .2, .3, .4, .5), (.4,), cast=2, heal_mana=.2)


def party(*events, **changes):
    """Three players and two enemies with too much health to die."""
    units = [tuple(Unit(key, 9000, 9000) for key in keys) for keys in (("tank", "priest", "mage"), "ab")]
    return replace(fight(*events, mana=0), members=units[0], enemies=units[1], **changes)


class RecordedTargets(unittest.TestCase):
    def test_the_first_trial_attacks_whom_the_log_shows_whatever_the_chances(self):
        # The mage has 40 times the tank's threat and still the log shows two swings at the priest.
        case = party(Action(0, "spell", "mage", "a", 4000), Action(0, "spell", "tank", "a", 100),
                     *(Action(1 + i, "swing", "a", who, 10) for i, who in enumerate(
                         ("tank", "tank", "priest", "priest", "tank", "mage"))))
        for seed in range(30):
            base, alternative = plans(case, replace(FOLLOW, seed=seed))
            self.assertEqual([m["taken"] for m in base["members"]], [30, 20, 10])
            self.assertEqual(alternative["off_tank_swings"], 3)

    def test_without_a_changed_target_both_trials_agree(self):
        rng = random.Random(4)
        for seed in range(40):
            events = [Action(round(i / 7, 6), rng.choice(("swing", "spell")), *rng.choice((
                ("tank", "a"), ("mage", "a"), ("priest", "b"), ("a", "tank"), ("a", "mage"), ("b", "priest"),
                ("b", "tank"))), rng.randrange(300), rates=None) for i in range(60)]
            events += [Action(3, "heal", "priest", "tank", 900, cast=0),
                       Action(6, "heal", "priest", "mage", 400, cast=1)]
            casts = Cast(1.5, 3, "tank", 20, False, heal="direct"), Cast(6, 6, "mage", 10, False, heal="direct")
            # Nobody is in reach, so the plan changes nothing. The second trial must then match the first.
            events = [replace(e, reach=frozenset()) for e in events]
            case = replace(party(*events, casts=casts), mana=100)
            base, alternative = plans(case, replace(FOLLOW, seed=seed))
            self.assertEqual(alternative, base)

    def test_each_swing_at_the_same_instant_has_its_own_roll(self):
        # The enemy leaves the tank for the mage with its first swing at 2 s and stays there with the second.
        swings = [Action(0, "swing", "a", "tank", 10), *[Action(2, "swing", "a", "mage", 10)] * 2,
                  Action(3, "swing", "a", "mage", 10)]
        other = [Action(2, "swing", "b", "tank", 0), Action(2, "spell", "mage", "b", 1)]
        for seed in range(400):
            policy = replace(FOLLOW, seed=seed)
            base, alternative = plans(party(*swings), policy)
            self.assertEqual(alternative, base)
            # Nothing else at that instant changes which swing is which.
            taken = [[m["taken"] for m in trial["members"]] for trial in plans(party(*other, *swings), policy)]
            self.assertEqual(taken, [[10, 0, 30]] * 2)

    def test_an_added_miss_or_reading_changes_nothing(self):
        healer = replace(HEALS, lookback=3, heal_mana=.02)
        moved = 0
        for seed in range(120):
            rng = random.Random(seed)

            def times(n, rng=rng):
                return [round(rng.uniform(.1, 20), 3) for _ in range(n)]

            events = [Action(0, "spell", "mage", "a", 10), Action(0, "swing", "a", "mage", 2),
                      Action(0, "swing", "b", "tank", 0)]
            events += [Action(t, "swing", rng.choice("ab"), rng.choice(("tank", "mage", "priest")),
                              rng.randrange(1, 16)) for t in times(30)]
            events += [Action(t, "swing", "tank", rng.choice("ab"), rng.randrange(1, 60)) for t in times(12)]
            casts = [Cast(t, t + 2, rng.choice(("tank", "mage")), 2, False, heal="direct") for t in range(2, 18, 4)]
            events += [Action(cast.success, "heal", "priest", cast.target, 40, cast=i) for i, cast in enumerate(casts)]
            case = replace(fight(*events, mana=100, end=20, profile=healer), casts=tuple(casts),
                           enemies=party().enemies)
            wakes = [Action(t, "spell", "mage", "a", 0) for t in times(10)]
            wakes += [Action(t, "unlogged", None, "tank", 0) for t in times(10)]
            policy = replace(FOLLOW, seed=seed)
            before, after = plans(case, policy), plans(replace(case, events=(*case.events, *wakes)), policy)
            for trial in after:
                trial["healer_attacks"] = before[0]["healer_attacks"]
            self.assertEqual(after, before)
            moved += before[1]["healer_spent"] != before[0]["healer_spent"]
        self.assertGreater(moved, 30)

    def test_luck_is_shared_so_a_hit_only_ever_wins_an_enemy_back(self):
        # The log shows ten swings at the mage. The tank's hits move to that enemy, so each of them can
        # only bring it back sooner. The teammate never takes more than in the first trial.
        events = [Action(0, "spell", "mage", "a", 500), Action(0, "swing", "a", "mage", 50)]
        events += [Action(1 + i, "swing", "tank", "b", 80) for i in range(10)]
        events += [Action(1.5 + i, "swing", "a", "mage", 50) for i in range(10)]
        moved = 0
        for seed in range(60):
            base, alternative = plans(party(*events, seconds=12), replace(FOLLOW, seed=seed))
            self.assertEqual(base["members"][2]["taken"], 550)
            self.assertLessEqual(alternative["off_tank_swings"], base["off_tank_swings"])
            moved += base["off_tank_swings"] - alternative["off_tank_swings"]
        self.assertGreater(moved, 60)

    def test_a_dead_players_attacker_goes_where_the_log_shows(self):
        case = replace(party(Action(0, "swing", "a", "mage", 9000), Action(1, "spell", "tank", "a", 900),
                             Action(2, "swing", "a", "priest", 30), Action(3, "swing", "a", "priest", 30)))
        base, _ = plans(case, FOLLOW)
        self.assertEqual([m["taken"] for m in base["members"]], [0, 60, 9000])


class Plan(CertainTargets):
    """What moves when the tank changes target."""

    def switch(self, *events, **policy):
        opening = (Action(0, "spell", "mage", "a", 100), Action(0, "swing", "a", "mage", 10),
                   Action(0, "swing", "b", "tank", 0))
        case = party(*opening, *events, Action(3, "swing", "a", "mage", 10))
        return plans(case, replace(FOLLOW, **policy))[1]

    def test_a_judgement_and_a_strike_move_with_the_swing_unless_the_plan_is_melee_alone(self):
        cast = Action(1, "aimed", "tank", "b", 150, taunt=True)
        self.assertEqual(self.switch(cast)["off_tank_swings"], 1)
        self.assertEqual(self.switch(cast)["redirects"], 1)
        self.assertEqual(self.switch(cast, casts=False)["off_tank_swings"], 2)
        self.assertEqual(self.switch(replace(cast, kind="spell"))["off_tank_swings"], 2)

    def test_a_proc_lands_where_its_swing_did(self):
        swing, proc = Action(1, "swing", "tank", "b", 60), Action(1.03, "proc", "tank", "b", 60)
        self.assertEqual(self.switch(swing)["off_tank_swings"], 2)
        self.assertEqual(self.switch(swing, proc)["off_tank_swings"], 1)
        self.assertEqual(self.switch(swing, proc)["redirects"], 1)
        # A proc of an earlier spell on another enemy stays there.
        self.assertEqual(self.switch(replace(swing, dst="a"), proc)["off_tank_swings"], 2)

    def test_only_an_enemy_in_reach_can_be_attacked(self):
        swing = Action(1, "swing", "tank", "b", 150)
        for reach, left in ((None, 1), (frozenset("ab"), 1), (frozenset("b"), 2), (frozenset(), 2)):
            with self.subTest(reach=reach):
                row = self.switch(replace(swing, reach=reach))
                self.assertEqual((row["off_tank_swings"], row["redirects"]), (left, 2 - left))

    def test_the_attack_that_brings_an_enemy_into_the_fight_stays_on_it(self):
        opening = Action(0, "spell", "mage", "a", 100), Action(0, "swing", "a", "mage", 10)
        for kind in ("swing", "aimed"):
            case = party(*opening, Action(1, kind, "tank", "b", 150), Action(2, kind, "tank", "b", 150))
            self.assertEqual(plans(case, FOLLOW)[1]["redirects"], 1)

    def test_a_dead_tank_or_a_missing_swing_gives_no_proc(self):
        proc = Action(1.03, "proc", "tank", "b", 60)
        dead = self.switch(Action(.5, "spell", "a", "tank", 9000), Action(1, "swing", "tank", "b", 60), proc)
        self.assertEqual(dead["members"][0]["dealt"], 0)


class RecordedHeals(CertainTargets):
    """The healer's recorded choices bound the threshold for each heal."""

    def case(self, *events, casts=(), end=10, mana=100):
        return replace(fight(*events, mana=mana, end=end, profile=HEALS), casts=casts)

    def heal(self, start, patient, amount, index, cost=20):
        return (Cast(start, start + 2, patient, cost, False, heal="direct"),
                Action(start + 2, "heal", "priest", patient, amount, cast=index))

    def test_the_first_trial_makes_the_recorded_heals_and_no_others(self):
        cast, effect = self.heal(1, "mage", 15, 0)
        hurt = Action(0, "spell", "a", "mage", 10), Action(0, "spell", "b", "tank", 80)
        base, alternative = plans(self.case(*hurt, effect, casts=(cast,)), FOLLOW)
        self.assertEqual([m["healed"] for m in base["members"]], [0, 0, 10])
        self.assertEqual((base["healer_spent"], base["healer_left"], base["healer_utility_spent"]), (20, 80, 0))
        self.assertEqual(alternative, base)
        # Without following the log the rules heal the tank instead.
        self.assertGreater(simulate(self.case(*hurt, effect, casts=(cast,)))["members"][0]["healed"], 0)

    def test_after_the_recorded_end_the_fitted_healer_takes_over(self):
        hurt = Action(0, "swing", "a", "tank", 10), Action(1, "swing", "a", "tank", 10)
        case = self.case(*hurt, Action(1.5, "spell", "tank", "b", 200), Action(2, "swing", "tank", "a", 20),
                         Action(4, "swing", "tank", "a", 20))
        case = replace(case, seconds=4, kills=(4, 1.5))
        base, _ = plans(case, FOLLOW)
        self.assertGreater(base["seconds"], 4)
        self.assertGreater(base["members"][0]["healed"], 0)

    def loose(self, amount, seen):
        """An enemy hits the mage until the tank's swing at 1 s wins it back. The heal at 2 s follows."""
        cast, effect = self.heal(2, "mage", 20, 0)
        events = [Action(0, "spell", "mage", "a", 50), Action(0, "swing", "a", "mage", seen),
                  Action(0, "swing", "b", "tank", 0), Action(1, "swing", "tank", "b", 80),
                  Action(1.5, "swing", "a", "mage", amount), effect]
        return plans(self.case(*events, casts=(cast,)), FOLLOW)

    def test_a_heal_nobody_needs_any_more_is_not_cast(self):
        base, alternative = self.loose(20, 1)
        self.assertEqual((base["healer_spent"], alternative["healer_spent"]), (20, 0))
        self.assertEqual(alternative["members"][2]["healed"], 0)

    def test_a_heal_still_needed_is_cast(self):
        # Half the thresholds at or below the need healed in the log lie at or below 30%.
        base, alternative = self.loose(10, 15)
        self.assertEqual((base["healer_spent"], alternative["healer_spent"]), (20, 20))

    def test_a_heal_cast_at_a_need_no_threshold_explains_stays(self):
        base, alternative = self.loose(2, 1)
        self.assertEqual((base["healer_spent"], alternative["healer_spent"]), (20, 20))

    def test_a_player_worse_off_than_in_the_log_gets_an_extra_heal(self):
        # The swings the tank wins back cost the tank health the log never saw.
        events = [Action(0, "spell", "a", "tank", 20), Action(0, "spell", "mage", "a", 10),
                  Action(0, "swing", "b", "tank", 0), Action(0, "swing", "a", "mage", 1),
                  Action(1, "swing", "tank", "b", 60),
                  Action(2, "swing", "a", "mage", 19), Action(2.5, "swing", "a", "mage", 19)]
        base, alternative = plans(self.case(*events), FOLLOW)
        self.assertEqual(base["healer_spent"], 0)
        self.assertEqual((alternative["healer_spent"], alternative["members"][0]["healed"]), (20, 40))

    def test_a_need_left_untreated_counts_until_the_next_heal(self):
        # In the log the tank's need with recent hits is 25% at 1 s and falls to 15% by 4.5 s. The healer lets
        # it be, so the threshold is above 25%. With the enemy won back the need reaches 42% and then 32%.
        healer = replace(HEALS, start_deficit=(.1, .2, .3, .9, .95), lookback=3)
        events = [Action(0, "spell", "mage", "a", 10), Action(0, "swing", "a", "mage", 1),
                  Action(0, "swing", "b", "tank", 0), Action(1, "spell", "b", "tank", 15),
                  Action(1, "swing", "tank", "b", 60), Action(2, "swing", "a", "mage", 19)]
        miss = Action(4.5, "spell", "mage", "a", 0)
        for extra in ((), (miss,)):
            _, alternative = plans(replace(self.case(*events, *extra), profile=healer), FOLLOW)
            self.assertEqual((alternative["members"][0]["taken"], alternative["healer_spent"]), (25, 0))
        # A direct heal ends that evidence, because the next threshold is a new draw. A Renew does not.
        for kind, healed in (("other", 25), ("direct", 25), ("hot", 0)):
            cast, effect = Cast(3, 4.2, "mage", 20, False, heal=kind), Action(4.2, "heal", "priest", "mage", 1, cast=0)
            _, alternative = plans(replace(self.case(*events, effect, casts=(cast,)), profile=healer), FOLLOW)
            self.assertEqual((kind, alternative["members"][0]["healed"]), (kind, healed))

    def test_a_healer_who_survives_only_in_the_switch_heals_by_the_fitted_rule(self):
        # In the log the enemy kills the priest at 2 s and nobody heals the tank, who misses 30%.
        events = [Action(0, "spell", "b", "tank", 25), Action(0, "spell", "mage", "a", 50),
                  Action(0, "swing", "b", "tank", 0), Action(0, "swing", "a", "priest", 1),
                  Action(1, "swing", "tank", "b", 80), Action(2, "swing", "a", "priest", 99),
                  Action(4, "spell", "b", "tank", 5)]
        base, alternative = plans(self.case(*events), FOLLOW)
        self.assertEqual([m["died"] for m in base["members"]], [False, True, False])
        self.assertEqual([m["died"] for m in alternative["members"]], [False, False, False])
        self.assertGreater(alternative["members"][0]["healed"], 0)

    def test_mana_stays_in_range_and_pays_for_every_heal(self):
        cast, effect = self.heal(2, "mage", 20, 0, cost=90)
        events = [Action(0, "spell", "a", "tank", 20), Action(0, "spell", "mage", "a", 50),
                  Action(0, "swing", "a", "mage", 25), Action(1, "swing", "tank", "b", 80), effect]
        events += [Action(2 + i / 2, "swing", "a", "mage", 38) for i in range(12)]
        for mana in (0, 20, 95, 100):
            for row in plans(self.case(*events, casts=(cast,), mana=mana), FOLLOW):
                self.assertTrue(0 <= row["healer_left"] <= 100)
                self.assertAlmostEqual(row["healer_left"] + row["healer_spent"], mana)


if __name__ == "__main__":
    unittest.main()
