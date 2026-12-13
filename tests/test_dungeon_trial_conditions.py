"""Opening conditions and independent mana histories in paired dungeon trials."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

import checkout_paths  # noqa: F401
import dungeon_trials as trials
from rotation_search import RotationRules


def saved(index, seconds, mana=.1, length=5):
    return dict(index=index, log="run", zone="Dungeon", start=f"2026-12-12T12:00:{seconds:06.3f}",
                length=length, start_mana=mana, addon_ids=[index])


def evidence():
    return dict(incoming=dict(incoming_table=(1, 0, 0, 0, 0, 1, 2), physical_hit=0, magic_dps=0,
                              block_value=0, health=100, regular_swings=1, landing=1, swings_out=1,
                              resolve=0, absorb_per_swing=0),
                assumptions=dict(STACKING_STA=0, HP_PER_STA=10, KINGS=1, RF_ALL=0, MANA_SPRING=0, SS_ICD=3),
                talents=dict(HS_BLOCK=0, REDOUBT=0, REDOUBT_ANY_SWING=True, REDOUBT_PROC=0,
                             RECK_BLOCK=0, RECK_CRIT=0),
                white_threat_per_second=0, shield_damage_threat_per_proc=0, passive_mana=0, refund_fraction=0)


class DungeonConditions(unittest.TestCase):
    def setUp(self):
        snap = dict(auras=[dict(spell_id=45, name="Camp Benefits",
                                 desc="Mana Well: Restores 29 Mana every 5 seconds."),
                           dict(spell_id=55, name="Warchief's Blessing", desc="10 mana regen every 5 seconds.")])
        self.ch = SimpleNamespace(fight=dict.fromkeys(trials.rt.FIGHT_KEYS, 1), snap=snap)
        self.db = dict(pulls=[], buff_info={45: dict(name="Camp Benefits"), 55: dict(name="Warchief's Blessing")})

    def sequence(self, rows, **kwargs):
        cfg = dict(names=dict(righteous_fury="Righteous Fury"))
        zeros = np.zeros(2)
        result = dict.fromkeys(("tps", "rate", "wait", "death", "end"), zeros)
        with patch.object(trials.et, "character", return_value=(self.ch, {})), \
             patch.object(trials.et, "variants", return_value=[("Equipped", self.ch, {})]), \
             patch.object(trials.rt.gear, "encounter_inputs", return_value=(dict(N_MOBS=1), [], [])), \
             patch.object(trials, "run", return_value=result) as run:
            trials.describe({}, self.db, cfg, rows, **kwargs)
        return run.call_args_list[0].args[2]

    def test_camp_and_blessing_are_added_only_when_confirmed(self):
        self.db["pulls"] = [dict(id=i, start=i, buffs=[45, 55], buffs_source=source, instance=dict(type="party"))
                            for i, source in ((1, "live"), (2, "unknown"))]
        for i, expected in ((1, 49), (2, 10)):
            with self.subTest(index=i):
                sequence = self.sequence([(saved(i, 0), {})])
                with patch.object(trials, "projected", return_value=(RotationRules(100, {}), evidence())):
                    result = trials.run(self.ch, {}, sequence, {}, "Retry Fury", n=2)
                np.testing.assert_allclose(result["end"], expected)

    def test_timer_excludes_spirit_time_after_recorded_casts(self):
        # The last three of the four seconds outside the rule follow the second payment.
        native = dict(duration_s=14, spends=[3, 6], out5_s=4)
        sequence = self.sequence([(saved(1, 0, length=14), native)])
        rules = RotationRules(100, {}, spirit_mana_per_second=2)
        with patch.object(trials, "projected", return_value=(rules, evidence())):
            result = trials.run(self.ch, {}, sequence, {}, "Retry Fury", n=2)
        # The alternative casts nothing. The opening delay still costs two seconds of regeneration.
        np.testing.assert_allclose(result["end"], 34)

    def test_recorded_death_and_mana_spent_in_gap_restart_the_sequence(self):
        rows = [(saved(1, 0), dict(health=dict(died=True))), (saved(2, 6), {}),
                (saved(3, 16), dict(duration_s=5, spends=[], out5_s=3)), (saved(4, 22), {})]
        self.assertEqual([pause for _, _, pause, _ in self.sequence(rows)], [None, None, None, 1])

    def test_trace_resolves_expired_and_partially_observed_opening_delays(self):
        rows = [(saved(1, 0), dict(duration_s=5, spends=[0], out5_s=0)),
                (saved(2, 13), dict(duration_s=5, spends=[], out5_s=5))]
        traces = {("run", 1): dict(carry_in=dict(last_spend=-.5)),
                  ("run", 2): dict(carry_in=dict(last_spend=-6))}
        first, second = self.sequence(rows, traces=traces)
        self.assertEqual(first[0]["initial_spirit_delay"], 4.5)
        self.assertIsNone(second[2])
        self.assertEqual(second[0]["initial_spirit_delay"], 0)

    def test_gap_respects_zone_and_native_milliseconds(self):
        first = saved(1, 0, length=.1)
        self.assertEqual(trials.gap(first, saved(2, .1)), 0)
        self.assertIsNone(trials.gap(first, saved(2, .099)))
        self.assertIsNone(trials.gap(first, dict(saved(2, 1), zone="Another")))

    def test_opening_delay_is_limited_by_the_first_recorded_payment(self):
        self.assertEqual(trials._opening_delay(dict(duration_s=9, spends=[1], out5_s=3)), 1)
        self.assertEqual(trials._opening_delay(dict(duration_s=9, spends=[0], out5_s=4)), 0)
        self.assertEqual(trials._opening_delay({}), 0)
        first = saved(1, 0)
        # The payment was exactly at the end of the first pull, outside the gap.
        self.assertEqual(trials.gap(first, dict(saved(2, 8), initial_spirit_delay=2)), 3)

    def test_paired_encounters_with_mixed_deaths_restart_only_the_affected_runs(self):
        rules = RotationRules(100, {})
        danger = evidence()
        danger["incoming"].update(incoming_table=(.5, 0, 0, 0, 0, 1, 1), physical_hit=200)
        sequence = [(saved(1, 0, length=1), dict(N_MOBS=1), None, 0),
                    (saved(2, 2, mana=.7, length=1), dict(N_MOBS=1), 1, 0)]
        with patch.object(trials, "projected", side_effect=[(rules, danger), (rules, evidence())] * 2):
            a, b = [trials.run(self.ch, {}, sequence, {}, plan, n=32) for plan in ("Retry Fury", "Downrank")]
        self.assertTrue(a["death"].any() and not a["death"].all())
        np.testing.assert_array_equal(a["death"], b["death"])
        np.testing.assert_allclose(a["wait"], np.where(a["death"], 0, 6))
        np.testing.assert_allclose(a["end"], np.where(a["death"], 70, 40))
        np.testing.assert_allclose(a["end"], b["end"])

    def test_only_newly_dead_trials_restart_and_all_pairs_keep_their_seeds(self):
        sequence = [(saved(i, 6 * i, mana=.25), dict(N_MOBS=1), None if i == 1 else 1, 0) for i in (1, 2, 3)]
        starts = []

        def simulate(rules, ev, duration, fraction, *args, seed, spirit_delay, **kwargs):
            starts.append((seed, fraction.copy(), np.broadcast_to(spirit_delay, (2,)).copy()))
            first = seed == trials.et.SEED
            return dict(tps=np.array([20., 10.]), mana=np.array([0., 10.] if first else [70., 90.]),
                        dead=np.array([first, False]), spirit_delay=np.array([4., 4.]))

        with patch.object(trials, "projected", return_value=(RotationRules(100, {}), evidence())), \
             patch.object(trials.et, "simulate", side_effect=simulate):
            for plan in ("Retry Fury", "Downrank"):
                result = trials.run(self.ch, {}, sequence, {}, plan, n=2)
        self.assertEqual([s for s, _, _ in starts], [trials.et.SEED + k for k in (0, 1, 2)] * 2)
        for _, fraction, delay in starts[1::3]:
            np.testing.assert_allclose(fraction, [.25, .4])
            np.testing.assert_allclose(delay, [0, 0])
        for _, fraction, delay in starts[2::3]:
            np.testing.assert_allclose(fraction, [.7, .9])
            np.testing.assert_allclose(delay, [3, 3])
        np.testing.assert_allclose(result["wait"], [0, 6])
        np.testing.assert_allclose(result["rate"], [300/17, 150/23])
        np.testing.assert_array_equal(result["death"], [True, False])

    def test_repeated_trials_do_not_accumulate_pull_buffs_on_the_projection(self):
        sequence = [(saved(1, 0), dict(N_MOBS=1), None, 10)]
        ev = evidence()
        with patch.object(trials, "projected", return_value=(RotationRules(100, {}), ev)):
            a, b = [trials.run(self.ch, {}, sequence, {}, "Retry Fury", n=2) for _ in range(2)]
        np.testing.assert_allclose(a["end"], [20, 20])
        np.testing.assert_allclose(b["end"], a["end"])
        self.assertEqual(ev["passive_mana"], 0)
