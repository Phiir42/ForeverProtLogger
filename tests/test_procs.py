"""Wisdom forecasts, chronological updates and simulated spell opportunities."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

import checkout_paths  # noqa: F401
from model import procs
from pipeline import wisdom_observations as wc
from pipeline import fpl_refresh
from model.cast_replay import Action, RotationRules, replay, WISDOM, FURY, GROUND


class ProcModel(TestCase):
    def test_log_only_watcher_needs_two_equal_readings(self):
        with TemporaryDirectory() as folder:
            p = Path(folder) / "log"
            p.write_text("x")
            with mock.patch.object(wc.fpl_logs, "find_logs", return_value=[p]), mock.patch.object(wc,
                "refresh") as refresh:
                state = fpl_refresh.check_wisdom({}, None, None)
                p.write_text("xx")
                state = fpl_refresh.check_wisdom({}, *state)
                refresh.assert_not_called()
                state = fpl_refresh.check_wisdom({}, *state)
                fpl_refresh.check_wisdom({}, *state)
                refresh.assert_called_once()

    def test_multiple_returns_do_not_inflate_hit_probability(self):
        row = dict(effect="Judgement", trigger="Judgement of Fury", rank=20354, weapon=5, hits=5, returns=8, n=10)
        self.assertEqual(procs.fit([row], "Judgement", "Judgement of Fury", 20354, 5)[0], .5)
        self.assertAlmostEqual(procs.multiplicity([row], "Judgement", "Judgement of Fury"), 1.3)
        _, checks = wc.validate({"a": dict(rows=[row]), "b": dict(rows=[row])}, {})
        self.assertEqual([r["projected_returns"] for r in checks], [5, 6.5])

    def test_fixed_ppm_and_shared_cooldown(self):
        self.assertAlmostEqual(procs.SEAL.probability("Melee", 1.9), .475)
        self.assertEqual(procs.SEAL.probability("Melee", 5), 1)
        self.assertEqual(procs.FLAT.probability("Melee", 1.9), .5)
        self.assertEqual(procs.SEAL.probability("Consecration", 2), 0)
        rule = replace(procs.JUDGED, cooldown=2)
        self.assertEqual(list(rule.expected([(0, "Melee", 1), (1, "Holy Strike", 1), (2, "Melee", .5)])),
                         [.5, .25, .1875])
        self.assertEqual(rule.rate({"Melee": 1, "Hammer": 10}), .25)
        with self.assertRaises(ValueError):
            procs.Proc({"Melee"}, ppm=10, chance=.4)

    def test_weapon_speed_and_extra_swings(self):
        model = procs.Wisdom({"Melee": .5}, {"Melee": .5}, 70, 40, .5, .2, .8, 1)
        rules = RotationRules(1000, {}, wisdom=model)
        def income(w, **kwargs):
            return replay(replace(rules, wisdom=w), 5, 0, [], initial_seal=WISDOM,
                          initial_wisdom_remaining=10, **kwargs).wisdom_mana
        self.assertAlmostEqual(income(model), 110)
        self.assertAlmostEqual(income(replace(model, swings=1)), 220)
        self.assertAlmostEqual(income(model, initial_shield_remaining=5, initial_shield_charges=4), 154)
        self.assertAlmostEqual(income(model, blocked_windows=[(1, 3)]), 66)
        with self.assertRaises(ValueError):
            income(model, mana_events=[(1, 70, WISDOM)])

    def test_cast_rolls_only_once_and_cap(self):
        w = procs.Wisdom({"Holy Strike": .5}, {"Holy Strike": .5, GROUND: .5, "Judgement of Fury": .5},
                         70, 40, 0, 0, 1, 1)
        actions = {n: Action(0) for n in ("Holy Strike", GROUND, FURY, "Judgement")}
        rules = RotationRules(1000, actions, wisdom=w)
        r = replay(rules, 12, 980, [(0, "Holy Strike"), (2, GROUND), (4, FURY), (6, "Judgement")],
                   initial_seal=WISDOM, initial_wisdom_remaining=20)
        self.assertFalse(r.issues)
        self.assertEqual(r.wisdom_mana, 95)
        self.assertEqual(r.wisdom_kept, 18.75)
        self.assertEqual(r.mana_remaining, 998.75)

    def test_wisdom_caps_each_outcome_after_cost_and_shares_one_landing_roll(self):
        w = procs.Wisdom({"Holy Strike": .5}, {"Holy Strike": .5, GROUND: .5, "Judgement of Fury": .5},
                         70, 40, 0, 0, .8, .9, fury_returns=1.5)
        self.assertEqual(w.cast_gain(GROUND, False, True, 20), (20, 10))
        gross, kept = w.cast_gain("Holy Strike", True, True, 50)
        self.assertAlmostEqual(gross, 44)
        self.assertAlmostEqual(kept, .8 * (50 + 40 + 50) / 4)
        gross, kept = w.cast_gain("Judgement of Fury", False, True, 50)
        self.assertAlmostEqual(gross, 27)
        self.assertAlmostEqual(kept, .9 * .5 * 45)
        rules = RotationRules(100, {GROUND: Action(20)}, wisdom=w)
        result = replay(rules, 1, 100, [(0, GROUND)], initial_wisdom_remaining=10)
        self.assertEqual((result.wisdom_mana, result.wisdom_kept, result.mana_remaining), (20, 10, 90))
        self.assertEqual(w.cast_gain(GROUND, False, True, 0), (20, 0))
        self.assertEqual(w.cast_gain("Judgement of Fury", False, True, 80), (27, 27))
        self.assertEqual(w.cast_gain("Judgement of Fury", False, False, 30), (0, 0))

    def test_continuous_wisdom_only_keeps_room_after_passive_mana(self):
        w = procs.Wisdom({"Melee": .5}, {}, 40, 0, 1, 0, 1, 1)
        rules = RotationRules(100, {}, wisdom=w, base_mana_per_second=5)
        result = replay(rules, 1, 90, [], initial_seal=WISDOM)
        self.assertEqual((result.wisdom_mana, result.wisdom_kept, result.mana_remaining), (20, 5, 100))

    def test_cold_start_and_rank_specific_fitting(self):
        args = ("Seal", "Melee", 20356, 5, 1.9)
        self.assertAlmostEqual(procs.fit([], *args)[0], .475)
        self.assertEqual(procs.fit([], *args, flat=True)[0], .5)
        row = dict(effect="Seal", trigger="Melee", rank=20356, weapon=5, hits=6, n=10)
        self.assertAlmostEqual(procs.fit([row], *args)[0], (9.5+6)/30)
        self.assertEqual(procs.fit([dict(row, weapon=1)], *args)[2], 0)
        self.assertEqual(procs.fit([dict(row, trigger="Holy Strike")], *args)[0], .475)

    def test_isolation_and_no_future_information(self):
        hits = [(100, "Melee", {wc.S: 20166}), (150, "Holy Strike", {wc.S: 20166}),
                (300, "Melee", {wc.S: 20166})]
        self.assertEqual(list(wc.trials(hits, {wc.S: [120, 320]}, 80)), [(300, wc.S, 20166, "Melee", 1)])
        row = dict(effect="Judgement", trigger="Melee", rank=20354, weapon=5, hits=10, returns=10, n=10)
        first = dict(rows=[row, dict(row, hits=0)])
        later = dict(rows=[dict(row, hits=0)])
        _, checks = wc.validate({"b": later, "a": first}, {})
        self.assertEqual([r["expected"] for r in checks], [5, 5, 5])
        self.assertEqual(checks[-1]["prior_sessions"], 1)

    def test_cache_replaces_growing_sessions_and_retains_archived_counts(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "WoWCombatLog-120126_120000.txt"
            path.write_text("a")
            cfg = {"character": {"guid": "p"}}
            row = dict(effect="Seal", trigger="Melee", rank=20356, weapon=5, hits=5, returns=5, n=10)
            with mock.patch.object(wc.fpl_logs, "find_logs", return_value=[str(path)]) as logs, \
                    mock.patch.object(wc, "scan", return_value=[row]) as scan:
                wc.refresh(cfg, [], root)
                wc.refresh(cfg, [], root)
                scan.assert_called_once()
                path.write_text("more")
                scan.return_value = [dict(row, n=15)]
                wc.refresh(cfg, [], root)
                logs.return_value = []
                result = wc.refresh(cfg, [], root)
                self.assertEqual([r["n"] for r in result["history"]], [15])
                self.assertEqual(wc.load("other", root), {})
                self.assertIn("limited", wc.report(result))

