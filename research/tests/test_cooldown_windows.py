"""The immunities that a combat log shows, and what your enemies then deal to the group (research/cooldown_windows.py)."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import checkout_paths  # noqa: F401  (the checkout root on the import path)
import log_clock
from research import cooldown_spends as cs, cooldown_visits as cv, cooldown_windows as cw

setUpModule = log_clock.read_as_local
ps = cs.ps
ME, FRIEND, HEALER, STRANGER = (f"Player-1-0000000{k}" for k in range(1, 5))
PET = "Pet-0-1-109-7-1860-0000000009"
OGRE, MAGE = "Creature-0-1-109-7-5710-0000000001", "Creature-0-1-109-7-5226-0000000002"
FLAGS = {ME: "0x511", FRIEND: "0x512", HEALER: "0x512", PET: "0x1112", STRANGER: "0x548", OGRE: "0xa48", MAGE: "0xa48"}


def line(t, event, source, target, *rest):
    m, s = divmod(t, 60)
    who = ",".join(f'{unit},"Name",{FLAGS[unit]},0x0' for unit in (source, target))
    return f"12/19/2026 00:{int(m):02d}:{s:06.3f}-5  {event},{who}," + ",".join(map(str, rest))


def info(unit):
    return f"{unit},0000000000000000,100,100,0,0,0,0,0,0,0,0,0,0,1.0,1.0,0,0.0,50"


def swing(t, source, target, amount, base, absorbed=0):
    return line(t, "SWING_DAMAGE", source, target, info(source), amount, base, -1, 1, 0, 0, absorbed, "nil", "nil", "nil")


def spell(t, source, target, amount, event="SPELL_DAMAGE"):
    return line(t, event, source, target, 99, '"Fire Bolt"', "0x4", info(source), amount, amount, -1, 4, 0, 0, 0, "nil",
                "nil", "nil", "ST")


def aura(t, name, on=True, source=ME):
    return line(t, f"SPELL_AURA_{'APPLIED' if on else 'REMOVED'}", source, ME, 1020, f'"{name}"', "0x2", "BUFF")


def died(t, unit):
    return f"12/19/2026 00:00:{t:06.3f}-5  UNIT_DIED,0000000000000000,nil,0x0,0x0,{unit},\"Name\",{FLAGS[unit]},0x0"


def read(*lines):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "WoWCombatLog-121926_000000.txt"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return cw.read(path, ME)


def at(t):
    return (dt.datetime(2026, 12, 19) + dt.timedelta(seconds=t)).timestamp()


BEFORE = [swing(1.0, OGRE, ME, 500, 1000),          # more than twelve seconds before the cast
          swing(9.0, OGRE, ME, 60, 200, absorbed=10), line(11.0, "SWING_MISSED", OGRE, ME, "PARRY", "nil"),
          spell(12.0, MAGE, ME, 50), swing(13.0, OGRE, FRIEND, 120, 200), spell(14.0, MAGE, FRIEND, 30)]
UNDER = [swing(21.0, OGRE, FRIEND, 150, 200), line(22.0, "SWING_MISSED", OGRE, ME, "IMMUNE", "nil"),
         swing(23.0, OGRE, HEALER, 170, 200, absorbed=20), swing(24.0, OGRE, PET, 90, 200),
         spell(25.0, MAGE, HEALER, 80), spell(26.0, MAGE, FRIEND, 15, "SPELL_PERIODIC_DAMAGE"),
         spell(27.0, MAGE, FRIEND, 999, "DAMAGE_SHIELD"),   # what the friend's own attacks bring back
         spell(28.0, MAGE, STRANGER, 999)]


class Windows(unittest.TestCase):
    def test_a_window_sets_the_groups_damage_against_the_attacks_on_you_before_it(self):
        deaths, (seen,) = read(*BEFORE, aura(20.0, ps.DIVINE_SHIELD), *UNDER, died(25.5, FRIEND), died(26.0, PET),
                               aura(32.0, ps.DIVINE_SHIELD, on=False), swing(33.0, OGRE, FRIEND, 999, 999),
                               died(40.0, HEALER), died(50.0, ME))
        self.assertEqual(deaths, [at(50.0)])
        self.assertEqual((seen["name"], seen["at"], seen["seconds"]), (ps.DIVINE_SHIELD, at(20.0), 12.0))
        # The two swings at you count at the ogre's mean damage before armor, whatever came of them.
        size = (1000 + 200 * 5 + 999) / 7
        self.assertAlmostEqual(seen["swings"], 2 * size)
        self.assertEqual(seen["other"], 50)
        self.assertEqual(seen["group"], 150 + 190 + 90 + 80 + 15 - (120 + 30))
        self.assertEqual(seen["deaths"], 1)

    def test_blessing_of_protection_keeps_no_spells_off_you(self):
        deaths, (seen,) = read(*BEFORE, aura(20.0, ps.PROTECTION), *UNDER, died(28.5, ME), aura(29.0, ps.PROTECTION, on=False))
        self.assertGreater(seen["swings"], 0)
        self.assertEqual(seen["other"], 0)
        # So you can die under it. That is no death of another member.
        self.assertEqual((deaths, seen["deaths"]), ([at(28.5)], 0))

    def test_only_your_own_whole_immunities_in_a_fight_count(self):
        deaths, windows = read(*BEFORE, aura(20.0, ps.PROTECTION, source=HEALER), aura(30.0, ps.PROTECTION, False, HEALER),
                               aura(22.0, ps.BULWARK), aura(34.0, ps.BULWARK, on=False), aura(40.0, ps.PROTECTION),
                               aura(42.0, ps.PROTECTION, on=False), aura(50.0, ps.DIVINE_SHIELD))
        self.assertEqual((deaths, windows), ([], []))

    def test_the_check_prices_a_logged_window_as_the_simulator_prices_its_own(self):
        rows = [dict(at=at(20.0), name=ps.DIVINE_SHIELD, seconds=12.0, swings=1000.0, other=100.0, group=600.0, deaths=2),
                dict(at=at(90.0), name=ps.PROTECTION, seconds=10.0, swings=500.0, other=0.0, group=250.0, deaths=0)]
        got = cw.check([cs.Visit("A", [], windows=rows[:1]), cs.Visit("B", []), cs.Visit("C", [], windows=rows[1:])])
        self.assertAlmostEqual(got.pop("charged"), cs.PER_SWING * 1500 + cs.TURNED_OTHER * 100)
        self.assertEqual(got, dict(uses=2, seconds=22.0, logged=850.0, deaths=2, with_deaths=1, first="2026-12-19",
                                   last="2026-12-19"))
        self.assertEqual(cw.check([])["uses"], 0)


class Deaths(unittest.TestCase):
    def test_a_death_belongs_to_the_pull_it_ends(self):
        pull = SimpleNamespace(at=100.0, seconds=30.0)
        for deaths, inside in (([], False), ([99.9], False), ([100.0], True), ([115.0], True), ([130.0], True),
                               ([130.0 + cv.LATE], True), ([130.1 + cv.LATE], False), ([50.0, 120.0], True)):
            self.assertEqual(cv.died_in(pull, deaths), inside, deaths)


if __name__ == "__main__":
    unittest.main()
