"""One changed decision in a run with a second occurrence of the same disagreement."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import checkout_paths  # noqa: F401
from research import replay_branch as rb
from pipeline import play_disagreements as pd


class Branch(unittest.TestCase):
    def test_dynamic_only_uses_the_exact_saved_pulls_without_mana_replay(self):
        case = SimpleNamespace(when="start", index=7)
        data = dict(session="date", zone="Temple", pulls=[dict(start="start", index=7)])
        lengths = Mock()
        lengths.viewer_row.return_value = dict(trials=2, paired=0, reason="No paired kills")
        lengths.with_tails.return_value = [("extended", "group")]
        with patch.object(rb.ad, "load_cases", return_value=([(case, "group")], "orders", [])), \
                patch.object(pd, "run_reaction", return_value=.5), patch.object(rb.ad, "replay") as replay:
            rb.branch(data, None, 2, lengths=lengths)
            replay.assert_not_called()
            lengths.viewer_row.assert_called_once_with("extended", "group", "orders", .5)
            self.assertEqual(data["pulls"][0]["dynamic"]["paired"], 0)
            case.index = 9
            with self.assertRaisesRegex(ValueError, "different pulls"):
                rb.branch(data, None, 2, lengths=lengths)
            lengths.viewer_row.assert_called_once()

    def test_duration_for_a_single_cast_uses_only_the_matched_edit(self):
        case = SimpleNamespace(when="start", index=7)
        moments = [{}, {}]
        data = dict(session="date", zone="Temple", pulls=[dict(start="start", index=7, moments=moments)])
        lengths = Mock()
        lengths.viewer_row.side_effect = [{"paired": 2}, {"paired": 1}]
        lengths.with_tails.return_value = [("extended", "group")]
        with patch.object(rb.ad, "load_cases", return_value=([(case, "group")], "orders", [])), \
                patch.object(pd, "run_reaction", return_value=.5), patch.object(rb.ad, "replay"), \
                patch.object(rb.rm, "links"), patch.object(rb.rm, "Chain", return_value=SimpleNamespace(trials=2)), \
                patch.object(rb, "single_casts", return_value=[(moments[1], ["new"])]) as edits, \
                patch.object(rb, "impacts", return_value=[]):
            rb.branch(data, 7, 2, lengths=lengths)
            edits.assert_called_once_with(case, "orders", .5, data["pulls"][0])
            lengths.viewer_row.assert_called_with("extended", "group", "orders", .5, casts=["new"])
            self.assertEqual(data["pulls"][0]["dynamic"]["paired"], 2)
            self.assertEqual(moments, [{}, {"branch": [], "dynamic": {"paired": 1}}])

    def test_match_exact_decision_and_leave_a_second_occurrence_alone(self):
        cases = [pd.Instance("instead", "Holy Strike", "Consecration", 2.001, 0),
                 pd.Instance("instead", "Holy Strike", "Consecration", 8, 1)]
        choice = dict(yours="Holy Strike", advice="Consecration")
        self.assertIs(rb.match(cases, choice, 2), cases[0])
        self.assertIsNone(rb.match(cases, choice, 2.02))
        self.assertIsNone(rb.match(cases, dict(choice, advice="Holy Shield"), 2))
        self.assertIsNone(rb.match(cases + cases, choice, 2))

    def test_compare_only_from_the_edit_and_keep_paired_noise(self):
        def result(opening, threat, hp):
            return SimpleNamespace(open=opening, measures=dict(threat=threat, taken=10, lowest=hp, mana_end=70,
                                                               survival=None, skipped=0, dealt=40))

        cases = [SimpleNamespace(index=n, casts=[1], setup=SimpleNamespace(char={"MANA": 500})) for n in (2, 5, 9)]
        base = [[result(500, 1, .8), result(300, 100, .5), result(250, 50, None)] for i in range(2)]
        alt = [[b[0], result(300, t, .6), result(200, 30, None)] for b, t in zip(base, (110, 120))]
        rows = rb.impacts(alt, base, cases, 1)
        self.assertEqual([r["index"] for r in rows], [5, 9])
        self.assertEqual(rows[0]["effect"]["threat"], 15)
        self.assertAlmostEqual(rows[0]["noise"]["threat"], 10)
        self.assertAlmostEqual(rows[0]["effect"]["lowest"], .1)
        self.assertEqual(rows[1]["effect"]["open"], -50)
        self.assertIsNone(rows[1]["effect"]["lowest"])
        self.assertEqual(len(rb.impacts(base, base, cases, 1)), 1)
