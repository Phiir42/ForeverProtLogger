"""The written per-dungeon tips (pipeline/dungeon_tips.py) and their notes on the rotation panel."""
import unittest

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import dungeon_tips as dt
from test_rotation_frame import HIDDEN_COOLDOWNS, StyledBase


def row(zone, profile, *enemies):
    return dict(zone=zone, profile=profile, enemies=[dict(name=n, id=i) for n, i in enemies])


class Build(unittest.TestCase):
    def test_long_lived_trash_and_exorcism_kinds_by_dungeon(self):
        sessions = {"a": dict(rows=[
            row("Maraudon", "2–4", ("Primordial Behemoth", 12201), ("Putridus Satyr", 11790), ("Barbed Lasher", 1)),
            row("Maraudon", "Solo", ("Putridus Satyr", 11790)),
            row("Maraudon", "Noxxion", ("Noxxion", 13282)),
            row("Wailing Caverns", "Solo", ("Deviate Lasher", 5055))])}
        lifetimes = {"Primordial Behemoth": dict(seconds=16.9), "Barbed Lasher": dict(seconds=14.9),
                     "Noxxion": dict(seconds=60.0), "Putridus Satyr": dict(seconds=20.0),
                     "Deviate Lasher": dict(seconds=5.0)}
        tips = dt.build(sessions, lifetimes, {11790})
        # Bosses have their own opener; under 15 seconds stays out; ordered by lifetime.
        self.assertEqual(tips["Maraudon"], dict(long=["Putridus Satyr", "Primordial Behemoth"],
                                                exorcism=["Putridus Satyr"]))
        self.assertNotIn("Wailing Caverns", tips)

    def test_the_config_lists_undead_and_demons(self):
        ids = dt.exorcism_ids()
        self.assertIn(7286, ids)          # Zul'Farrak Zombie, Undead
        self.assertIn(11790, ids)         # Putridus Satyr, Demon


class Notes(StyledBase):
    def test_tips_show_between_pulls_in_their_dungeon_only(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute("""
            FPLRotationData.dungeon_tips = {Maraudon = {long = {"Primordial Behemoth", "Celebrian Dryad"},
                                                        exorcism = {"Putridus Satyr"}}}
            Mock.addon.rotation.R.rebuild()
        """)

        def notes():
            st = self.state()
            return [st.notes[i][2] for i in range(1, len(st.notes) + 1)]
        self.assertFalse(any("Crusader" in n for n in notes()))           # outside a dungeon
        g.lua.execute('Mock.setInstance({name = "Maraudon"})')
        self.assertIn("Open Crusader + Judgement on: Primordial Behemoth, Celebrian Dryad", notes())
        self.assertIn("Exorcism hits: Putridus Satyr", notes())
        g.setTarget({})
        g.enter_combat()
        self.assertFalse(any("Exorcism hits" in n for n in notes()))      # in a pull the live list takes over
        g.leave_combat()
        g.lua.execute('Mock.leaveInstance(); Mock.setInstance({name = "Zul\'Farrak"})')
        self.assertFalse(any("Crusader" in n for n in notes()))
        self.assertEqual(g.errors, [])


if __name__ == "__main__":
    unittest.main()
