"""pipeline/dungeon_mana_build.py on a hand-made world database dump."""
import unittest

import checkout_paths  # noqa: F401
from pipeline import dungeon_mana_build as dmb

DUMP = """CREATE TABLE `creature_template` (
  `Entry` mediumint unsigned NOT NULL,
  `Name` char(100) NOT NULL,
  `UnitClass` tinyint NOT NULL
) ENGINE=MyISAM;
INSERT INTO `creature_template` VALUES (11,'Witch Doctor',2),(12,'Warrior',1),(13,'Imp',8),(14,'Skulker',4);
"""


class Build(unittest.TestCase):
    def test_mana_classes_and_forever_namesakes(self):
        catalog = {"Temple": [dict(id=11, name="Witch Doctor"), dict(id=211, name="Witch Doctor"),
                              dict(id=12, name="Warrior"), dict(id=13, name="Imp"), dict(id=14, name="Skulker"),
                              dict(id=300, name="Forever Only")]}
        self.assertEqual(dmb.mana_creatures(catalog, dmb.unit_classes(DUMP)),
                         [("Temple", 11, "Witch Doctor"), ("Temple", 211, "Witch Doctor"), ("Temple", 13, "Imp")])

    def test_lines_have_a_header(self):
        out = dmb.lines(DUMP, {"Temple": [dict(id=13, name="Imp")]})
        self.assertTrue(all(line.startswith("#") for line in out[:-1]))
        self.assertEqual(out[-1], "Temple|13|Imp")


if __name__ == "__main__":
    unittest.main()
