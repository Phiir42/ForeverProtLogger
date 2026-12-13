"""Finite enemy HP and the end of a recorded pull."""
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import checkout_paths  # noqa: F401
import enemy_health as health
import pull_sim as ps
import rotation_observations as ro
from test_pull_sim import mobs, one, setup
from test_rotation_observations import ALLY, LOG, ME, MOB, adv, row


class Health(unittest.TestCase):
    def test_kill_removes_only_that_enemy_and_caps_damage(self):
        first, second = mobs(2, hp=50, armor=0, swing_times=(1,), leave=None, other_hits=((1, 20),))
        enc = ps.Encounter(mobs=(first, replace(second, hp=200, other_hits=((1, 30),))))
        def run(damage):
            return one(setup(char=dict(W_MIN=damage, W_MAX=damage, SPEED=2, CRIT=0)),
                       enc, ps.Start(mana=0, seal=None))
        slow, fast = run(25), run(500)
        self.assertLess(fast.seconds, slow.seconds)
        self.assertEqual([i for _, i, _ in fast.deaths], [0, 1])
        self.assertEqual((slow.counts["swings_in"], fast.counts["swings_in"]), (2, 1))
        self.assertEqual((slow.taken["other"], fast.taken["other"]), (50, 30))
        self.assertAlmostEqual(sum(fast.damage_by_source.values()), 250)
        self.assertEqual(fast.threat, run(250).threat)

    def test_player_hit_reschedules_party_kill_without_rival_damage(self):
        curve = ps.PartyDamage((1, 3), (30, 60), 3, 10)
        self.assertEqual(curve.delivered(2), 30)
        self.assertEqual(curve.lethal_time(80), 5)
        enc = ps.Encounter(mobs=mobs(hp=80, armor=0, leave=None, party=curve, swing_times=()), rival_tps=500)
        char = setup(char=dict(W_MIN=30, W_MAX=30, SPEED=10, CRIT=0))
        result = one(char, enc, ps.Start(mana=0, seal=None))
        self.assertEqual(result.seconds, 3)
        self.assertEqual(result.enemy_seconds, 3)
        self.assertGreater(result.at_risk, 0)
        with self.assertRaises(ValueError):
            one(char, replace(enc, group_dps=500))
        with self.assertRaisesRegex(ValueError, "Unfinished"):
            health.require_kill(one(char, replace(enc, max_seconds=2), ps.Start(mana=0, seal=None)), enc)

    def test_heal_revises_pending_party_kill_only_with_living_healer(self):
        curve = ps.PartyDamage((1, 3, 5), (60, 100, 150), 5, 30)
        target = mobs(hp=100, leave=None, party=curve, swing_times=(), heals=((2, 50, 1),))[0]
        healer = mobs(hp=10, leave=None, swing_times=(), party=ps.PartyDamage((1,), (10,), 1, 0))[0]
        enc = ps.Encounter(mobs=(target, healer), no_melee=((0, 10),))
        self.assertEqual(one(setup(), enc).seconds, 3)
        self.assertEqual(one(setup(), replace(enc, mobs=(replace(target, heals=((2, 50, None),)),))).seconds, 5)
        unit = dict(hp=100, first=0, heals=[(2, 50, 1)],
                    health_events=[(1, False, 60, -1), (3, True, 40, -1), (5, False, 50, 0)])
        self.assertEqual(health.replay_death(unit), 5)
        self.assertEqual(health.crossing(unit, 1), 5)

    def test_first_contact_can_switch_to_ward_while_primary_lives(self):
        primary, ward = mobs(2, hp=200, leave=None, armor=0, swing_times=())
        enc = ps.Encounter(mobs=(primary, replace(ward, hp=4, arrive=1, focus_at=1)))
        char = setup(char=dict(W_MIN=50, W_MAX=50, SPEED=2, CRIT=0))
        result = one(char, enc, ps.Start(mana=0, seal=None))
        self.assertEqual(result.deaths[0], (2, 1, True))

    def test_party_damage_after_last_exchange_counted_once(self):
        def swing(t, src, dst, excess, event="SWING_DAMAGE"):
            return row(t, event, src, dst, advanced=adv(src), suffix=(50, 100, excess, 1, 0, 0, 0, 0, 0, 0))
        lines = [swing(1, ME, MOB, -1), swing(1, ME, MOB, -1, "SWING_DAMAGE_LANDED"),
                 swing(3, ALLY, MOB, 0), swing(8, ALLY, MOB, 1)]
        saved = dict(log=LOG, index=1, start="2026-12-10T12:00:00.000", zone="Dungeon")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / LOG
            path.write_text("\n".join(lines), encoding="utf-8")
            pairs = [(saved, dict(duration_s=2, attackers={MOB: dict(name="Target")}))]
            trace = ro.extract_timelines(pairs, {"character": {"guid": ME}}, [path], damage_tail=5)[LOG, 1]
        enemy = dict(trace["targets"][MOB], hp=100)
        self.assertEqual(enemy["health_events"], [(1, True, 50, -1), (3, False, 50, 0)])
        self.assertEqual(enemy["last"], 1)
        self.assertIsNone(health.exclusion(enemy))
        self.assertEqual(health.replay_death(enemy), 3)
        self.assertEqual(health.crossing(enemy, 2), 1)
        self.assertIsNone(health.replay_death(dict(enemy, hp=101)))
        self.assertFalse(health.reproducible(dict(enemies=[dict(enemy, hp=50)])))
        self.assertFalse(health.complete(dict(enemies=[dict(enemy, hp=None)])))
