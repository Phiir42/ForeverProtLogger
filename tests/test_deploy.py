"""tools/deploy.ps1 and the key bindings (addon/ForeverProtLogger/Bindings.xml)."""
import json
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from harness import ADDON_DIR, Game
from private_home import addon_checkout

BINDINGS = Path(ADDON_DIR) / "Bindings.xml"


class Deploy(unittest.TestCase):
    """These run before each update, in the checkout or version that is being updated. The script runs from a checkout of
    its own, so that they don't depend on which installation the real one belongs to."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo, self.env = addon_checkout(Path(folder.name))

    @unittest.skipUnless(shutil.which("pwsh") or shutil.which("powershell"), "needs PowerShell")
    def test_damaged_trial_bounds_do_not_allow_deployment(self):
        dest = self.repo.parent / "outside"
        record = self.repo / "inputs" / "auto" / "installation.json"
        record.parent.mkdir(parents=True)
        shell = shutil.which("pwsh") or shutil.which("powershell")
        record.write_text(json.dumps({"addon": str(dest), "within": []}))
        result = subprocess.run([shell, "-NoProfile", "-File", str(self.repo / "tools" / "deploy.ps1"),
                                 "-Destination", str(dest)], env=self.env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("trial folder", result.stderr)
        self.assertFalse(dest.exists())

    @unittest.skipUnless(shutil.which("pwsh") or shutil.which("powershell"), "needs PowerShell")
    def test_copies_every_toc_file_and_the_bindings(self):
        shell = shutil.which("pwsh") or shutil.which("powershell")
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "ForeverProtLogger"
            missing = Path(tmp) / "none.lua"
            missing.write_text("-- stand-in\n", encoding="utf-8")
            subprocess.run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            str(self.repo / "tools" / "deploy.ps1"),
                            "-Destination", str(dest), "-ScoreData", str(missing), "-RotationData", str(missing),
                            "-AdviceData", str(missing)],
                           capture_output=True, check=True, env=self.env)
            toc = (Path(ADDON_DIR) / "ForeverProtLogger.toc").read_text(encoding="utf-8").splitlines()
            listed = [line for line in toc if line and not line.startswith("#")]
            for name in listed + ["Bindings.xml"]:
                self.assertTrue((dest / name).is_file(), name)
            # the generated tables are copied and listed after the addon's own files, in this order
            installed = (dest / "ForeverProtLogger.toc").read_text(encoding="utf-8").split()
            tables = ["ItemScoreData.lua", "RotationData.lua", "AdviceData.lua", "RunReviewData.lua",
                      "ServiceHealthData.lua"]
            self.assertEqual(installed[-5:], tables)
            for name in tables[:3]:
                self.assertEqual((dest / name).read_text(encoding="utf-8"), "-- stand-in\n", name)
            # without a review yet, an empty one is installed so the after-run report can replace it later
            for name in ("RunReviewData.lua", "ServiceHealthData.lua"):
                self.assertTrue((dest / name).read_text(encoding="utf-8").startswith("--"), name)
            # a second deploy over the installed addon, without new tables, keeps them listed and leaves no staging
            subprocess.run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            str(self.repo / "tools" / "deploy.ps1"), "-Destination", str(dest),
                            "-ScoreData", str(missing)], capture_output=True, check=True, env=self.env)
            self.assertEqual((dest / "ForeverProtLogger.toc").read_text(encoding="utf-8").split()[-5:], tables)
            self.assertEqual(list(dest.glob(".deploy-staging*")), [])
            # the installed .toc names the checkout's commit right after the version, once after two deploys
            commit = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "--short=12", "HEAD"], capture_output=True,
                                    text=True, check=True).stdout.strip()
            lines = (dest / "ForeverProtLogger.toc").read_text(encoding="utf-8").splitlines()
            builds = [line for line in lines if line.startswith("## X-Build:")]
            self.assertEqual(len(builds), 1, builds)
            self.assertRegex(builds[0], rf"^## X-Build: {commit}(-modified)?$")
            self.assertTrue(lines[lines.index(builds[0]) - 1].startswith("## Version:"))


    @unittest.skipUnless(shutil.which("pwsh") or shutil.which("powershell"), "needs PowerShell")
    def test_the_staging_folder_of_another_run_stays_until_that_run_has_ended(self):
        """Windows can fail to say whether a process runs. No process has the number 99999999."""
        shell = shutil.which("pwsh") or shutil.which("powershell")
        dest = self.repo.parent / "ForeverProtLogger"
        other = dest / ".deploy-staging-99999999"
        other.mkdir(parents=True)
        for answer, stays in (("function Get-Process { throw 'no answer' }; ", True), ("", False)):
            subprocess.run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                            f"{answer}& '{self.repo / 'tools' / 'deploy.ps1'}' -Destination '{dest}'"],
                           capture_output=True, check=True, env=self.env)
            self.assertEqual([p.name for p in dest.glob(".deploy-staging*")], [other.name] * stays)


class Bindings(unittest.TestCase):
    def test_bindings_toggle_the_panel_and_open_settings(self):
        g = Game(prelude="Settings = nil").login()
        root = ET.parse(BINDINGS).getroot()
        names = [b.get("name") for b in root.findall("Binding")]
        self.assertEqual(names, ["FPL_TOGGLE_PANEL", "FPL_OPEN_SETTINGS"])
        for name in names:
            self.assertTrue(g.G["BINDING_NAME_" + name])
        self.assertEqual(g.G.BINDING_HEADER_FPL, "ForeverProtLogger")
        frame = g.ns.rotation.R.ui.frame
        shown = frame.IsShown(frame)
        g.lua.execute(root.find("Binding[@name='FPL_TOGGLE_PANEL']").text)
        self.assertNotEqual(frame.IsShown(frame), shown)
        g.lua.execute("FPLTestOpened = false; FPLOptions.open = function() FPLTestOpened = true end")
        g.lua.execute(root.find("Binding[@name='FPL_OPEN_SETTINGS']").text)
        self.assertTrue(g.G.FPLTestOpened)


if __name__ == "__main__":
    unittest.main()
