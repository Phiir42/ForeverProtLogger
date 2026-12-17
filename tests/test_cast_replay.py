"""Recorded payments, damage, spell timers and eligibility in cast_replay."""
import unittest
from dataclasses import replace

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model.cast_replay import Action, CRUSADER, FURY, GROUND, RotationRules, WISDOM, replay


class CastReplayTest(unittest.TestCase):
    def test_replay_reports_every_reason_for_an_illegal_cast(self):
        from model.cast_replay import make_fight
        rules = RotationRules(100, {"Judgement": Action(50, cooldown=8, legal_windows=((2, 3),))})
        fight = make_fight(rules, 4, initial_cooldowns={"Judgement": 2}, initial_gcd_remaining=1,
                       blocked_windows=((0, 2),), target_counts=((0, 0),))
        state = fight.start(10)
        self.assertFalse(fight.can_cast(state, "Judgement"))
        self.assertEqual(fight.problems(state, "Judgement"),
                         ["cooldown", "global cooldown", "40.0 mana short", "outside eligibility window",
                          "player incapacitated", "no target", "no active seal"])
        child = fight.advance(state, 2)
        self.assertEqual(state.time, 0)
        self.assertEqual(child.time, 2)
        self.assertEqual(fight.problems(child, "Judgement"), ["40.0 mana short", "no target", "no active seal"])

    def test_periodic_spirit_is_replay_only_and_independent_of_event_splits(self):
        rules = RotationRules(100, {"Hit": Action(10)}, spirit_mana_per_second=10)
        for end, expected in ((5, 40), (5.001, 45), (5.5, 45), (5.501, 50)):
            result = replay(rules, end, 50, [(0, "Hit")], spirit_period=.5)
            self.assertEqual(result.mana_remaining, expected)
        events = [(5.1, 1, None), (5.2, 2, None)]
        self.assertEqual(replay(rules, 5.3, 50, [(0, "Hit")], mana_events=events,
                                spirit_period=.5).mana_remaining, 48)
        self.assertAlmostEqual(replay(rules, 5.3, 50, [(0, "Hit")]).mana_remaining, 43)
        self.assertEqual(replay(rules, 1.1, 50, [], initial_spirit_delay=1, spirit_period=.5).mana_remaining, 55)
        for bad in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                replay(rules, 1, 50, [], spirit_period=bad)

    def test_cast_time_payment_and_spirit_restart_at_success(self):
        rules = RotationRules(100, {"Execute": Action(50, cast_time=1)}, spirit_mana_per_second=10)
        payments = []
        result = replay(rules, 6, 60, [(0, "Execute")], initial_spirit_delay=.5, payments=payments)
        self.assertEqual(payments, [(1, "Execute", 65, 50)])
        self.assertEqual(result.mana_remaining, 15)
        self.assertTrue(replay(rules, 2, 45, [(0, "Execute")]).issues)
        self.assertEqual(replay(rules, .5, 100, [(0, "Execute")]).mana_remaining, 100)
        self.assertEqual(replay(rules, 1, 100, [(0, "Execute")]).mana_remaining, 50)

    def test_off_gcd_judgements_are_independent_and_keep_seals(self):
        rules = RotationRules(100, {
            "Judgement": Action(5, 8, False, threat=5, crusader_threat=3),
            "Swift Judgement": Action(0, 60, False, threat=5, crusader_threat=3),
            FURY: Action(10),
            "Holy Strike": Action(1, 10, threat=10, crusader_threat=7),
        })
        casts = [(0, "Judgement"), (0, FURY), (0, "Swift Judgement"),
                 (1.5, "Holy Strike"), (8, "Judgement")]
        result = replay(rules, 9, 100, casts, initial_seal=CRUSADER)
        self.assertEqual(result.issues, ())
        self.assertAlmostEqual(result.threat, 33)
        self.assertEqual(result.mana_remaining, 79)
        violated = replay(rules, 3, 100, [(0, "Judgement"), (0, "Swift Judgement"), (1, "Judgement")],
                          initial_seal=FURY)
        self.assertEqual(violated.issues, ((1, "Judgement", "cooldown"),))

    def test_wisdom_returns_require_the_matching_active_aura(self):
        rules = RotationRules(100, {FURY: Action(10), CRUSADER: Action(10),
                                    "Judgement": Action(5, 1, False, threat=5)})
        mana = ((0.5, 3, WISDOM), (1.0, 3, "Judgement of Wisdom"), (2.0, 5, WISDOM),
                (2.0, 3, "Judgement of Wisdom"), (4.0, 10, "Judgement of Wisdom"), (4.0, 2, None))
        casts = [(0, "Judgement"), (1, FURY), (1, "Judgement"), (3, CRUSADER), (3, "Judgement")]
        result = replay(rules, 5, 50, casts, initial_seal=WISDOM, mana_events=mana)
        self.assertEqual(result.issues, ())
        self.assertEqual(result.mana_remaining, 26)
        self.assertEqual(result.threat, 5)

    def test_consecration_ticks_follow_target_count_and_end_at_pull_boundary(self):
        rules = RotationRules(100, {"Consecration": Action(20, 8)},
                              consecration_primary_threat_per_tick=10, consecration_extra_threat_per_tick=3)
        pulls = ((0, 6), (2, 3), (3, 0))
        result = replay(rules, 3.5, 100, [(0, "Consecration")], target_counts=pulls)
        self.assertAlmostEqual(result.threat, 76)
        result = replay(rules, 2.25, 100, [], initial_consecration_remaining=2.2, target_counts=pulls)
        self.assertAlmostEqual(result.threat, 122)

    def test_fractional_consecration_last_tick_at_fight_end(self):
        rules = RotationRules(100, {GROUND: Action(20, 8)}, consecration_threat_per_tick=10)
        for duration, threat in ((8.87, 80), (8.869, 70)):
            result = replay(rules, duration, 100, [(.87, GROUND)], initial_gcd_remaining=.87)
            self.assertEqual(result.casts, ((.87, GROUND),))
            self.assertEqual(result.threat, threat)
            self.assertEqual(result, replay(rules, duration, 100, result.casts))

    def test_holy_shield_consumes_fractional_charges_on_timed_blocks(self):
        rules = RotationRules(100, {"Holy Shield": Action(20, 10)}, base_damage_per_second=10,
                              shield_charges=4, shield_threat_per_proc=15, shield_prevention_per_proc=5,
                              shield_mana_per_proc=2)
        opportunities = ((0.25, 0.5), (0.75, 0.5), (1.25, 1), (1.75, 3), (2.25, 1), (5, 5))
        result = replay(rules, 5, 75, [(0, "Holy Shield")], shield_opportunities=opportunities)
        self.assertEqual((result.threat, result.prevented, result.damage_taken, result.mana_remaining),
                         (60, 20, 30, 63))

    def test_delayed_payment_and_a_fixed_mana_gain(self):
        rules = RotationRules(100, {
            "Execute": Action(50, 6, gcd=1., threat=100, requires_target=True, cast_time=1, legal_windows=((2, 5),)),
            "Potion": Action(0, gcd=False, mana_gain=60, searchable=False),
        })
        self.assertEqual(replay(rules, 4, 100, [(3.25, "Execute")]).threat, 0)
        result = replay(rules, 5, 0, [(2.25, "Potion"), (2.25, "Execute")])
        self.assertFalse(result.issues)
        self.assertEqual(result.threat, 100)

    def test_replay_reports_native_timing_model_and_mana_disagreement(self):
        rules = RotationRules(30, {"Attack": Action(20, 1.5, threat=10)})
        result = replay(rules, 5, 25, [(0, "Attack"), (1.488, "Attack"), (2, "Unknown")])
        self.assertEqual(result.issues, ((1.488, "Attack", "15.0 mana short"), (2, "Unknown", "unsupported action")))
        self.assertEqual((result.threat, result.mana_remaining), (20, 0))

    def test_locks_prevent_activation_and_interrupt_casts(self):
        rules = RotationRules(100, {"Execute": Action(0, threat=100, cast_time=1),
                                    "Instant": Action(0, threat=10)})
        locks = ((0.75, 2.25),)
        observed = replay(rules, 4, 100, [(0, "Execute"), (1.5, "Instant"), (3, "Execute")],
                          blocked_windows=locks)
        self.assertEqual(observed.issues, ((0, "Execute", "player incapacitated"),
                                           (1.5, "Instant", "player incapacitated")))
        self.assertEqual(observed.threat, 100)

    def test_refunds_follow_observed_anchors_and_candidate_blocks_after_icd(self):
        rules = RotationRules(200, {"Holy Shield": Action(0, 10)}, shield_charges=4,
                              shield_refund_mana=40, shield_refund_extra_per_proc=0.5)
        combat = dict(shield_opportunities=((0.501, 1), (1.967, 1), (3.503, 1), (4.672, 1)),
                      shield_refund_events=((0.501, 40, True, 0.5),),
                      observed_shield_windows=((0, 2),))
        historical = replay(rules, 5, 0, [(0, "Holy Shield")], **combat)
        # Native refund at .501 then .5 probability at 3.503 and .25 at 4.672.
        self.assertEqual(historical.mana_remaining, 70)
        inactive = replay(rules, 5, 0, [], **combat)
        self.assertEqual(inactive.mana_remaining, 20)
        blocked = replay(rules, 5, 0, [], initial_refund_icd_remaining=1, **combat)
        self.assertEqual(blocked.mana_remaining, 0)

    def test_exhausted_recorded_shield_does_not_earn_extra_refunds(self):
        rules = RotationRules(200, {"Holy Shield": Action(0, 10)}, shield_charges=4,
                              shield_refund_mana=40, shield_refund_extra_per_proc=.5)
        fight = dict(shield_opportunities=((4, 1),), shield_refund_events=((1, 40, True, .5),),
                     observed_shield_windows=((0, 2),), spent_shields=((0, 2),))
        matched = replay(rules, 5, 0, [(.001, "Holy Shield")], **fight)
        moved = replay(rules, 5, 0, [(.1, "Holy Shield")], **fight)
        self.assertEqual(matched.mana_remaining, 40)
        self.assertEqual(moved.mana_remaining, 60)

    def test_lower_consecration_ranks_share_cooldown_and_keep_their_ground_damage(self):
        lower = f"{GROUND} (Rank 1)"
        rules = RotationRules(400, {
            GROUND: Action(288, 8),
            lower: Action(122, 8, family=GROUND, ground_primary_threat_per_tick=6,
                          ground_extra_threat_per_tick=2),
        }, consecration_primary_threat_per_tick=15, consecration_extra_threat_per_tick=6)
        fight = dict(target_counts=((0, 6),))
        candidate = replay(rules, 11, 150, [(0, lower)], **fight)
        self.assertEqual(candidate.threat, (6 * 4 + 2 * 2) * 8)
        self.assertEqual(candidate.mana_remaining, 28)
        blocked = replay(rules, 2, 400, [(1.5, GROUND)], initial_cooldowns={lower: 2}, **fight)
        self.assertEqual(blocked.issues, ((1.5, GROUND, "cooldown"),))
        carry = replay(rules, 2.25, 0, [], initial_consecration_action=lower,
                       initial_consecration_remaining=2.2, **fight)
        self.assertEqual(carry.threat, (6 * 4 + 2 * 2) * 3)

    def test_mana_cap_changes_clamp_absolute_mana_and_scale_modeled_refund(self):
        rules = RotationRules(200, {}, base_mana_per_second=10)
        result = replay(rules, 5, 150, [], mana_caps=((1.1, 100), (3.25, 200)))
        self.assertAlmostEqual(result.mana_remaining, 117.5)
        low = replay(rules, 5, 50, [], mana_caps=((1, 100), (3.25, 200)))
        self.assertAlmostEqual(low.mana_remaining, 100)
        shields = replace(rules, actions={"Holy Shield": Action(0)}, base_mana_per_second=0,
                          shield_refund_mana=40, shield_refund_extra_per_proc=1)
        result = replay(shields, 5, 0, [(0, "Holy Shield")], mana_caps=((1.1, 100),),
                        shield_opportunities=((2.31, 1),), shield_refund_events=())
        self.assertEqual(result.mana_remaining, 20)

    def test_locks_suspend_melee_and_blocks_but_keep_persistent_damage(self):
        rules = RotationRules(200, {GROUND: Action(20)}, base_threat_per_second=25,
                              locked_melee_threat_per_second=15, fury_threat_per_second=12,
                              fury_prevention_per_second=5, shield_threat_per_proc=60,
                              consecration_threat_per_tick=12)
        result = replay(rules, 5, 100, [(0, GROUND)], initial_seal=FURY, initial_shield_remaining=5,
                        blocked_windows=((1.1, 3.1),), shield_opportunities=((1.6, 1), (2.2, 1)))
        self.assertAlmostEqual(result.threat, 25 * 3 + 10 * 2 + 12 * 3 + 12 * 5)
        self.assertAlmostEqual(result.prevented, 5 * 3)
