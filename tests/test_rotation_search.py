"""Tests of model/rotation_search.py: the rotation rules (global cooldown, Judgements, seals, Consecration ticks,
Holy Shield charges, mana refunds) and the priority, replay and search functions."""

import unittest
from dataclasses import replace

import checkout_paths  # noqa: F401  (pipeline/ and model/ on the import path)
from rotation_search import Action, CRUSADER, FURY, GROUND, RotationRules, WISDOM, optimize, replay, run_priority


class RotationSearchTest(unittest.TestCase):
    def test_search_rejects_an_illegal_cast_and_replay_reports_every_reason(self):
        from rotation_search import _Fight
        rules = RotationRules(100, {"Judgement": Action(50, cooldown=8, legal_windows=((2, 3),))})
        fight = _Fight(rules, 4, initial_cooldowns={"Judgement": 2}, initial_gcd_remaining=1,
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

    def test_spacing_delays_off_global_combinations_without_delaying_fixed_spells(self):
        rules = RotationRules(100, {"A": Action(10, cooldown=8, gcd=False),
                                    "B": Action(10, cooldown=8), "C": Action(10, cooldown=8),
                                    "Utility": Action(5, gcd=False)})
        base = run_priority(rules, 2, 100, ["A", "B", "C"])
        self.assertEqual(base.casts, ((0, "A"), (0, "B"), (1.5, "C")))
        timed = run_priority(rules, 2, 100, ["A", "B", "C"], cast_spacing=.25,
                             fixed_casts=[(.125, "Utility")], step=.5)
        self.assertEqual(timed.casts, ((0, "A"), (.125, "Utility"), (.25, "B"), (1.75, "C")))
        self.assertEqual(timed.mana_remaining, 65)
        for bad in (-1, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                run_priority(rules, 2, 100, ["A"], cast_spacing=bad)

    def test_spacing_rechecks_eligibility_and_never_extends_the_pull(self):
        rules = RotationRules(100, {"A": Action(0, cooldown=8, gcd=False),
                                    "B": Action(40, cooldown=8, legal_windows=((0, .2),)),
                                    "C": Action(15, cooldown=8)})
        result = run_priority(rules, .4, 100, ["A", "B", "C"], cast_spacing=.25)
        self.assertEqual(result.casts, ((0, "A"), (.25, "C")))
        self.assertEqual(run_priority(rules, .4, 100, ["A", "C"], cast_spacing=.5).casts, ((0, "A"),))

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

    def test_ending_mana_allows_temporary_deficit_and_rechecks_incumbent(self):
        rules = RotationRules(100, {"Cheap": Action(20, threat=10), "Expensive": Action(50, threat=30)},
                              base_mana_per_second=10)
        actual = replay(rules, 1, 100, [(0, "Expensive")])
        best = optimize(rules, 1, 100, minimum_end_mana=90, incumbent=actual)
        self.assertEqual(best.threat, 10)
        self.assertAlmostEqual(best.mana_remaining, 90)
        with self.assertRaisesRegex(ValueError, "ending mana"):
            optimize(rules, 1, 100, minimum_end_mana=90, fixed_casts=actual.casts, incumbent=actual)
        for bad in (-1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                optimize(rules, 1, 100, minimum_end_mana=bad)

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
            result = run_priority(rules, duration, 100, [GROUND], initial_gcd_remaining=.87)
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

    def test_optimize_waits_for_mana_preserves_utility_and_meets_survival_floor(self):
        rules = RotationRules(20, {
            "Holy Shield": Action(10, 10), "Big hit": Action(15, 10, threat=90),
            "Small hit": Action(5, 5, threat=50), "Cleanse": Action(5, searchable=False),
        }, base_mana_per_second=5, shield_charges=4, shield_procs_per_second=2,
            shield_prevention_per_proc=4)
        fixed = [(1, "Cleanse")]
        result = optimize(rules, 5, 5, minimum_prevention=16, fixed_casts=fixed)
        self.assertTrue(result.meets_floor)
        self.assertIn((1, "Cleanse"), result.casts)
        self.assertEqual(result, replay(rules, 5, 5, result.casts))
        self.assertEqual(result.threat, 50)
        self.assertEqual(result.prevented, 16)

    def test_priority_uses_each_spells_gcd_and_keeps_beam_grid(self):
        haste = 1.5 / 1.15
        rules = RotationRules(100, {"Fast": Action(10, 8, gcd=haste, threat=20),
                                    "Normal": Action(10, threat=10)})
        result = run_priority(rules, 2.9, 100, ["Fast", "Normal"])
        self.assertEqual(result.casts, ((0, "Fast"), (haste, "Normal"), (haste + 1.5, "Normal")))
        self.assertEqual(result.mana_remaining, 70)
        self.assertEqual(result, replay(rules, 2.9, 100, result.casts, tolerance=0))
        self.assertEqual(optimize(rules, 2.9, 100).casts, ((0, "Fast"), (1.5, "Normal")))
        self.assertEqual(optimize(rules, 2.9, 100, incumbent=result), result)

    def test_priority_wakes_at_cast_completion_and_independent_cooldowns(self):
        rules = RotationRules(100, {"Cast": Action(20, 8, gcd=1.3, cast_time=.87),
                                    "Instant": Action(10, 8),
                                    "Extra": Action(5, .62, gcd=False)})
        result = run_priority(rules, 1.6, 50, ["Cast", "Instant", "Extra"])
        self.assertEqual(result.casts, ((0, "Cast"), (.87, "Extra"), (1.3, "Instant"), (.87 + .62, "Extra")))
        self.assertEqual(result.mana_remaining, 10)
        self.assertEqual(result, replay(rules, 1.6, 50, result.casts, tolerance=0))

    def test_priority_mana_event_and_fixed_cast_share_a_deadline(self):
        rules = RotationRules(100, {"Hit": Action(20, gcd=1.3),
                                    "Utility": Action(30, searchable=False)})
        fight = dict(initial_gcd_remaining=.17, mana_events=((.23, 25, None),))
        result = run_priority(rules, 2, 30, ["Hit"], fixed_casts=[(1.53, "Utility")],
                              mana_reserve={"Hit": 5}, **fight)
        self.assertEqual(result.casts, ((.23, "Hit"), (1.53, "Utility")))
        self.assertEqual(result.mana_remaining, 5)
        self.assertEqual(result, replay(rules, 2, 30, result.casts, **fight))
        late = run_priority(rules, 2, 30, ["Hit"], fixed_casts=[(1.52, "Utility")], **fight)
        self.assertEqual(late.casts, ((1.52, "Utility"),))

    def test_priority_fixed_off_gcd_deadline_and_end_of_fight(self):
        rules = RotationRules(100, {"Cast": Action(20, gcd=1.3, cast_time=.8),
                                    "Utility": Action(10, gcd=False, searchable=False)})
        fight = dict(initial_gcd_remaining=.2, fixed_casts=[(.99, "Utility"), (1.79, "Utility")])
        result = run_priority(rules, 2.29, 100, ["Cast"], **fight)
        self.assertEqual(result.casts, ((.99, "Utility"), (.99, "Cast"), (1.79, "Utility")))
        self.assertEqual(result.mana_remaining, 60)

    def test_fixed_rank_reserves_shared_cooldown_across_unrelated_utility(self):
        lower = f"{GROUND} (Rank 1)"
        rules = RotationRules(100, {GROUND: Action(30, 8, searchable=False),
                                    lower: Action(10, 8, family=GROUND, threat=100),
                                    "Hit": Action(10, 10, threat=10),
                                    "Utility": Action(5, gcd=False, searchable=False)})
        fixed = [(2.1, "Utility"), (4.3, GROUND)]
        expected = ((0, "Hit"), *fixed)
        result = run_priority(rules, 6, 100, [lower, "Hit"], fixed_casts=fixed)
        self.assertEqual(result.casts, expected)
        self.assertEqual(result.mana_remaining, 55)
        self.assertEqual(optimize(rules, 6, 100, fixed_casts=fixed, beam_width=1).casts, expected)

    def test_fixed_family_deadline_includes_cast_time_and_advances_after_each_use(self):
        rules = RotationRules(100, {"Rank": Action(10, 4, cast_time=.3, family="Spell"),
                                    "Spell": Action(10, 1, searchable=False)})
        fixed = [(4.3, "Spell"), (10, "Spell")]
        result = run_priority(rules, 12, 100, ["Rank"], fixed_casts=fixed)
        self.assertEqual(result.casts, ((0, "Rank"), *fixed, (11.5, "Rank")))
        self.assertEqual(result, replay(rules, 12, 100, result.casts))

    def test_priority_charges_cast_at_decimal_deadline_before_fixed_cast(self):
        rules = RotationRules(100, {"Cast": Action(20, cast_time=.2, threat=10),
                                    "Utility": Action(10, gcd=False, searchable=False)})
        result = run_priority(rules, .3, 100, ["Cast"], initial_gcd_remaining=.1,
                              fixed_casts=[(.3, "Utility")])
        self.assertEqual(result.casts, ((.1, "Cast"), (.3, "Utility")))
        self.assertEqual((result.mana_remaining, result.threat), (70, 10))
        self.assertEqual(result, replay(rules, .3, 100, result.casts, initial_gcd_remaining=.1))

    def test_priority_includes_exact_minimum_remaining_at_gcd(self):
        rules = RotationRules(100, {"Opener": Action(0, 10, gcd=1.3), "Hit": Action(10, 8)})
        for duration, hits in ((3.3, ((1.3, "Hit"),)), (3.29, ())):
            result = run_priority(rules, duration, 100, ["Opener", "Hit"], minimum_remaining={"Hit": 2})
            self.assertEqual(result.casts, ((0, "Opener"), *hits))

    def test_priority_uses_event_before_later_cooldown_and_skips_closed_windows(self):
        rules = RotationRules(100, {"Hit": Action(10, gcd=1.3),
                                    "Extra": Action(5, 8, gcd=False, requires_target=True,
                                                    legal_windows=((.19, .28),))})
        result = run_priority(rules, 1.31, 100, ["Hit", "Extra"], step=2,
                              target_counts=((0, 0), (.21, 1)), blocked_windows=((.1, .24),))
        self.assertEqual(result.casts, ((0, "Hit"), (.24, "Extra"), (1.3, "Hit")))

    def test_priority_rechecks_regeneration_and_reserve_at_gcd(self):
        rules = RotationRules(100, {"Hit": Action(13, gcd=1.3)}, base_mana_per_second=10)
        result = run_priority(rules, 3.9, 15, ["Hit"], mana_reserve={"Hit": 2})
        self.assertEqual(result.casts, ((0, "Hit"), (1.3, "Hit"), (2.6, "Hit")))
        self.assertAlmostEqual(result.mana_remaining, 15)
        short = run_priority(rules, 1.6, 14, ["Hit"], mana_reserve={"Hit": 2})
        self.assertEqual(short.casts, ((.5, "Hit"),))

    def test_priority_cast_time_clips_at_end_and_search_preserves_external_timing(self):
        rules = RotationRules(100, {
            "Execute": Action(50, 6, gcd=1.0, threat=100, requires_target=True, cast_time=1, legal_windows=((2, 5),)),
            "Fast": Action(0, 2, threat=1),
            "Potion": Action(0, gcd=False, mana_gain=60, searchable=False),
        })
        assert replay(rules, 4, 100, [(3.25, "Execute")]).threat == 0
        result = run_priority(rules, 5, 0, ["Execute"], fixed_casts=[(2.25, "Potion")])
        self.assertEqual(result.casts, ((2.25, "Potion"), (2.25, "Execute")))
        self.assertEqual(result.threat, 100)

    def test_per_spell_gcd_allows_cast_before_fixed_gcd_and_incumbent_survives(self):
        rules = RotationRules(100, {"Attack": Action(0, 10, gcd=1.0, threat=40, legal_windows=((0.1, 0.3),)),
                                    "Utility": Action(0, searchable=False)})
        fixed = [(1.25, "Utility")]
        actual = replay(rules, 4, 0, [(0.2, "Attack"), *fixed])
        found = optimize(rules, 4, 0, fixed_casts=fixed, incumbent=actual)
        self.assertEqual(actual, found)
        found = optimize(rules, 4, 0, step=0.25, fixed_casts=fixed)
        self.assertEqual(found.casts, ((0.25, "Attack"), (1.25, "Utility")))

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
        searched = optimize(rules, 4, 100, blocked_windows=locks)
        self.assertEqual(searched.issues, ())
        self.assertIn((2.5, "Execute"), searched.casts)

    def test_priority_reserves_mana_for_later_utility_by_default(self):
        rules = RotationRules(40, {"Attack": Action(20, threat=80),
                                    "Cleanse": Action(30, searchable=False)})
        fixed = [(3.287, "Cleanse")]
        result = run_priority(rules, 4, 40, ["Attack"], fixed_casts=fixed)
        self.assertEqual(result.casts, ((3.287, "Cleanse"),))
        self.assertEqual(result.mana_remaining, 10)
        with self.assertRaisesRegex(ValueError, "could not preserve"):
            run_priority(rules, 4, 40, ["Attack"], fixed_casts=fixed, reserve_fixed_mana=False)

    def test_search_falls_back_to_the_fixed_casts_when_the_beam_spent_their_mana(self):
        """The beam ranks states by threat, so every state it keeps can have spent the mana a later fixed cast needs."""
        rules = RotationRules(60, {"Attack": Action(20, 1.5, threat=80), "Cleanse": Action(30, searchable=False)})
        fixed = [(5, "Cleanse")]
        result = optimize(rules, 6, 40, fixed_casts=fixed, beam_width=1)
        self.assertEqual((result.casts, result.issues, result.mana_remaining), (((5, "Cleanse"),), (), 10))
        self.assertTrue(result.search_pruned)
        self.assertTrue(result.meets_floor)
        self.assertFalse(optimize(rules, 6, 40, fixed_casts=fixed, beam_width=1, minimum_prevention=5).meets_floor)
        costly = RotationRules(60, {"Attack": Action(20, 1.5, threat=80), "Cleanse": Action(70, searchable=False)})
        with self.assertRaisesRegex(ValueError, "No legal schedule"):
            optimize(costly, 6, 40, fixed_casts=fixed, beam_width=1)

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
        candidate = run_priority(rules, 11, 150, [GROUND, lower], mana_reserve={GROUND: 25}, **fight)
        self.assertEqual(candidate.casts, ((0, lower),))
        self.assertEqual(candidate.threat, (6 * 4 + 2 * 2) * 8)
        self.assertEqual(candidate, replay(rules, 11, 150, candidate.casts, **fight))
        too_reserved = run_priority(rules, 11, 150, [GROUND, lower], mana_reserve={GROUND: 30}, **fight)
        self.assertEqual(too_reserved.casts, ())
        blocked = replay(rules, 2, 400, [(1.5, GROUND)], initial_cooldowns={lower: 2}, **fight)
        self.assertEqual(blocked.issues, ((1.5, GROUND, "cooldown"),))
        carry = replay(rules, 2.25, 0, [], initial_consecration_action=lower, initial_consecration_remaining=2.2, **fight)
        self.assertEqual(carry.threat, (6 * 4 + 2 * 2) * 3)
        best = optimize(rules, 5, 150, **fight)
        self.assertEqual(best.casts, ((0, lower),))
        self.assertEqual(best.threat, (6 * 4 + 2 * 2) * 5)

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
