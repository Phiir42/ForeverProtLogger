"""pipeline/table_install.py: the addon folder found from the save file, and the files a .toc loads."""
import tempfile
import unittest
from pathlib import Path

import checkout_paths  # noqa: F401
from pipeline import table_install


class Paths(unittest.TestCase):
    def test_addon_folder_from_the_save_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            sv = Path(tmp) / "_forever_" / "WTF" / "Account" / "1#1" / "SavedVariables" / "ForeverProtLogger.lua"
            self.assertEqual(table_install.addon_dir(sv),
                             (Path(tmp) / "_forever_" / "Interface" / "AddOns" / "ForeverProtLogger").resolve())

    def test_toc_files_skip_metadata_comments_and_blank_lines(self):
        toc = "## Version: 1\n# ItemScoreData.lua is added by deploy.ps1\n\nA.lua\r\n  B.lua  \nRotationData.lua\n"
        self.assertEqual(table_install.toc_files(toc), ["A.lua", "B.lua", "RotationData.lua"])

    def test_installed_toc_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            sv = Path(tmp) / "g" / "WTF" / "Account" / "1" / "SavedVariables" / "x.lua"
            self.assertIsNone(table_install.toc_entries(sv))
            addon = table_install.addon_dir(sv)
            addon.mkdir(parents=True)
            (addon / "ForeverProtLogger.toc").write_text("\ufeff## Title: x\nA.lua\nAdviceData.lua\n", encoding="utf-8")
            self.assertEqual(table_install.toc_entries(sv), {"A.lua", "AdviceData.lua"})


if __name__ == "__main__":
    unittest.main()
