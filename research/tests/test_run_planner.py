"""The run planner's loading, study and report (research/run_planner.py, research/planner_report.py): the seconds you stood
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
import test_recovery as trc

from model import pull_rules
from pipeline import combatlog_lines as cl
from pipeline import mana_strategies as ms
from pipeline import recovery
from pipeline import run_trials as rt
from research import mana_plans as mp
from research import mana_value as mv
from research import planner_arms as pa
from research import planner_report as report
from research import run_planner as rpl

HERE = os.path.dirname(os.path.abspath(__file__))


def gap(places, casts=(), end=100.0, start=130.0, gains=()):
    """A recovery.Gap from your readings [(seconds, x, y, mana, cost of the cast read)], the last two optional, the
    seconds of your casts and your logged gains [(seconds, mana)]."""
    you = [recovery.Reading(t, mana, 2975, None, None, x, y, cost)
           for t, x, y, mana, cost in ((*p, *(None, 0)[len(p) - 3:]) for p in places)]
    return recovery.Gap(log="x", zone="z", instance=True, end=end, start=start, pull_before=5.0, you=you,
                        casts=[(t, "Seal of Fury", 126) for t in casts], gain_times=list(gains))


class Standing(unittest.TestCase):
    def seconds(self, *gaps, fights=(), since=100.0, until=130.0):
        found = rpl.standing(gaps, fights, since, until, (0.0, 0.0), 100.0)
        return found and found[0]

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
        self.assertIsNone(self.seconds(gap([(202, 1, 1), (212, 1, 1)], end=200.0, start=230.0)))

    def test_no_second_of_a_fight_the_replay_left_out_counts(self):
        """The recorded pull between two replayed ones ends one gap and starts the next, and the readings of both
        reach 5 s into it. Only the 6 s after it are free."""
        before = gap([(118, 1, 1), (121, 1, 1), (123, 1, 1)], start=120.0)
        after = gap([(121, 1, 1), (123, 1, 1), (126, 1, 1), (130, 1, 1)], end=124.0, start=160.0)
        self.assertEqual(self.seconds(before, after, fights=[(120.0, 124.0)], until=160.0), 6)
        self.assertEqual(self.seconds(before, after, until=160.0), 6)

    def test_no_second_in_which_the_group_fights_counts(self):
        places = [(102, 1, 1), (130, 1, 1)]
        self.assertEqual(self.seconds(gap(places), fights=[(110.0, 113.0)]), 8 + 17)
        self.assertEqual(self.seconds(gap(places), fights=[(106.0, 113.0), (117.0, 117.0)]), 13)
        # The others can still be fighting when your part of the pull is over, and start the next one before you.
        self.assertEqual(self.seconds(gap(places), fights=[(90.0, 107.0), (121.0, 140.0)]), 14)
        self.assertEqual(self.seconds(gap(places), fights=[(90.0, 140.0)]), 0)
        self.assertEqual(self.seconds(gap(places, casts=[111]), fights=[(110.0, 113.0)]), 8 + 17)


class Fights(unittest.TestCase):
    """When anyone in your group exchanges hits with an enemy, from a combat log."""

    def read(self, *lines, since=0.0, until=60.0):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "WoWCombatLog-121326_210000.txt"
            path.write_text("".join([trc.line(0, trc.ZONE), *lines]), encoding="utf-8")
            zero = cl.parse_time("12/13/2026 21:00:00.000-5").timestamp()
            return [(round(a - zero, 3), round(b - zero, 3)) for a, b in rpl.fights(path, zero + since, zero + until)]

    def hit(self, sec, src=trc.PRIEST, flags="0x512", dst=trc.MOB, to="0xa48", event="SPELL_DAMAGE"):
        tail = "nil,0,nil" if event == "SPELL_MISSED" else "50,60,-1,1,0,0,0,nil,nil,nil"
        adv = "" if event == "SPELL_MISSED" else f"{trc.adv(src, 900)},"
        return trc.line(sec, f'{event},{src},"P",{flags},0x0,{dst},"Mob",{to},0x0,589,"Smite",0x2,{adv}{tail}')

    def test_hits_of_the_group_join_into_fights(self):
        self.assertEqual(self.read(self.hit(10), self.hit(12), trc.swing(16.5, 900), self.hit(30)),
                         [(10.0, 16.5), (30.0, 30.0)])

    def test_a_miss_on_a_member_and_a_pets_hit_count(self):
        self.assertEqual(self.read(self.hit(10, trc.MOB, "0xa48", trc.PRIEST, "0x512", "SPELL_MISSED")),
                         [(10.0, 10.0)])
        self.assertEqual(self.read(self.hit(10, "Pet-0-1-1-1-1-01", "0x1112")), [(10.0, 10.0)])

    def test_heals_other_players_and_other_times_do_not(self):
        lines = trc.heal(10, 900), self.hit(12, "Player-1-0000000C", "0x518"), self.hit(20), self.hit(50)
        self.assertEqual(self.read(*lines, since=30.0, until=40.0), [])
        self.assertEqual(self.read(*lines, until=40.0), [(20.0, 20.0)])


class Drinks(unittest.TestCase):
    """A drink the log shows, by mana that rises faster than regeneration, is in the recorded opening already."""

    def found(self, *places, since=100.0, until=130.0, **kw):
        """(seconds left, seconds a drink used) with 10 mana a second of regeneration and a drink of 100."""
        found = rpl.standing([gap(places, **kw)], [], since, until, (0.0, 10.0), 100.0)
        return tuple(round(x, 9) for x in found)

    def test_a_drink_takes_its_seconds_from_the_stop(self):
        """1,200 mana in 20 s, 200 of them regeneration: ten seconds of the best drink."""
        self.assertEqual(self.found((102, 1, 1, 100), (122, 1, 1, 1300)), (10.0, 10.0))

    def test_every_stop_is_read_alone(self):
        self.assertEqual(self.found((102, 1, 1, 100), (110, 1, 1, 980), (111, 9, 9, 990), (119, 9, 9, 1070)),
                         (8.0, 8.0))

    def test_regeneration_and_logged_gains_are_no_drink(self):
        self.assertEqual(self.found((102, 1, 1, 100), (122, 1, 1, 300)), (20.0, 0.0))
        self.assertEqual(self.found((102, 1, 1, 100), (122, 1, 1, 1300), gains=[(105, 500), (110, 500)]), (20.0, 0.0))

    def test_only_a_rise_that_drinking_alone_reaches_is_one(self):
        line = 100 + 200 + 20 * recovery.DRINK_EXCESS
        self.assertEqual(self.found((102, 1, 1, 100), (122, 1, 1, line)), (20.0, 0.0))
        used = (line + 10 - 300) / 100
        self.assertEqual(self.found((102, 1, 1, 100), (122, 1, 1, line + 10)), (round(20 - used, 9), round(used, 9)))

    def test_what_your_casts_cost_counts_as_mana_you_had(self):
        """The reading of a cast is taken after its cost."""
        self.assertEqual(self.found((102, 1, 1, 100), (122, 1, 1, 1174, 126), casts=[122]), (10.0, 10.0))
        # Read 1 s after the cast, inside the five-second rule.
        self.assertEqual(self.found((102, 1, 1, 100), (123, 1, 1, 1174), casts=[122]), (10.0, 10.0))

    def test_no_stop_gives_more_than_its_seconds(self):
        """A level gained fills the bar at once."""
        self.assertEqual(self.found((102, 1, 1, 100), (110, 1, 1, 1900)), (0.0, 8.0))

    def test_a_stop_read_from_inside_both_pulls(self):
        self.assertEqual(self.found((98, 1, 1, 100), (131, 1, 1, 100 + 330 + 1650)), (13.5, 16.5))

    def test_a_stop_without_two_readings_of_mana_counts_whole(self):
        self.assertEqual(self.found((102, 1, 1, 100), (122, 1, 1)), (20.0, 0.0))


class Load(unittest.TestCase):
    """One recorded run from its replayed pulls and its log, both made up."""

    def load(self, run, readings, fights=(), beyond=0.0):
        """readings: seconds after the first pull's end, x, y and mana. beyond: seconds by which the log's own gap
        reaches into the pulls on either side."""
        end, start = run.links[0].at + run.links[0].seconds, run.links[1].at
        found = gap([(end + t, *rest) for t, *rest in readings], end=end - beyond, start=start + beyond)
        fought = [(end + a, end + b) for a, b in fights]
        inputs = dict(character=dict(guid="me")), None, {}, {}, {}
        with mock.patch.object(rpl, "_inputs", lambda work, save: inputs), \
                mock.patch.object(rpl.rp, "log_for", lambda consts, session: "log"), \
                mock.patch.object(rpl.pd, "collect_cases", lambda *args: [(c, None) for c in run.cases]), \
                mock.patch.object(rpl.cr, "own_mana", lambda log, guid: []), \
                mock.patch.object(rpl.rm, "links", lambda cases, changes: run.links), \
                mock.patch.object(rpl.pd, "run_reaction", lambda cases: 0.4), \
                mock.patch.object(rpl, "fights", lambda log, since, until: fought), \
                mock.patch.object(rpl.recovery, "scan", lambda log, guid: [found]):
            return rpl.load(dict(session=run.day, zone="Maraudon"), "work", None, 2)

    def test_only_the_seconds_left_beside_a_logged_drink_are_free(self):
        made = tpa.run([tpa.MANY, tpa.FEW], gap=20, top=3000.0)
        setup = made.links[1].setup
        every, spirit = pull_rules.regen(setup)
        # 16 s at one place after the five-second rule, 8 of them drinking.
        rise = 16 * (every + spirit) + 8 * pa.drink_rate(setup)
        run = self.load(made, [(2, 1, 1, 100), (18, 1, 1, 100 + rise)])
        self.assertIsNone(run.still[0])
        self.assertAlmostEqual(run.still[1], 8.0)
        self.assertAlmostEqual(run.drunk[1], 8.0)
        chain = tpa.chain_of(run)
        self.assertAlmostEqual(chain.rest(1), 8.0 * chain.rate(1) / 3000.0)
        run = self.load(made, [(2, 1, 1, 100), (18, 1, 1, 100)], fights=[(6, 9)])
        self.assertAlmostEqual(run.still[1], 9.0)
        self.assertEqual(run.drunk, [0.0, 0.0])

    def test_only_the_seconds_between_the_two_pulls_are_free(self):
        made = tpa.run([tpa.MANY, tpa.FEW], gap=20, top=3000.0)
        run = self.load(made, [(-5, 1, 1, 100), (25, 1, 1, 100)], beyond=5.0)
        self.assertAlmostEqual(run.still[1], 20.0)

    def test_every_run_has_dice_of_its_own(self):
        """The runs' errors are added as those of independent samples, so two runs must not meet the same dice."""
        still = [(2, 1, 1, 100), (18, 1, 1, 100)]
        first, again, later = (self.load(tpa.run([tpa.MANY, tpa.MANY], day=day), still)
                               for day in ("2026-12-10", "2026-12-10", "2026-12-12"))
        self.assertEqual([c.seed for c in first.cases], [c.seed for c in again.cases])
        self.assertEqual(len({c.seed for c in first.cases}), 1)
        self.assertNotEqual(tpa.flat(tpa.chain_of(first).play()), tpa.flat(tpa.chain_of(later).play()))
        self.assertEqual(tpa.flat(tpa.chain_of(first).play()), tpa.flat(tpa.chain_of(again).play()))
        # Two runs start at least a second apart, and the dice of both the trials and the tables stay between them.
        self.assertGreaterEqual(abs(later.cases[0].seed - first.cases[0].seed), pa.SEEDS)
        self.assertGreater(pa.SEEDS, pa.TABLE_SEED + 1000 * pa.DICE)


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
        first = tpa.run([tpa.MANY, tpa.FEW, tpa.MANY], day="2026-12-10", still=[None, 6.0, None], level=near,
                        drunk=[0.0, 4.0, 0.0])
        last = tpa.run([tpa.MANY, [0, 0, 0]], day="2026-12-12", still=[None, 0.0], level=near)
        cls.runs = first, "no combat log", last
        cls.found = study(cls.runs, level=near + 1)

    def test_each_run_learns_from_the_ones_before_it(self):
        self.assertEqual([(r["session"], r["pulls"], r["prior"]) for r in self.found["runs"]],
                         [("2026-12-10", 3, 0), ("2026-12-12", 2, 1)])
        self.assertEqual(self.found["left_out"],
                         [dict(zone="Maraudon", session="2026-12-11", reason="no combat log")])
        self.assertEqual([self.found["runs"][0][key] for key in ("still", "drunk")], [[6.0, None], [4.0, 0.0]])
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
            self.assertIn(f"| {arm} |" if arm != mp.PANEL else f"| {arm} (its totals) |", text)
        self.assertIn("- Maraudon 2026-12-11: no combat log", text)
        self.assertIn("for 10 of the 60 seconds between pulls, in 1 of 3 gaps", text)
        self.assertIn("In 1 of those your mana rose as only a drink raises it, for 4 s", text)
        self.assertIn("so the 6 s left are", text)
        text.encode("cp1252")       # what a Windows console prints

    def test_survival_is_unknown_without_a_healer(self):
        """The made-up runs have none, so no sentence and no cell may read as no change."""
        text = report.report(self.found)
        self.assertIn("(survival unknown without a modeled healer)", text)
        self.assertNotIn("%) and threat", text)
        self.assertIn(f"| {mp.PANEL} (its totals) | - |", text)
        self.assertIn("so the build's margins can't be applied", text)

    def test_no_run_gives_a_plain_answer(self):
        for loads in ([], ["no combat log"]):
            text = report.report(study(loads))
            self.assertIn("No finished run could be replayed.", text)
        self.assertIn("no combat log", text)

    def made_up(self, **changes):
        """The study's data with every way of playing equal but for `changes`: {arm: totals to add}."""
        found = json.loads(json.dumps(self.found))
        for r in found["runs"]:
            for arm, totals in r["played"].items():
                for k, t in enumerate(totals):
                    t.update(survival=100.0 + k, cost=100.0 + k, threat=1000.0, dealt=500.0, wait=0.0, low=1.0,
                             healer=60.0 + k, health=30.0, others=6.0, death=4.0, rest=96.0 + k, net=98.0 + k)
                    for key, more in changes.get(arm, {}).items():
                        t[key] += more
        return found

    def short(self, found):
        return report.report(found).split("## In short\n\n")[1].split("\n\n")[0].split("\n")

    def test_the_summary_says_first_what_clears_the_builds_margins(self):
        first = self.short(self.made_up())[0]
        self.assertIn("within two standard errors or 2%, here 4.0 pools, count as tied", first)
        self.assertIn("make nobody wait, none clears the margins", first)
        self.assertIn("With every pull known in advance none does either", first)
        self.assertIn("Of those that make the group wait none does", first)
        # A real saving of 1.5% is no reason to change the game.
        small = self.made_up(**{pa.LEARNED: dict(survival=-1.5)})
        self.assertIn("none clears the margins", self.short(small)[0])
        self.assertIn("(safer; a tie by the build's margins)", self.short(small)[2])
        large = self.made_up(**{pa.KIND: dict(survival=-9.0), pa.drinking(1.0): dict(survival=-9.0, wait=30.0),
                                "hindsight: most threat": dict(threat=90.0)})
        first = self.short(large)[0]
        self.assertIn(f"make nobody wait, 1 clears the margins by which the build changes the installed advice: "
                      f"{pa.KIND}.", first)
        self.assertIn("With every pull known in advance 1 does: hindsight: most threat.", first)
        self.assertIn(f"Of those that make the group wait 1 does: {pa.drinking(1.0)} (30 s a run).", first)

    def test_every_table_compares_with_the_panel(self):
        """The earlier studies' advice is one row among the others."""
        found = self.made_up(**{mp.JOINED: dict(survival=10.0, low=2.0), pa.drinking(pa.EXAMPLE): dict(survival=-2.0),
                                pa.LEARNED: dict(survival=-1.0)})
        text = report.report(found)
        self.assertEqual({line.split(" (its totals)")[0] for line in text.split("\n") if "(its totals)" in line},
                         {f"| {mp.PANEL}"})
        rows = [line for line in text.split("\n") if line.startswith(f"| {pa.drinking(pa.EXAMPLE)} |")]
        self.assertTrue(rows)
        for row in rows:
            self.assertTrue(row.startswith(f"| {pa.drinking(pa.EXAMPLE)} | -4.00 "), row)
        self.assertIn(f"| {mp.JOINED} | +20.00 ", text)
        self.assertIn("opens 6 pulls under 30% of maximum mana, and the panel's advice 2", text)
        self.assertIn("### Learned plans\n\n| Run", text)
        self.assertIn("| 3 | 0 | -1.00 ", text)      # the first run's row: 3 pulls, no earlier run

    def test_the_change_in_survival_cost_is_split_into_its_parts(self):
        found = self.made_up(**{pa.LEARNED: dict(survival=-3.0, others=-2.0, healer=1.0, death=-2.0, rest=-1.0,
                                                 net=-2.25)})
        text = report.report(found)
        row = next(line for line in text.split("## Where the change")[1].split("\n") if line.startswith("| learned plans |"))
        cells = [cell.strip().split(" ")[0] for cell in row.strip("|").split("|")]
        self.assertEqual(cells[1:8], ["-6.00", "-4.50", "+2.00", "+0.00", "-4.00", "-4.00", "-2.00"])
        self.assertIn("a swing at you takes 36% of what one at another player takes", text)
        self.assertIn("+2.00 ± 0.00 pools for the healer's mana, +0.00 ± 0.00 for your lowest health, -4.00 ± 0.00 for "
                      "the melee on other players and -4.00 ± 0.00 for deaths", text)

    def test_the_plans_that_ignore_your_mana_meet_the_learned_ones_that_drink_alike(self):
        found = self.made_up(**{pa.LEARNED: dict(survival=-3.0), pa.KIND: dict(survival=-2.0),
                                pa.learned(0.0): dict(survival=-7.0), pa.way(pa.KIND, 0.0): dict(survival=-5.0)})
        blind = report.report(found).split("### Plans that ignore your mana")[1].split("\n## ")[0]
        self.assertIn(f"| {pa.KIND} | -4.00 ", blind)
        self.assertIn(f"| {pa.way(pa.KIND, 0.0)} | -10.00 ", blind)
        self.assertIn(f"| {pa.KIND} | {pa.LEARNED} | +2.00 ", blind)
        self.assertIn(f"| {pa.way(pa.KIND, 0.0)} | {pa.learned(0.0)} | +4.00 ", blind)

    def test_the_pulls_a_plan_changes_are_those_it_can_change(self):
        found = self.made_up()
        for r in found["runs"]:
            r["chosen"][pa.LEARNED]["pulls"] = {mp.HOLD: 1.5, mp.PANEL: 0.5}
        self.assertIn("change the play in 3 of 5 pulls", report.report(found))

    def test_the_most_a_plan_can_save_is_read_on_the_same_pulls(self):
        """Both numbers count every pull, those without a modeled healer too."""
        safest = "hindsight: least survival cost"
        found = self.made_up(**{safest: dict(survival=-1.0, cost=-3.0)})
        for r in found["runs"]:
            r["seen"][safest] = [-4.0, 50.0]
        ceiling = self.short(found)[1]
        self.assertIn("by -6.00 ± 0.00 of 202.0 pools on the dice of the trials and by -8.00 on those that chose them",
                      ceiling)
        self.assertIn(f"| {safest} | -6.00 ± 0.00 | -8.00 | +0.0 ± 0.0 | +5.0 |", report.report(found))

    def test_one_trial_has_no_error(self):
        one = study([tpa.run([tpa.MANY, tpa.FEW])], trials=1, dice=1)
        for r in one["runs"]:
            r["played"] = {arm: trials[:1] for arm, trials in r["played"].items()}
            for totals in r["played"].values():
                totals[0].update(survival=1.0, healer=0.5, health=0.3, others=0.2, death=0.0, rest=1.0, net=0.93)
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
            found = report.Against([{"base": base, "arm": trials(cost, threat)}], "base")
            self.assertEqual(found.verdict("arm"), verdict)
            self.assertEqual(found.verdict("arm", between=True), "one run has no error")

    def test_the_builds_margins_are_wider_than_the_error(self):
        """The build keeps the installed advice within 2% of the least survival cost, within 8% while threat is tied,
        and within 8% of the most threat (live_encounters.select), which a challenger passes with 8.7% more."""
        def against(cost, threat=100.0, spread=0.0, runs=1, **kw):
            base = trials([100.0, 101.0, 99.0])
            arm = trials([100.0 + cost + spread, 101.0 + cost, 99.0 + cost - spread], threat, **kw)
            return report.Against([{"base": base, "arm": arm}] * runs, "base")
        for cost, threat, verdict, margins in (
                (-1.5, 102.0, "safer", "tie"), (-5.0, 100.0, "safer", "tie"), (-5.0, 109.0, "safer", "passes"),
                (-9.0, 100.0, "safer", "passes"), (3.0, 200.0, "less safe", "less safe"),
                (1.0, 109.0, "less safe", "passes"), (0.0, 108.5, "as safe, more threat", "tie"),
                (0.0, 109.0, "as safe, more threat", "passes"), (0.0, 90.0, "as safe, less threat", "less threat"),
                (0.0, 100.0, "no difference beyond the error", "tie")):
            for runs in (1, 3):
                found = against(cost, threat, runs=runs)
                self.assertEqual((found.verdict("arm"), found.margins("arm")), (verdict, margins), (cost, threat))
        # 10% less, but the trials disagree by more than that.
        self.assertEqual(against(-10.0, spread=20.0).margins("arm"), "tie")
        self.assertEqual(against(0.0, dealt=55.0).margins("arm"), "passes")
        self.assertEqual(against(0.0, dealt=53.0).margins("arm"), "tie")

    def test_the_margins_need_a_healer_and_an_error(self):
        none = [dict(t, survival=None) for t in trials([1.0, 1.0])]
        self.assertEqual(report.Against([{"base": none, "arm": none}], "base").margins("arm"),
                         "survival unknown without a modeled healer")
        # A run without a healer says nothing about survival, and the others still do.
        mixed = [{"base": none, "arm": none}, {"base": trials([100.0, 101.0]), "arm": trials([90.0, 91.0])}]
        self.assertEqual(report.Against(mixed, "base").margins("arm"), "passes")
        one = trials([100.0]), trials([50.0])
        self.assertEqual(report.Against([dict(zip(("base", "arm"), one))], "base").margins("arm"),
                         "one trial has no error")

    def test_a_gain_from_one_run_does_not_hold_between_runs(self):
        """Every trial agrees, but one of three runs makes the whole gain."""
        arms = [{"base": trials([1.0, 1.0]), "arm": trials([1.0 - gain] * 2)} for gain in (0.0, 0.0, 0.9)]
        found = report.Against(arms, "base")
        self.assertEqual((found.verdict("arm"), found.verdict("arm", between=True)),
                         ("safer", "no difference beyond the error"))

    def test_the_two_errors_are_the_trials_and_the_runs(self):
        arms = [{"base": trials([1.0, 1.0]), "arm": trials([1.0 + d, 1.2 + d])} for d in (0.0, 0.3, 0.9)]
        found = report.Against(arms, "base")
        mean, error = found.change("arm", "survival")
        self.assertAlmostEqual(mean, 0.1 + 0.4 + 1.0)
        self.assertAlmostEqual(error, math.sqrt(3) * 2 * statistics.stdev([0.0, 0.2]) / math.sqrt(2))
        self.assertAlmostEqual(found.between("arm", "survival"), 2 * math.sqrt(3) * statistics.stdev([0.1, 0.4, 1.0]))
        self.assertIsNone(report.Against(arms[:1], "base").between("arm", "survival"))

    def test_the_comparison_is_the_earlier_studies(self):
        """Its numbers are those of mana_strategies.compare and overall, whose base has a fixed name."""
        arms = [{ms.BASE: trials([1.0, 1.1, 0.7], 90.0), "arm": trials([0.9, 1.3, 0.8], 95.0 + k, wait=2.0 * k)}
                for k in range(3)]
        study = ms.overall([dict(strategies=ms.compare({a: [dict(t) for t in ts] for a, ts in played.items()}))
                            for played in arms])["arm"]
        found = report.Against(arms, ms.BASE)
        for key in ("survival", "threat", "dealt", "lowest", "deaths", "low", "wait"):
            for mine, theirs in zip(found.change("arm", key), study[key], strict=True):
                self.assertAlmostEqual(mine, theirs * found.scale(key))
        self.assertEqual((found.runs("arm", "survival", -1), found.runs("arm", "threat", 1)),
                         (study["safer_runs"], study["threat_runs"]))

    def test_equal_waiting_mixes_the_lines_on_either_side(self):
        runs = [{"none": trials([3.0, 3.2], wait=0.0), "some": trials([2.0, 2.4], wait=10.0),
                 "full": trials([1.0, 1.0], wait=40.0), "arm": trials([1.5, 1.5], wait=wait)} for wait in (16.0, 16.0)]
        found, reached = report.same_wait(runs, "arm", ("none", "some", "full"))
        # 16 s is a fifth of the way from 10 to 40, so the lines give 1.8 and 2.12.
        self.assertAlmostEqual(found.total(found.base, "survival"), 2 * (1.8 + 2.12) / 2)
        self.assertAlmostEqual(found.total(found.base, "wait"), 32.0)
        self.assertAlmostEqual(found.change("arm", "wait")[0], 0.0)
        self.assertTrue(reached)
        runs[0]["arm"] = trials([1.5, 1.5], wait=100.0)
        found, reached = report.same_wait(runs, "arm", ("none", "some", "full"))
        self.assertEqual((found.total(found.base, "survival"), reached), (2.0, False))
        still = [{"none": trials([3.0, 3.2]), "some": trials([2.0, 2.4], wait=10.0), "arm": trials([2.9, 3.1])}]
        self.assertAlmostEqual(report.same_wait(still, "arm", ("some", "none"))[0].change("arm", "survival")[0], -0.1)

    def test_leaving_one_out_gives_the_error_of_a_mean(self):
        values = [1.0, 4.0, 2.0, 7.0]
        left = [statistics.fmean(values[:k] + values[k + 1:]) for k in range(4)]
        self.assertAlmostEqual(report.left_out(left), 2 * statistics.stdev(values) / 2)
        self.assertIsNone(report.left_out([1.0]))

    def test_plans_read_from_low_to_high_mana(self):
        plans = [mp.HOLD, mp.HOLD, *[mp.PANEL] * (len(mv.LEVELS) - 3), mp.LIMIT]
        self.assertEqual(report.spans(plans), f"{mp.HOLD} up to 15%; {mp.PANEL} above 15%; {mp.LIMIT} above 90%")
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
        self.assertTrue(found["joined"], "one plan and no drinking must be the earlier study's advice")
        self.assertTrue(found["yours"], "your casts must be the earlier study's")
        self.assertTrue(found["first"], "a run without earlier runs must play the panel's advice")
        self.assertTrue(found["parts"], "the parts of the survival cost must add up to it")
        self.assertTrue(found["future"], "a later run must not change what an earlier one plays")
        self.assertEqual(found["pulls"], 8)
        self.assertIn("## Drinking", found["report"])


if __name__ == "__main__":
    unittest.main()
