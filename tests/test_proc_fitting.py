"""Proc exposure, sparse fits and held-out session scores on synthetic counts."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

import checkout_paths  # noqa: F401
from model import procs
from pipeline import rotation_character
from pipeline import wisdom_observations as wc
from model.cast_replay import RotationRules, WISDOM


def row(n, hits, weapon=5, rank=20356, trigger="Melee", effect="Seal"):
    return dict(effect=effect, trigger=trigger, rank=rank, weapon=weapon, hits=hits, n=n, returns=hits)


class Exposure(TestCase):
    def test_missing_base_speed_does_not_use_hasted_swing_interval(self):
        spell = dict(spell_id=20356, melee_mana=71, judgement_mana=46, mana_cost=153)
        ch = SimpleNamespace(spells={WISDOM: spell}, weapon=dict(item_id=5), char={"SPEED": 1.2}, proc_rows=[])
        evidence = dict(swings=1 / 1.2, extra_swings=0, landing=.8, judge_landing=1)
        model = rotation_character.with_wisdom(ch, RotationRules(1000, {}), evidence).wisdom
        self.assertEqual(model.seal["Melee"], .5)
        self.assertAlmostEqual(model.swings, 1 / 1.2)

    def test_ppm_uses_base_speed_and_landed_opportunities(self):
        # At two seconds per swing and 80% landing, 15 PPM gives 12 procs/min.
        self.assertAlmostEqual(60 * procs.SEAL.rate({"Melee": .4}, 2), 12)
        self.assertAlmostEqual(60 * procs.SEAL.rate({"Melee": .8}, 2), 24)
        self.assertAlmostEqual(sum(procs.SEAL.expected([(i * 2, "Melee", .8) for i in range(30)], 2)), 12)
        self.assertEqual(procs.SEAL.rate({"Melee": 0}), 0)

    def test_invalid_rates_times_and_trial_counts(self):
        for rate in (-1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                procs.FLAT.rate({"Melee": rate})
        for time in (float("inf"), float("nan"), -1):
            with self.assertRaises(ValueError):
                list(procs.FLAT.expected([(0, "Melee", .5), (time, "Melee", .5)]))
        for n, hits in ((1, 2), (-1, 0), (1, -1), (1.5, 1), (1, .5)):
            with self.assertRaises(ValueError):
                procs.fit([row(n, hits)], "Seal", "Melee", 20356, 5)
            with self.assertRaises(ValueError):
                wc.validate({"a": dict(rows=[row(n, hits)])}, {})


class SparseFits(TestCase):
    def test_different_weapon_cannot_override_speed_prior(self):
        args = ("Seal", "Melee", 20356, 5, 1.6)
        history = [row(1000, 999, weapon=6), row(300, 300, weapon="unknown")]
        for flat in (False, True):
            self.assertEqual(procs.fit(history, *args, flat=flat), procs.fit([], *args, flat=flat))
        self.assertAlmostEqual(procs.fit(history + [row(1, 1)], *args)[0], 9 / 21)

    def test_prior_weight_caps_other_ranks_and_unknown_ids(self):
        for rank, weapon, source in ((20356, 5, row(1000, 1000, rank=20166)),
                                     ("unknown", 5, row(1000, 1000, rank="unknown")),
                                     (20356, "unknown", row(1000, 1000, weapon="unknown"))):
            p, hits, n, sd = procs.fit([source], "Seal", "Melee", rank, weapon)
            self.assertEqual((p, hits, n), (.75, 0, 0))
            self.assertAlmostEqual(sd**2, .75 * .25 / 41)

    def test_judgement_borrows_across_weapons_with_one_shared_cap(self):
        history = [row(50, 50, weapon=6, effect="Judgement"), row(150, 0, weapon=7, effect="Judgement")]
        p, hits, n, sd = procs.fit(history, "Judgement", "Melee", 20354, 5, 3.8)
        self.assertEqual((p, hits, n), (.375, 0, 0))
        self.assertAlmostEqual(sd**2, p * (1 - p) / 41)


class SessionChecks(TestCase):
    def test_existing_cache_can_report_new_scores_without_the_logs(self):
        sessions = {"a": dict(rows=[row(10, 5)]), "b": dict(rows=[row(12, 6)])}
        old = dict(guid="p", version=wc.VERSION, sessions=sessions, checks=[dict(prior_sessions=1)])
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "wisdom.json").write_text(json.dumps(old))
            state = wc.load("p", root)
        self.assertEqual([r["prior_matched"] for r in state["checks"]], [0, 10])
        self.assertIn("| All | All | 1 | 12 | 0.2500 | 0.2500 | 0.2500 |", wc.report(state))

    def test_sessions_count_only_relevant_positive_exposure(self):
        sessions = {"d": dict(rows=[row(10, 1)]),
                    "c": dict(rows=[row(2, 1), row(8, 6, rank=20166)]),
                    "b": dict(rows=[row(9, 4, weapon=1), row(0, 0)]),
                    "a": dict(rows=[row(9, 3, trigger="Holy Strike")])}
        history, checks = wc.validate(sessions, {"5": 1.6})
        self.assertEqual(len(history), 5)
        self.assertEqual([r["prior_sessions"] for r in checks], [0, 0, 0, 0, 1])
        self.assertEqual([r["prior_matched"] for r in checks], [0, 0, 0, 0, 2])
        self.assertAlmostEqual(checks[-1]["expected"], 5)
        self.assertAlmostEqual(checks[-1]["theory"], 4)
        self.assertAlmostEqual(checks[-1]["flat"], 17 / 3)
        self.assertAlmostEqual(checks[-1]["variance"], 10 * .25 + 90 * .25 / 31)
        report = wc.report(dict(sessions=sessions, checks=checks))
        self.assertIn("| Seal | Melee | 1 | 10 | 0.1800 | 0.2500 |", report)
        self.assertIn("| Seal | Holy Strike | 0 | 0 | — | — | — |", report)

    def test_brier_weights_individual_events_and_preserves_failures(self):
        small = dict(n=1, hits=1, expected=.9)
        large = dict(n=9, hits=2, expected=4.5)
        self.assertAlmostEqual(wc.brier([small, large], "expected"), (.01 + 9 * .25) / 10)

    def test_repeated_returns_affect_fury_mana_only(self):
        for trigger, factor in (("Judgement of Fury", 1.5), ("Consecration", 1)):
            first = dict(row(10, 5, trigger=trigger, effect="Judgement"), returns=10)
            _, checks = wc.validate({"a": dict(rows=[first]), "b": dict(rows=[first])}, {})
            self.assertEqual(checks[1]["expected"], 5)
            self.assertEqual(checks[1]["projected_returns"], 5 * factor)
