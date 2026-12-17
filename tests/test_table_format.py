"""The format number on the tables the PC writes: the scripts and the addon agree on it, the addon sets aside a
table in another format and says so in /fpl status, and the PC's own readers refuse one."""
import re
import tempfile
import unittest
from pathlib import Path

import checkout_paths  # noqa: F401
from harness import Game
from pipeline import generated, lua_data

ROOT = Path(__file__).resolve().parents[1]


class TableFormat(unittest.TestCase):
    def test_scripts_and_addon_use_the_same_numbers(self):
        text = (ROOT / "addon" / "ForeverProtLogger" / "ForeverProtLogger.lua").read_text(encoding="utf-8")
        listed = re.search(r"U\.TABLE_FORMATS = \{(.*?)\}\n", text, re.S).group(1)
        addon = {name: int(n) for name, n in re.findall(r'\{ "(\w+)", (\d+) \}', listed)}
        self.assertEqual(addon, generated.TABLE_FORMATS)

    def test_a_written_table_carries_its_format(self):
        text = generated.table_file("FPLAdvice", "pipeline/advice_data.py", {"level": 52})
        self.assertTrue(text.startswith("-- Generated locally by pipeline/advice_data.py\nFPLAdvice = {"))
        self.assertEqual(lua_data.assigned(text, "FPLAdvice"), {"format": 1, "level": 52})

    def test_the_readers_refuse_another_format(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "RotationData.lua"
            path.write_text("FPLRotationData = {profiles={}}\n", encoding="utf-8")
            self.assertEqual(lua_data.read_table(path, "FPLRotationData"), {"profiles": {}})   # before formats
            path.write_text(generated.table_file("FPLRotationData", "test", {"profiles": []}), encoding="utf-8")
            self.assertEqual(lua_data.read_table(path, "FPLRotationData")["format"], 1)
            path.write_text("FPLRotationData = {format=99, profiles={}}\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "format 99"):
                lua_data.read_table(path, "FPLRotationData")
            with self.assertRaisesRegex(ValueError, "no table"):
                lua_data.read_table(path, "FPLAdvice")

    def test_the_addon_sets_aside_a_table_in_another_format(self):
        g = Game(prelude='FPLAdvice = { format = 99, character_guid = "x" }\n'
                        'FPLGearScores = { format = 1, profiles = {} }\nFPLRotationData = { profiles = {} }').login()
        self.assertIsNone(g.G.FPLAdvice)
        self.assertIsNotNone(g.G.FPLGearScores)
        self.assertIsNotNone(g.G.FPLRotationData)                  # no format field: written before formats
        status = "\n".join(g.slash("/fpl"))
        self.assertIn("FPLAdvice set aside: it has format 99 and this version reads format 1", status)
        self.assertNotIn("FPLGearScores set aside", status)
        self.assertEqual(g.errors, [])


if __name__ == "__main__":
    unittest.main()
