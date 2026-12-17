"""Hammer of Justice on recorded enemies, Turn Undead, and their checks in live_encounters."""
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import live_encounters as le
from model import pull_sim as ps
from test_pull_sim import mobs, setup

ORDER = (ps.JUDGE, ps.SWIFT, ps.SHIELD, ps.FURY, ps.GROUND, ps.STRIKE)
TURN = ps.Spell(cost=50, cooldown=30, gcd=1.5, cast_time=1.3, flee_seconds=15)


class JusticePlace(unittest.TestCase):
    def test_places(self):
        self.assertEqual(le.with_justice(ORDER, "first"), (ps.JUSTICE,) + ORDER)
        self.assertEqual(le.with_justice(ORDER, "low"), (ps.JUSTICE,) + ORDER)
        self.assertEqual(le.with_justice(ORDER, "early"),
                         (ps.JUDGE, ps.SWIFT, ps.SHIELD, ps.FURY, ps.JUSTICE, ps.GROUND, ps.STRIKE))
        self.assertEqual(le.with_justice(ORDER + (ps.JUSTICE,), "last"), ORDER + (ps.JUSTICE,))

    def check(self, taken):
        seen = []

        def measure(full, key, mana_value, runs, seed, below=None):
            seen.append((key[0], below, full[0][1][0].spells[ps.JUSTICE].stun_seconds))
            label = ("skip" if ps.JUSTICE not in key[0] else "low" if below
                     else next(p for p in ("first", "early", "last") if key[0] == le.with_justice(ORDER, p)))
            return dict(taken=taken[label], seconds=30.0, spend=1000.0, threat=450.0, dps=150.0,
                        value=400.0 - (label != "skip"), priority=key[0], reserve=key[1], lowest=None, lowest_se=None)
        full = [(1.0, (setup(), ps.Encounter(mobs=mobs(2)), None))]
        with mock.patch.object(le, "measure", measure):
            tested = le.justice_check(full, (ORDER, False), 2.0, 0, ps.Spell(cost=68, cooldown=60, stun_seconds=5))
        self.assertEqual(len(seen), 5)
        self.assertEqual(seen[-1][1], {ps.JUSTICE: le.LOW_HEALTH})
        self.assertTrue(all(s[2] == 5 for s in seen))
        return tested["place"]

    def test_it_goes_in_only_past_the_replay_error_in_damage_taken(self):
        taken = dict(skip=104.0, first=100.0, early=101.0, last=102.0, low=103.0)
        self.assertIsNone(self.check(taken))
        taken["skip"] = 110.0
        self.assertEqual(self.check(taken), "first")


class TurnUndead(unittest.TestCase):
    def test_spell_from_tooltip(self):
        rule = dict(mana_cost=50, cooldown=30.0, gcd=1.5, cast_time=1.3,
                    tooltip="The targeted undead enemy will be compelled to flee for up to 15 sec.")
        self.assertEqual(le.turn_spell(SimpleNamespace(spells={ps.TURN: rule})), TURN)
        self.assertIsNone(le.turn_spell(SimpleNamespace(spells={ps.TURN: dict(rule, tooltip="")})))

    def pull(self, kinds, party_times=(), max_seconds=30):
        sheet = replace(setup(), spells={**setup().spells, ps.TURN: TURN})
        party = ps.PartyDamage(tuple(party_times), tuple(range(1, len(party_times) + 1)), 60.0, 0.0)
        enemies = tuple(replace(m, creature_type=kind, swing_times=tuple(range(1, 30, 2)), leave=None, hp=1e6,
                                party=party)
                        for m, kind in zip(mobs(len(kinds)), kinds))
        return ps.Pull(sheet, ps.Encounter(mobs=enemies, max_seconds=max_seconds), ps.Start(mana=2000),
                       ps.Priority([ps.TURN]))

    def test_only_another_undead_enemy_is_turned(self):
        sim = self.pull(("Undead", "Humanoid"))
        r = sim.run()
        self.assertEqual(r.counts["turns"], 0)
        r = self.pull(("Humanoid", "Undead")).run()
        self.assertEqual(r.counts["turns"], 1)
        self.assertLess(r.by_mob[1]["swings"], r.by_mob[0]["swings"])

    def test_the_fear_ends_at_the_next_hit_from_someone_else(self):
        sim = self.pull(("Humanoid", "Undead"), party_times=(4.0,))
        sim.run()
        # Cast at 0 s, 1.3 s long; the group's hit at 4 s ends it, so the cast's 30 s cooldown limits it to one.
        self.assertAlmostEqual(sim.stunned_until[1], 4.0)
        self.assertEqual(sim.counts["turns"], 1)


class BelowHealth(unittest.TestCase):
    def test_an_ability_waits_for_low_health(self):
        sim = SimpleNamespace(now=0.0, health=900.0, max_hp=1000.0, spells={ps.JUSTICE: ps.Spell(cost=0)},
                              mana=100.0, engaged=1, seal=None, seal_end=0.0, shield_charges=0, shield_end=0.0,
                              ground_ticks=0, crusader_on_target=lambda: False,
                              crusader_target=lambda: True)
        policy = ps.Priority([ps.JUSTICE], below={ps.JUSTICE: 0.5})
        self.assertFalse(policy.wants(sim, ps.JUSTICE))
        sim.health = 400.0
        self.assertTrue(policy.wants(sim, ps.JUSTICE))
        sim.health = None                    # a run that does not track your health never casts it
        self.assertFalse(policy.wants(sim, ps.JUSTICE))


if __name__ == "__main__":
    unittest.main()


class PackVariants(unittest.TestCase):
    def test_holy_strike_is_tried_ahead_of_consecration(self):
        from pipeline import live_encounters as le
        ps = le.ps
        order = (ps.JUDGE, ps.SWIFT, ps.SHIELD, ps.FURY, ps.GROUND)
        spells = dict.fromkeys(order + (ps.STRIKE,))
        got = list(le.variants(order, False, spells))
        self.assertIn((order + (ps.STRIKE,), False), got)
        self.assertIn(((ps.JUDGE, ps.SWIFT, ps.SHIELD, ps.FURY, ps.STRIKE, ps.GROUND), False), got)


class RecordedTiebreak(unittest.TestCase):
    """live_encounters.recorded_tiebreak: the owner's rule of 15 December 2026."""

    @staticmethod
    def fake(costs, values):
        def measure(cases, key, mana_value, runs, seed):
            noise = (seed % 7) * 1e-4
            return dict(priority=key[0], reserve=key[1], survival=costs[key[0]] + noise, survival_se=0.001,
                        value=values[key[0]] + noise, taken=1.0, seconds=10.0, threat=values[key[0]], spend=0.0,
                        dps=1.0, lowest=0.6, lowest_se=0.01, healer_mana=0.5, group_taken=0.0)
        return measure

    def run_case(self, costs, values):
        from unittest.mock import patch
        from pipeline import live_encounters as le
        keys = [(k, False) for k in costs]
        with patch.object(le, "measure", self.fake(costs, values)):
            return le.recorded_tiebreak([(1.0, None)], keys, 0.0, 0)[0][0]

    def test_more_net_threat_at_equal_survival_wins(self):
        self.assertEqual(self.run_case({"a": 0.9, "b": 0.9}, {"a": 100.0, "b": 103.6}), "b")

    def test_lower_survival_cost_wins_over_threat(self):
        self.assertEqual(self.run_case({"a": 0.9, "b": 0.9, "c": 0.8}, {"a": 100.0, "b": 110.0, "c": 99.0}), "c")

    def test_higher_survival_cost_keeps_the_pick(self):
        self.assertEqual(self.run_case({"a": 0.9, "b": 1.0}, {"a": 100.0, "b": 110.0}), "a")

    def test_no_difference_keeps_the_pick(self):
        self.assertEqual(self.run_case({"a": 0.9, "b": 0.9}, {"a": 100.0, "b": 100.0}), "a")
