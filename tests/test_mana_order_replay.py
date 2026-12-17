"""Recorded mana ordering from native success through the report and audit."""
from copy import deepcopy
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
from pipeline import mana_audit
from pipeline import recorded_casts as rr
from model.cast_replay import Action, RotationRules, replay
from test_mana_order import tied


def prepare(trace, *, spell=rr.FURY, cost=18, start=80, ranks=None):
    trace = deepcopy(trace)
    trace["casts"][0]["name"] = spell
    trace["mana_readings"][0]["name"] = spell
    trace.update(length=4, before=[], incoming=[], melee=[],
                 targets={"mob": dict(first=0, last=4, death=None, health=[dict(t=0, hp=10, max_hp=100)])},
                 carry_in=dict(auras=[], last_casts={}, cooldowns={}, gcd=0, last_spend=None, last_mana_gains={}))
    saved = dict(log="synthetic", index=1, length=4)
    spells = {spell: dict(mana_cost=cost, cast_time=1 if spell == rr.HAMMER else 0,
                          tooltip="Hits for 10 to 20 Holy damage")}
    evidence = dict(conditional_block=.5, base_block=.25, refund_fraction=.04, execute_multiplier=1, swing_threat=0)
    refunds = [dict(e, holy_shield_active=False) for e in trace["mana_changes"] if e["name"] == "Shield Specialization"]
    conditions = dict(blocked_windows=[], shield_windows=[], max_mana=100, start_mana=start,
                      mana_budget=dict(pool_changes=[]), shield_refunds=dict(events=refunds))
    with patch.object(rr, "consecration_ranks", return_value=ranks or ({}, {})):
        pull = rr.prepare(saved, trace, dict(max_mana=100), {}, evidence, spells, conditions, {}, [], 0)
    return pull, mana_audit.audit(pull, trace)


class MeasuredReplay(unittest.TestCase):
    def test_initial_cap_and_hypothetical_schedule_remain_separate(self):
        trace = tied(before=100, after=87)
        for rows in trace.values():
            for row in rows:
                row["t"] = 0
        pull, audit = prepare(trace, start=100)
        self.assertEqual(pull.actual.mana_remaining, 87)
        self.assertEqual(audit["events"][0], (0, rr.FURY, -18, 100, 100, 0))
        self.assertEqual(pull.fight["mana_events"], [(0, 5, None)])
        alternative = replay(pull.rules, pull.duration, pull.mana, pull.casts, **pull.fight)
        self.assertEqual(alternative.mana_remaining, 82)

    def test_same_amount_before_and_after_only_moves_verified_gain(self):
        trace = tied()
        trace["mana_changes"].insert(0, dict(trace["mana_changes"][0], order=1))
        pull, audit = prepare(trace, start=75)
        self.assertEqual(pull.actual.mana_remaining, 67)
        self.assertEqual(audit["events"][1], (1, rr.FURY, -18, 80, 80, 0))
        self.assertIsNone(audit["first"])

    def test_unverified_ties_keep_gain_first(self):
        for reason in ("missing power", "overflow", "wrong cost", "unknown order"):
            trace = tied()
            if reason == "missing power":
                trace["mana_readings"].pop()
            elif reason == "overflow":
                trace["mana_changes"][0]["overflow"] = 1
            elif reason == "unknown order":
                del trace["casts"][0]["order"]
            with self.subTest(reason=reason):
                pull, audit = prepare(trace, cost=17 if reason == "wrong cost" else 18)
                self.assertFalse(pull.post_payment)
                self.assertEqual(audit["first"], (1, rr.FURY, -5))

    def test_separate_rank_cost_selects_recorded_action(self):
        lower = "Consecration (Rank 1)"
        ranks = ({lower: Action(18, family=rr.GROUND)}, {lower: dict(spell_id=20271)})
        pull, audit = prepare(tied(), spell=rr.GROUND, cost=40, ranks=ranks)
        self.assertEqual(pull.actual.mana_remaining, 67)
        self.assertEqual(audit["events"][0], (1, lower, -18, 80, 80, 0))

    def test_measurement_is_applied_at_cast_completion(self):
        trace = tied()
        trace["casts"][0]["cast_elapsed"] = .875
        pull, audit = prepare(trace, spell=rr.HAMMER)
        self.assertEqual(pull.casts, [(.125, rr.HAMMER)])
        self.assertEqual(pull.actual.mana_remaining, 67)
        self.assertEqual(audit["events"][0], (1, rr.HAMMER, -18, 80, 80, 0))

    def test_shield_return_and_normal_gain_use_distinct_positions(self):
        trace = tied()
        trace["mana_changes"][0]["name"] = "Shield Specialization"
        trace["mana_changes"].append(dict(t=1, order=7, name="Wisdom", amount=3))
        trace["mana_readings"].append(dict(t=1, order=7, mana=70, mana_max=100))
        trace["mana_changes"].append(dict(t=2, order=8, name="Shield Specialization", amount=5))
        pull, audit = prepare(trace)
        self.assertEqual(pull.actual.mana_remaining, 70)
        self.assertEqual(audit["events"][0], (1, rr.FURY, -18, 80, 80, 0))


class ReplayEligibility(unittest.TestCase):
    def test_gain_cannot_fund_its_own_cast(self):
        rules = RotationRules(100, {"Hit": Action(20)})
        result = replay(rules, 1, 15, [(1, "Hit")], mana_events=[(1, 6, None)],
                        post_payment={(1, "Hit"): ({0}, set())})
        self.assertEqual(result.issues, ((1, "Hit", "5.0 mana short"),))
        self.assertEqual(result.mana_remaining, 6)

    def test_seal_check_precedes_switch_even_when_credit_is_deferred(self):
        rules = RotationRules(100, {rr.FURY: Action(20)})
        for initial, expected in [(rr.WISDOM, 85), (None, 80)]:
            result = replay(rules, 2, 100, [(1, rr.FURY)], initial_seal=initial,
                            mana_events=[(1, 5, rr.WISDOM)], post_payment={(1, rr.FURY): ({0}, set())})
            self.assertEqual(result.mana_remaining, expected)

    def test_shield_probability_and_cooldown_are_unchanged(self):
        rules = RotationRules(100, {rr.SHIELD: Action(20), "Free": Action(0, gcd=False)})
        payments = []
        result = replay(rules, 3, 100, [(1, rr.SHIELD), (1.5, "Free")], payments=payments,
                        shield_refund_events=[(1, 8, True, .25), (2, 8, False, 1)],
                        post_payment={(1, rr.SHIELD): (set(), {0})})
        self.assertEqual(payments[-1], (1.5, "Free", 82, 0))
        self.assertEqual(result.mana_remaining, 88)

    def test_refund_during_initial_cooldown_stays_suppressed(self):
        rules = RotationRules(100, {"Hit": Action(20)})
        result = replay(rules, 2, 100, [(1, "Hit")], initial_refund_icd_remaining=2,
                        shield_refund_events=[(1, 8, False, 1)], post_payment={(1, "Hit"): (set(), {0})})
        self.assertEqual(result.mana_remaining, 80)

    def test_skipped_or_absent_payment_does_not_lose_the_gain(self):
        rules = RotationRules(100, {"Hit": Action(10)})
        for casts in ([], [(1, "Hit")], [(2, "Hit")]):
            with self.subTest(casts=casts):
                settings = dict(mana_events=[(1, 5, None)], blocked_windows=[(0, 1.5)])
                expected = replay(rules, 3, 8, casts, **settings)
                actual = replay(rules, 3, 8, casts, post_payment={(1, "Hit"): ({0}, set())}, **settings)
                self.assertEqual(actual, expected)
