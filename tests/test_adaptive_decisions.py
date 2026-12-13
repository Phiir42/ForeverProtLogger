"""Adaptive cast choices in the encounter simulator, with deterministic damage and mana."""
from unittest import TestCase, mock

import numpy as np

import checkout_paths  # noqa: F401
import adaptive_rotation as adaptive
import encounter_trials
from procs import Wisdom
from rotation_search import Action, FURY, GROUND, JUDGEMENTS, RotationRules, WISDOM

JUDGE, SWIFT = JUDGEMENTS
SHIELD, STRIKE = adaptive.SHIELD, adaptive.STRIKE


class AdaptiveDecisions(TestCase):
    def setUp(self):
        self.actions = {FURY: Action(2), WISDOM: Action(2), JUDGE: Action(0, 8, False, threat=50)}
        self.wisdom = Wisdom({}, {}, 0, 0, 0, 0, 1, 1)

    def simulate(self, plan, seconds, *mana, passive=0, landing=1, **overrides):
        # No incoming contact or melee swings. Only paid casts and passive regeneration change mana.
        incoming = dict(incoming_table=(1, 0, 0, 0, 0, 1, 2), health=100, regular_swings=0,
                        physical_hit=0, block_value=0, magic_dps=0, resolve=0, absorb_per_swing=0,
                        swings_out=0, landing=1, judge_landing=landing)
        evidence = dict(incoming=incoming, assumptions=dict(RF_ALL=0, MANA_SPRING=0, SS_ICD=3),
                        talents=dict(HS_BLOCK=0, REDOUBT=0, REDOUBT_ANY_SWING=True,
                                     REDOUBT_PROC=0, RECK_BLOCK=0, RECK_CRIT=0),
                        white_threat_per_second=0, shield_damage_threat_per_proc=0,
                        passive_mana=passive, refund_fraction=0)
        rules = RotationRules(100, self.actions, wisdom=self.wisdom, **overrides)
        casts = [[] for _ in mana]

        class Record(adaptive.Policy):
            def choose(self, now, *args):
                for name, mask in super().choose(now, *args):
                    for i in np.flatnonzero(mask):
                        casts[i].append((now, name))
                    yield name, mask

        with mock.patch.object(adaptive, "Policy", Record):
            result = encounter_trials.simulate(rules, evidence, seconds, np.array(mana) / 100, (), {}, 0,
                                               n=len(mana), plan=plan)
        self.assertFalse(result["short"].any())
        self.assertTrue((result["mana"] >= 0).all())
        return casts, result

    def test_hold_switches_at_half_mana_or_last_five_seconds_per_fight(self):
        casts, result = self.simulate("Hold Wisdom", 10, 52, 51)
        self.assertEqual([row[2] for row in casts], [(1.5, FURY), (5, FURY)])
        np.testing.assert_array_equal(result["mana"], [48, 47])

    def test_short_debuff_does_not_restart_wisdom_judgements(self):
        self.actions[SWIFT] = Action(0, 60, False, threat=50)
        casts, result = self.simulate("Hold Wisdom", 20, 25, wisdom_debuff_duration=4)
        self.assertEqual(casts[0], [(0, WISDOM), (0, JUDGE), (15, FURY), (15, JUDGE), (15, SWIFT)])
        self.assertEqual(result["tps"][0], 5)

    def test_missed_judgements_retry_until_the_seal_expires(self):
        self.actions[JUDGE] = Action(0, 2, False)
        casts, result = self.simulate("Judge Wisdom", 4, 25, landing=0, wisdom_duration=3)
        self.assertEqual(casts[0], [(0, WISDOM), (0, JUDGE), (2, JUDGE), (3, FURY)])
        self.assertFalse(result["policy"].judged_once[0])

    def test_judgement_rechecks_seal_before_swift_and_strike(self):
        for name in (JUDGE, SWIFT):
            self.actions[name] = Action(0, 8, False, threat=50, legal_windows=((2, 3),))
        self.actions[STRIKE] = Action(1, 5, legal_windows=((2, 4),))
        casts, result = self.simulate("Judge Wisdom", 4, 75)
        self.assertEqual(casts[0], [(0, WISDOM), (2, JUDGE), (2, FURY), (2, SWIFT), (3.5, STRIKE)])
        self.assertEqual(result["tps"][0], 12.5)

    def test_unaffordable_opener_retries_without_spending_on_cheaper_fury(self):
        self.actions[WISDOM] = Action(10)
        casts, result = self.simulate("Judge Wisdom", 3, 5, 10, 0, passive=5)
        self.assertEqual([row[0] for row in casts], [(1, WISDOM), (0, WISDOM), (2, WISDOM)])
        self.assertTrue(result["policy"].used.all())

    def test_free_swift_judgement_can_land_when_paid_judgement_is_unaffordable(self):
        self.actions[JUDGE] = Action(5, 8, False)
        self.actions[SWIFT] = Action(0, 60, False)
        casts, result = self.simulate("Hold Wisdom", 3, 2, 7)
        self.assertEqual(casts, [[(0, WISDOM), (0, SWIFT)], [(0, WISDOM), (0, JUDGE)]])
        self.assertTrue(result["policy"].judged_once.all())
        np.testing.assert_array_equal(result["policy"].ready[JUDGE], [0, 8])
        np.testing.assert_array_equal(result["policy"].ready[SWIFT], [60, 0])

    def test_mixed_judgement_outcomes_only_retry_the_misses(self):
        self.actions[JUDGE] = Action(1, 2, False, legal_windows=((0, 3),))
        casts, _ = self.simulate("Hold Wisdom", 10, *([25] * 32), landing=.5, wisdom_debuff_duration=1)
        attempts = [sum(name == JUDGE for _, name in row) for row in casts]
        self.assertEqual(set(attempts), {1, 2})

    def test_late_requires_active_fury_and_fifteen_seconds_at_most_thirty_percent(self):
        for duration, used in ((16.5, True), (16.49, False)):
            casts, result = self.simulate("Late Wisdom", duration, 32, 33)
            np.testing.assert_array_equal(result["policy"].used, [used, False])
            self.assertEqual([t for t, n in casts[0] if n == WISDOM], [1.5] if used else [])
            self.assertEqual(casts[0][:2], [(0, FURY), (0, JUDGE)])

    def test_hasted_cooldown_cannot_authorize_an_early_cast_between_simulation_steps(self):
        self.actions[FURY] = Action(2, gcd=1.5 / 1.15)
        for duration, expected in ((16.30, []), (16.49, [1.5 / 1.15]), (16.5, [1.5 / 1.15])):
            casts, _ = self.simulate("Late Wisdom", duration, 30)
            self.assertEqual([t for t, name in casts[0] if name == WISDOM], expected)

    def test_late_switch_after_payment_before_another_global_cooldown(self):
        self.actions[JUDGE] = Action(4, 4, False)
        self.actions[STRIKE] = Action(10, 5, legal_windows=((4, 5),))
        casts, _ = self.simulate("Late Wisdom", 19, 40)
        self.assertEqual(casts[0][:4], [(0, FURY), (0, JUDGE), (4, JUDGE), (4, WISDOM)])
        self.assertNotIn(STRIKE, [n for _, n in casts[0]])

    def test_late_reseals_expired_fury_and_uses_wisdom_only_once(self):
        self.actions[STRIKE] = Action(5, 30)
        casts, _ = self.simulate("Late Wisdom", 20, 37, fury_duration=3, wisdom_duration=2)
        seals = [(t, name) for t, name in casts[0] if name in (FURY, WISDOM)]
        self.assertEqual(seals[:4], [(0, FURY), (3, FURY), (4.5, WISDOM), (6.5, FURY)])
        self.assertEqual(sum(name == WISDOM for _, name in seals), 1)

    def test_shield_reserve_requires_a_window_in_the_next_five_seconds(self):
        self.actions = {GROUND: Action(25, 8), SHIELD: Action(20, 10, legal_windows=((5, 6),))}
        casts, _ = self.simulate("Delay", 6, 44, 45, shield_charges=4)
        self.assertEqual(casts, [[(5, SHIELD)], [(0, GROUND), (5, SHIELD)]])
        casts, _ = self.simulate("Delay", 5, 44, shield_charges=4)
        self.assertEqual(casts, [[(0, GROUND)]])

    def test_lower_rank_shares_tick_lockout_and_its_own_longer_cooldown(self):
        self.actions = {GROUND: Action(80, 4), "Low": Action(10, 9, family=GROUND),
                        "Hidden": Action(15, family=GROUND, searchable=False)}
        casts, result = self.simulate("Downrank", 11, 25, 90)
        self.assertEqual(casts, [[(0, "Low"), (9, "Low")], [(0, GROUND), (8, "Low")]])
        self.assertTrue(result["policy"].lower.all())

    def test_unavailable_plans_do_not_hide_an_affordable_lower_rank(self):
        self.actions.update({GROUND: Action(110), "Low": Action(10, family=GROUND),
                             WISDOM: Action(101), STRIKE: Action(1, searchable=False)})
        rules = RotationRules(100, self.actions, wisdom=self.wisdom)
        self.assertEqual(list(adaptive.plans(rules, 1)), ["Retry Fury", "Downrank"])
        casts, result = self.simulate("Downrank", 3, 12)
        self.assertEqual(casts[0], [(0, FURY), (0, JUDGE), (1.5, "Low")])
        self.assertFalse(result["policy"].delayed.any())

    def test_roundoff_in_ready_times_does_not_relax_payment_or_window_end(self):
        rules = RotationRules(100, {STRIKE: Action(10, 5, legal_windows=((.3, .5),))})
        policy = adaptive.Policy(rules, "Retry Fury", 3)
        policy.gcd[:] = policy.ready[STRIKE][:] = .1 + .2
        args = (2, np.array([True, True, False]), np.array([10, 10 - 1e-10, 10]), *np.zeros((5, 3)))
        [(name, mask)] = policy.choose(.3, *args)
        self.assertEqual(name, STRIKE)
        np.testing.assert_array_equal(mask, [True, False, False])
        args[2][1] = 10
        self.assertEqual(list(policy.choose(.5, *args)), [])
