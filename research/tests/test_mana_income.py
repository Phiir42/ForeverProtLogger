"""Mana between pulls (research/mana_income.py and cannibalize.py), on the made-up run of tests/test_run_mana.py: a stat
moves only the openings its way of playing should move, and the Cannibalize rule respects the cooldown and the gap."""
import contextlib
import io
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import checkout_paths  # noqa: F401
import test_run_mana as trm

from pipeline import run_mana as rm
from research import cannibalize
from research import mana_income as mi


class Openings(unittest.TestCase):
    def setUp(self):
        self.cases = [trm.case(f"2026-12-18T19:{when}", mana, trm.CASTS)
                      for when, mana in (("40:00", 600.0), ("40:30", 400.0), ("41:00", 300.0))]
        self.plain = rm.Chain(self.cases, [trm.link(c) for c in self.cases])
        self.yours = self.plain.play()

    def opened(self, name=None, amount=0, mode="carried", **kw):
        cases = [mi.stepped(c.setup, name, amount) for c in self.cases] if name else None
        chain = mi.Income(self.plain, cases, rested=mode if mode in ("rested", "filled") else None, **kw)
        return [o.open for o in chain.play(anchor=self.yours if mode == "carried" else None)[0]]

    def test_nothing_changed_opens_as_recorded(self):
        for mode in ("one", "rested", "filled", "carried"):
            self.assertEqual(self.opened(mode=mode), [600.0, 400.0, 300.0])

    def test_mana_per_five_seconds_moves_later_openings_by_the_time_between_pulls(self):
        self.assertEqual(self.opened("MP5", 20, "one"), [600.0, 400.0, 300.0])
        # 18 s lie between the pulls: 4 mana a second.
        self.assertEqual(self.opened("MP5", 20, "rested"), [600.0, 472.0, 372.0])
        self.plain.links = [replace(x, mana_end=x.setup.char["MANA"]) for x in self.plain.links]
        self.assertEqual(self.opened("MP5", 20, "filled"), [600.0, 400.0, 300.0])      # the bar was full already
        carried = self.opened("MP5", 20)
        self.assertEqual(carried[0], 600.0)
        self.assertGreater(carried[1], 472.0)       # with what the 12 s of the pull itself left

    def test_regeneration_in_a_pause_can_stop_at_a_full_bar(self):
        base = self.cases[0].setup
        full = base.char["MANA"]
        start = replace(self.cases[0].start, mana=.9 * full, item_mana=0.)

        def opening(name, rest, left):
            return mi.filled(start, base, mi.stepped(base, name, 20), rest, left).item_mana
        self.assertAlmostEqual(opening("MP5", 10, 0), 40)
        self.assertEqual(opening("MP5", 600, .9), 0)
        self.assertAlmostEqual(opening("Intellect", 600, .9), 20 * base.values["KINGS"] * base.values["MANA_PER_INT"])
        self.assertEqual(opening("Intellect", 10, 0), 0)

    def test_a_measured_spirit_regeneration_moves_with_spirit(self):
        s = replace(self.cases[0].setup, spirit_mps=15.0)
        more = mi.stepped(s, "Spirit", 40)
        self.assertAlmostEqual(more.spirit_mps, 15 + 40 * s.values["KINGS"] * s.values["SPI_REGEN"])

    def test_a_rest_adds_its_mana_to_the_next_opening_only_where_mana_is_carried(self):
        second = self.plain.links[1].at
        self.assertEqual(self.opened(rests=((second - 5, 50.0),), mode="one"), [600.0, 400.0, 300.0])
        self.assertEqual(self.opened(rests=((second - 5, 50.0),))[1], 450.0)


class Rule(unittest.TestCase):
    def test_the_rule_waits_for_the_cooldown_and_cuts_ticks_at_the_next_pull(self):
        def gap(end, seconds, at=None, share=0.5, corpses=1):
            return dict(end=end, s=seconds, at=at, corpses=corpses, a=share, cap=1000)
        rows = [gap(0, 30), gap(100, 30), gap(130, 10), gap(300, 30, share=0.9), gap(500, 30, corpses=0),
                gap(700, 30), gap(800, 30, at=803)]     # 700: your own cast at 803 needs the cooldown
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            out = Path(folder) / "rests.txt"
            cannibalize.rule({("day", "zone"): rows}, 4.0, 0.65, out)
            times = [float(x.split(",")[0]) for x in out.read_text(encoding="utf-8").split()]
        self.assertEqual(times, [6, 8, 10, 12, 14, 136, 138, 140])


if __name__ == "__main__":
    unittest.main()
