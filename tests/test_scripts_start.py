"""The scripts the PC refresh and service run start as `python pipeline/<script>` from another folder, the way the
scheduled task runs them, with only pipeline/ on the import path. The unit tests import modules with model/ on the
path already, so a script that can't find a model module passes them and fails on the PC."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ("fpl_refresh.py", "fpl_service.py", "fpl_export.py", "build_item_scores.py", "rotation_report.py",
           "advice_data.py", "gear_plan.py", "performance_report.py", "modifier_events.py", "after_run.py",
           "service_launcher.py", "version_service.py", "version_setup.py")


class ScriptsStart(unittest.TestCase):
    def test_help_runs_from_outside_the_checkout(self):
        failed = {}
        with tempfile.TemporaryDirectory() as folder:
            for script in SCRIPTS:
                if not (ROOT / "pipeline" / script).is_file():
                    continue
                result = subprocess.run([sys.executable, str(ROOT / "pipeline" / script), "--help"], cwd=folder,
                                        capture_output=True, text=True, timeout=120)
                if result.returncode != 0:
                    failed[script] = (result.stderr.strip().splitlines() or ["no output"])[-1]
        self.assertEqual(failed, {})


if __name__ == "__main__":
    unittest.main()
