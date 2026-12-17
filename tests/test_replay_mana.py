"""Compare mana before post-combat effects without changing the full trace."""
import unittest
from dataclasses import replace

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from pipeline import replay_mana
from test_pull_sim import mobs, one, setup


class CombatExit(unittest.TestCase):
    def setUp(self):
        self.last = dict(id=7, start=106, stop=110, clock="anchored")
        self.trace = dict(length=15, casts=[], mana_changes=[dict(t=12, order=2)],
                          mana_readings=[dict(t=9.5, mana=400, mana_max=800, order=1),
                                         dict(t=15, mana=700, mana_max=800, order=3)])

    def sample(self):
        return replay_mana.at_exit(self.trace, self.last, 100, 800)

    def test_only_long_extensions_with_reliable_clocks(self):
        self.assertEqual(self.sample(), dict(pull=7, exit_seconds=10, tail=5, at=9.5, mana=400))
        self.last["clock"] = "coarse"
        self.assertIsNone(self.sample())
        self.last.update(clock="anchored", stop=114)
        self.assertIsNone(self.sample())

    def test_payment_or_gain_after_the_reading_but_before_exit_excludes_it(self):
        self.trace["mana_changes"][0]["t"] = 10
        self.assertEqual(self.sample()["excluded"], "later mana event")
        self.trace["mana_changes"].clear()
        self.trace["casts"].append(dict(t=9.7, order=2, native_cost=70))
        self.assertEqual(self.sample()["excluded"], "later mana event")

    def test_last_reading_must_belong_to_the_final_combat_window(self):
        self.last["start"] = 109.6
        self.assertEqual(self.sample()["excluded"], "before final combat window")
        self.trace["mana_readings"][0]["t"] = 7
        self.assertEqual(self.sample()["excluded"], "outside final second")

    def test_comparison_stops_at_read_time_even_if_enemies_left_earlier(self):
        sheet = setup()
        sheet = replace(sheet, spirit_mps=0, char=dict(sheet.char, MP5=0), values=dict(sheet.values, MANA_SPRING=0))
        enc = ps.Encounter(mobs=mobs(swing_times=(), leave=8), mana_events=((9, 50), (9.7, 70), (12, 180)),
                           replay_to_end=True, max_seconds=15)
        start = ps.Start(mana=350, seal=None)
        result = replay_mana.compare_exit(self.sample(), sheet, enc, sheet, enc, start, [], 2, 0)
        self.assertEqual((result["predicted"], result["fixed"]), (400, 400))
        self.assertEqual(one(sheet, enc, start).mana_end, 650)
