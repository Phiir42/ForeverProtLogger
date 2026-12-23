"""Synthetic fights where changing one swing changes who attacks, casts or survives."""
from dataclasses import replace
from itertools import product
import unittest

import checkout_paths  # noqa: F401
from test_party_sim import CertainTargets
from model.pull_healer import Healer
from research.party_battle import Action, Fight, Policy, Unit, simulate


PARTY = tuple(Unit(key, 100, 100) for key in ("tank", "priest", "mage"))
HEALER = Healer((.3,), (.4,), cast=2, heal_mana=.2)
RECOVER = Policy(rescue=True)
FOLLOW = Policy(targets=True, heals=True)


def delayed():
    events = (Action(0, "swing", "a", "tank", 10), Action(0, "spell", "mage", "b", 10),
              Action(0, "swing", "tank", "a", 20), Action(1, "swing", "b", "mage", 5),
              Action(1, "swing", "a", "tank", 10), Action(2, "swing", "tank", "a", 60),
              Action(3, "swing", "b", "mage", 5), Action(4, "spell", "mage", "b", 50))
    return Fight(PARTY, (Unit("a", 80, 80), Unit("b", 60, 60)), events, 4,
                 "priest", 20, 100, HEALER, kills=(2, 4))


class KillTimes(CertainTargets):
    def test_recovery_extends_fight_and_changes_incoming_damage_heals_and_mana(self):
        fight = delayed()
        before, after = simulate(fight), simulate(fight, RECOVER)
        self.assertEqual((before["status"], before["seconds"], before["kill_times"]), ("clear", 4, [2, 4]))
        # The target of the mage's spell at 4 s is already dead. It hits the other enemy, which turns to the mage
        # for two swings of 19 HP until the tank's swing at 6 s ends the fight.
        self.assertEqual((after["status"], after["seconds"], after["kill_times"]), ("clear", 6, [6, 2]))
        self.assertEqual((before["extra_swings"], before["healer_spent"], before["group_damage"]), (0, 0, 10))
        self.assertEqual((after["extra_swings"], after["healer_spent"], after["group_damage"]), (4, 20, 43))
        tank, _, mage = after["members"]
        self.assertEqual((tank["taken"], tank["healed"], tank["dealt"], mage["dealt"]), (40, 40, 80, 60))
        self.assertEqual(after["redirects"], 1)
        self.assertEqual(simulate(fight), before)
        wake = Action(1.5, "free", "mage", "a", 0)
        late = Action(5, "spell", "mage", "a", 100)
        self.assertEqual(simulate(replace(fight, events=fight.events + (wake, late)), RECOVER), after)

    def test_last_enemy_dies_before_heal_lands(self):
        events = (Action(0, "swing", "a", "tank", 0), Action(0, "spell", "mage", "b", 10),
                  Action(.25, "swing", "b", "mage", 40), Action(1, "swing", "tank", "a", 100, overkill=70),
                  Action(2, "swing", "tank", "b", 30), Action(4, "swing", "b", "mage", 5),
                  Action(5, "spell", "mage", "b", 60))
        fight = Fight(PARTY, (Unit("a", 30, 30), Unit("b", 100, 100)), events, 5,
                      "priest", 20, 100, HEALER, kills=(1, 5))
        base, alt = simulate(fight), simulate(fight, RECOVER)
        self.assertEqual((base["seconds"], base["healer_spent"]), (5, 20))
        self.assertEqual((alt["seconds"], alt["kill_times"], alt["healer_spent"]), (2, [2, 1], 0))
        self.assertEqual(alt["members"][2]["healed"], 0)
        self.assertEqual(alt["members"][0]["taken"], 0)

    def test_missing_melee_cadence_never_awards_a_kill(self):
        fight = delayed()
        events = tuple(replace(e, kind="spell") if e.t == 0 else e for e in fight.events)
        case = replace(fight, events=events)
        self.assertEqual(simulate(case)["status"], "clear")
        alt = simulate(case, RECOVER)
        self.assertEqual((alt["status"], alt["seconds"], alt["kill_times"]), ("unfinished", None, [None, 2]))
        fixed = simulate(replace(fight, kills=()), RECOVER)
        self.assertEqual((fixed["status"], fixed["seconds"], fixed["extra_swings"]), ("window", None, 0))
        self.assertEqual(fixed["kills"], 1)

    def test_zero_time_kill_is_a_complete_fight(self):
        fight = Fight(PARTY, (Unit("a", 10, 10),), (Action(0, "swing", "tank", "a", 10),), 0, kills=(0,))
        result = simulate(fight)
        self.assertEqual((result["status"], result["seconds"], result["kill_times"]), ("clear", 0, [0]))

    def test_surviving_enemy_can_wipe_the_party_after_its_recorded_death(self):
        fight = delayed()
        events = tuple(replace(e, amount=40) if e.src == "a" else e for e in fight.events)
        alt = simulate(replace(fight, events=events, profile=None), RECOVER)
        self.assertEqual((alt["deaths"], alt["kills"], alt["status"], alt["seconds"]), (3, 1, "wipe", 6))
        self.assertEqual(alt["members"][0]["dealt"], 70)
        # One by the second enemy at 1 s, then three at the teammates once the tank dies at 3 s.
        self.assertEqual(alt["off_tank_swings"], 4)

    def test_continuation_uses_effective_damage_per_attempt_including_misses(self):
        fight = delayed()
        events = tuple(replace(e, amount=80, overkill=30) if e.t == 2 else e for e in fight.events[:-1])
        case = replace(fight, enemies=(Unit("a", 70, 70), fight.enemies[1]), events=events)
        self.assertEqual(simulate(case, RECOVER)["seconds"], 8)  # Two swings of 35 HP each cover 50 HP.
        miss = Action(1, "swing", "tank", "a", 0)
        case = replace(case, events=events + (miss,))
        self.assertEqual(simulate(case, RECOVER)["seconds"], 7)  # Three swings of 70/3 HP at 1 s intervals.

    def test_hit_on_limit_counts_and_a_later_hit_does_not(self):
        fight = delayed()
        # Enemy a loses both swings to misses, and the tank has no damage left to spend.
        events = tuple(replace(e, amount=0) if e.src == "a" else
                       replace(e, kind="spell") if e.src == "tank" and e.t == 0 else e for e in fight.events)
        alt = simulate(replace(fight, events=events), RECOVER)
        self.assertEqual((alt["status"], alt["seconds"], alt["extra_swings"]), ("unfinished", None, 298))

    def test_a_hit_the_log_wasted_on_a_dead_enemy_stays_wasted(self):
        # Enemy a dies at 1 s and the tank hits it again. Enemy b dies at 3 s.
        for kind, when, kills, policy in product(("swing", "spell", "aimed", "proc"), (1, 1.5), ((1, 3), ()),
                                                 (Policy(), FOLLOW)):
            events = (Action(0, "swing", "b", "tank", 0), Action(0, "swing", "tank", "b", 10),
                      Action(1, "spell", "mage", "a", 20), Action(when, kind, "tank", "a", 30),
                      Action(2, "spell", "mage", "b", 25), Action(3, "spell", "mage", "b", 25))
            case = Fight(PARTY, (Unit("a", 20, 20), Unit("b", 60, 60)), events, 3, kills=kills)
            with self.subTest(kind=kind, when=when, kills=kills, policy=policy):
                self.assertEqual(simulate(case, policy)["kill_times"], [1, 3])

    def test_only_a_hit_that_landed_in_the_log_moves_on_when_its_target_died_sooner(self):
        # The changed target kills enemy b at 2 s. In the log the mage's hit at 4 s kills it, and a second one is lost.
        for kills in ((2, 4), ()):
            case = replace(delayed(), kills=kills, profile=None)
            for lost in ((), (Action(4, "spell", "mage", "b", 7),), case.events[-1:]):
                events = (*case.events, *lost)
                with self.subTest(kills=kills, lost=lost):
                    result = simulate(replace(case, events=events), RECOVER)
                    self.assertEqual(result["kill_times"][1], 2)
                    self.assertEqual(result["members"][2]["dealt"], 60)

    def test_bad_kill_roster_and_times(self):
        for times in ((3,), (-.1, 1), (1, 4.01), (1, float("nan"))):
            with self.subTest(times=times), self.assertRaises(ValueError):
                simulate(replace(delayed(), kills=times))


class HealerTime(unittest.TestCase):
    def encounter(self, mana=30):
        from research.party_healer import Cast
        events = (Action(0, "spell", "a", "tank", 40), Action(1, "spell", "priest", "a", 5, cast=0),
                  Action(1, "swing", "priest", "a", 10),
                  Action(1.5, "spell", "priest", "a", 5, cast=0, trigger=3),
                  Action(1.5, "spell", "priest", "a", 1), Action(2, "spell", "priest", "a", 20, cast=1),
                  Action(2.1, "swing", "priest", "a", 5),
                  Action(1.5, "passive", "priest", "tank", 5, trigger=3))
        casts = (Cast(.25, 1, "a", 10), Cast(2, 2, "a", 10))
        return Fight(PARTY, (Unit("a", 100, 100),), events, 4, "priest", mana, 100, HEALER, casts=casts)

    def test_cast_conflict_blocks_dependent_effects_and_melee_but_not_unlinked_impacts(self):
        result = simulate(self.encounter())
        self.assertEqual((result["healer_cast_conflicts"], result["healer_swings_blocked"]), (1, 1))
        self.assertEqual((result["healer_attacks"], result["healer_unlinked"]), (3, 1))
        self.assertEqual((result["healer_spent"], result["healer_left"], result["healer_offense_spent"]), (30, 0, 10))
        self.assertEqual((result["members"][0]["healed"], result["members"][1]["dealt"]), (40, 26))
        # A different spell on the same enemy at the same time cannot trigger the passive heal.
        early = simulate(replace(self.encounter(), seconds=1.5))
        self.assertEqual(early["members"][0]["healed"], 0)
        # A cast starting on the direct heal's completion must see the balance after its payment.
        short = simulate(self.encounter(mana=29))
        self.assertEqual((short["healer_cast_short"], short["healer_spent"], short["members"][1]["dealt"]), (1, 20, 6))

    def test_suppressing_attacks_leaves_the_same_healing_budget(self):
        result = simulate(self.encounter(), Policy(replay_healer_attacks=False))
        self.assertEqual((result["healer_spent"], result["healer_left"], result["healer_offense_spent"]), (20, 10, 0))
        self.assertEqual((result["healer_attacks"], result["healer_cast_conflicts"], result["healer_unlinked"]),
                         (0, 0, 0))

    def test_hard_cast_delays_first_direct_heal_and_cannot_pay_twice(self):
        fight = self.encounter()
        events = (Action(.5, "spell", "a", "tank", 70),) + fight.events[1:5] + fight.events[7:]
        case = replace(fight, events=events, casts=fight.casts[:1])
        result = simulate(case)
        self.assertEqual((result["healer_spent"], result["healer_left"], result["healer_offense_spent"]), (30, 0, 10))
        self.assertEqual((result["members"][0]["healed"], result["members"][1]["dealt"]), (45, 21))
        early = simulate(replace(case, seconds=2.999999))
        self.assertEqual((early["healer_spent"], early["members"][0]["healed"]), (10, 5))
        other = replace(case.events[-1], trigger=4)
        blocked = simulate(replace(case, seconds=2.999999, events=case.events[:-1] + (other,)))
        self.assertEqual(blocked["members"][0]["healed"], 0)


if __name__ == "__main__":
    unittest.main()
