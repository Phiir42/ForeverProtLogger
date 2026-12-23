"""Checks of observed combat, replay eligibility and the performance report's totals."""
from collections import Counter
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
from pipeline import fpl_sv
from pipeline import performance_report as report
from pipeline import performance_trials as trials
from model.cast_replay import Action, RotationRules, replay


class PerformanceReport(unittest.TestCase):
    def test_spacing_counts_adjacent_successes_in_both_orders_within_each_pull(self):
        rows = [dict(successes=[(0, "Judgement"), (.5, "Holy Strike"), (1.001, "Swift Judgement"),
                                (2.001, "Consecration"), (3.002, "Holy Shield"), (3.1, "Seal of Fury"),
                                (3.2, "Judgement")]),
                dict(successes=[(3.3, "Holy Strike"), (3.3, "Judgement")])]
        lines = report.cast_spacing(rows)
        self.assertIn("| Judgement | 2 | 2 | 0 | 0 | 0 |", lines)
        self.assertIn("| Swift Judgement | 2 | 0 | 2 | 0 | 501 |", lines)
        self.assertIn("| Shared cooldown | 1 | 0 | 0 | 1 | 1001 |", lines)
        self.assertEqual(report.cast_spacing([{}, dict(successes=[(0, "Judgement")])]), [])

    def test_creed_alternative_normalizes_only_previously_reduced_hits(self):
        rf = dict(name="Righteous Fury", target="me")
        trace = dict(length=10, carry_in=dict(auras=[rf]), casts=[dict(name="Holy Strike", t=1, order=1)],
                     aura_events=[dict(spell_id=1311033, source="me", target="me", t=t, order=i, event=event)
                                  for t, i, event in [(1, 2, "applied"), (7, 6, "removed")]])
        hits = [dict(event="SWING_DAMAGE", t=t, order=i, target="mob", defender_armor=100, amount=amount,
                     base=1000, school=1) for t, i, amount in [(2, 3, 98), (5, 4, 196), (8, 7, 300)]]
        hits.append(dict(hits[0], blocked=50))
        def timing(casts):
            return report.creed_coverage(trace, hits, "me", alternative=casts)["timing"]
        self.assertEqual(timing([(1, "Holy Strike")])["delta"], 0)
        self.assertEqual(timing([(4, "Holy Strike"), (5, "Holy Strike")]),
                         dict(swings=3, gained=1, lost=1, delta=-4))
        self.assertEqual(timing([])["delta"], 6)
        trace["casts"][0]["t"] = 2
        self.assertIsNone(timing([]))
        trace["casts"][0]["t"] = 1
        trace["carry_in"]["auras"] = []
        self.assertIsNone(timing([]))

    def test_creed_compares_only_like_swings_in_one_pull(self):
        trace = dict(length=6, aura_events=[dict(spell_id=1311033, source="me", target="me",
                                                 t=3, order=3, event="applied")])
        hits = [dict(event="SWING_DAMAGE", t=i, order=i, target="mob", defender_armor=100,
                     amount=49 if i > 3 else 50, base=100, school=1) for i in (1, 2, 4, 5)]
        for change in (dict(target="add"), dict(defender_armor=120), dict(defender_armor=None),
                       dict(blocked=1), dict(crit=True), dict(crushing=True), dict(absorbed=2),
                       dict(school=4), dict(resisted=1), dict(base=10), dict(glancing=True)):
            hits.append(dict(hits[0], **change))
        c = report.creed_coverage(trace, hits, "me")
        pair, = c["comparisons"]
        self.assertEqual((pair["off"], pair["on"]), (2, 2))
        self.assertAlmostEqual(pair["reduction"], .02)
        self.assertIn("+2.00%", report.creed_lines([dict(creed=c)])[-1])
        trace["aura_events"].append(dict(name="Righteous Fury", target="me"))
        self.assertEqual(report.creed_coverage(trace, hits, "me")["comparisons"], [])

    def test_creed_uses_native_order_for_hits_and_clips_refreshed_windows(self):
        aura = dict(spell_id=1311033, source="me", target="me")
        trace = dict(length=8, carry_in=dict(auras=[dict(aura, t=-4, remaining=2)]),
                     casts=[dict(name="Holy Strike", t=1, order=2)],
                     aura_events=[dict(aura, t=1, order=3, event="refresh"),
                                  dict(aura, t=7, order=5, event="removed"),
                                  dict(aura, t=7, order=7, event="applied", source="other")])
        hits = [dict(t=0, order=1, amount=4), dict(t=7, order=4, amount=6),
                dict(t=7, order=6, amount=8), dict(t=8, order=8, amount=10)]
        c = report.creed_coverage(trace, hits, "me")
        self.assertEqual((c["starts"], c["seconds"], c["total"]), (1, 7, 28))
        self.assertEqual((c["covered"], c["modeled"], c["different"]), (10, 4, 6))
        self.assertIn("| 2 | 1 | 1 | 87.5% | 28 | 10 | 4 | 6 |", report.creed_lines([{}, dict(creed=c)]))

    def test_creed_missing_end_and_truncated_pull_are_distinct(self):
        aura = dict(spell_id=1311033, source="me", target="me", t=1, order=2, event="applied")
        trace = dict(length=9, aura_events=[aura], casts=[dict(name="Holy Strike", t=1, order=1)])
        c = report.creed_coverage(trace, [], "me")
        self.assertFalse(c["valid"])
        self.assertIn("Unknown", report.creed_lines([dict(creed=c)])[-1])
        trace["length"] = 4
        c = report.creed_coverage(trace, [], "me")
        self.assertTrue(c["valid"])
        self.assertEqual(c["seconds"], 3)
        trace["aura_events"] = []
        self.assertEqual(report.creed_lines([dict(creed=report.creed_coverage(trace, [], "me"))]), [])

    def ground_pull(self, gain=0):
        ground, lower = "Consecration", "Consecration (Rank 1)"
        rules = RotationRules(200, {ground: Action(60, 8),
                                    lower: Action(30, 8, family=ground, ground_primary_threat_per_tick=5)},
                              consecration_primary_threat_per_tick=15)
        casts = [(0, ground), (9, ground)]
        fight = dict(mana_events=[(10, gain, None)] if gain else [])
        actual = replay(rules, 11.1, 200, casts, **fight)
        return SimpleNamespace(rules=rules, casts=casts, duration=11.1, mana=200, actual=actual,
                               post_payment={}, observed_durations={}, fight=fight)

    def test_last_ground_only_changes_two_remaining_ticks_and_respects_cap(self):
        for gain, expected in [(0, 30), (110, 10), (200, 0)]:
            pull = self.ground_pull(gain)
            option, = report.last_ground_options(pull, 9)
            self.assertEqual(option, ("Consecration (Rank 1)", 30, expected, -20))
            self.assertEqual(pull.casts, [(0, "Consecration"), (9, "Consecration")])
            self.assertEqual(list(report.last_ground_options(pull, 0)), [])

    def test_same_time_return_still_follows_downrank_payment(self):
        pull = self.ground_pull()
        pull.fight = dict(mana_events=[(8, 60, None), (9, 35, None)])
        pull.post_payment = {(9, "Consecration"): ({0}, set())}
        pull.actual = replay(pull.rules, 11.1, 200, pull.casts, post_payment=pull.post_payment, **pull.fight)
        self.assertEqual(pull.actual.mana_remaining, 175)
        option, = report.last_ground_options(pull, 9)
        self.assertEqual(option[2], 25)
        self.assertIn((9, "Consecration"), pull.post_payment)

    def test_ground_report_counts_unmodeled_casts_without_comparing_dead_pulls(self):
        rows = [dict(ground=[(0, "Spell 123")], pull=None),
                dict(ground=[(9, "Rank 2")], pull=self.ground_pull(), died=True),
                dict(ground=[(9, "Rank 2")], pull=self.ground_pull(), died=False)]
        text = "\n".join(report.ground_lines(rows))
        self.assertIn("Rank 2 × 2", text)
        self.assertIn("Spell 123 × 1", text)
        self.assertEqual(text.count("Rank 2 → Rank 1"), 1)
        self.assertIn("| 3 | 2.1 |", text)
        self.assertEqual(report.ground_lines([{}]), [])

    def test_reserve_keeps_prevention_utility_and_checks_next_pull(self):
        from dataclasses import replace
        from test_rank_limits import example, LOW, MID, GROUND, ps
        sheet, enc, start = example(120, 16)
        sheet = replace(sheet, spells={**sheet.spells, "Utility": ps.Spell(cost=10, gcd=0)})
        case = dict(setup=sheet, encounter=enc, start=start, casts=[(2, "Utility", None)])
        rules = RotationRules(120, {GROUND: Action(90, 8), MID: Action(55, 8, family=GROUND),
                                    LOW: Action(30, 8, family=GROUND), "Utility": Action(10, gcd=False)})
        actual = replay(rules, 16, 120, [(2, "Utility")])
        pull = SimpleNamespace(rules=rules, duration=16, mana=120, actual=actual, fixed=[(2, "Utility")], fight={})
        base, alt, issue, keep = trials.alternatives(pull, case, "2-4 attackers", 0)
        self.assertIsNone(issue)
        self.assertGreater(alt.threat, keep.threat)
        self.assertEqual(keep.mana_remaining, 110)
        self.assertIn((2, "Utility"), keep.casts)
        self.assertIn((2, "Utility"), alt.casts)
        self.assertEqual(base, keep)
        self.assertNotEqual(base.threat, actual.threat)
        row = dict(saved=dict(self.saved, length=3), pull=pull, baseline=base, alt=alt, reserve=keep)
        nxt = dict(self.saved, index=13, start="2026-12-11T12:00:10")
        self.assertIn("7.0 s", report.reserve_lines([row, dict(saved=nxt)])[-1])
        for change in (dict(index=14), dict(log="another"), dict(start=self.saved["start"])):
            self.assertIn("unknown", report.reserve_lines([row, dict(saved={**nxt, **change})])[-1])

    def setUp(self):
        self.saved = dict(log="session", index=12, start="2026-12-11T12:00:00", length=4, addon_ids=[1],
                          zone="Dungeon", n_attackers=1, start_mana=1)
        self.data = dict(snapshot=dict(id=17, level=48), selection=dict(pull_levels=[48]),
                         per_pull=[self.saved, dict(start="12:03", skip="fragment")])

    def test_target_readings_are_bounded_and_missing_is_unknown(self):
        pull = dict(start=fpl_sv.epoch_of(self.saved["start"]) - 1,
                    threat=dict(samples="0 0 0 0 0 100 1;1 1 3 100 100 40 1;2 - 1;3 0 1 55 60 235 2;"
                                        "4 1 3 100 100 ? 2;6 0 1 50 50 245 2"))
        self.assertEqual(report.tanking_samples(self.saved, {1: pull}), (1, 2))
        self.assertEqual(report.tanking_samples(self.saved, {}), (0, 0))

    def test_losses_require_same_selection_and_unbroken_numeric_readings(self):
        pull = dict(start=fpl_sv.epoch_of(self.saved["start"]),
                    threat=dict(samples="0 1 3 100 100 100 1;0.5 0 1 80 80 120 1;1 1 3 100 100 140 1;"
                                        "1.5 0 1 80 80 150 2;2 1 3 100 100 180 2;2.5 - 2;3 0 1 0 0 0 2;"
                                        "3.5 1 3 100 100 0 2;4 0 1 0 0 0 2"))
        losses = []
        self.assertEqual(report.tanking_samples(self.saved, {1: pull}, losses), (4, 8))
        self.assertEqual(losses, [(0, .5, 100, 120), (3.5, 4, 0, 0)])
        row = dict(saved=self.saved, label="Boss", damage=10, casts=Counter(), died=False, tanking=(4, 8),
                   losses=losses, mana=[], pull=None, alt=None, issue="No replay")
        text = report.describe("Dungeon", self.data, [row])
        self.assertIn("| 1 | 0.000 | 0.500 | 100 | 120 | Positive threat |", text)
        self.assertIn("| 1 | 3.500 | 4.000 | 0 | 0 | Uncertain |", text)

    def test_native_data_survives_missing_reference_and_absorbs_are_excluded(self):
        native = dict(health=dict(died=True), zone="Dungeon", n_attackers=1, casts={"Strike": dict(n=2)})
        trace = dict(incoming_damage=[dict(event="SWING_DAMAGE", amount=12, t=1, name="Melee"),
                                      dict(event="DAMAGE_SHIELD", amount=3, t=2.75, name="Shield"),
                                      dict(event="SPELL_MISSED", amount=100, t=2)],
                     casts=[dict(t=1.5, name="Strike"), dict(t=3, name="Strike")],
                     mana_readings=[dict(mana=n) for n in (110, 30, 45)])
        with patch.object(report.recordings, "match_recordings", return_value=[(self.saved, native)]), \
             patch.object(report.recordings, "saved_character"), \
             patch.object(report.rr, "replay_groups", side_effect=ValueError("Missing reference")), \
             patch.object(report.rr.observations, "extract_timelines", return_value={("session", 12): trace}):
            text = report.build(self.data, {}, {})
        self.assertIn("15 damage taken", text)
        self.assertIn("| 1 | 1.000 to 2.750 | 2 | 15 | Melee (12) |", text)
        self.assertIn("1.500s Strike, 3.000s Strike", text)
        self.assertIn("No repeated change", text)
        self.assertNotIn("highest average", text)
        self.assertIn("1 attacker (died) | 4.0 | 15 | 110 / 30 / 45 | unknown | 2", text)
        self.assertIn("Missing reference", text)
        self.assertIn("fragment", text)
        self.assertNotIn("Modeled total threat", text)

    def test_damage_windows_use_half_open_interval_and_earliest_tie(self):
        hits = [dict(t=t, amount=value, name=name) for t, value, name in (
            (5.1, 6, "Fire"), (0.1, 6, "Fire"), (5.099, 7, "Melee"), (1, 3, "Fire"))]
        self.assertEqual(report.damage_window(hits), (0.1, 5.099, 16, 3, "Fire", 9))
        hits.append(dict(t=10.099, amount=20, name="Ice"))
        self.assertEqual(report.damage_window(hits), (5.1, 10.099, 26, 2, "Ice", 20))
        self.assertIsNone(report.damage_window([]))
        self.assertIsNone(report.damage_window([dict(amount=0, t=0)]))
        self.assertIsNone(report.damage_window(hits + [dict(amount=1)]))

    def reserve_row(self, seconds=4, gain=10, label="Boss"):
        actual = SimpleNamespace(threat=100, issues=[], casts=[(0, "Strike"), (2, "Block")])
        keep = SimpleNamespace(threat=100+gain, casts=[(0, "Hit"), (2, "Block")])
        audit = dict(first=None, events=[(0, "Strike", -5, 50, 50, 0), (2, "Block", -5, 45, 44, 1)])
        return dict(label=label, died=False, pull=SimpleNamespace(actual=actual, duration=seconds),
                    reserve=keep, audit=audit)

    def test_repeated_changes_use_only_shared_directions_and_total_time(self):
        second = self.reserve_row(seconds=6, gain=30)
        second["reserve"].casts.append((4, "Extra"))
        rows = [self.reserve_row(), self.reserve_row(label="Pack"), second]
        text = "\n".join(report.repeated_changes(rows))
        self.assertIn("Boss (pulls 1, 3)", text)
        self.assertIn("more Hit casts", text)
        self.assertIn("fewer Strike casts", text)
        self.assertIn("+4.00 threat/s", text)
        self.assertNotIn("Extra", text)
        self.assertIn("Pack had only one matched pull (pull 2)", text)

    def test_real_reserve_search_and_mana_audit_gate_feedback(self):
        rules = RotationRules(100, {"Strike": Action(10, threat=1), "Hit": Action(10, threat=10)})
        casts = [(0, "Strike"), (2, "Strike")]
        pull = SimpleNamespace(rules=rules, duration=4, mana=100, casts=casts, fixed=[], fight={},
                               actual=replay(rules, 4, 100, casts))
        keep = replay(rules, 4, 100, [(0, "Hit"), (2, "Hit")])
        self.assertTrue(trials.legal(pull, dict(casts=keep.casts, issues=[]), keep=True))
        trace = dict(mana_changes=[], mana_readings=[], carry_in=dict(last_spend=None),
                     casts=[dict(t=0, name="Strike", mana=100), dict(t=2, name="Strike", mana=90)])
        row = dict(pull=pull, reserve=keep, died=False, audit=report.mana_audit.audit(pull, trace))
        self.assertIsNone(report.review_exclusion(row))
        trace["casts"][1]["mana"] = 85
        row["audit"] = report.mana_audit.audit(pull, trace)
        self.assertIn("discrepancy", report.review_exclusion(row))

    def test_sparse_or_contradictory_evidence_blocks_repeated_changes(self):
        warning = self.reserve_row()
        warning["pull"].actual.issues = [(0, "Strike", "global cooldown")]
        opposite = self.reserve_row()
        opposite["pull"].actual.casts, opposite["reserve"].casts = (
            opposite["reserve"].casts, opposite["pull"].actual.casts)
        row = self.reserve_row()
        one = dict(first=None, events=[(0, "Strike", -5, 50, 50, 0), (1, "Gain", 5, None, None, None)])
        for rows in ([row], [row, warning], [row, opposite], [row, self.reserve_row(gain=0)],
                     [row, dict(row, died=True)], [row, dict(row, audit=None)], [row, dict(row, audit=one)],
                     [row, dict(row, audit=dict(row["audit"], first=(2, "Block", -5)))],
                     [row, row, dict(row, reserve=None)]):
            with self.subTest(rows=rows):
                self.assertIn("No repeated change", "\n".join(report.repeated_changes(rows)))
        self.assertIn("pull 3", report.repeated_changes([row, row, dict(row, reserve=None)])[-1])
        self.assertIn("fewer than two comparable", report.review_exclusion(dict(row, audit=one)))

    def test_search_keeps_utility_and_prevention(self):
        rules = RotationRules(max_mana=100, base_damage_per_second=10,
                              actions={"Utility": Action(cost=0, searchable=False, gcd=False),
                                       "Block": Action(cost=0, prevention=10, cooldown=10),
                                       "Hit": Action(cost=0, threat=20)})
        casts = [(0, "Block"), (2, "Utility")]
        actual = replay(rules, 4, 100, casts)
        pull = SimpleNamespace(rules=rules, duration=4, mana=100, actual=actual, fixed=casts[1:], fight={})
        for order, expected in [(casts, True), (casts[:1], False), (casts[1:], False),
                                ([(0, "Unknown"), (2, "Utility")], False),
                                ([(0, "Block"), (1.5, "Hit"), (2, "Utility")], True)]:
            self.assertEqual(trials.legal(pull, dict(casts=order, issues=[]), keep=False), expected)
        self.assertFalse(trials.legal(pull, dict(casts=casts, issues=["mana short"]), keep=False))

    def test_warning_in_any_event_trial_blocks_feedback(self):
        pull = SimpleNamespace(actual=SimpleNamespace(issues=[]))
        warning = dict(casts=[], issues=[(1, "Cleanse", "4 mana short")], threat=30, taken=20, ending_mana=0)
        with patch.object(trials.event_replays, "play", return_value=warning):
            base, alt, issue, reserve = trials.alternatives(pull, {}, "Boss", 0)
        self.assertIsNone(alt)
        self.assertIsNone(reserve)
        self.assertIn("4 mana short", issue)
        self.assertEqual(base.threat, 30)

    def test_timing_diagnostics_do_not_inflate_total(self):
        def row(gain, issues):
            actual = SimpleNamespace(threat=100, issues=issues, casts=[(0, "Strike")], damage_taken=10,
                                     mana_remaining=5)
            alt = SimpleNamespace(threat=100+gain, casts=[(0, "Hit")], damage_taken=9, mana_remaining=3)
            pull = SimpleNamespace(actual=actual, rules=SimpleNamespace(base_damage_per_second=10), duration=4)
            return dict(saved=self.saved, label="Boss", damage=10, casts=Counter(Strike=1), died=False,
                        tanking=(0, 0), mana=[], pull=pull, alt=alt, issue=None)
        text = report.describe("Dungeon", self.data, [row(10, []), row(800, [(0, "Strike", "global cooldown")])])
        self.assertIn("+10.0%", text)
        self.assertIn("2 *", text)
        self.assertIn("Hit +1, Strike -1", text)
        self.assertIn("unknown", text)
