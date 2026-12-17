"""The written per-dungeon tips (pipeline/dungeon_tips.py) and their notes on the rotation panel."""
import unittest

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import dungeon_tips as dt
from test_rotation_frame import HIDDEN_COOLDOWNS, StyledBase


def row(zone, profile, *enemies):
    return dict(zone=zone, profile=profile, enemies=[dict(name=e[0], id=e[1], kind=dict(power=e[2]) if len(e) > 2
                                                          else None) for e in enemies])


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
                                                exorcism=["Putridus Satyr"], mana=[]))
        self.assertNotIn("Wailing Caverns", tips)

    def test_trash_with_a_mana_bar_is_listed_by_dungeon(self):
        sessions = {"a": dict(rows=[
            row("Ragefire Chasm", "2–4", ("Ragefire Shaman", 11319, 0), ("Ragefire Trogg", 11318, 1),
                ("Searing Blade Cultist", 11322, 0)),
            row("Ragefire Chasm", "Solo", ("Ragefire Shaman", 11319, 0)),
            row("Ragefire Chasm", "Jergosh the Invoker", ("Jergosh the Invoker", 11518, 0)),
            row("Ragefire Chasm", "Solo", ("Earthborer", 11320))])}
        tips = dt.build(sessions, {}, set())
        # Bosses and kinds with no profile stay out; ordered by how often they were fought.
        self.assertEqual(tips["Ragefire Chasm"], dict(long=[], exorcism=[], mana=["Ragefire Shaman",
                                                                                  "Searing Blade Cultist"]))

    def test_enemies_without_a_profile_use_the_catalog_mana_list(self):
        sessions = {"p": dict(rows=[
            row("Sunken Temple", "2–4", ("Atal'ai Witch Doctor", 5259), ("Atal'ai Warrior", 5256)),
            row("Sunken Temple", "Solo", ("Atal'ai Witch Doctor", 5259)),
            # A logged rage bar wins over the catalog.
            row("Sunken Temple", "Solo", ("Nightmare Wyrmkin", 5280, 1))])}
        tips = dt.build(sessions, {}, set(), {5259, 5280})
        self.assertEqual(tips["Sunken Temple"]["mana"], ["Atal'ai Witch Doctor"])
        # Also under Wowhead's Forever name for the instance.
        self.assertIs(tips["The Temple of Atal'Hakkar"], tips["Sunken Temple"])

    def test_the_config_lists_casters(self):
        ids = dt.mana_ids()
        self.assertIn(5259, ids)          # Atal'ai Witch Doctor, classic unit class 2
        self.assertNotIn(5256, ids)       # Atal'ai Warrior, class 1

    def test_the_config_lists_undead_and_demons(self):
        ids = dt.exorcism_ids()
        self.assertIn(7286, ids)          # Zul'Farrak Zombie, Undead
        self.assertIn(11790, ids)         # Putridus Satyr, Demon


class Notes(StyledBase):
    def test_tips_show_between_pulls_in_their_dungeon_only(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute("""
            FPLRotationData.dungeon_tips = {Maraudon = {long = {"Primordial Behemoth", "Celebrian Dryad"},
                                                        exorcism = {"Putridus Satyr"},
                                                        mana = {"Maraudine Priest"}}}
            Mock.addon.rotation.R.rebuild()
        """)

        def notes():
            st = self.state()
            return [st.notes[i][2] for i in range(1, len(st.notes) + 1)]
        self.assertFalse(any("Crusader" in n for n in notes()))           # outside a dungeon
        g.lua.execute('Mock.setInstance({name = "Maraudon"})')
        self.assertIn("Open Crusader + Judgement on: Primordial Behemoth, Celebrian Dryad", notes())
        self.assertIn("Exorcism hits: Putridus Satyr", notes())
        self.assertIn("Mana bar (casters): Maraudine Priest", notes())
        g.setTarget({})
        g.enter_combat()
        self.assertFalse(any("Exorcism hits" in n for n in notes()))      # in a pull the live list takes over
        g.leave_combat()
        g.lua.execute('Mock.leaveInstance(); Mock.setInstance({name = "Zul\'Farrak"})')
        self.assertFalse(any("Crusader" in n for n in notes()))
        self.assertEqual(g.errors, [])


if __name__ == "__main__":
    unittest.main()
