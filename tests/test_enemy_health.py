"""Finite enemy HP and the end of a recorded pull."""
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import checkout_paths  # noqa: F401
import log_clock
from pipeline import history_store
from pipeline import enemy_lifetimes as health
from pipeline import kill_records
from pipeline import live_encounters as live
from model.ability_formulas import physical_share
from model import pull_sim as ps
from pipeline import rotation_observations as ro
from test_pull_sim import mobs, one, setup
from test_rotation_observations import ALLY, LOG, ME, MOB, adv, row

setUpModule = log_clock.read_as_local


class Health(unittest.TestCase):
    def test_count_only_pulls_used_to_draw_event_shapes(self):
        from test_rotation_cumulative import row as pull
        rows = [dict(pull("Solo", 47, mobs=1), session=session, level_offset=-2, level_weight=weight)
                for session, weight in [("older", .1)] * 8 + [("a", 1.), ("b", .9)] * 4]
        rows += [dict(rows[0], session="partial", level_weight=5., enemies=[])]
        weighted = [(r["level_weight"], r) for r in rows]
        with patch.object(health, "complete", side_effect=lambda r: bool(r["enemies"])), \
                patch.object(health, "reproducible", return_value=True), \
                patch.object(health, "dynamic_case", return_value=(setup(), ps.Encounter(mobs=mobs()), None)):
            sample = health.summary_for(weighted, 49, "1 attacker")
            cases = live.qualifying_cases(weighted, "1 attacker", sample, {}, None)
        self.assertEqual((sample["pulls"], sample["sessions"]), (8, 2))
        self.assertEqual(len(cases), sample["pulls"])
        self.assertAlmostEqual(sample["weight"], sum(w for w, _ in cases))
        self.assertEqual(sample["complete_pulls"], 16)
        self.assertAlmostEqual(sample["complete_weight"], 8.4)

    def test_finite_roster_keeps_the_creature_swing_school(self):
        unit = dict(unit=1, level=20, armor=None, name="Elemental", first=0, focus=0, raw=100, hp=500,
                    swing_times=[1], other=[], health_events=[(2, False, 500, 0)], kind=dict(swing_school=16))
        encounter = health.encounter(ps.Encounter(mobs=mobs(1)), dict(roster=[unit]),
                                     dict(MOB_LVL=20, MOB_RAW_HIT=100, MOB_SPEED=2))
        self.assertEqual(encounter.mobs[0].swing_school, 16)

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

    def test_death_stops_player_actions_and_is_never_a_fast_kill(self):
        sheet = setup(char=dict(HP=1000, W_MIN=100, W_MAX=100))
        enc = ps.Encounter(mobs=mobs(hp=1500, leave=None, armor=0, swing_times=()),
                           other_hits=((0.1, 5000),), max_seconds=30)
        start = ps.Start(health=500, mana=1000, seal=None)
        dead = one(sheet, enc, start, casts=[(10, ps.STRIKE, 0)])
        self.assertEqual(dead.seconds, dead.died_at)
        self.assertEqual(dead.died_at, 0.1)
        self.assertEqual(dead.casts, [])
        self.assertEqual(dead.deaths, [])
        self.assertLessEqual(dead.counts["swings_out"], 1)
        self.assertEqual(dead.lowest_share, 0)
        with self.assertRaisesRegex(ValueError, "Player died"):
            health.require_kill(dead, enc)
        result = live.measure([(1, (sheet, enc, start))], ((), False), 0, 2, 0)
        self.assertEqual(result["died"], 1)
        self.assertEqual(result["seconds"], 30)
        self.assertEqual(result["lowest"], 0)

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

    def enemy(self, hits, **fields):
        return dict(dict(name="Target", hp=100, first=0.0, life=None, died=5.02, heals=[], corrections=[],
                         health_events=hits), **fields)

    def test_a_kill_that_takes_exactly_the_health_left_is_a_kill(self):
        # The log marks such a hit -1 like any other.
        enemy = self.enemy([(1.0, True, 40, -1), (5.0, False, 60, -1)])
        self.assertIsNotNone(health.exclusion(enemy))
        self.assertTrue(health.complete(dict(enemies=[kill_records.repaired(enemy)])))
        self.assertTrue(health.reproducible(dict(enemies=[kill_records.repaired(enemy)])))
        self.assertEqual(kill_records.repaired(enemy)["hp"], 100)

    def test_a_clean_kill_keeps_its_record(self):
        enemy = self.enemy([(1.0, True, 40, -1), (5.0, False, 70, 10)])
        self.assertIs(kill_records.repaired(enemy), enemy)

    def test_several_killing_marks_and_missing_damage_still_end_at_the_last_hit(self):
        # Each marked hit counts what it took off: 30 of 50 and 1 of 20. 40 of the 100 health were never logged.
        enemy = self.enemy([(1.0, True, 29, -1), (4.99, False, 50, 20), (5.0, False, 20, 19), (6.5, False, 9, -1)],
                           heals=[(2.0, 5, None)], corrections=[(0, 1)])
        fixed = kill_records.repaired(enemy)
        self.assertEqual(fixed["health_events"], [(1.0, True, 29, -1), (4.99, False, 30, -1), (5.0, False, 1, 0)])
        self.assertEqual((fixed["hp"], fixed["max_hp"], fixed["heals"], fixed["corrections"]), (60, 100, [], []))
        self.assertEqual(health.replay_death(fixed), 5.0)
        self.assertEqual(len(enemy["health_events"]), 4)            # the recorded enemy is left as it was

    def test_a_death_is_taken_from_the_log_only(self):
        hits = [(1.0, True, 40, -1), (5.0, False, 30, -1)]
        self.assertIsNone(kill_records.repaired(self.enemy(hits, died=None)))
        self.assertEqual(kill_records.repaired(self.enemy(hits, died=None, first=.5, life=4.6))["hp"], 70)
        self.assertEqual(kill_records.repaired(self.enemy([hits[0], (5.0, False, 30, 0)], died=None))["hp"], 70)
        self.assertIsNone(kill_records.repaired(self.enemy([])))
        self.assertIsNone(kill_records.repaired(self.enemy([(9.0, True, 40, -1)])))   # nothing hit it before its death

    def test_the_end_of_a_longer_fight_is_not_a_kill(self):
        half = [(1.0, True, 20, -1), (5.0, False, 30, -1)]
        self.assertEqual(kill_records.repaired(self.enemy(half))["hp"], 50)
        self.assertIsNone(kill_records.repaired(self.enemy(half, hp=101)))
        self.assertEqual(kill_records.repaired(self.enemy(half, hp=None))["hp"], 50)     # its health was never logged

    def test_an_enemy_can_die_to_its_first_hit(self):
        fixed = kill_records.repaired(self.enemy([(5.0, True, 8, -1)], hp=8, first=5.0))
        self.assertEqual((fixed["hp"], health.replay_death(fixed)), (8, 5.0))

    def test_only_a_win_in_which_every_enemy_died_is_repaired(self):
        exact = self.enemy([(1.0, True, 40, -1), (5.0, False, 60, -1)])
        fled = self.enemy([(1.0, True, 40, -1)], died=None)
        rows = dict(win=dict(died=False, enemies=[exact, exact]), lost=dict(died=True, enemies=[exact]),
                    fled=dict(died=False, enemies=[exact, fled]), older=dict(enemies=[exact]))
        kill_records.repair_wins({"a": dict(rows=list(rows.values()))})
        self.assertEqual([name for name, row in rows.items() if health.complete(row) and health.reproducible(row)], ["win"])
        self.assertIs(rows["fled"]["enemies"][0], exact)

    def test_display_rounding_needs_adjacent_samples_and_one_side(self):
        enemy = dict(health=[dict(t=0, hp=100), dict(t=1, hp=88), dict(t=2, hp=81)])
        hits = [(1, True, 6, -1), (1, True, 4, -1), (2, True, 6, -1)]
        self.assertEqual(history_store.health_deltas(enemy, hits, []), [(1, 2), (2, 1)])
        hits[1] = (1, False, 4, -1)
        self.assertEqual(history_store.health_deltas(enemy, hits, [(2, 1, None)]), [])
        hits.insert(2, (1.5, False, 1, -1))
        self.assertEqual(history_store.health_deltas(enemy, hits, []), [])

    def test_geometry_overrides_only_known_attempts(self):
        pack = mobs(swing_times=(1, 2, 3), behind=(False, True, None), leave=4)
        char = setup(char=dict(BLOCK=100))
        result = one(char, ps.Encounter(mobs=pack, behind_share=1))
        self.assertEqual(result.counts["behind"], 2)
        self.assertEqual(result.counts["swings_in"], 3)

    def test_extreme_armor_cap_in_both_models(self):
        char = setup(char=dict(W_MIN=100, W_MAX=100, CRIT=0))
        self.assertEqual(physical_share(1037000, 48), .25)
        enc = ps.Encounter(mobs=mobs(armor=1037000, leave=.5, swing_times=()))
        self.assertEqual(one(char, enc).damage_by_source["white"], 25)

    def test_replay_only_hits_do_not_change_live_rates(self):
        curve = ps.PartyDamage((2,), (50,), 3, 10)
        target = mobs(guid="a", party=curve)[0]
        hits = [dict(target=t, name=n, amount=20, t=1)
                for t, n in [("a", "Touch of the Grave"), ("a", "Melee"), ("b", "Hammer of Wrath")]]
        replay = health.with_recorded_hits(target, hits)
        self.assertEqual(replay.party.delivered(4), 80)
        self.assertEqual(target.party.delivered(4), 60)

    def test_live_rule_prioritizes_total_damage_and_keeps_uncertain_ties(self):
        base = dict(taken=100, value=100, dps=10)
        for challenger, wins in [(dict(taken=108, value=1000), False), (dict(taken=90, value=1), True),
                                 (dict(taken=99, value=105), False), (dict(taken=100, value=120), True)]:
            challenger["dps"] = 10
            self.assertIs(live.select([base, challenger]), challenger if wins else base)
        self.assertIs(live.select([base, dict(taken=104, value=120, dps=15)]), base)
        faster = dict(taken=100, value=100, dps=12)
        self.assertIs(live.select([base, faster]), faster)
        row = dict(choice=base, event=dict(faults=["Holy Shield"], choice=challenger))
        self.assertIs(live.choice(row), base)

    def test_weighted_confirmation_can_reject_a_sampled_priority(self):
        initial = (ps.JUDGE, ps.SWIFT, ps.SHIELD, ps.FURY, ps.STRIKE)
        choice = dict(priority=initial, reserve=False)
        cases = [(1., (setup(), None, None))]

        def measured(cases, key, price, runs, seed):
            order, reserve = key
            return dict(priority=order, reserve=reserve, taken=100, seconds=10, spend=0, threat=100,
                        value=100 if ps.GROUND in order else 80, dps=10)

        for value, accepted in [(60, False), (100, True)]:
            def confirm(old, new):
                return [dict(measured(cases, k, 0, 1, 0), value=v) for k, v in [(old, 80), (new, value)]]

            with patch.object(live, "measure", measured):
                event = live.compare(cases, choice, 0, confirm)
            self.assertTrue(event["agree"])
            self.assertIsNotNone(event["verification"])
            self.assertEqual(ps.GROUND in live.choice(dict(event=event))["priority"], accepted)
            self.assertEqual(ps.GROUND in event["without"], accepted)
