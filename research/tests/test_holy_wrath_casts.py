"""research/holy_wrath_casts.py: casts read from log lines and the pushback prediction."""
import os
import tempfile
import unittest

import checkout_paths  # noqa: F401
from research import holy_wrath_casts as hw

ME = "Player-1-0001"
ADV = ",".join(["x"] * 19)          # the advanced fields, unused by the tool


def line(t, body):
    return f"12/19/2026 00:50:{t:06.3f}-5  {body}\n"


def swing(t, amount):
    return line(t, f'SWING_DAMAGE,Creature-0-1-1-1-8318-1,"Slave",0x1,0x0,{ME},"Me",0x511,0x0,{ADV},{amount},'
                   f'{amount},-1,1,0,0,0,nil,nil,nil')


def cast(t, event, extra=""):
    return line(t, f'{event},{ME},"Me",0x511,0x0,0000000000000000,nil,0x0,0x0,2812,"Holy Wrath",0x2{extra}')


def hit(t, amount, crit="nil"):
    return line(t, f'SPELL_DAMAGE,{ME},"Me",0x511,0x0,Creature-0-1-1-1-8318-2,"Slave",0x1,0x0,2812,"Holy Wrath",0x2,'
                   f'{ADV},{amount},{amount},-1,2,0,0,0,{crit},nil,nil')


class HolyWrathCasts(unittest.TestCase):
    def test_pushback_never_exceeds_the_time_cast(self):
        self.assertAlmostEqual(hw.predicted([], 1.75), 1.75)
        self.assertAlmostEqual(hw.predicted([0.1], 1.75), 1.85)             # 0.1 s cast so far
        self.assertAlmostEqual(hw.predicted([1.0, 1.5], 1.75), 1.75 + 1.0 + 0.5)   # 0.5 s cast at the second hit

    def test_reads_casts_before_and_after_the_pull(self):
        lines = [cast(1.0, "SPELL_CAST_START"), cast(2.75, "SPELL_CAST_SUCCESS"), hit(2.75, 440), hit(2.75, 660, "1"),
                 swing(4.0, 120), cast(5.0, "SPELL_CAST_START"), swing(5.5, 100), swing(5.6, 0),
                 cast(7.75, "SPELL_CAST_SUCCESS"), hit(7.75, 430)]
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as fh:
            fh.writelines(lines)
        try:
            first, second = hw.casts([fh.name], ME)
        finally:
            os.unlink(fh.name)
        self.assertTrue(first["before"])
        self.assertAlmostEqual(first["length"], 1.75)
        self.assertEqual([(a, c) for _, a, c in first["targets"]], [(440, False), (660, True)])
        self.assertFalse(second["before"])
        self.assertEqual(len(second["hits"]), 1)                            # a swing for 0 does not push
        self.assertAlmostEqual(hw.predicted(second["hits"], 1.75), 2.25, places=6)


if __name__ == "__main__":
    unittest.main()
