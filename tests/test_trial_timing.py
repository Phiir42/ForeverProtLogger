"""Exact cast times, paired trial outcomes and encounter recommendations."""
from types import SimpleNamespace
from unittest import TestCase, mock

import numpy as np

import checkout_paths  # noqa: F401
import adaptive_rotation as adaptive
import encounter_trials as et
from procs import Wisdom
from rotation_search import Action, FURY, GROUND, JUDGEMENTS, RotationRules, WISDOM


JUDGE, _ = JUDGEMENTS
HASTED = 1.5 / 1.15


class TrialTiming(TestCase):
    def setUp(self):
        self.actions = {FURY: Action(2, gcd=HASTED), WISDOM: Action(2),
                        JUDGE: Action(0, 8, False, threat=50)}
        self.incoming = dict(incoming_table=(1, 0, 0, 0, 0, 1, 2), health=100, regular_swings=0,
                             physical_hit=0, block_value=0, magic_dps=0, resolve=0, absorb_per_swing=0,
                             swings_out=0, landing=1, judge_landing=1)
        self.ev = dict(incoming=self.incoming, assumptions=dict(RF_ALL=0, MANA_SPRING=0, SS_ICD=3),
                       talents=dict(HS_BLOCK=0, REDOUBT=0, REDOUBT_ANY_SWING=True,
                                    REDOUBT_PROC=0, RECK_BLOCK=0, RECK_CRIT=0),
                       white_threat_per_second=0, shield_damage_threat_per_proc=0,
                       passive_mana=0, refund_fraction=0)

    def sample(self, seconds, plan="Retry Fury", mana=(30,), **fields):
        rules = RotationRules(100, self.actions, wisdom=Wisdom({}, {}, 0, 0, 0, 0, 1, 1), **fields)
        casts = [[] for _ in mana]

        class Record(adaptive.Policy):
            def choose(self, now, *args):
                for name, mask in super().choose(now, *args):
                    for i in np.flatnonzero(mask):
                        casts[i].append((now, name))
                    yield name, mask

        with mock.patch.object(adaptive, "Policy", Record):
            result = et.simulate(rules, self.ev, seconds, np.array(mana)/100, (), {}, 0,
                                 n=len(mana), plan=plan)
        return casts, result

    def test_hasted_gcd_meets_exact_late_wisdom_cutoff(self):
        for duration, expected in ((15 + HASTED - .001, []), (15 + HASTED, [HASTED]), (16.49, [HASTED])):
            casts, result = self.sample(duration, "Late Wisdom", (32, 33))
            np.testing.assert_allclose([t for t, name in casts[0] if name == WISDOM], expected,
                                       rtol=0, atol=1e-12)
            np.testing.assert_array_equal(result["policy"].used, [bool(expected), False])

    def test_late_wisdom_cannot_spend_future_regeneration(self):
        self.actions[WISDOM] = Action(21.1)
        self.ev["passive_mana"] = 10
        casts, _ = self.sample(16.32, "Late Wisdom", (10, 9.8))
        # The first fight has 21.04 mana when the GCD ends and 21.2 at the cutoff.
        self.assertAlmostEqual(next(t for t, name in casts[0] if name == WISDOM), 1.32)
        self.assertNotIn(WISDOM, [name for _, name in casts[1]])

    def test_hold_switches_with_five_seconds_remaining(self):
        casts, _ = self.sample(10.125, "Hold Wisdom")
        self.assertIn((5.125, FURY), casts[0])

    def test_cooldown_checks_only_the_fights_that_cast(self):
        self.actions = {adaptive.STRIKE: Action(13, 5, gcd=HASTED)}
        self.ev["passive_mana"] = 10
        together, _ = self.sample(2, mana=(20, 0))
        alone, _ = self.sample(2, mana=(0,))
        self.assertEqual(together[1], alone[0])
        self.assertEqual(alone[0], [(1.5, adaptive.STRIKE)])

    def test_fractional_off_gcd_payment_triggers_late_wisdom_at_cutoff(self):
        self.actions[JUDGE] = Action(4, 4.125, False)
        casts, result = self.sample(19.125, "Late Wisdom", (40,))
        self.assertEqual(casts[0][2:4], [(4.125, JUDGE), (4.125, WISDOM)])
        self.assertTrue(result["policy"].used[0])

    def test_fractional_cooldowns_do_not_round_or_cast_at_pull_end(self):
        self.actions = {adaptive.STRIKE: Action(5, 1.69, threat=12)}
        for duration, times in ((3.38, [0, 1.69]), (3.39, [0, 1.69, 3.38])):
            casts, result = self.sample(duration)
            self.assertEqual([t for t, _ in casts[0]], times)
            self.assertAlmostEqual(result["spirit_delay"][0], 5 + times[-1] - duration)
            self.assertAlmostEqual(result["tps"][0] * duration, 12 * len(times))

    def test_narrow_window_and_exact_final_ground_tick(self):
        self.actions = {GROUND: Action(5, cooldown=8, legal_windows=((.38, .39),))}
        for seconds, expected in ((1.379, 0), (1.38, 1), (2.379, 1), (2.38, 2)):
            _, result = self.sample(seconds, consecration_threat_per_tick=10)
            self.assertAlmostEqual(result["tps"][0] * seconds, 10 * expected)

    def test_shield_window_end_releases_reserved_mana_before_ground_window_closes(self):
        self.actions = {adaptive.SHIELD: Action(40, 10, legal_windows=((0, .37),)),
                        GROUND: Action(15, 8, legal_windows=((0, .46),))}
        casts, _ = self.sample(2, "Delay")
        self.assertEqual(casts[0], [(.37, GROUND)])

    def test_extra_decisions_do_not_shift_attacks_or_oil_rolls(self):
        self.incoming.update(incoming_table=(.1, 0, 0, .1, .5, 2, 1), physical_hit=15, block_value=15,
                             regular_swings=1, swings_out=1, landing=.75)
        self.ev.update(white_threat_per_second=3, refund_fraction=.04)
        rules = RotationRules(100, {FURY: Action(0, gcd=HASTED), JUDGE: Action(0, 1.7, False)},
                              base_threat_per_second=3)
        counts = dict(oil_attacks=5, oil_hits=2, oil_damage=16)
        fixed, adaptive_result = [et.simulate(rules, self.ev, 6.125, .2, (), counts, 0, oil=True,
                                               n=64, seed=93, plan=plan) for plan in (None, "Retry Fury")]
        for key in ("hp", "dead", "mana", "tps"):
            np.testing.assert_array_equal(fixed[key], adaptive_result[key], err_msg=key)

    def test_fixed_and_adaptive_casts_pay_at_the_fractional_gcd(self):
        actions = {FURY: Action(2, gcd=HASTED), GROUND: Action(13, cooldown=8)}
        rules = RotationRules(100, actions, consecration_threat_per_tick=10)
        self.ev["passive_mana"] = 10
        # The cast needs 13 mana. At 1.25 s only 12.5 mana has accumulated.
        casts = [(0, FURY), (HASTED, GROUND)]
        fixed = et.simulate(rules, self.ev, 3.31, .02, casts, {}, 0, n=4)
        retry = et.simulate(rules, self.ev, 3.31, .02, (), {}, 0, n=4, plan="Retry Fury")
        self.assertFalse(fixed["short"].any())
        self.assertAlmostEqual(fixed["tps"][0] * 3.31, 20)
        self.assertAlmostEqual(fixed["spirit_delay"][0], HASTED + 5 - 3.31)
        for key in ("short", "tps", "mana", "spirit_delay"):
            np.testing.assert_array_equal(fixed[key], retry[key], err_msg=key)

    def test_fixed_schedule_keeps_order_and_drops_casts_at_or_after_end(self):
        rules = RotationRules(100, self.actions)
        casts = [(.38, FURY), (.38, JUDGE), (.39, WISDOM), (.4, FURY)]
        fixed = et.simulate(rules, self.ev, .39, 1, casts, {}, 0, n=3)
        np.testing.assert_array_equal(fixed["mana"], 98)
        np.testing.assert_allclose(fixed["tps"] * .39, 50)

    def test_fixed_ground_cannot_gain_a_tick_by_rounding_cast_time_down(self):
        rules = RotationRules(100, {GROUND: Action(1, cooldown=8)}, consecration_threat_per_tick=10)
        casts = [(1.1, GROUND)]
        for seconds, ticks in ((6.06, 4), (6.1, 5)):
            fixed = et.simulate(rules, self.ev, seconds, 1, casts, {}, 0, n=3)
            np.testing.assert_allclose(fixed["tps"] * seconds, 10 * ticks)

    def test_unlimited_shield_charges_block_every_swing(self):
        self.incoming.update(incoming_table=(0, 0, 0, 0, 0, 1, 1), physical_hit=150, block_value=150)
        self.ev["talents"]["HS_BLOCK"] = 1
        self.ev["shield_damage_threat_per_proc"] = 10
        for plan in (None, "Retry Fury"):
            for charges in (None, np.inf, 0):
                rules = RotationRules(100, {adaptive.SHIELD: Action(0, cooldown=10)}, shield_charges=charges)
                result = et.simulate(rules, self.ev, 4, 1, [(0, adaptive.SHIELD)], {}, 0, n=8, plan=plan)
                np.testing.assert_array_equal(result["dead"], charges == 0)
                np.testing.assert_array_equal(result["tps"], 0 if charges == 0 else 10)

    def test_shield_reserve_can_be_spent_inside_a_short_window(self):
        self.actions = {adaptive.SHIELD: Action(20, 10, legal_windows=((.11, .20),)), GROUND: Action(15, 8)}
        casts, _ = self.sample(2, "Delay", shield_charges=4)
        self.assertEqual(casts[0], [(.11, adaptive.SHIELD)])

    def test_wisdom_can_only_win_if_cast_and_successfully_judged(self):
        for cost, landing, expected, use in ((40, 1, "Fixed Fury", "0.0% | 0.0%"),
                                             (5, 0, "Fixed Fury", "100.0% | 0.0%"),
                                             (5, 1, "Judge Wisdom", "100.0% | 100.0%")):
            self.incoming["judge_landing"] = landing
            actions = {FURY: Action(30), WISDOM: Action(cost), JUDGE: Action(0, 8, False),
                       adaptive.STRIKE: Action(10, 1.5, threat=100)}
            rules = RotationRules(100, actions, wisdom=Wisdom({}, {}, 0, 0, 0, 0, 1, landing))
            fixed = et.simulate(rules, self.ev, 3, .3, [(0, FURY)], {}, 0)
            lines = et.comparison(rules, self.ev, 3, .3, {}, 0, False, fixed, None)
            row = next(line for line in lines if line.startswith("| Judge Wisdom |"))
            self.assertGreater(float(row.split("|")[2]), 0)
            self.assertIn(f"| {use} |", row)
            self.assertIn(f"**{expected}**", lines[-1])

    def test_missed_wisdom_judgements_remain_in_the_reported_mean(self):
        self.incoming["judge_landing"] = .5
        actions = {FURY: Action(30), WISDOM: Action(5), JUDGE: Action(0, 8, False),
                   adaptive.STRIKE: Action(10, 1.5, threat=100)}
        wisdom = Wisdom({}, {adaptive.STRIKE: 1}, 0, 20, 0, 0, 1, .5)
        rules = RotationRules(100, actions, wisdom=wisdom)
        fixed = et.simulate(rules, self.ev, 3, .3, [(0, FURY)], {}, 0)
        judged = et.simulate(rules, self.ev, 3, .3, (), {}, 0, plan="Judge Wisdom")
        successes = judged["policy"].judged_once
        self.assertTrue(successes.any() and not successes.all())
        lines = et.comparison(rules, self.ev, 3, .3, {}, 0, False, fixed, None)
        row = next(line for line in lines if line.startswith("| Judge Wisdom |"))
        self.assertIn(f"| 100.0% | {successes.mean():.1%} | {20 * successes.mean():.0f} |", row)
        self.assertIn("**Judge Wisdom**", lines[-1])


class EncounterIncome(TestCase):
    def setUp(self):
        self.consts = dict(names=dict(righteous_fury="Righteous Fury"))
        self.info = {1: dict(name="Warchief's Blessing"), 2: dict(name="Camp Benefits")}
        self.snap = dict(auras=[dict(name="Warchief's Blessing", desc="Restores 10 mana every 5 seconds."),
                                dict(name="Camp Benefits", desc="Mana Well: Restores 29 Mana every 5 seconds.")])
        self.party = dict(id=1, start=1, buffs=[1], buffs_source="live", instance=dict(type="party"))

    def test_rates_require_pull_evidence_and_a_readable_tooltip(self):
        pulls = [self.party, dict(self.party, id=2, instance=dict(type="raid")),
                 dict(self.party, id=3, buffs=[1, 2], buffs_source="unknown"), dict(self.party, id=4, buffs=[2])]
        addons = {p["id"]: p for p in pulls}
        group = [(dict(addon_ids=[k]), {}) for k in addons]
        self.assertEqual(et._confirmed_mp5(group, addons, self.snap, self.info, self.consts), (2.5, 7.25))
        self.assertEqual(et._confirmed_mp5(group, addons, {}, self.info, self.consts), (0, 0))

    def test_confirmed_income_reaches_schedule_replay_and_each_variant_once(self):
        ch = SimpleNamespace(snap=self.snap, fight=dict.fromkeys(et.rt.FIGHT_KEYS, 1))
        db = dict(pulls=[self.party], buff_info=self.info)
        group = [(dict(addon_ids=[1]), dict(mana=dict(max=125)))]
        rules = RotationRules(100, {FURY: Action(5)}, base_mana_per_second=4, spirit_mana_per_second=6)
        ev = dict(passive_mana=1, assumptions=dict(STACKING_STA=0, HP_PER_STA=10, KINGS=1, MANA_SPRING=0),
                  incoming=dict(incoming_table=(0, 0, 0, 0, 0, 1, 2)))
        result = dict(tps=np.ones(2), hp=np.ones(2), mana=np.ones(2), dead=np.zeros(2, bool),
                      short=np.zeros(2, bool), policy=None)
        with mock.patch.object(et, "character", return_value=(ch, {})), \
             mock.patch.object(et, "variants", return_value=[("Equipped", ch, {}), ("Swap", ch, {})]), \
             mock.patch.object(et.rt.gear, "encounter_inputs", return_value=({"N_MOBS": 1}, [], [(.5, 6)])), \
             mock.patch.object(et.seal_planner, "projected", return_value=(rules, ev)), \
             mock.patch.object(et.seal_planner, "simulate", return_value=SimpleNamespace(casts=())) as fixed, \
             mock.patch.object(et, "simulate", return_value=result) as trial:
            report = et.describe({}, db, self.consts, [("Boss", group)])
        self.assertEqual(fixed.call_args.args[0].base_mana_per_second, 6)
        self.assertEqual([call.kwargs.get("plan") for call in trial.call_args_list], [None, "Retry Fury", None])
        self.assertEqual([call.args[1]["passive_mana"] for call in trial.call_args_list], [3, 3, 3])
        self.assertEqual(ev["passive_mana"], 1)
        self.assertIn("Equipped mana cap 100 (recorded median 125)", report)
        self.assertIn("3.00 mana/s (15.00 MP5)", report)
        self.assertIn("10.00 MP5 from Warchief's Blessing", report)
        self.assertIn("Spirit adds 6.00 mana/s", report)
