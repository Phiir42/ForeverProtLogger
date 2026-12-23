"""Resource costs and delayed passive heals in native party windows."""
from dataclasses import replace
import unittest

import checkout_paths  # noqa: F401
from model.pull_healer import Healer
from test_party_native import native
from test_party_sim import fight as synthetic
from test_party_threat import A, HEALER, ME, advanced, attack, event, heal
from research.party_battle import Action, Policy, simulate
from research.party_healer import Cast
from research.party_ranks import Direct


def sacrifice(t, hp, mana, cast=False, cap=1000):
    block = advanced(HEALER).replace(",900,1000,", f",{hp},{cap},").replace(",100,100,0,", f",{mana},100,0,")
    kind = "SPELL_CAST_SUCCESS" if cast else "SPELL_PERIODIC_ENERGIZE"
    return event(t, kind, HEALER, HEALER, f'3,"Dark Sacrifice",0x20,{block}' + ("" if cast else ",20,0,0"))


def party(*actions):
    record = native(attack(0, A, ME, 1), heal(.1, ME, 1), *actions, attack(4, ME, A, 1))
    return record, replace(record.encounter(), profile=Healer((.99,), (.2,), cast=2))


class Sacrifice(unittest.TestCase):
    def test_health_and_mana_after_an_instant_cast_at_the_same_time(self):
        _, fight = party(sacrifice(.3, 900, 10, True), sacrifice(.3, 885, 30))
        for cost, low, gain in [(0, .885, 20), (11, .9, 0)]:
            result = simulate(replace(fight, casts=(replace(fight.casts[0], cost=cost),)))
            self.assertEqual((result["members"][1]["low"], result["healer_recovered"]), (low, gain))

    def test_rejected_effects_do_not_offer_a_new_heal(self):
        pull = synthetic(Action(0, "spell", "a", "tank", 40), end=1, mana=20,
                         profile=Healer((.3,), (.4,), cast=2, heal_mana=.3))
        base = replace(pull, casts=(Cast(0, 0, "priest", 21, False),), ranks=(Direct(.25, 10, 40, .1),))
        for effect in (Action(.5, "mana", None, "priest", 20, cast=0),
                       Action(.5, "health_cost", None, "priest", 15, cast=0),
                       Action(.5, "passive", "priest", "priest", 15, trigger=1)):
            self.assertEqual(simulate(base), simulate(replace(base, events=base.events + (effect,))))
            valid = Action(.5, "mana", None, "priest", 10)
            result = simulate(replace(base, events=base.events + (effect, valid)))
            self.assertEqual(result["healer_recovered"], 10)

    def test_a_missing_health_reading_does_not_shift_two_payments_to_the_later_tick(self):
        unreadable = sacrifice(.5, 890, 20).replace(",890,1000,", ",nil,1000,")
        missing = event(.5, "SPELL_PERIODIC_ENERGIZE", HEALER, HEALER, '3,"Dark Sacrifice",0x20,20,0,0')
        for between in (missing, unreadable):
            _, fight = party(sacrifice(.3, 900, 10, True), between, sacrifice(1, 875, 30))
            self.assertFalse(any(e.kind == "health_cost" for e in fight.events))

    def test_only_an_accepted_utility_spends_health_and_recovers_its_mana(self):
        record, fight = party(sacrifice(.3, 900, 10, True), sacrifice(1, 885, 35), sacrifice(2, 871, 55))
        self.assertEqual(record.observed()["healer_recovered"], 45)
        self.assertEqual(fight.recovery, ((1, 5),))
        cast, = fight.casts
        for attacks in (True, False):
            for cost, low, gain in [(0, .871, 45), (11, .9, 5)]:
                trial = replace(fight, casts=(replace(cast, cost=cost),))
                result = simulate(trial, Policy(replay_healer_attacks=attacks))
                self.assertEqual((result["healer_left"], result["healer_recovered"]), (10 + gain, gain))
                self.assertEqual((result["members"][1]["low"], result["group_damage"]), (low, 0))
        self.assertEqual(simulate(replace(fight, profile=None))["members"][1]["low"], .871)
        self.assertEqual(simulate(replace(fight, seconds=1))["members"][1]["low"], .885)

    def test_no_health_debit_from_an_ambiguous_change(self):
        cast = sacrifice(.3, 900, 10, True)
        tick = sacrifice(1, 885, 30)
        for actions in [(cast, attack(1, A, HEALER, 15), tick), (cast, tick, attack(1, A, HEALER, 15)),
                        (cast, attack(.8, A, HEALER, 15), tick), (cast, sacrifice(1, 885, 30, cap=1100)),
                        (cast, sacrifice(1, 0, 30)), (cast, sacrifice(1, 920, 30)), (tick,)]:
            _, fight = party(*actions)
            self.assertFalse(any(e.kind == "health_cost" for e in fight.events))


class Grave(unittest.TestCase):
    def encounter(self, target):
        name = "Touch of the Grave"
        hit = attack(1, HEALER, target, 20, name)
        restore = heal(1.015, HEALER, 20).replace('2,"Heal"', f'1,"{name}"')
        return party(heal(.2, HEALER, 0), hit, restore)[1]

    def test_return_requires_its_own_hit_across_timestamps(self):
        no_attacks = Policy(replay_healer_attacks=False)
        for target in (HEALER, A):
            fight = self.encounter(target)
            self.assertEqual(simulate(fight)["members"][1]["healed"], 20)
            self.assertEqual(simulate(fight, no_attacks)["members"][1]["healed"], 20 if target == HEALER else 0)
            self.assertEqual(simulate(replace(fight, seconds=1.01))["members"][1]["healed"], 0)

    def test_a_previous_hit_cannot_trigger_a_second_return_after_the_enemy_dies(self):
        fight = self.encounter(A)
        first, second = [e for e in fight.events if e.t >= 1 and e.t < 2 and e.kind != "unlogged"]
        later = (replace(first, t=2, trigger=99), replace(second, t=2.015, trigger=99))
        fight = replace(fight, enemies=(replace(fight.enemies[0], hp=20),), events=fight.events + later)
        self.assertEqual(simulate(fight)["members"][1]["healed"], 20)


if __name__ == "__main__":
    unittest.main()
