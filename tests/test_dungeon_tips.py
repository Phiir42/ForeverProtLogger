"""The written per-dungeon tips (pipeline/dungeon_tips.py). tests/test_prep_view.py checks the page that shows them."""
import unittest

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import dungeon_tips as dt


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

    def test_the_deathwalkers_spirit_is_in_no_list(self):
        # It is Undead, but immune to every spell (24 December 2026: Holy Wrath, Judgement and Holy Strike), and leaves
        # by itself after 15 seconds.
        sessions = {"a": dict(rows=[
            row("Sunken Temple", "5+", ("Atal'ai Deathwalker", 5271, 0), ("Atal'ai Deathwalker's Spirit", 8317, 0))])}
        lifetimes = {"Atal'ai Deathwalker": dict(seconds=16.0), "Atal'ai Deathwalker's Spirit": dict(seconds=15.4)}
        tips = dt.build(sessions, lifetimes, {5271, 8317}, {5271, 8317})
        only = ["Atal'ai Deathwalker"]
        self.assertEqual(tips["Sunken Temple"], dict(long=only, exorcism=only, mana=only))
        self.assertNotIn(8317, dt.exorcism_ids())

    def test_the_config_lists_casters(self):
        ids = dt.mana_ids()
        self.assertIn(5259, ids)          # Atal'ai Witch Doctor, classic unit class 2
        self.assertNotIn(5256, ids)       # Atal'ai Warrior, class 1

    def test_the_config_lists_undead_and_demons(self):
        ids = dt.exorcism_ids()
        self.assertIn(7286, ids)          # Zul'Farrak Zombie, Undead
        self.assertIn(11790, ids)         # Putridus Satyr, Demon


if __name__ == "__main__":
    unittest.main()
