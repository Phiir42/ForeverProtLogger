"""Projected seal strategies and measured Wisdom exposure."""
import unittest
from dataclasses import replace

import checkout_paths  # noqa: F401
import seal_planner as sp
from procs import Wisdom
from rotation_search import Action, CRUSADER, FURY, WISDOM, RotationRules, replay, run_priority


class SealPlanner(unittest.TestCase):
    def setUp(self):
        self.rules = RotationRules(1000, {
            WISDOM: Action(20), CRUSADER: Action(10), FURY: Action(20),
            "Judgement": Action(0, 8, False, threat=50),
            "Holy Strike": Action(50, 5, threat=40, crusader_threat=20)},
            fury_threat_per_second=10, crusader_fury_threat_per_second=5,
            wisdom_mana_per_second=10, judged_mana_per_second=5)

    def test_active_seconds_include_zero_returns_and_omit_other_players(self):
        aura = dict(name=sp.JOW, source="me", target="enemy", event="applied", t=1)
        trace = dict(length=10, targets={"enemy": {}}, carry_in=dict(auras=[]),
                     aura_events=[aura, dict(aura, event="refresh", t=3), dict(aura, event="removed", t=5),
                                  dict(aura, source="other", t=6)],
                     mana_changes=[dict(name=sp.JOW, amount=40, source=who) for who in ("me", "other")])
        sample = sp.estimate([trace, dict(trace, mana_changes=[]), dict(trace, targets={"a": {}, "b": {}})],
                             "me", {WISDOM: dict(judgement_mana=40)})[sp.JOW]
        self.assertEqual(sample, dict(pulls=2, count=1, seconds=8, rate=5))

    def test_wisdom_and_judgement_end_independently(self):
        result = replay(self.rules, 8, 200, [(0, WISDOM), (1, "Judgement"), (3, FURY)])
        self.assertFalse(result.issues)
        self.assertAlmostEqual(result.mana_remaining, 200 - 40 + 30 + 35)
        result = replay(self.rules, 8, 200, [(0, WISDOM), (1, "Judgement"), (3, FURY)],
                        blocked_windows=[(4, 6)])
        self.assertAlmostEqual(result.mana_remaining, 200 - 40 + 30 + 25)

    def test_opener_charges_the_precast_and_can_judge_at_zero(self):
        result = sp.simulate(self.rules, 20, 100, "Crusader", precast=True)
        self.assertEqual(result.casts[0], (0, "Judgement"))
        self.assertNotIn(CRUSADER, dict(result.casts).values())
        self.assertEqual(result.mana_remaining, 990 - sum(self.rules.actions[n].cost for _, n in result.casts))
        self.assertIn(sp.opener(self.rules, 20)["seal"], (FURY, CRUSADER))

    def test_precast_delays_spirit_until_five_seconds_after_payment(self):
        rules = RotationRules(100, {FURY: Action(30, gcd=1.3)}, spirit_mana_per_second=10)
        result = sp.simulate(rules, 4, 100, "Fury", precast=True)
        self.assertAlmostEqual(result.mana_remaining, 73)

    def test_fury_matches_priority_at_hasted_gcd_and_cooldown(self):
        gcd = 1.5 / 1.15
        rules = replace(self.rules, actions={**self.rules.actions, FURY: Action(20, gcd=gcd)})
        result = sp.simulate(rules, 6.4, 100, "Fury")
        self.assertEqual(result.casts, ((0, FURY), (0, "Judgement"),
                                        (gcd, "Holy Strike"), (gcd + 5, "Holy Strike")))
        self.assertEqual(result, run_priority(rules, 6.4, 1000, (FURY, "Judgement", "Holy Strike")))

    def test_hasted_late_switch_at_fifteen_seconds_before_end(self):
        gcd = 1.5 / 1.15
        rules = replace(self.rules, actions={**self.rules.actions, FURY: Action(20, gcd=gcd)})
        result = sp.simulate(rules, 15 + gcd, 30, "Late")
        self.assertIn((gcd, WISDOM), result.casts)
        self.assertNotIn(WISDOM, [n for _, n in sp.simulate(rules, 14.99 + gcd, 30, "Late").casts])

    def test_hold_switches_between_polls_on_expiry_or_last_five_seconds(self):
        for duration, switch in ((2.27, 2.27), (30, 3.19)):
            with self.subTest(duration=duration):
                rules = RotationRules(1000, {WISDOM: Action(20), FURY: Action(20),
                                             "Judgement": Action(0, 8, False)},
                                      wisdom_duration=duration)
                result = sp.simulate(rules, 8.19, 25, "Hold")
                self.assertEqual(result.casts[2][1], FURY)
                self.assertAlmostEqual(result.casts[2][0], switch)

    def test_priority_wakes_at_legal_window_and_cast_completion(self):
        rules = RotationRules(1000, {FURY: Action(20), "Holy Strike": Action(20, 8, cast_time=.87,
                                                                            legal_windows=((.19, .24),)),
                                     "Judgement": Action(0, 8, False, legal_windows=((.25, 1.1),))})
        result = sp.simulate(rules, 1.1, 100, "Fury", True)
        self.assertEqual(result.casts, ((.19, "Holy Strike"), (.19 + .87, "Judgement")))
        self.assertEqual(result, replay(rules, 1.1, 1000, result.casts, initial_seal=FURY))

    def test_switch_and_hold(self):
        def fury_time(plan):
            r = sp.simulate(self.rules, 20, 25, plan)
            return next(t for t, n in r.casts if n == FURY)
        self.assertLess(fury_time("Wisdom"), fury_time("Hold"))
        self.assertFalse(any(n == WISDOM for _, n in sp.simulate(self.rules, 10, 25, "Late").casts))
        self.assertTrue(any(n == WISDOM for _, n in sp.simulate(self.rules, 30, 25, "Late").casts))

    def test_hold_and_late_return_to_fury_at_seal_expiry(self):
        rules = RotationRules(1000, {WISDOM: Action(20), FURY: Action(20),
                                     "Judgement": Action(0, 8, False, threat=50)},
                              fury_threat_per_second=10, wisdom_mana_per_second=1,
                              judged_mana_per_second=1)
        for plan, up in (("Hold", False), ("Late", True)):
            with self.subTest(plan=plan):
                result = sp.simulate(rules, 60, 25, plan, up)
                self.assertEqual(result.casts, ((0, WISDOM), (0, "Judgement"), (30, FURY),
                                                (30, "Judgement"), (38, "Judgement"),
                                                (46, "Judgement"), (54, "Judgement")))
                self.assertEqual(result.mana_remaining, 250 - 40 + 30 + 40)
                self.assertEqual(result.threat, 30 * 10 + 4 * 50)
                self.assertEqual(result, replay(rules, 60, 250, result.casts,
                                                initial_seal=FURY if up else None))

    def test_late_requires_active_fury_and_fifteen_seconds_left(self):
        for seconds, up, start in ((15, False, None), (16.5, False, 1.5), (15, True, 0)):
            with self.subTest(seconds=seconds, up=up):
                casts = sp.simulate(self.rules, seconds, 30, "Late", up).casts
                if not up:
                    self.assertEqual(casts[0], (0, FURY))
                self.assertEqual([t for t, n in casts if n == WISDOM], [] if start is None else [start])

    def test_late_reseals_expired_fury_before_switching(self):
        # Holy Strike spends the last 5% above the threshold when the cast finishes.
        rules = replace(self.rules, fury_duration=3,
                        actions={**self.rules.actions, "Holy Strike": Action(50, 5, cast_time=3)})
        casts = sp.simulate(rules, 20, 35, "Late", True).casts
        seals = [(t, n) for t, n in casts if n in (FURY, WISDOM)]
        self.assertEqual(seals[:2], [(3, FURY), (4.5, WISDOM)])

    def test_hold_switches_at_exactly_half_mana(self):
        rules = RotationRules(1000, {WISDOM: Action(20), FURY: Action(20),
                                     "Judgement": Action(0, 8, False)}, wisdom_mana_per_second=10)
        result = sp.simulate(rules, 20, 48, "Hold")
        self.assertIn((4, FURY), result.casts)

    def test_short_judgement_expires_without_a_second_wisdom_judgement(self):
        rules = RotationRules(1000, {WISDOM: Action(20), FURY: Action(20),
                                     "Judgement": Action(0, 8, False, threat=50),
                                     "Swift Judgement": Action(0, 60, False, threat=50)},
                              wisdom_debuff_duration=4,
                              wisdom=Wisdom({"Melee": 1}, {"Melee": 1}, 1, 2, 1, 0, 1, 1))
        result = sp.simulate(rules, 20, 25, "Hold")
        self.assertEqual(result.casts, ((0, WISDOM), (0, "Judgement"), (15, FURY),
                                        (15, "Judgement"), (15, "Swift Judgement")))
        self.assertEqual(result.wisdom_mana, 15 + 4 * 2)
        self.assertEqual(result, replay(rules, 20, 250, result.casts))

    def test_unjudged_wisdom_expiry_does_not_restart_the_strategy(self):
        judge = Action(0, 8, False, legal_windows=((4, 20),))
        rules = replace(self.rules, wisdom_duration=3, actions={**self.rules.actions, "Judgement": judge})
        casts = sp.simulate(rules, 20, 25, "Hold").casts
        self.assertEqual([(t, n) for t, n in casts if n in (FURY, WISDOM)], [(0, WISDOM), (3, FURY)])

    def test_live_encoding_preserves_order_and_rejects_incomplete_tables(self):
        plan = sp.grid(self.rules, {}, 12)
        rows = plan["live_rows"]
        rows[0].update(best="Wisdom", stable=False)
        rows[1].update(best="Late", stable=True)
        rows[-1].update(best="Hold", stable=True)
        encoded = sp.encode(plan)
        self.assertEqual((len(encoded), encoded[:2], encoded[-1]), (280, "FL", "H"))
        self.assertIn("1 attacker (12 encounters)", sp.history_report({"1 attacker": plan}))
        rows.reverse()
        with self.assertRaises(ValueError):
            sp.encode(plan)
        rows.pop()
        with self.assertRaises(ValueError):
            sp.encode(plan)

    def test_winners_preserve_fury_damage_and_mana(self):
        for up in (False, True):
            best, results = sp.compare(self.rules, 40, 25, up)
            self.assertEqual(len(results), 5)
            self.assertGreaterEqual(results[best].mana_remaining, results["Fury"].mana_remaining)
            self.assertLessEqual(results[best].damage_taken, results["Fury"].damage_taken)
        bare = RotationRules(1000, self.rules.actions)
        self.assertEqual(set(sp.compare(bare, 15, 50)[1]), {"Fury", "Crusader"})

