import unittest

import checkout_paths  # noqa: F401
from research import cloud_check as cc

ME = "Player-1-00000001"
MOB = "Creature-0-1-109-1-5710-0000000001"      # a troll boss: ticks at twice the base
WORM = "Creature-0-1-109-1-5226-0000000002"
FAR = "Creature-0-1-109-1-5711-0000000003"


def info(guid, x, y):
    return f"{guid},0000000000000000,100,100,0,0,0,0,0,0,0,0,0,0,{x},{y},0,0.0,50"


def cast(t):
    return (f"12/19/2026 {t}-5  SPELL_CAST_SUCCESS,{ME},\"Me\",0x512,0x0,0000000000000000,nil,0x0,0x0,12766,"
            f"\"Cloud of Chained Essence\",0x8,{info(ME, 0.0, 0.0)}")


def tick(t, guid, name, x, amount, crit=False):
    return (f"12/19/2026 {t}-5  SPELL_PERIODIC_DAMAGE,{ME},\"Me\",0x512,0x0,{guid},\"{name}\",0xa48,0x0,1300240,"
            f"\"Cloud of Chained Essence\",0x8,{info(guid, x, 0.0)},{amount},140,-1,8,0,0,0,"
            f"{'1' if crit else 'nil'},nil,nil,ST")


def seen(t, guid, name, x):
    return (f"12/19/2026 {t}-5  SWING_DAMAGE,{guid},\"{name}\",0xa48,0x0,{ME},\"Me\",0x512,0x0,"
            f"{info(guid, x, 0.0)},100,100,-1,1,0,0,0,nil,nil,nil")


class CloudCheckTest(unittest.TestCase):
    def test_ticks_crits_doubles_and_misses(self):
        lines = [cast("00:00:00.000"), seen("00:00:00.500", FAR, "Far Ghost", 7.0),
                 tick("00:00:02.000", MOB, "Boss", 2.0, 280), tick("00:00:02.000", WORM, "Worm", 4.0, 210, crit=True),
                 tick("00:00:04.000", WORM, "Worm", 4.0, 140),
                 f"12/19/2026 00:00:05.000-5  UNIT_DIED,0000000000000000,nil,0x0,0x0,{MOB},\"Boss\",0x10a48,0x0"]
        uses = cc.read(lines)
        self.assertEqual(len(uses), 1)
        out = cc.report(uses)
        self.assertIn("Use 1: 3 ticks, 630 damage, 1 crits, twice the base on: Boss", out)
        self.assertIn("Boss: nearest 2.0 yd, 1 ticks, died 5.0 s after the use", out)
        self.assertIn("Worm: nearest 4.0 yd, 2 ticks", out)
        self.assertIn("Far Ghost: nearest 7.0 yd, 0 ticks (not hit)", out)

    def test_lines_after_the_cloud_ends_are_not_counted(self):
        lines = [cast("00:00:00.000"), tick("00:00:30.000", WORM, "Worm", 4.0, 140)]
        self.assertEqual(cc.read(lines)[0]["ticks"], [])


if __name__ == "__main__":
    unittest.main()
