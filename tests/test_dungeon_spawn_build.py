"""pipeline/dungeon_spawn_build.py on a hand-made world database dump."""
import unittest

import checkout_paths  # noqa: F401
from pipeline import dungeon_spawn_build as dsb

DUMP = """CREATE TABLE `creature` (
  `guid` int unsigned NOT NULL,
  `id` mediumint unsigned NOT NULL,
  `map` smallint unsigned NOT NULL
) ENGINE=MyISAM;
INSERT INTO `creature` VALUES (1,11,70),(2,11,70),(3,0,70),(4,0,70),(5,12,70),(6,14,70),(7,11,1);
CREATE TABLE `creature_spawn_entry` (
  `guid` int unsigned NOT NULL,
  `entry` mediumint unsigned NOT NULL
) ENGINE=MyISAM;
INSERT INTO `creature_spawn_entry` VALUES (3,11),(3,12);
CREATE TABLE `spawn_group_spawn` (
  `Id` int NOT NULL,
  `Guid` int NOT NULL
) ENGINE=InnoDB;
INSERT INTO `spawn_group_spawn` VALUES (9,4);
CREATE TABLE `spawn_group_entry` (
  `Id` int NOT NULL,
  `Entry` int NOT NULL,
  `MinCount` int NOT NULL,
  `MaxCount` int NOT NULL,
  `Chance` int NOT NULL
) ENGINE=InnoDB;
INSERT INTO `spawn_group_entry` VALUES (9,12,0,0,75),(9,13,0,0,25);
CREATE TABLE `creature_template` (
  `Entry` mediumint unsigned NOT NULL,
  `Name` char(100) NOT NULL,
  `MinLevel` tinyint NOT NULL,
  `MaxLevel` tinyint NOT NULL,
  `Rank` tinyint NOT NULL,
  `CreatureType` tinyint NOT NULL,
  `MinMeleeDmg` float NOT NULL,
  `MaxMeleeDmg` float NOT NULL,
  `DamageMultiplier` float NOT NULL,
  `MeleeBaseAttackTime` int NOT NULL,
  `HealthMultiplier` float NOT NULL
) ENGINE=MyISAM;
INSERT INTO `creature_template` VALUES (11,'Brawler',44,45,1,7,100,200,2,2000,3),\
(12,'Rocksmasher',43,44,0,4,90,110,1,1000,1.35),(13,'Rat',1,1,0,8,1,2,1,2000,1),(14,'Brawler',44,45,1,7,100,200,2,2000,5);
"""


class Build(unittest.TestCase):
    def test_placements_split_random_entries(self):
        counts = dsb.placements(DUMP)[70]
        self.assertEqual(counts[11], 2.5)
        self.assertEqual(counts[12], 0.5 + 0.75 + 1)
        self.assertEqual(counts[13], 0.25)
        self.assertEqual(dsb.placements(DUMP)[1][11], 1)

    def test_ordinary_share_leaves_out_critters(self):
        templates = dsb.creature_templates(DUMP)
        counts = dsb.placements(DUMP)[70]
        self.assertAlmostEqual(dsb.ordinary_share(counts, templates), 2.25 / 5.75)

    def test_namesakes_share_one_count(self):
        templates = dsb.creature_templates(DUMP)
        creatures = [dict(id=11, name="Brawler"), dict(id=211, name="Brawler"), dict(id=12, name="Rocksmasher")]
        out = dsb.catalog_counts(creatures, dsb.placements(DUMP)[70], templates)
        self.assertEqual(out, {11: 1.75, 211: 1.75, 12: 2.25})

    def test_classic_hits_per_two_seconds_and_by_name(self):
        templates = dsb.creature_templates(DUMP)
        creatures = [dict(id=11, name="Brawler"), dict(id=211, name="Brawler"), dict(id=12, name="Rocksmasher"),
                     dict(id=99, name="Forever Only")]
        out = dsb.classic_hits(creatures, dsb.placements(DUMP)[70], templates)
        # Brawler (100 + 200) / 2 x 2 at a 2.0 s swing; Rocksmasher 100 a swing at 1.0 s is 200 per 2 s.
        self.assertEqual(out, {11: 300.0, 211: 300.0, 12: 200.0})

    def test_lines_give_each_placed_creature_its_class(self):
        catalog = {"Uldaman": [dict(id=11, name="Brawler"), dict(id=12, name="Rocksmasher")]}
        text = dsb.lines(DUMP, catalog)
        self.assertIn("melee|Uldaman|11|300.0", text)
        self.assertIn("health|Uldaman|11|3", text)
        self.assertIn("health|Uldaman|12|1.35", text)
        self.assertIn("rank|11|1", text)
        self.assertIn("rank|12|0", text)
        self.assertIn("rank|13|0", text)


if __name__ == "__main__":
    unittest.main()
