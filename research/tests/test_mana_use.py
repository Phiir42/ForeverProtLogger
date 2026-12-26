"""What mana withheld and what pauses gave back (research/mana_use.py), on made-up traces and one made-up log."""
import tempfile
import unittest
from pathlib import Path

import checkout_paths  # noqa: F401

from research import mana_use as mu

SPELLS = {"Consecration": (400., 8.), "Judgement": (80., 8.), "Seal of Fury": (150., 0.)}


def trace():
    """20 s: Consecration at 2 s leaves 200 of 1,000 mana, which then grows 20 a second. A seal is up from 0 to 14 s."""
    return mu.Trace(readings=[(0., 600., 1000., 1.), (2., 600., 1000., 1.), (12., 400., 1000., .9), (20., 560., 1000., .9)],
                    casts=[(2., "Consecration", 400.)], seals=[(0., 14.)])


class Counting(unittest.TestCase):
    def test_a_payment_is_a_step(self):
        line = mu.knots(trace())
        self.assertEqual(line, [(0., 600.), (2., 600.), (2., 200.), (12., 400.), (20., 560.)])
        self.assertEqual(mu.level_at(line, 1.), 600.)
        self.assertEqual(mu.level_at(line, 2.), 200.)
        self.assertEqual(mu.level_at(line, 7.), 300.)
        self.assertIsNone(mu.level_at(line, 21.))

    def test_constrained_needs_the_cooldown_over_and_the_mana_short(self):
        held = mu.constrained(trace(), SPELLS, 0., 20.)
        self.assertEqual(held["Consecration"], [(10., 12.)])        # ready again at 10 s, 400 mana at 12 s
        self.assertEqual(held["Judgement"], [])
        self.assertEqual(held["Seal of Fury"], [])                  # ready from 14 s, with 440 mana
        dear = mu.constrained(trace(), {"Judgement": (300., 8.)}, 0., 20.)
        self.assertEqual(dear["Judgement"], [(2., 7.)])
        self.assertEqual(mu.constrained(trace(), {"Judgement": (900., 8.)}, 0., 20.)["Judgement"], [(0., 14.)])

    def test_a_free_spell_is_never_constrained(self):
        self.assertEqual(mu.constrained(trace(), {"Swift Judgement": (0., 60.)}, 0., 20.), {"Swift Judgement": []})

    def test_chances(self):
        alive = [(0., 20.), (0., 11.)]
        found = mu.chances(trace(), "Consecration", 400., 8., 0., 20., alive)
        self.assertEqual([(round(t, 6), round(share, 6), many, taken) for t, share, many, taken in found],
                         [(0., .6, 2, True), (12., .4, 1, False)])
        self.assertEqual(len(mu.chances(trace(), "Consecration", 400., 8., 0., 14., alive)), 1)    # too late to tell

    def test_mana_that_would_have_paid(self):
        # Full at 5 s, short of mana from 8 s to 9 s, never again after 12 s.
        self.assertEqual(mu.wanted([(0., 10.), (11., 20.)], [(8., 9.)], [5., 12.]), (19., 4.))

    def test_spans(self):
        self.assertEqual(mu.without(0., 10., [(2., 3.), (2.5, 4.), (9., 12.)]), [(0., 2.), (4., 9.)])
        self.assertEqual(mu.meet([(0., 5.)], [(1., 2.), (4., 8.)]), [(1., 2.), (4., 5.)])


class Pauses(unittest.TestCase):
    def test_opening_after_a_pause(self):
        sheet = dict(regen=22., casting=2.)
        spent = mu.Trace(casts=[(10., "Blessing of Kings", 100.)], gains=[(12., "Restore Mana", 50.)])
        # 2 a second throughout, 20 more outside the five seconds after a payment (0.4 s early), one payment and one gain.
        got = mu.opened(sheet, 5000., 1000., 0., -100., spent, 20.)
        self.assertAlmostEqual(got, 1000 + 2 * 20 + 20 * 10 - 100 + 50 + 20 * (20 - 14.6))
        self.assertEqual(mu.opened(sheet, 1100., 1000., 0., -100., mu.Trace(), 60.), 1100.)

    def test_measured_regeneration(self):
        t = mu.Trace(readings=[(0., 100., 1000., 1.), (2., 40., 1000., 1.), (4., 44., 1000., 1.), (8., 100., 1000., 1.),
                               (10., 144., 1000., 1.)], casts=[(1., "Judgement", 80.)])
        got = mu.steady(t, lambda at: dict(regen=20., casting=2.))
        self.assertEqual(got["inside"], [2., 4., 4.])               # 2 s to 4 s
        self.assertEqual(got["outside"], [2., 44., 40.])            # 8 s to 10 s


ME, FOE = "Player-1-A", "Creature-0-1-1-1-99-1"


def line(t, event, *rest):
    return f"12/25/2026 21:00:{t:06.3f}-5  {event},{','.join(map(str, rest))}"


def block(guid, mana, top=1000, cost=0, health=900, level=55):
    owner = "0000000000000000"
    return guid, owner, health, 1000, 0, 0, 0, 0, 0, 0, 0 if guid == ME else 1, mana, top, cost, 0, 0, 0, 0, level


MINE = f'{ME},"Me",0x511,0x0', f'{FOE},"Foe",0xa48,0x0'


def cast(t, name, spell_id, mana, cost):
    return line(t, "SPELL_CAST_SUCCESS", *MINE, spell_id, f'"{name}"', "0x2", *block(ME, mana, cost=cost))


def swing(t, mana):
    return line(t, "SWING_DAMAGE", *MINE, *block(ME, mana), 100, 100, -1, 1, 0, 0, 0, "nil", "nil", "nil")


class Reading(unittest.TestCase):
    def test_a_log(self):
        rows = [line(0, "ZONE_CHANGE", 0, '"Blasted Lands"', 0)]
        for t in (1, 11):                                          # listed at 100 mana, 80 taken
            rows += [cast(t, "Judgement", 20271, 700, 100), swing(t + .05, 620), swing(t + 3.2, 640)]
        rows += [line(14.5, "SPELL_ENERGIZE", *MINE[:1], f'{ME},"Me",0x511,0x0', 1, '"Shield Specialization"', "0x2",
                      *block(ME, 700), "40.0", "0.0", 0, 1000), swing(15, 700),
                 line(15.5, "UNIT_DIED", '0000000000000000,nil,0x0,0x0', f'{FOE},"Foe",0xa48,0x0', 0)]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "log.txt"
            path.write_text("\n".join(rows) + "\n", encoding="utf-8")
            got = mu.study([dict(log=str(path), setting="solo")], [dict(at=0., level=55, regen=20., casting=0.)],
                           {"Judgement": 8.})
        self.assertEqual([f["kind"] for f in got["fights"]], ["solo", "solo"])
        first, second = got["fights"]
        self.assertEqual((first["opening"], first["ending"], first["lowest"], first["spent"]),
                         (700, 640, 620, {"Judgement": 80.}))
        self.assertEqual(second["gained"], {"Shield Specialization": 40.})
        self.assertEqual(second["enemy_level"], 0)
        pause, = got["pauses"]
        self.assertAlmostEqual(pause["seconds"], 11 - 4.2)
        # 640 mana at 4.2 s, spent at 1 s: Spirit from 5.6 s to 11 s.
        self.assertAlmostEqual(pause["predicted"] * 1000, 640 + 20 * 5.4, places=3)
        self.assertEqual(got["costs"], {"Judgement listed 100": [(0, 2, 80)]})


if __name__ == "__main__":
    unittest.main()
