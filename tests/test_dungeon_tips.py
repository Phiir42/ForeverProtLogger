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
                                                        mana = {"Maraudine Priest", "Putridus Satyr"}}}
            Mock.addon.rotation.R.rebuild()
        """)

        def notes():
            st = self.state()
            return [(st.notes[i][2], st.notes[i][3]) for i in range(1, len(st.notes) + 1)]
        self.assertFalse(any(n == "Mobs in this dungeon" for n, _ in notes()))     # outside a dungeon
        g.lua.execute('Mock.setInstance({name = "Maraudon"})')
        # One line per mob: a mob in two lists gets one line with both.
        shown = notes()
        at = shown.index(("Mobs in this dungeon", None))
        self.assertEqual(shown[at + 1:at + 5], [
            ("Primordial Behemoth", "Crusader + Judgement"), ("Celebrian Dryad", "Crusader + Judgement"),
            ("Putridus Satyr", "Exorcism, caster"), ("Maraudine Priest", "caster")])
        g.setTarget({})
        g.enter_combat()
        self.assertFalse(any(n == "Mobs in this dungeon" for n, _ in notes()))     # the live list takes over
        g.leave_combat()
        g.lua.execute('Mock.leaveInstance(); Mock.setInstance({name = "Zul\'Farrak"})')
        self.assertFalse(any(n == "Mobs in this dungeon" for n, _ in notes()))
        self.assertEqual(g.errors, [])

    def test_the_temple_is_found_under_the_clients_name(self):
        # The client says "Sunken Temple" and the combat log, which names the tables, "The Temple of Atal'Hakkar".
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute("""
            FPLRotationData.zone = "The Temple of Atal'Hakkar"
            FPLRotationData.dungeon_tips = { ["The Temple of Atal'Hakkar"] = { long = { "Atal'ai Warrior" } } }
            local R = Mock.addon.rotation.R
            R.rebuild()
            Mock.setInstance({name = "Sunken Temple"})
        """)
        st = self.state()
        self.assertIn("Atal'ai Warrior", [st.notes[i][2] for i in range(1, len(st.notes) + 1)])
        self.assertEqual(g.ns.rotation.R.bossInstance(), g.ns.rotation.R.d.zone)

    def test_long_mob_lines_stay_apart_inside_the_widest_panel(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute("""
            local long = "Twilight's Hammer Executioner of the Deep"
            FPLRotationData.dungeon_tips = {Maraudon = {long = {long, "Imp"}, exorcism = {long}, mana = {long}}}
            Mock.addon.rotation.R.rebuild()
            Mock.setInstance({name = "Maraudon"})
        """)
        self.state()
        view = g.ns.rotationView
        self.assertEqual(view.width, view.MAX_W)
        lines = [view.ui.notes[i] for i in range(1, len(view.state.notes) + 1) if view.state.notes[i][1] == "mob"]
        self.assertEqual(len(lines), 2)
        for line in lines:
            used = line.text.GetWidth(line.text) + line.right.GetWidth(line.right)
            self.assertLess(used, view.width - 2 * 8 - 10)           # the panel's padding and the dot
            self.assertTrue(self.shown(line.right))
        # The lines are reused: none keeps its right column once the list is gone.
        g.lua.execute("Mock.leaveInstance()")
        self.state()
        for i in range(1, len(view.ui.notes) + 1):
            self.assertFalse(self.shown(view.ui.notes[i].right))
        self.assertEqual(g.errors, [])


if __name__ == "__main__":
    unittest.main()
