"""Synthetic native readings and replay payments for the mana report."""
from types import SimpleNamespace
import unittest

import checkout_paths  # noqa: F401
from pipeline import mana_audit
from model.cast_replay import Action, RotationRules, replay


def sample(order, t, mana, cap=100, player_cast=False, **fields):
    return dict(order=order, t=t, mana=mana, mana_max=cap, player_cast=player_cast, **fields)


def cast(order, t, mana, name="Hit", cost=10):
    return sample(order, t, mana, name=name, native_cost=cost, player_cast=True, spell_id=123)


def gain(order, t, amount, overflow=0):
    return dict(order=order, t=t, amount=amount, overflow=overflow, name="Wisdom")


def audit(readings, gains=(), *, casts=None, actions=None, schedule=None, start=80, last=-1, duration=15, **fight):
    if casts is None:
        casts = [r for r in readings if r.get("player_cast")]
    if schedule is None:
        schedule = [(c["t"], c["name"]) for c in casts]
    rules = RotationRules(100, actions or {"Hit": Action(10, gcd=False)})
    pull = SimpleNamespace(rules=rules, duration=duration, mana=start, casts=schedule, fight=fight,
                           actual=replay(rules, duration, start, schedule, **fight))
    trace = dict(casts=casts, mana_readings=readings, mana_changes=gains, carry_in=dict(last_spend=last))
    return mana_audit.audit(pull, trace)


class ManaSamples(unittest.TestCase):
    def test_affordability_includes_first_shortfall_and_excludes_clamped_followups(self):
        result = audit([cast(1, 1, 20), cast(2, 2, 10)], start=9)
        sample = result["affordability"]
        self.assertEqual(sample["checked"], 1)
        self.assertEqual(sample["changed"], [(1, "Hit", 10, 20, 9)])
        text = "\n".join(mana_audit.affordability_lines([(7, result)]))
        self.assertIn("1 of 1", text)
        self.assertIn("| 7 | 1.000 | Hit | 10 | 20 | 9.0 |", text)

    def test_shortfall_separates_gap_growth_from_opening_balance(self):
        result = audit([cast(1, 1, 26), cast(2, 6, 18), cast(3, 12, 15), cast(4, 13, 10)], start=22)
        self.assertEqual(mana_audit.gap_breakdown(result, 12, 13), (1, 2, 1, 7, 4))
        text = "\n".join(mana_audit.affordability_lines([(7, result)]))
        self.assertIn("| 7 | 12.000 | +13.0 | +2.0 (1) | +7.0 (1) | +4.0 |", text)

    def test_gap_growth_excludes_ambiguous_and_capped_intervals(self):
        result = audit([cast(1, 1, 85), cast(2, 1, 75), cast(3, 4, 68),
                        sample(4, 5, 100), cast(5, 11, 60)])
        self.assertEqual(mana_audit.gap_breakdown(result, 11, 10), (0, 0, 0, 0, 10))

    def test_recovery_replay_shows_a_later_miss_after_covering_the_first_cast(self):
        rules = RotationRules(100, {"Hit": Action(10, gcd=False)}, spirit_mana_per_second=10)
        schedule = [(0, "Hit"), (5.1, "Hit"), (6, "Hit")]
        pull = SimpleNamespace(rules=rules, duration=7, mana=12, casts=schedule, fight={},
                               actual=replay(rules, 7, 12, schedule))
        trace = dict(casts=[cast(1, 0, 12), cast(2, 5.1, 22), cast(3, 6, 12)],
                     mana_readings=[], mana_changes=[], carry_in=dict(last_spend=None))
        result = mana_audit.audit(pull, trace)
        cases = result["recovery_replays"]
        self.assertEqual([(p, round(m), issue and issue[0]) for p, m, issue, _, _ in cases],
                         [(None, 3, 5.1), (.5, 7, 5.1), (1, 12, 6), (2, 22, None)])
        text = "\n".join(mana_audit.affordability_lines([(1, result)]))
        self.assertIn("| 1 | 5.100s Hit | 1 s | 12.0 | 5.00 (2) | 6.000s Hit,", text)
        self.assertIn("| 1 | 5.100s Hit | 2 s | 22.0 | 0.00 (2) | None |", text)
        self.assertEqual(pull.actual.issues[0][0], 5.1)
        self.assertEqual(mana_audit.recovery_replays(pull, {"changed": []}, trace, []), [])

    def test_pair_uses_first_balance_and_timed_reserve_in_either_order(self):
        low = "Consecration (Rank 1)"
        actions = {"Judgement": Action(10, gcd=False), low: Action(20, family="Consecration"),
                   "Holy Shield": Action(15, cooldown=10)}
        for names in (("Judgement", low), (low, "Judgement")):
            casts = [cast(1, 1, 44, names[0].split(" (")[0]), cast(3, 1.5, 60, names[1].split(" (")[0])]
            options = dict(actions=actions, initial_seal="Seal of Fury", schedule=list(zip((1, 1.5), names)))
            result = audit(casts, gains=[gain(2, 1.2, 36)], **options, start=45,
                           initial_cooldowns={"Holy Shield": 6}, mana_events=[(1.2, 36, None)])
            p, = result["pair_budgets"]
            self.assertEqual((p["native"], p["replay"], p["cost"], p["keep"]), (44, 45, 30, 15))
            self.assertIn("recorded mana covered 0 of 1 pairs and replay mana covered 1",
                          " ".join(mana_audit.pair_budget_lines([(2, result)])))
            later = audit(casts, **options, initial_cooldowns={"Holy Shield": 6.001})
            self.assertEqual(later["pair_budgets"][0]["keep"], 0)

    def test_pair_requires_adjacent_matched_casts_and_stops_at_first_issue(self):
        actions = {"Swift Judgement": Action(0, gcd=False), "Holy Strike": Action(10)}
        a = cast(1, 1, 30, "Swift Judgement", 0)
        b = cast(2, 1.4, 30, "Holy Strike")
        c = cast(3, 1.5, 20, "Swift Judgement", 0)
        options = dict(actions=actions, initial_seal="Seal of Fury")
        self.assertEqual(len(audit([a, b, c], **options)["pair_budgets"]), 1)
        for readings in ([a, dict(b, t=1.501)], [a, dict(b, mana_max=120)], [a, dict(b, native_cost=0)],
                         [dict(a, mana_max=None), dict(b, mana_max=None)],
                         [a, dict(b, mana=None)], [a, cast(4, 1.1, 30), b]):
            self.assertFalse(audit(readings, **options)["pair_budgets"])
        self.assertFalse(audit([a, b], **options, start=5)["pair_budgets"])
        incomplete = dict(a)
        del incomplete["t"]
        result = audit([], **options, schedule=[(1, a["name"]), (1.4, b["name"])],
                       casts=[incomplete, b])
        self.assertFalse(result["pair_budgets"])

    def test_affordability_excludes_free_missing_delayed_and_illegal_casts(self):
        actions = {"Hit": Action(10, cooldown=3), "Slow": Action(10, cast_time=1)}
        result = audit([cast(1, 1, 80, "Slow"), cast(2, 2, 72, cost=0), cast(3, 3, 70)],
                       actions=actions, schedule=[(0, "Slow"), (2, "Hit"), (3, "Hit")])
        self.assertEqual(result["affordability"]["checked"], 0)
        self.assertEqual(audit([cast(1, 1, 80, cost=None)])["affordability"]["checked"], 0)

    def test_affordability_distinguishes_rank_threshold_from_cast_viability(self):
        ground, low = "Consecration", "Consecration (Rank 1)"
        actions = {ground: Action(40), low: Action(20, family=ground), "Holy Shield": Action(15)}
        result = audit([cast(1, 1, 55, ground, 40)], actions=actions, start=54)
        sample = result["affordability"]
        self.assertEqual(sample["changed"], [])
        self.assertEqual(sample["ground"], 1)
        self.assertEqual(sample["reserve"], [(1, ground, low)])

    def test_shield_reserve_uses_opening_cooldown_including_exact_boundary(self):
        actions = {"Consecration": Action(40), "Holy Shield": Action(15, cooldown=10)}
        for remaining, due in ((6, 1), (6.001, 0)):
            result = audit([cast(1, 1, 54, "Consecration", 40)], actions=actions, start=55,
                           initial_cooldowns={"Holy Shield": remaining})
            sample = result["affordability"]
            self.assertEqual(sample["due"], due)
            self.assertEqual(len(sample["timed"]), due)
            self.assertEqual(len(sample["released"]), 1 - due)

    def test_shield_recast_without_balance_releases_reserve_for_lower_rank(self):
        ground, low = "Consecration", "Consecration (Rank 1)"
        actions = {ground: Action(40), low: Action(20, family=ground), "Holy Shield": Action(15, cooldown=10)}
        result = audit([cast(1, 1, None, "Holy Shield", 15), cast(2, 3, 42, ground, 40)],
                       actions=actions, start=57)
        sample = result["affordability"]
        self.assertEqual(sample["due"], 0)
        self.assertEqual(sample["released"], [(3, low, ground)])
        self.assertEqual(sample["timed"], [])
        text = "\n".join(mana_audit.affordability_lines([(2, result)]))
        self.assertIn("Pull 2 at 3.000s", text)

    def test_post_payment_check_uses_no_spell_cost_and_no_return_twice(self):
        for cost in (1, 90):
            a, b = cast(1, 0, 100, cost=cost), cast(8, 7, 67)
            trace = dict(casts=[a, b], mana_readings=[a, sample(2, 0, 99), sample(4, 1, 40),
                                                      cast(6, 4, 50, cost=0), b],
                         mana_changes=[gain(3, 1, 11), gain(5, 1, 3), gain(7, 7, 4), gain(9, 7, 1)])
            row, = mana_audit.post_payment_windows(trace, 2, 4)
            self.assertEqual((row["start"], row["observed"], row["prediction"], row["difference"]),
                             (1, 20, 20, 0))

    def test_post_payment_check_excludes_ambiguous_and_capped_intervals(self):
        a, b = cast(1, 0, 90), cast(5, 7, 90)
        for middle, gains, extra in [([sample(2, 5, 80)], [], []),
                                     ([sample(2, 1, 80), sample(3, 2, 100)], [], []),
                                     ([sample(2, 1, 80)], [gain(3, 2, 20, overflow=1)], []),
                                     ([sample(2, 1, 80)], [], [cast(3, 2, None, cost=None)]),
                                     ([sample(2, 1, 80), sample(3, 2, 85, cap=110)], [], [])]:
            trace = dict(casts=[a, *extra, b], mana_readings=[a, *middle, b], mana_changes=gains)
            self.assertEqual(list(mana_audit.post_payment_windows(trace, 2, 4)), [])

    def test_recovery_split_uses_exact_boundary_and_subtracts_returns_in_order(self):
        a, b = cast(1, 0, 95), cast(8, 8, 80)
        trace = dict(casts=[a, b], mana_readings=[a, sample(2, 1, 30), sample(3, 5, 39),
                                                  sample(4, 6, 58), sample(5, 6, 65), b],
                     mana_changes=[gain(4, 6, 10), gain(5, 6, 7)])
        w, = mana_audit.post_payment_windows(trace, 2, 4)
        self.assertEqual(w["difference"], 7)
        text = mana_audit.post_payment_report([{}, dict(post_payment_windows=[w])])
        self.assertIn("| 2 | 0.000 | 5.000 to 6.000 | +1.00 | +3.00 | +3.00 | +7.00 |", text)
        self.assertIsNone(w["pair"])

    def test_paid_endpoint_pairs_compare_same_rule_and_remove_gains(self):
        a, b, c = cast(1, 0, 95), cast(4, 5, 40), cast(10, 14, 70)
        trace = dict(casts=[a, b, c], mana_readings=[
            a, sample(2, 1, 30), sample(3, 3, 34), b, sample(5, 6, 30), sample(6, 9, 36),
            sample(7, 11, 49), sample(8, 13, 60), c], mana_changes=[gain(9, 13.5, 3)])
        windows = list(mana_audit.post_payment_windows(trace, 2, 4))
        self.assertEqual([w["pair"] for w in windows], [(2, 0, 2, 2), (2, -1, 1, 1)])
        lines = mana_audit.post_payment_report([dict(post_payment_windows=windows)])
        self.assertIn("| Up to 5 s | 1 | 2.000 | +0.00 | 2.000 | +2.00 | 1 |", lines)
        self.assertIn("| Over 5 s | 1 | 2.000 | -1.00 | 1.000 | +1.00 | 1 |", lines)

    def test_later_balance_compares_discounted_payments_and_subtracts_logged_gains(self):
        first, control, late = cast(1, 0, 90), cast(2, 2, 82), cast(6, 10, 80)
        trace = dict(casts=[first, control, late], mana_readings=[
            first, control, sample(3, 3, 75), sample(4, 8, 76), sample(5, 9, 77),
            late, sample(7, 11, 78)], mana_changes=[gain(7, 11, 5)])
        windows = list(mana_audit.post_payment_windows(trace, 1, 1))
        self.assertEqual(windows[-1]["followup"], (1, 1, 0))
        lines = mana_audit.post_payment_report([dict(post_payment_windows=windows)])
        self.assertIn("| 1 | 10.000 | Hit | 1 | 1.000 | +1.00 | +1.00 |", lines)
        trace["mana_readings"][-1]["mana"] -= 1
        self.assertEqual(list(mana_audit.post_payment_windows(trace, 1, 1))[-1]["followup"], (1, 1, -1))

    def test_later_balance_requires_matching_control_and_unambiguous_reading(self):
        for field, value in (("spell_id", 44), ("native_cost", 12), ("mana_max", 120),
                             ("name", "Other"), ("native_cost", None)):
            control = cast(2, 2, 82)
            control[field] = value
            first, late = cast(1, 0, 90), cast(5, 10, 80)
            readings = [first, control, sample(3, 3, 75), late, sample(7, 11, 73)]
            trace = dict(mana_readings=readings, mana_changes=[], casts=[first, control, late])
            drops = mana_audit._payment_drops(mana_audit._mana_events(trace), 1)
            self.assertNotIn(5, drops)
        controls = {1: first, 2: cast(2, 2, 82), 5: late}
        for end, gains, extra in [(sample(7, 11, 100), {}, {}), (sample(7, 16, 70), {}, {}),
                                  (sample(7, 11, 70), {6: gain(6, 10, 4, 1)}, {}),
                                  (sample(7, 11, 70), {}, {6: cast(6, 10.5, None)})]:
            trace = dict(mana_readings=[*controls.values(), sample(3, 3, 75), end],
                         mana_changes=gains.values(), casts=[*controls.values(), *extra.values()])
            drops = mana_audit._payment_drops(mana_audit._mana_events(trace), 1)
            self.assertNotIn(5, drops)

    def test_paid_endpoint_excludes_zero_duration_and_crossing_spans(self):
        a, b = cast(1, 0, 95), cast(5, 8, 70)
        for last in (5, 8):
            trace = dict(casts=[a, b], mana_readings=[a, sample(2, 1, 30), sample(3, 5, 38),
                                                      sample(4, last, 45), b], mana_changes=[])
            window, = mana_audit.post_payment_windows(trace, 2, 4)
            self.assertIsNone(window["pair"])

    def test_recovery_split_does_not_invent_outer_intervals(self):
        a, b = cast(1, 0, 95), cast(3, 7, 60)
        trace = dict(casts=[a, b], mana_readings=[a, sample(2, 1, 40), b], mana_changes=[])
        text = mana_audit.post_payment_report([dict(post_payment_windows=list(
            mana_audit.post_payment_windows(trace, 2, 4)))])
        self.assertIn("| 1 | 0.000 | 1.000 to 7.000 | — | +0.00 | — | +0.00 |", text)

    def test_spirit_scenarios_compare_each_pull_with_its_own_rate(self):
        windows = [dict(age=6, difference=2, spirit_rate=10),
                   dict(age=8, difference=2, spirit_rate=20),
                   dict(age=6, difference=30, spirit_rate=0)]
        lines = mana_audit.post_payment_report([dict(post_payment_windows=[w]) for w in windows])
        self.assertIn("| 0.00 s | 2.00 | 0 | 0 |", lines)
        self.assertIn("| 0.15 s | 0.75 | 2 | 0 |", lines)
        self.assertIn("| 0.35 s | 3.25 | 1 | 1 |", lines)
        self.assertIn("| 0.45 s | 4.75 | 0 | 2 |", lines)

    def test_periodic_scenarios_credit_only_partial_period_remainder(self):
        windows = [dict(age=5.25, difference=2.5, spirit_rate=10),
                   dict(age=6, difference=0, spirit_rate=10),
                   dict(age=5, difference=99, spirit_rate=10)]
        lines = mana_audit.post_payment_report([dict(post_payment_windows=windows)])
        self.assertIn("| 0.50 s | 0.00 | 1 | 0 |", lines)
        self.assertIn("| 1.00 s | 2.50 | 0 | 1 |", lines)

    def test_spirit_scenarios_exclude_exactly_five_seconds(self):
        a, b = cast(1, 3.002, 90), cast(3, 8.002, 90)
        trace = dict(casts=[a, b], mana_readings=[a, sample(2, 4, 80), b], mana_changes=[])
        windows = list(mana_audit.post_payment_windows(trace, 2, 4))
        self.assertEqual(windows[0]["age"], 5)
        lines = mana_audit.post_payment_report([dict(post_payment_windows=windows)])
        self.assertFalse(any("Extra recovery" in line for line in lines))

    def test_post_payment_summary_separates_time_bands_and_missing_data(self):
        self.assertEqual(mana_audit.post_payment_report([{}]), [])
        windows = [dict(age=age, difference=e) for age, e in [(5, -1), (6, -3), (7, 5), (8, 0)]]
        lines = mana_audit.post_payment_report([dict(post_payment_windows=windows)])
        self.assertIn("| Up to 5 s | 1 | 0 | -1.00 | 1.00 |", lines)
        self.assertIn("| Over 5 to 7 s | 2 | 1 | +1.00 | 4.00 |", lines)
        self.assertIn("| Over 7 s | 1 | 0 | +0.00 | 0.00 |", lines)

    def test_regen_windows_use_native_order_and_ignore_free_casts(self):
        first, free, end = cast(2, 1, 50), cast(4, 5, 53, cost=0), cast(6, 8, 69)
        trace = dict(mana_readings=[first, free, end], casts=[first, free, end],
                     mana_changes=[gain(1, 1, 4), gain(3, 1, 5), gain(5, 8, 2), gain(7, 8, 9)])
        row, = mana_audit.regeneration_windows(trace, {2: 10}, 2, 4)
        self.assertEqual(row, dict(start=1, stop=8, outside=2, logged=7, residual=22, expected=22, difference=0))

    def test_capped_missing_and_overflow_observations_break_regen_windows(self):
        a, b = cast(1, 0, 80), cast(3, 7, 96)
        for middle, gains in [([sample(2, 2, 100)], []), ([sample(2, 2, 80, cap=105)], []),
                              ([cast(2, 3, None)], []), ([cast(2, 3, 80, cost=None)], []),
                              ([], [gain(2, 2, 4, overflow=1)])]:
            trace = dict(mana_readings=[a, *middle, b], casts=[a, b], mana_changes=gains)
            self.assertEqual(list(mana_audit.regeneration_windows(trace, {1: 10}, 2, 4)), [])

    def test_five_seconds_exactly_has_no_spirit_income(self):
        row, = audit([cast(1, 1, 80), cast(2, 6, 70)])["regen_windows"]
        self.assertEqual((row["outside"], row["difference"]), (0, 0))

    def test_costs_and_gains_on_both_sides_of_one_timestamp(self):
        readings = [sample(1, 0, 80), cast(3, 1, 85), cast(5, 1, 78), sample(6, 2, 68)]
        result = audit(readings, [gain(2, 1, 5), gain(4, 1, 3)], mana_events=[(1, 5, None), (1, 3, None)])
        self.assertEqual(result["balance"], dict(pairs=3, total=3, change=-12, costs=20, gains=8, residual=0))
        self.assertEqual(result["events"], [(1, "Wisdom", 5, None, None, None),
                                           (1, "Hit", -10, 85, 88, -3),
                                           (1, "Wisdom", 3, None, None, None),
                                           (1, "Hit", -10, 78, 78, 0)])
        self.assertEqual(result["quiet"]["samples"], 0)
        text = "\n".join(mana_audit.describe([dict(audit=result)]))
        self.assertIn("Sample balance across 3 of 3 intervals", text)
        self.assertIn("Residual +0.0 mana", text)

    def test_logged_gains_include_right_endpoint_and_exclude_left(self):
        readings = [cast(2, 1, 80), sample(4, 1, 77), sample(5, 2, 80)]
        result = audit(readings, [gain(1, 1, 8), gain(3, 1, 3), gain(4, 1, 4), gain(6, 2, 6)])
        self.assertEqual([event[2] for event in result["events"]], [8, -10, 3, 4, 6])
        self.assertEqual(result["balance"], dict(pairs=2, total=2, change=0, costs=10, gains=7, residual=3))
        self.assertEqual(result["quiet"]["mana"], 3)

    def test_each_rank_charged_once_even_without_middle_balance(self):
        actions = {"Low": Action(8, family="Ground"), "High": Action(24, family="Ground")}
        casts = [cast(1, 0, 80, "Ground", 9), cast(2, 2, None, "Ground", None), cast(3, 4, 48, "Ground", 9)]
        result = audit([casts[0], casts[2]], casts=casts, actions=actions,
                       schedule=[(0, "Low"), (2, "High"), (4, "Low")])
        self.assertEqual(result["balance"]["costs"], 32)
        self.assertEqual(result["balance"]["residual"], 0)
        self.assertEqual(result["events"][-1], (4, "Low", -8, 48, 48, 0))

    def test_missing_cast_reading_does_not_make_a_quiet_interval(self):
        result = audit([sample(1, 0, 80), sample(3, 2, 81), sample(4, 3, 83)],
                       casts=[cast(2, 1, None, cost=None)], last=None)
        self.assertEqual(result["quiet"]["seconds"], 1)
        self.assertEqual(result["quiet"]["mana"], 2)
        self.assertEqual(result["balance"]["residual"], 13)

    def test_overflow_full_pool_and_pool_changes_exclude_pairs(self):
        readings = [sample(1, 0, 80), sample(3, 1, 90), sample(4, 2, 100),
                    sample(5, 3, 95), sample(6, 4, 95, 105), sample(7, 5, 97, 105)]
        result = audit(readings, [gain(2, .5, 10, 6)])
        self.assertEqual(result["balance"], dict(pairs=1, total=5, change=2, costs=0, gains=0, residual=2))
        self.assertEqual(result["events"][0][2], 10)
        self.assertEqual(result["quiet"]["samples"], 0)

    def test_unknown_cost_and_incomplete_endpoints_stay_unknown(self):
        result = audit([cast(1, 0, 80, "Unknown"), sample(2, 1, 90),
                        sample(3, 2, None), sample(4, 3, 92), sample(5, 4, 93, None)])
        self.assertEqual(result["balance"]["pairs"], 0)
        self.assertIsNone(result["balance"]["residual"])
        self.assertEqual(result["quiet"]["samples"], 0)

    def test_unknown_cost_does_not_hide_a_later_valid_interval(self):
        readings = [cast(1, 0, 80, "Unknown"), sample(2, 1, 75), sample(3, 2, 76)]
        result = audit(readings, actions={"Unknown": Action(0)}, last=None)
        self.assertEqual(result["balance"]["pairs"], 1)
        self.assertEqual(result["balance"]["residual"], 1)
        self.assertEqual(result["quiet"]["mana"], 1)

    def test_same_time_gains_with_partial_amount_exclude_only_affected_pair(self):
        readings = [sample(1, 0, 80), sample(4, 2, 85), sample(5, 3, 85)]
        result = audit(readings, [gain(2, 1, None), gain(3, 1, 3)])
        self.assertEqual(result["balance"]["pairs"], 1)
        self.assertEqual(result["balance"]["gains"], 0)
        self.assertEqual(result["quiet"]["seconds"], 1)
        self.assertEqual(result["quiet"]["per_second"], 0)

    def test_empty_readings_do_not_claim_measured_zero(self):
        result = audit([], casts=[cast(1, 1, None)])
        self.assertIsNone(result["first"])
        self.assertIsNone(result["peak"])
        self.assertIsNone(result["balance"]["residual"])
        text = "\n".join(mana_audit.describe([dict(audit=result)]))
        self.assertNotIn("0 / 0.0s", text)

    def test_quiet_time_ends_at_five_seconds(self):
        result = audit([sample(1, 0, 50), sample(2, 4, 55), sample(3, 4.1, 59)])
        self.assertEqual(result["quiet"]["mana"], 5)
        self.assertEqual(result["quiet"]["seconds"], 4)

    def test_fractional_spend_includes_exact_five_second_endpoint(self):
        readings = [cast(1, .238, 80), sample(2, 1, 70), sample(3, 5.238, 73), sample(4, 5.239, 77)]
        result = audit(readings)
        self.assertEqual(result["quiet"]["mana"], 3)
        self.assertAlmostEqual(result["quiet"]["seconds"], 4.238)

    def test_native_zero_is_free_even_when_replay_charges_mana(self):
        readings = [cast(1, 2, 80, cost=0), sample(2, 3, 80), sample(3, 5, 90)]
        result = audit(readings)
        self.assertEqual(result["quiet"]["mana"], 0)
        self.assertEqual(result["quiet"]["seconds"], 1)
        self.assertEqual(result["balance"]["costs"], 0)
        self.assertEqual(result["events"][0][2], -10)
        self.assertIn("native cost was zero", "\n".join(mana_audit.describe([dict(audit=result)])))

    def test_legacy_report_without_sample_balance(self):
        result = audit([cast(1, 0, 80)])
        del result["balance"]
        del result["free_casts"]
        result["quiet"] = dict(mana=3, seconds=1.5)
        text = "\n".join(mana_audit.describe([dict(audit=result)]))
        self.assertIn("| 0.000 | Hit |", text)
        self.assertIn("3 / 1.5s", text)
        self.assertNotIn("No comparable mana intervals.", text)


class ReplayPayments(unittest.TestCase):
    def test_fixed_spell_payment_at_start_cannot_compare_to_success(self):
        result = audit([cast(2, 3, 90, "Holy Light")], [gain(1, 2, 10)],
                       actions={"Holy Light": Action(10)}, schedule=[(1, "Holy Light")],
                       mana_events=[(2, 10, None)])
        self.assertEqual(result["events"], [(1, "Holy Light", -10, None, 80, None),
                                           (2, "Wisdom", 10, None, None, None),
                                           (3, "Holy Light", None, 90, None, None)])
        self.assertIsNone(result["first"])
        self.assertIsNone(result["peak"])
        self.assertFalse(result["checks"])

    def test_rounding_cast_completion_does_not_split_matching_events(self):
        result = audit([cast(1, .3, 85)], actions={"Hit": Action(10, cast_time=.2)}, schedule=[(.1, "Hit")])
        self.assertEqual(result["events"], [(.3, "Hit", -10, 85, 80, 5)])

    def test_coincident_mana_gain_is_included_before_the_rounded_payment(self):
        result = audit([cast(2, .3, 85)], [gain(1, .3, 5)], actions={"Hit": Action(10, cast_time=.2)},
                       schedule=[(.1, "Hit")], mana_events=[(.3, 5, None)])
        self.assertEqual(result["events"], [(.3, "Wisdom", 5, None, None, None),
                                           (.3, "Hit", -10, 85, 85, 0)])

    def test_pull_ending_hammer_preserves_the_first_mana_gap(self):
        hammer, end = "Hammer of Wrath", 1.872
        actions = {"Hit": Action(5, gcd=False), hammer: Action(10, cast_time=.87)}
        readings = [cast(1, 0, 80, cost=5), cast(2, .5, 75, cost=5), cast(3, end, 82, hammer)]
        result = audit(readings, actions=actions, duration=end,
                       schedule=[(0, "Hit"), (.5, "Hit"), (end - .87, hammer)])
        self.assertEqual(result["events"][-1], (end, hammer, -10, 82, 70, 12))
        self.assertEqual(result["first"], (end, hammer, 12))

    def test_spend_disagreement_suppresses_transition_until_clocks_agree(self):
        for cost, modeled, blocked in [(10, 10, [(3, 5)]), (10, 0, []), (0, 10, []), (None, 0, [])]:
            with self.subTest(cost=cost, modeled=modeled, blocked=blocked):
                readings = [cast(1, 1, 80), cast(2, 4, 70, "Other", cost), cast(3, 7, 90), cast(4, 12, 85)]
                result = audit(readings, actions={"Hit": Action(10), "Other": Action(modeled)},
                               blocked_windows=blocked)
                self.assertEqual(result["transitions"], [(7, 12, 5)])

    def test_no_boundary_when_only_the_replay_spends(self):
        result = audit([cast(1, 1, 80, cost=0), cast(2, 7, 80, cost=0)], last=None)
        self.assertEqual(result["transitions"], [])

    def test_skipped_cast_does_not_borrow_the_next_payment(self):
        result = audit([cast(1, 1, 80), cast(2, 3, 70)], blocked_windows=[(0, 2)])
        self.assertEqual(result["events"][0], (1, "Hit", None, 80, None, None))
        self.assertEqual(result["events"][1], (3, "Hit", -10, 70, 80, -10))
        self.assertEqual(result["first"], (3, "Hit", -10))

    def test_start_shortage_and_completion_balance_are_distinct(self):
        result = audit([cast(1, 2, 15)], actions={"Hit": Action(10, cast_time=1)}, schedule=[(1, "Hit")],
                       start=5, mana_events=[(1.5, 10, None)])
        self.assertEqual(result["checks"], [("Hit", 15, 10, 5, 1)])
        self.assertEqual(result["events"][-1], (2, "Hit", -10, 15, 15, 0))
        self.assertEqual(result["issues"], [(1, "Hit", "5.0 mana short")])

    def test_transition_needs_two_balances_and_one_crossing(self):
        free = {"Hit": Action(0, gcd=False)}
        result = audit([cast(1, 1, 80, cost=0), cast(2, 4, 85, cost=0), cast(3, 5, 90, cost=0)], actions=free)
        self.assertEqual(result["transitions"], [(-1, 4, 5)])
        self.assertEqual(audit([cast(1, 5, 90, cost=0)], actions=free)["transitions"], [])
