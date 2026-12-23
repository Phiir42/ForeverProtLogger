"""tools/restore_addon.py and the copies and the hold in pipeline/table_install.py."""
import contextlib
import io
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from private_home import setUpModule  # noqa: F401  (its own inputs/auto and settings)
from pipeline import locations, pc_service, table_install
from tools import restore_addon


class RestoreAddon(unittest.TestCase):
    def setUp(self):
        game = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sv = game / "WTF" / "Account" / "1" / "SavedVariables" / "ForeverProtLogger.lua"
        self.dest = table_install.addon_dir(self.sv)
        self.dest.mkdir(parents=True)
        self.enterContext(mock.patch.object(pc_service, "WORK", locations.WORK))
        self.enterContext(mock.patch.object(pc_service, "saved_variables", return_value=str(self.sv)))
        self.addCleanup(lambda: shutil.rmtree(locations.WORK / "kept-addons", ignore_errors=True))
        self.addCleanup(lambda: table_install.hold_file().unlink(missing_ok=True))

    def install(self, build, table="1"):
        for name, text in (("A.lua", build), ("RotationData.lua", table),
                           ("ForeverProtLogger.toc", f"## Version: 1\n## X-Build: {build}\nA.lua\nRotationData.lua\n")):
            (self.dest / name).write_text(text, encoding="utf-8")

    def update(self, build):
        """The service finds a new addon and installs it."""
        def deploy(_dest):
            self.install(build)
            return True, ""
        with mock.patch.object(pc_service, "addon_differs", side_effect=[["A.lua"], []]), \
                mock.patch.object(pc_service, "deploy", side_effect=deploy) as called:
            pc_service.deploy_if_needed(self.dest, {}, [])
        return called

    def command(self, *args):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["restore_addon.py", *args]), contextlib.redirect_stdout(out):
            return restore_addon.main(), out.getvalue()

    def test_restore_holds_back_both_writers_until_resume(self):
        self.install("aaa1", table="old")
        self.update("bbb2")
        self.assertEqual(self.command()[0], 0)
        self.assertEqual((self.dest / "A.lua").read_text(), "aaa1")
        self.assertEqual((self.dest / "RotationData.lua").read_text(), "old")
        self.update("ccc3").assert_not_called()
        table = self.sv.parent / "RotationData.lua"
        table.parent.mkdir(parents=True)
        table.write_text("new")
        self.assertTrue(table_install.install_tables(self.sv, [table])[0])
        self.assertEqual((self.dest / "RotationData.lua").read_text(), "old")
        with mock.patch.object(pc_service, "deploy", return_value=(True, "")) as deploy:
            self.assertEqual(self.command("--resume")[0], 0)
        deploy.assert_called_once()
        table_install.install_tables(self.sv, [table])
        self.assertEqual((self.dest / "RotationData.lua").read_text(), "new")

    def test_one_copy_for_each_build_and_only_the_newest_stay(self):
        for i in range(table_install.KEPT + 2):
            self.install(f"b{i}")
            table_install.keep_addon(self.dest)
            table_install.keep_addon(self.dest)
            os.utime(table_install.kept_addons()[0].parent / f"b{i}", (i + 1, i + 1))
        self.assertEqual([p.name for p in table_install.kept_addons()][0], f"b{table_install.KEPT + 1}")
        self.assertLessEqual(len(table_install.kept_addons()), table_install.KEPT)

    def test_a_failed_deploy_does_not_replace_the_good_copy(self):
        def half(_dest):
            (self.dest / "A.lua").write_text("bbb2")
            return False, "stopped"
        self.install("aaa1")
        state = {}
        with mock.patch.object(pc_service, "addon_differs", return_value=["A.lua"]), \
                mock.patch.object(pc_service, "deploy", side_effect=half):
            for _ in range(2):
                pc_service.deploy_if_needed(self.dest, state, [])
        self.assertEqual((table_install.kept_addons()[0] / "A.lua").read_text(), "aaa1")

    def test_a_failed_restore_changes_nothing(self):
        self.install("aaa1")
        self.update("bbb2")
        with mock.patch.object(table_install, "replace", side_effect=PermissionError("in use")):
            self.assertEqual(self.command()[0], 1)
        self.assertEqual((self.dest / "A.lua").read_text(), "bbb2")
        self.assertFalse(table_install.hold_file().exists())

    def test_a_restore_waits_for_a_running_deploy(self):
        self.install("aaa1")
        self.update("bbb2")
        with mock.patch.object(table_install.child_process, "only_one", side_effect=BlockingIOError("held")):
            self.assertEqual(self.command()[0], 1)
        self.assertEqual((self.dest / "A.lua").read_text(), "bbb2")

    def test_an_unknown_copy_changes_nothing(self):
        self.install("aaa1")
        self.assertEqual(self.command("--copy", "zzz")[0], 1)
        self.assertFalse(table_install.hold_file().exists())


if __name__ == "__main__":
    unittest.main()
