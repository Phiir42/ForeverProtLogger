"""pipeline/game_paths.py: game folders derived from forever_root, the SavedVariables file found under any
account, and config/local.yaml over the tracked settings."""
import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import checkout_paths  # noqa: F401
from pipeline import combatlog_lines, game_paths


class GamePaths(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))

    def save(self, account, mtime):
        path = self.tmp / "WTF" / "Account" / account / "SavedVariables" / game_paths.SV_NAME
        path.parent.mkdir(parents=True)
        path.write_text("ForeverProtLoggerDB = {}\n", encoding="utf-8")
        os.utime(path, (mtime, mtime))
        return path

    def test_paths_follow_the_game_folder(self):
        paths = game_paths.complete({"paths": {"forever_root": str(self.tmp)}}, {})["paths"]
        root = str(self.tmp).replace("\\", "/")
        self.assertEqual(paths["addons_dir"], root + "/Interface/AddOns")
        self.assertEqual(paths["combat_logs_dir"], root + "/Logs")
        self.assertEqual(paths["combat_log_archive"], root + "/Logs/warcraftlogsarchive")
        self.assertIn("/WTF/Account/<account>/SavedVariables/", paths["saved_variables"])   # no save yet

    def test_the_newest_save_of_any_account(self):
        self.save("111#1", 1000)
        newest = self.save("222#1", 2000)
        self.assertEqual(game_paths.saved_variables_file(self.tmp), newest)

    def test_the_account_with_the_characters_folder_wins(self):
        mine = self.save("111#1", 1000)
        (mine.parent.parent / "91" / "Tank-Realm").mkdir(parents=True)
        self.save("222#1", 2000)                                   # another player on the same PC, saved later
        self.assertEqual(game_paths.saved_variables_file(self.tmp, dict(name="Tank", realm_folder="91")), mine)
        other = game_paths.saved_variables_file(self.tmp, dict(name="Other", realm_folder="91"))
        self.assertEqual(other.parent.parent.name, "222#1")       # no account has the folder: the newest

    def test_set_paths_and_local_settings_win(self):
        consts = {"paths": {"forever_root": str(self.tmp), "combat_logs_dir": "D:/logs"},
                  "character": {"name": "A", "guid": "g"}}
        local = {"paths": {"saved_variables": "D:/sv.lua"}, "character": {"name": "B"}}
        out = game_paths.complete(consts, local)
        self.assertEqual(out["paths"]["combat_logs_dir"], "D:/logs")
        self.assertEqual(out["paths"]["saved_variables"], "D:/sv.lua")
        self.assertEqual(out["character"], {"name": "B", "guid": "g"})

    def test_watcher_and_service_follow_the_same_local_settings(self):
        from pipeline import fpl_common, pc_service as fpl_service

        save = self.save("test", 1000)
        local = {"paths": {"forever_root": self.tmp.as_posix()}}
        with mock.patch.object(game_paths, "local_settings", return_value=local), \
                mock.patch.object(game_paths.locations, "record_path", return_value=self.tmp / "absent"), \
                mock.patch.object(game_paths.locations, "there", return_value=False):
            self.assertEqual(Path(fpl_service.saved_variables()), save)
            paths = fpl_common.load_constants()["paths"]
            self.assertEqual(Path(paths["saved_variables"]), save)
            self.assertEqual(Path(paths["addons_dir"]), self.tmp / "Interface" / "AddOns")
            explicit = self.tmp / "constants.yaml"
            explicit.write_text("paths: {saved_variables: fixture.lua}", encoding="utf-8")
            self.assertEqual(fpl_common.load_constants(str(explicit))["paths"]["saved_variables"], "fixture.lua")

    def test_an_installed_version_cannot_fall_back_to_local_game_paths(self):
        record = self.tmp / "installation.json"
        local = {"paths": {"forever_root": str(self.tmp / "wrong")}}
        with (mock.patch.object(game_paths.locations, "record_path", return_value=record),
              mock.patch.object(game_paths.locations, "there", return_value=True),
              mock.patch.object(game_paths, "local_settings", return_value=local)):
            for text in (None, "{}", "[]", '{"paths":[]}'):
                if text:
                    record.write_text(text)
                with self.subTest(text=text), self.assertRaises(OSError):
                    game_paths.configured()
            record.write_text('{"paths":{"forever_root":"D:/fixed"}}')
            self.assertEqual(game_paths.configured()["paths"]["forever_root"], "D:/fixed")

    def test_worker_setting_must_be_a_positive_integer(self):
        for value, expected in ((False, None), (True, None), (0, None), (-2, None), ("4", None), (4, 4)):
            with self.subTest(value=value), mock.patch.object(game_paths, "local_settings",
                                                             return_value={"compute": {"workers": value}}):
                self.assertEqual(game_paths.workers(), expected)

    def test_local_file(self):
        self.assertEqual(game_paths.local_settings(self.tmp / "none.yaml"), {})
        (self.tmp / "local.yaml").write_text("paths:\n  forever_root: D:/wow\n", encoding="utf-8")
        self.assertEqual(game_paths.local_settings(self.tmp / "local.yaml"), {"paths": {"forever_root": "D:/wow"}})

    def test_the_tracked_constants_name_no_account(self):
        text = (Path(combatlog_lines.REPO) / "config" / "constants.yaml").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"WTF/Account/\d")
        self.assertIn("saved_variables", combatlog_lines.read_constants()["paths"])


if __name__ == "__main__":
    unittest.main()
