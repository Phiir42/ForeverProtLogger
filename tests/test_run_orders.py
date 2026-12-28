"""Advice orders over whole runs (pipeline/run_orders.py) and the log talents in replayed sheets
(recorded_encounters.with_log_talents)."""
import json
import os
import tempfile
import unittest
from collections import Counter
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import live_encounters as le
from pipeline import recorded_encounters as lsr
from pipeline import replay_experiment
from pipeline import run_orders as ro
from pipeline import run_trials as rt
from test_pull_sim import setup
from test_whole_runs import run_pull

ps = ro.ps
ORDER = (ps.JUDGE, ps.SWIFT, ps.SHIELD, ps.STRIKE, ps.FURY, ps.GROUND)


def label(key, order, reserve=False):
    return json.dumps([key, list(order), reserve])


def row(start, level, played, bands=None):
    return dict(start=start, level=level, played=played, bands=bands or {"2-4 attackers": 3}, pulls=3, bosses=0,
                zone="Test")


def trials(survival, threat, n=6, spread=0.01):
    return [dict(survival=survival + spread * (k % 2), threat=threat + k) for k in range(n)]


class LogTalents(unittest.TestCase):
    def test_ranks_come_from_the_combatant_info(self):
        snap = {"talents": {"nodes": [dict(name="Shieldsworn", rank=1, desc_rank="by 4 sec"),
                                      dict(name="Redoubt", rank=5, desc_rank="30%"),
                                      dict(name="Benediction", rank=0, desc_rank="")]}}
        out = lsr.with_log_talents(snap, Counter(Redoubt=5, Benediction=5))
        nodes = {n["name"]: n for n in out["talents"]["nodes"]}
        self.assertEqual((nodes["Shieldsworn"]["rank"], nodes["Shieldsworn"]["desc_rank"]), (0, ""))
        self.assertEqual((nodes["Redoubt"]["rank"], nodes["Redoubt"]["desc_rank"]), (5, "30%"))
        self.assertEqual(nodes["Benediction"]["rank"], 5)

    def test_the_holy_strike_tooltip_keeps_the_talent_it_was_read_with(self):
        def snap():
            return {"spellbook": {"spells": [dict(name="Holy Strike")]}, "talents": {"nodes": [
                dict(name="Sacred Arbiter", rank=1, desc_rank="Increases the damage of your Holy Strike ability by 20%")]}}
        for logged, factor in ((1, 1.0), (0, 1 / 1.2)):      # the pull with the talent, and one from before it
            sheet = lsr.with_log_talents(snap(), Counter({"Sacred Arbiter": logged}))
            shown = lsr.fpl_sv.shown_strike_talent(sheet)
            self.assertAlmostEqual(shown, 1.2)
            sheet_setup = lsr.replay.with_saved_talents(setup(), lsr.replay.saved_ranks(sheet), shown)
            self.assertAlmostEqual(sheet_setup.strike_damage, factor)

    def test_a_snapshot_without_talents_is_kept(self):
        self.assertEqual(lsr.with_log_talents({"stats": {}}, Counter()), {"stats": {}})


class Orders(unittest.TestCase):
    def test_a_candidate_replaces_every_objective_of_its_band(self):
        orders = {"2-4 attackers": dict(threat=(ORDER, False), speed=(ORDER, False), sustain=(ORDER, False),
                                        survival=(ORDER, True))}
        out = ro.with_order(orders, "2-4 attackers", ORDER[:-1], False)
        self.assertEqual(out["2-4 attackers"]["threat"], (ORDER[:-1], False))
        self.assertEqual(out["2-4 attackers"]["survival"], (ORDER[:-1], False))
        self.assertEqual(orders["2-4 attackers"]["threat"], (ORDER, False))

    def test_installed_order_comes_first_in_each_band(self):
        orders = {"2-4 attackers": dict(threat=(ORDER, False))}
        got = ro.candidates(orders, {n: None for n in ORDER})
        self.assertEqual(got[0], ("2-4 attackers", (ORDER, False)))
        self.assertIn(("2-4 attackers", (ORDER[:-1], False)), got)

    def test_boss_pulls_play_the_boss_order(self):
        pull = run_pull(0.0, boss="Gahz'rilla")
        orders = {ro.BOSS: dict(threat=((ps.STRIKE,), False), speed=((ps.STRIKE,), False),
                                sustain=((ps.STRIKE,), False), survival=((ps.STRIKE,), True)),
                  "1 attacker": dict(threat=((ps.JUDGE,), False), speed=((ps.JUDGE,), False),
                                     sustain=((ps.JUDGE,), False), survival=((ps.JUDGE,), True))}
        self.assertIsInstance(rt.policy(pull, pull.setup, orders), ro.wr.Ladder)
        out = ro.play([pull], orders, 2, 0, 0.0)
        self.assertEqual(len(out), 2)
        self.assertIn("survival", out[0])


class SharedPulls(unittest.TestCase):
    """Candidates of one run share the pulls that they play the same way (run_trials.play's known)."""

    def setUp(self):
        def plan(*order):
            return dict(threat=(order, False), speed=(order, False), sustain=(order, False), survival=(order, True))
        self.run_ = [run_pull(0.0), run_pull(40.0, boss="Gahz'rilla"), run_pull(80.0)]
        self.base = {"1 attacker": plan(*ORDER), ro.BOSS: plan(*ORDER)}
        self.boss = dict(self.base, **{ro.BOSS: plan(ps.STRIKE)})

    def pulls_played(self, orders, known):
        with patch.object(ps, "Pull", side_effect=ps.Pull) as pull:
            out = ro.play(self.run_, orders, 3, 7, (0.0, 0.0), known=known)
        return out, pull.call_count

    def test_a_shared_pull_gives_the_totals_of_playing_it_again(self):
        known = {}
        for orders in (self.base, self.boss):
            for carried in (True, False):
                self.assertEqual(ro.play(self.run_, orders, 3, 7, (0.0, 0.0), carried, known),
                                 ro.play(self.run_, orders, 3, 7, (0.0, 0.0), carried))
        self.assertNotEqual(ro.play(self.run_, self.base, 3, 7, (0.0, 0.0)),
                            ro.play(self.run_, self.boss, 3, 7, (0.0, 0.0)))

    def test_only_the_pulls_from_the_changed_band_on_are_played_again(self):
        known = {}
        self.assertEqual(self.pulls_played(self.base, known)[1], 9)
        self.assertEqual(self.pulls_played(self.base, known)[1], 0)
        # The first pull of each trial comes before the boss pull, so it is not played again.
        self.assertLessEqual(self.pulls_played(self.boss, known)[1], 6)


class Workers(unittest.TestCase):
    def test_the_worker_limit_of_the_build_holds_for_the_logs(self):
        # Windows drops empty Git config values when a mock clears the native environment, so replace the mapping.
        with patch.object(os, "environ", dict(os.environ, FPL_SIM_WORKERS="1")), \
                patch.object(ro.multiprocessing, "Pool", side_effect=AssertionError("pool used")), \
                patch.object(ro, "log_job", side_effect=lambda job: [job[3]]):
            rows = ro.play_logs(Path("t"), None, Path("h"), [Path("a"), Path("b")], Path("r"), 2)
        self.assertEqual(rows, ["a", "b"])


class Choice(unittest.TestCase):
    def setUp(self):
        self.base, self.lean = label("2-4 attackers", ORDER), label("2-4 attackers", ORDER[:-1])

    def test_lower_survival_cost_on_both_halves_wins(self):
        rows = [row(f"2026-12-0{d}", 52, {self.base: trials(5.0, 1000), self.lean: trials(4.0, 900)})
                for d in range(1, 5)]
        got = ro.choose(rows, 52)["2-4 attackers"]
        self.assertEqual(got["pick"], self.lean)

    def test_a_win_on_one_half_only_keeps_the_installed_order(self):
        rows = [row(f"2026-12-0{d}", 52, {self.base: trials(5.0, 1000),
                                          self.lean: trials(4.0 if d < 3 else 6.0, 1000)}) for d in range(1, 5)]
        self.assertEqual(ro.choose(rows, 52)["2-4 attackers"]["pick"], self.base)

    def test_more_threat_at_tied_survival_wins(self):
        rows = [row(f"2026-12-0{d}", 52, {self.base: trials(5.0, 1000, spread=0.0),
                                          self.lean: trials(5.0, 1100, spread=0.0)}) for d in range(1, 5)]
        self.assertEqual(ro.choose(rows, 52)["2-4 attackers"]["pick"], self.lean)

    def full_rows(self):
        def played(survival, threat):
            return [dict(t, taken=500 + k, deaths=0) for k, t in enumerate(trials(survival, threat))]
        return [row(f"2026-12-0{d}T20:00", 52, {self.base: played(5.0, 1000), self.lean: played(4.0, 900)})
                for d in range(1, 5)]

    def test_picks_file_names_base_and_pick_orders(self):
        got = ro.picks(self.full_rows(), 52)["2-4 attackers"]
        self.assertEqual(got, dict(base=[list(ORDER), False], pick=[list(ORDER[:-1]), False], runs=4, pulls=12))

    def test_report_lists_each_run_and_the_candidate_against_the_installed_order(self):
        text = ro.report(self.full_rows(), 52)
        self.assertIn("4 runs, 12 pulls, 6 trials each", text)
        self.assertIn("| Test 2026-12-01T20:00 | 52 | 3 | 0 | 1.00 |", text)
        self.assertIn("## 2-4 attackers: 12 pulls in 4 runs", text)
        self.assertIn(f"Pick: {' > '.join(ORDER[:-1])}.", text)
        line = next(x for x in text.splitlines() if x.startswith(f"| {' > '.join(ORDER[:-1])} |"))
        self.assertIn("| -19.98% ± 0.00 | -9.98% ± 0.00 | +0.00% ± 0.00 | +0.00 |", line)
        self.assertTrue(line.endswith("| yes |"))

    def test_auto_writes_the_picks_and_skips_an_unchanged_key(self):
        from types import SimpleNamespace
        template = SimpleNamespace(base=SimpleNamespace(char={"LEVEL": 52}, spells={ps.JUDGE: None}))
        sessions = {"2026-12-01": dict(rows=[dict(level=52)])}
        with tempfile.TemporaryDirectory() as tmp:
            work, log = Path(tmp), Path(tmp) / "WoWCombatLog-120126_200000.txt"
            log.write_text("", encoding="utf-8")
            (work / "dungeon-history.json").write_text("{}", encoding="utf-8")
            played = []
            with patch("pipeline.fpl_common.load_constants", return_value={}), \
                    patch("pipeline.fpl_sv.load_sv", return_value={}), \
                    patch("pipeline.run_predictions.template", return_value=(template, work / "t.json")), \
                    patch("pipeline.run_predictions.log_for", return_value=log), \
                    patch.object(ro.rx, "history", return_value=sessions), \
                    patch.object(ro, "installed", return_value={"2-4 attackers": {"threat": (ORDER, False)}}), \
                    patch.object(ro, "code_files", return_value=[]), \
                    patch.object(ro, "play_logs", side_effect=lambda *a, **k: played.append(a) or self.full_rows()):
                self.assertIn("No previous rotation", ro.auto(work, sv=work / "sv.lua"))
                prior = work / "previous-rotation.lua"
                prior.write_text("prior")
                first = ro.auto(work, runs=6, workers=1, sv=work / "sv.lua")
                self.assertEqual(played[0][4], prior)
                second = ro.auto(work, runs=6, workers=1, sv=work / "sv.lua")
            self.assertEqual(first, "Whole-run orders: 4 runs; new picks for 2-4 attackers.")
            self.assertEqual(second, "Whole-run orders unchanged.")
            self.assertEqual(len(played), 1)
            saved = json.loads((work / ro.wr.RUN_ORDERS).read_text(encoding="utf-8"))
            self.assertEqual((saved["level"], saved["runs"], saved["logs"]), (52, 4, [log.name]))
            self.assertIn("## 2-4 attackers", (work / "run-orders.md").read_text(encoding="utf-8"))

    def test_auto_without_near_runs(self):
        from types import SimpleNamespace
        template = SimpleNamespace(base=SimpleNamespace(char={"LEVEL": 52}, spells={}))
        with tempfile.TemporaryDirectory() as tmp, \
                patch("pipeline.fpl_common.load_constants", return_value={}), \
                patch("pipeline.fpl_sv.load_sv", return_value={}), \
                patch("pipeline.run_predictions.template", return_value=(template, None)), \
                patch.object(ro.rx, "history", return_value={"old": dict(rows=[dict(level=20)])}):
            self.assertEqual(ro.auto(Path(tmp), sv=Path(tmp) / "sv.lua"), "No near dungeon run in the history.")

    def test_the_code_of_two_folders_with_other_file_times_has_one_digest(self):
        """A new clone of the code has files with new times."""
        found = []
        for n in range(2):
            with tempfile.TemporaryDirectory() as tmp:
                for name in ("pipeline/requirements.txt", "model/a.txt", "config/b.txt", "pipeline/c.py"):
                    path = Path(tmp, name)
                    path.parent.mkdir(exist_ok=True)
                    path.write_text(name, encoding="utf-8")
                    os.utime(path, (n, n))
                with patch.object(ro, "ROOT", Path(tmp)):
                    files = ro.code_files()
                    self.assertEqual(len(files), 4)
                    found.append(ro.digest(files, {}))
        self.assertEqual(*found)

    def test_digest_changes_with_a_log_size_and_the_extra_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            log, data = Path(tmp) / "WoWCombatLog.txt", Path(tmp) / "history.json"
            log.write_text("a", encoding="utf-8")
            data.write_text("{}", encoding="utf-8")
            first = ro.digest([log, data], dict(runs=4))
            self.assertEqual(first, ro.digest([log, data], dict(runs=4)))
            self.assertNotEqual(first, ro.digest([log, data], dict(runs=5)))
            log.write_text("ab", encoding="utf-8")
            self.assertNotEqual(first, ro.digest([log, data], dict(runs=4)))

    def test_older_runs_count_less(self):
        w = ro.weights([dict(level=52), dict(level=44)], 52)
        self.assertAlmostEqual(w[0], 1.0)
        self.assertLess(w[1], 0.5)


class Held(unittest.TestCase):
    def picks_file(self, tmp, base, pick):
        path = Path(tmp) / "RotationData.lua"
        path.with_name(ro.wr.RUN_ORDERS).write_text(json.dumps(dict(bands={"2-4 attackers": dict(
            base=[list(base[0]), base[1]], pick=[list(pick[0]), pick[1]])})), encoding="utf-8")
        return path

    def test_a_pick_holds_only_while_its_base_is_installed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.picks_file(tmp, (ORDER, True), (ORDER[:-1], False))
            self.assertEqual(ro.wr.whole_run_picks(path, {"2-4 attackers": (ORDER, True)}),
                             {"2-4 attackers": (ORDER[:-1], False)})
            self.assertEqual(ro.wr.whole_run_picks(path, {"2-4 attackers": (ORDER[:-1], False)}), {})
            self.assertEqual(ro.wr.whole_run_picks(Path(tmp) / "none" / "RotationData.lua", {}), {})

    def test_held_start_drops_the_utility_spells(self):
        spells = {n: None for n in ORDER}
        start = dict(priority=list(ORDER), reserve=True)
        got = le.held_start(start, ((ps.JUSTICE,) + ORDER[:-1], False), spells)
        self.assertEqual((got["priority"], got["reserve"], got["held"]), (list(ORDER[:-1]), False, True))
        self.assertIs(le.held_start(start, ((ps.JUDGE, ps.STRIKE), False), spells), start)   # no Holy Shield

    def test_the_threat_order_keeps_the_profile_reserve(self):
        text = ('FPLRotationData = {["profiles"]={{["label"]="2-4 attackers",["reserve_shield"]=true,'
                '["priority"]={"Judgement","Consecration"}}},["plans"]={["2-4 attackers"]={}}}')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "RotationData.lua"
            path.write_text(text, encoding="utf-8")
            orders = replay_experiment.load_orders(path)
        self.assertEqual(orders["2-4 attackers"]["threat"], (("Judgement", "Consecration"), True))

    def test_the_review_of_a_dungeon_beside_one_priest_uses_the_order_the_panel_showed(self):
        plan = '{["priority"]={"Judgement","Holy Strike"}}'
        text = ('FPLRotationData = {["profiles"]={{["label"]="2-4 attackers",["priority"]={"Judgement","Holy Strike"}},'
                '{["label"]="1 attacker",["priority"]={"Judgement"}}},["plans"]={["1 attacker"]={},["2-4 attackers"]='
                '{["sustain"]=' + plan + '}}}')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "RotationData.lua"
            path.write_text(text, encoding="utf-8")
            shown = {}
            for partner in ("PRIEST", "ROGUE", None):
                sessions = {"s": dict(rows=[dict(zone="Blackrock Depths", partner=partner)] * 2)}
                shown[partner] = replay_experiment.orders_shown(path, dict(session="s", zone="Blackrock Depths"), sessions)
            installed = replay_experiment.load_orders(path)
        self.assertEqual(shown["ROGUE"], installed)
        self.assertEqual(shown[None], installed)
        self.assertEqual({goal: order for goal, (order, _) in shown["PRIEST"]["2-4 attackers"].items()},
                         dict.fromkeys(("threat", "sustain"), ("Judgement", "Holy Strike", "Consecration")))
        self.assertEqual(shown["PRIEST"]["1 attacker"], installed["1 attacker"])

    def test_a_held_order_is_kept_against_better_single_pulls(self):
        order = (ps.JUDGE, ps.SWIFT, ps.SHIELD, ps.FURY, ps.STRIKE)
        cases = [(1., (setup(), None, None))]

        def measured(cases, key, price, runs, seed):
            order, reserve = key
            return dict(priority=order, reserve=reserve, taken=100, seconds=10, spend=0, threat=100,
                        value=100 if ps.GROUND in order else 80, dps=10)

        with patch.object(le, "measure", measured):
            free = le.compare(cases, dict(priority=order, reserve=False), 0, lambda a, b: [measured(cases, k, 0, 1, 0)
                                                                                         for k in (a, b)])
            held = le.compare(cases, dict(priority=order, reserve=False, held=True), 0, None)
        self.assertIn(ps.GROUND, free["choice"]["priority"])
        self.assertEqual(held["choice"]["priority"], order)
        self.assertEqual((held["faults"], held["held"]), ([], True))


class Near(unittest.TestCase):
    def test_low_and_over_levelled_runs_are_left_out(self):
        def run(level, mob_level):
            pull = run_pull(0.0)
            pull.setup = replace(pull.setup, char=dict(pull.setup.char, LEVEL=level))
            pull.encounter = replace(pull.encounter, mobs=tuple(replace(m, level=mob_level)
                                                                for m in pull.encounter.mobs))
            return [pull]
        self.assertTrue(ro.near(run(50, 49), 52))
        self.assertFalse(ro.near(run(38, 37), 52))
        self.assertFalse(ro.near(run(50, 30), 52))


if __name__ == "__main__":
    unittest.main()
