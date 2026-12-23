"""The run planner's loading, study and report (tools/run_planner.py, tools/planner_report.py): the seconds you stood
still between pulls, which runs are replayed, a study of made-up runs from its tables to its text, and a run of the
whole planner on the replay fixture's pulls in a child process."""
import contextlib
import io
import json
import math
import os
import statistics
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import checkout_paths  # noqa: F401
import test_mana_plans as tmp
import test_planner_arms as tpa
import test_pull_sim as tps

from pipeline import mana_strategies as ms
from pipeline import recovery
from pipeline import run_trials as rt
from tools import mana_plans as mp
from tools import mana_value as mv
from tools import planner_arms as pa
from tools import planner_report as report
from tools import run_planner as rpl

HERE = os.path.dirname(os.path.abspath(__file__))


def gap(places, casts=(), end=100.0, start=130.0, hostile=()):
    """A recovery.Gap from [(seconds, x, y)] of your positions and [seconds] of your casts."""
    you = [recovery.Reading(t, None, None, None, None, x, y) for t, x, y in places]
    return recovery.Gap(log="x", zone="z", instance=True, end=end, start=start, pull_before=5.0, you=you,
                        casts=[(t, "Seal of Fury", 126) for t in casts], hostile=list(hostile))


class Standing(unittest.TestCase):
    def seconds(self, *gaps, since=100.0, until=130.0):
        return rpl.standing(gaps, since, until)

    def test_the_time_between_two_readings_at_one_place_counts(self):
        self.assertEqual(self.seconds(gap([(102, 1, 1), (112, 1.2, 1), (125, 9, 9)])), 10)
        self.assertEqual(self.seconds(gap([(102, 1, 1), (112, 1, 1.6)])), 0)

    def test_readings_at_one_place_join(self):
        self.assertEqual(self.seconds(gap([(102, 1, 1), (105, 1, 1), (108, 1, 1), (111, 5, 5)])), 6)

    def test_a_cast_splits_a_stop_and_short_stops_do_not_count(self):
        places = [(102, 1, 1), (114, 1, 1)]
        self.assertEqual(self.seconds(gap(places)), 12)
        self.assertEqual(self.seconds(gap(places, casts=[106])), 8)
        self.assertEqual(self.seconds(gap(places, casts=[106, 110])), 0)
        # The cast is the second reading: what follows it is a stop of its own.
        self.assertEqual(self.seconds(gap([(102, 1, 1), (106, 1, 1), (110, 1, 1)], casts=[106])), 0)

    def test_only_the_time_between_the_pulls_counts(self):
        """The readings reach 5 s into both pulls, where standing still is fighting."""
        self.assertEqual(self.seconds(gap([(95, 1, 1), (135, 1, 1)])), 30)
        self.assertEqual(self.seconds(gap([(95, 1, 1), (99, 1, 1), (131, 5, 5)])), 0)

    def test_what_cannot_be_read_says_so(self):
        self.assertIsNone(self.seconds())
        self.assertIsNone(self.seconds(gap([(110, 1, 1)])))
        self.assertIsNone(self.seconds(gap([(110, None, None), (120, None, None)])))
        self.assertIsNone(self.seconds(gap([(102, 1, 1), (112, 1, 1)], hostile=[(105, 6)])))
        self.assertIsNone(self.seconds(gap([(202, 1, 1), (212, 1, 1)], end=200.0, start=230.0)))


class Chosen(unittest.TestCase):
    def sessions(self):
        def rows(zone, end):
            return [dict(zone=zone, t1=end - 60 * k) for k in range(12)]
        return {"b": dict(rows=rows("Maraudon", 5000.0)), "a": dict(rows=rows("Zul'Farrak", 9000.0)),
                "c": dict(rows=rows("Maraudon", 1000.0)), "short": dict(rows=rows("Maraudon", 7000.0)[:3])}

    def test_finished_runs_come_oldest_first(self):
        self.assertEqual([r["session"] for r in rpl.chosen_runs(self.sessions())], ["c", "b", "a"])
        self.assertEqual([r["session"] for r in rpl.chosen_runs(self.sessions(), {"Maraudon"})], ["c", "b"])
        self.assertEqual([r["session"] for r in rpl.chosen_runs(self.sessions(), last=2)], ["b", "a"])
        self.assertEqual(rpl.chosen_runs({}), [])

    def test_the_installed_price_is_read_from_the_builds_report(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(rpl.installed_price(folder))
            path = Path(folder) / "rotation-comparison.md"
            path.write_text("Unspent mana is valued at 1.91 threat per mana: that share.", encoding="utf-8")
            self.assertEqual(rpl.installed_price(folder), 1.91)
            path.write_text("nothing", encoding="utf-8")
            self.assertIsNone(rpl.installed_price(folder))


class Inputs(unittest.TestCase):
    """The save a study reads. An export's snapshot is whole only in the save that was copied with it."""

    def read(self, folder, save=None):
        """The path of the save that run_planner._inputs loads."""
        (folder / "dungeon-history.json").write_text('{"sessions": {}}', encoding="utf-8")
        paths = []
        with mock.patch.object(rpl.fpl_sv, "load_sv", paths.append), \
                mock.patch.object(rpl.rp, "template", lambda *args: (None, None)), \
                mock.patch.object(rpl.rt, "installed", lambda path: {}), \
                mock.patch.object(rpl.lua_data, "read_table", lambda *args: {}), \
                mock.patch.object(rpl.fpl_common, "load_constants",
                                  lambda: dict(paths=dict(saved_variables=str(folder / "game" / "Save.lua")))):
            rpl._inputs.__wrapped__(str(folder), save)
        return Path(paths[0])

    def test_the_copy_in_the_work_folder_comes_before_the_games_own(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            self.assertEqual(self.read(folder), folder / "game" / "Save.lua")
            copy = folder / "save-copy" / "Save.lua"
            copy.parent.mkdir()
            copy.write_text("", encoding="utf-8")
            self.assertEqual(self.read(folder), copy)
            self.assertEqual(self.read(folder, str(folder / "named.lua")), folder / "named.lua")


def study(loads, trials=2, dice=2, level=50):
    """run_planner.study of made-up runs: {position: Run or the reason it can't be replayed}, in this process. level:
    the newest snapshot's."""
    rows = [dict(zone="Maraudon", session=f"2026-12-{10 + k}T19:40:00", pulls=9 - k, end=k) for k in range(len(loads))]
    base = SimpleNamespace(char=dict(LEVEL=level), snap=dict(id=321, date="2026-12-22 04:58:58"))
    inputs = None, SimpleNamespace(base=base), tmp.orders(), {}, {}

    def load(found, work, save, trials):
        return loads[found["end"]]
    with tempfile.TemporaryDirectory() as folder, mock.patch.object(rpl, "load", load), \
            mock.patch.object(rpl, "_inputs", lambda work, save: inputs), \
            mock.patch.dict(os.environ, FPL_SIM_WORKERS="1"), contextlib.redirect_stderr(io.StringIO()):
        return rpl.study(rows, folder, None, trials, dice, folder)


class Study(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        near = tps.m.FIGHT["MOB_LVL"]       # a run far above its enemies teaches nothing (run_trials.near)
        first = tpa.run([tpa.MANY, tpa.FEW, tpa.MANY], day="2026-12-10", still=[None, 6.0, None], level=near)
        last = tpa.run([tpa.MANY, [0, 0, 0]], day="2026-12-12", still=[None, 0.0], level=near)
        cls.runs = first, "no combat log", last
        cls.found = study(cls.runs, level=near + 1)

    def test_each_run_learns_from_the_ones_before_it(self):
        self.assertEqual([(r["session"], r["pulls"], r["prior"]) for r in self.found["runs"]],
                         [("2026-12-10", 3, 0), ("2026-12-12", 2, 1)])
        self.assertEqual(self.found["left_out"],
                         [dict(zone="Maraudon", session="2026-12-11", reason="no combat log")])
        self.assertEqual(self.found["runs"][0]["still"], [6.0, None])
        # The value of mana with one run left out is that of the other run alone.
        kinds = [set(r["worth"]) for r in self.found["runs"]]
        self.assertEqual(kinds, [{mv.KINDS[1], mv.KINDS[2]}, {mv.KINDS[0], mv.KINDS[2]}])

    def test_now_is_the_snapshots_level(self):
        """You can have gained levels since the last run, and the runs further below you say less."""
        near = tps.m.FIGHT["MOB_LVL"]
        self.assertEqual(self.found["now"], dict(snapshot=321, date="2026-12-22 04:58:58", level=near + 1))
        text = report.report(self.found)
        self.assertIn("snapshot #321 of 2026-12-22 04:58:58", text)
        self.assertIn(f"a run that starts now at level {near + 1}", text)
        far = study(self.runs, level=near + rt.MAX_LEVELS_BELOW + 1)
        self.assertEqual((far["worth"], [r["worth"] for r in far["runs"]]), ({}, [{}, {}]))
        self.assertEqual(far["next_run"][pa.LEARNED]["plans"], {})
        self.assertIn("No run near level", report.report(far))
        # What the recorded runs learned from each other stays.
        self.assertEqual([r["played"] for r in far["runs"]], [r["played"] for r in self.found["runs"]])

    def test_the_data_file_prints_the_same_report(self):
        text = report.report(self.found)
        again = json.loads(json.dumps(self.found))
        self.assertEqual(report.report(again), text)
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            source, out, copy = (Path(folder) / name for name in ("in.json", "out.md", "copy.json"))
            source.write_text(json.dumps(self.found), encoding="utf-8")
            rpl.main(["--from", str(source), "--out", str(out), "--json", str(copy)])
            self.assertEqual(out.read_text(encoding="utf-8"), text)
            self.assertEqual(json.loads(copy.read_text(encoding="utf-8")), again)

    def test_a_missing_output_folder_is_made_before_the_replay(self):
        """A run over the whole history takes most of an hour, so it must not fail when it writes."""
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            out, data = Path(folder) / "new" / "out.md", Path(folder) / "other" / "deep" / "out.json"
            (Path(folder) / "dungeon-history.json").write_text('{"sessions": {}}', encoding="utf-8")

            def replay(*args):
                self.assertTrue(out.parent.is_dir() and data.parent.is_dir())
                return self.found
            with mock.patch.object(rpl, "study", replay):
                rpl.main(["--work", folder, "--out", str(out), "--json", str(data)])
            self.assertEqual(out.read_text(encoding="utf-8"), report.report(self.found))
            self.assertTrue(data.is_file())

    def test_the_report_names_every_arm_and_the_runs_left_out(self):
        text = report.report(self.found)
        for arm in self.found["runs"][0]["played"]:
            self.assertIn(f"| {arm} |" if arm != ms.BASE else f"| {arm} (its totals) |", text)
        self.assertIn("- Maraudon 2026-12-11: no combat log", text)
        self.assertIn("6 of the 60 seconds between pulls, in 1 of 3 gaps", text)
        text.encode("cp1252")       # what a Windows console prints

    def test_survival_is_unknown_without_a_healer(self):
        """The made-up runs have none, so no sentence and no cell may read as no change."""
        text = report.report(self.found)
        self.assertIn("(survival unknown without a modeled healer)", text)
        self.assertNotIn("pools and", text)
        self.assertIn("| advice (its totals) | - |", text)

    def test_no_run_gives_a_plain_answer(self):
        for loads in ([], ["no combat log"]):
            text = report.report(study(loads))
            self.assertIn("No finished run could be replayed.", text)
        self.assertIn("no combat log", text)

    def test_one_trial_has_no_error(self):
        one = study([tpa.run([tpa.MANY, tpa.FEW])], trials=1, dice=1)
        for r in one["runs"]:
            r["played"] = {arm: trials[:1] for arm, trials in r["played"].items()}
            for totals in r["played"].values():
                totals[0].update(survival=1.0)
        text = report.report(one)
        self.assertIn("(one trial has no error)", text)
        self.assertNotRegex(text, r"\b(inf|nan|None)\b")

    def test_a_count_under_one_is_refused(self):
        for flag in ("--last", "--trials", "--dice"):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                rpl.main([flag, "0"])


def trials(cost, threat=100.0, wait=0.0, **kw):
    """Per-trial totals of an arm with the given survival costs."""
    return [dict(dict(survival=c, lowest=0.5, taken=1.0, threat=threat, dealt=50.0, time=10.0 + wait, wait=wait, low=1,
                      empty=0, deaths=0, waits=1 if wait else 0), **kw) for c in cost]


class Numbers(unittest.TestCase):
    def test_a_difference_is_judged_by_the_recorded_pull_rule(self):
        base = trials([1.0, 1.1, 0.9])
        for cost, threat, verdict in (([0.8, 0.9, 0.7], 50.0, "safer"), ([1.2, 1.3, 1.1], 200.0, "less safe"),
                                      ([1.1, 1.0, 0.9], 120.0, "as safe, more threat"),
                                      ([1.1, 1.0, 0.9], 80.0, "as safe, less threat"),
                                      ([1.1, 1.0, 0.9], 100.0, "no difference beyond the error")):
            found = report.Against([{ms.BASE: base, "arm": trials(cost, threat)}], ms.BASE)
            self.assertEqual(found.verdict("arm"), verdict)
            self.assertEqual(found.verdict("arm", between=True), "one run has no error")

    def test_a_gain_from_one_run_does_not_hold_between_runs(self):
        """Every trial agrees, but one of three runs makes the whole gain."""
        arms = [{ms.BASE: trials([1.0, 1.0]), "arm": trials([1.0 - gain] * 2)} for gain in (0.0, 0.0, 0.9)]
        found = report.Against(arms, ms.BASE)
        self.assertEqual((found.verdict("arm"), found.verdict("arm", between=True)),
                         ("safer", "no difference beyond the error"))

    def test_the_two_errors_are_the_trials_and_the_runs(self):
        arms = [{ms.BASE: trials([1.0, 1.0]), "arm": trials([1.0 + d, 1.2 + d])} for d in (0.0, 0.3, 0.9)]
        found = report.Against(arms, ms.BASE)
        mean, error = found.change("arm", "survival")
        self.assertAlmostEqual(mean, 0.1 + 0.4 + 1.0)
        self.assertAlmostEqual(error, math.sqrt(3) * 2 * statistics.stdev([0.0, 0.2]) / math.sqrt(2))
        self.assertAlmostEqual(found.between("arm", "survival"), 2 * math.sqrt(3) * statistics.stdev([0.1, 0.4, 1.0]))
        self.assertIsNone(report.Against(arms[:1], ms.BASE).between("arm", "survival"))

    def test_equal_waiting_mixes_the_lines_on_either_side(self):
        runs = [dict(played={"none": trials([3.0, 3.2], wait=0.0), "some": trials([2.0, 2.4], wait=10.0),
                             "full": trials([1.0, 1.0], wait=40.0), "arm": trials([1.5, 1.5], wait=wait)})
                for wait in (16.0, 16.0)]
        found, reached = report.same_wait(runs, "arm", ("none", "some", "full"))
        # 16 s is a fifth of the way from 10 to 40, so the lines give 1.8 and 2.12.
        self.assertAlmostEqual(found.base["survival"], 2 * (1.8 + 2.12) / 2)
        self.assertAlmostEqual(found.base["wait"], 32.0)
        self.assertAlmostEqual(found.change("arm", "wait")[0], 0.0)
        self.assertTrue(reached)
        runs[0]["played"]["arm"] = trials([1.5, 1.5], wait=100.0)
        found, reached = report.same_wait(runs, "arm", ("none", "some", "full"))
        self.assertEqual((found.base["survival"], reached), (2.0, False))
        still = [dict(played={"none": trials([3.0, 3.2]), "some": trials([2.0, 2.4], wait=10.0),
                              "arm": trials([2.9, 3.1])})]
        self.assertAlmostEqual(report.same_wait(still, "arm", ("some", "none"))[0].change("arm", "survival")[0], -0.1)

    def test_leaving_one_out_gives_the_error_of_a_mean(self):
        values = [1.0, 4.0, 2.0, 7.0]
        left = [statistics.fmean(values[:k] + values[k + 1:]) for k in range(4)]
        self.assertAlmostEqual(report.left_out(left), 2 * statistics.stdev(values) / 2)
        self.assertIsNone(report.left_out([1.0]))

    def test_plans_read_from_low_to_high_mana(self):
        plans = [mp.HOLD, mp.HOLD, *[mp.BY_COUNT] * (len(mv.LEVELS) - 3), mp.RANKS]
        self.assertEqual(report.spans(plans), f"{mp.HOLD} up to 15%; {mp.BY_COUNT} above 15%; {mp.RANKS} above 90%")
        self.assertEqual(report.spans([mp.HOLD] * len(mv.LEVELS)), mp.HOLD)


class Fixture(unittest.TestCase):
    def test_the_planner_runs_on_recorded_pulls(self):
        """The anonymised Maraudon pulls of 14 December, with few dice."""
        with tempfile.TemporaryDirectory() as folder:
            out = os.path.join(folder, "out.json")
            env = dict(os.environ, TZ="EST5EDT", PYTHONHASHSEED="0", FPL_SIM_WORKERS="1")
            done = subprocess.run([sys.executable, os.path.join(HERE, "planner_fixture.py"), out], env=env,
                                  capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr[-3000:])
            found = json.loads(Path(out).read_text(encoding="utf-8"))
        self.assertTrue(found["installed"], "one plan and no drinking must be the installed advice")
        self.assertTrue(found["yours"], "your casts must be the earlier study's")
        self.assertTrue(found["first"], "a run without earlier runs must play the advice by enemies now")
        self.assertTrue(found["future"], "a later run must not change what an earlier one plays")
        self.assertEqual(found["pulls"], 8)
        self.assertIn("## Drinking", found["report"])


if __name__ == "__main__":
    unittest.main()
