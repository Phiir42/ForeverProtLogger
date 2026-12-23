"""tools/restore_addon.py and the copies and the hold in pipeline/table_install.py."""
import contextlib
import io
import os
from pathlib import Path
import shutil
import subprocess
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
        self.state = {}
        self.enterContext(mock.patch.object(pc_service, "WORK", locations.WORK))
        self.enterContext(mock.patch.object(pc_service, "saved_variables", return_value=str(self.sv)))
        self.addCleanup(lambda: shutil.rmtree(locations.WORK / "kept-addons", ignore_errors=True))
        self.addCleanup(lambda: table_install.hold_file().unlink(missing_ok=True))

    def install(self, build, table="1"):
        for name, text in (("A.lua", build), ("RotationData.lua", table),
                           ("ForeverProtLogger.toc", f"## Version: 1\n## X-Build: {build}\nA.lua\nRotationData.lua\n")):
            (self.dest / name).write_text(text, encoding="utf-8")

    def update(self, build, head="0ld", changed="addon/A.lua", deploy=None):
        """The service on commit head takes a commit that changes one file, and installs the addon if it differs."""
        def install(_dest):
            self.install(build)
            return True, ""
        def git(*args):
            return subprocess.CompletedProcess(args, 0, f"{changed}\0" if args[0] == "diff" else head, "")
        differ = [["A.lua"], []] if changed.startswith("addon/") else [[]]
        with mock.patch.object(pc_service, "addon_differs", side_effect=differ), \
                mock.patch.object(pc_service, "pending", return_value=(head, "new")), \
                mock.patch.object(pc_service, "git", git), \
                mock.patch.object(pc_service, "apply_update", return_value=pc_service.KEPT), \
                mock.patch.object(pc_service, "deploy", side_effect=deploy or install) as called:
            pc_service.checkout_update(self.dest, self.state, lambda: None)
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
        self.install("b")
        for i in range(table_install.KEPT + 2):
            table_install.keep_addon(self.dest, f"b{i}")
            table_install.keep_addon(self.dest, f"b{i}")
            os.utime(table_install.kept_addons()[0].parent / f"b{i}", (i + 1, i + 1))
        self.assertEqual([p.name for p in table_install.kept_addons()][0], f"b{table_install.KEPT + 1}")
        self.assertLessEqual(len(table_install.kept_addons()), table_install.KEPT)

    def test_a_failed_deploy_does_not_replace_the_good_copy(self):
        def half(_dest):
            (self.dest / "A.lua").write_text("bbb2")
            return False, "stopped"
        self.install("aaa1")
        for _ in range(2):
            self.update("bbb2", deploy=half)
        self.assertEqual((table_install.kept_addons()[0] / "A.lua").read_text(), "aaa1")

    def test_advice_goes_back_after_an_update_of_the_builds_alone(self):
        self.install("aaa1", table="good advice")
        self.update("aaa1", changed="model/x.py").assert_not_called()
        self.install("aaa1", table="bad advice")                # the next build, with the same addon
        self.update("aaa1", head="bad", changed="docs/x.md")    # keeps nothing
        self.assertEqual([p.name for p in table_install.kept_addons()], ["0ld"])
        self.assertEqual(self.command()[0], 0)
        self.assertEqual((self.dest / "RotationData.lua").read_text(), "good advice")
        self.update("ccc3", head="0ld")                         # the restored files are not kept as that commit's
        self.assertEqual(self.command()[0], 1)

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
        self.assertIn("No copies are kept yet", self.command("--list")[1])
        self.assertEqual(self.command("--copy", "zzz")[0], 1)
        self.assertFalse(table_install.hold_file().exists())


if __name__ == "__main__":
    unittest.main()
