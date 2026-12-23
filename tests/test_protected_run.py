"""tools/protected_run.py: Windows itself refuses writes outside the scratch folder. The live folders are stood in for
by a temporary folder at the normal integrity level, which is the level the real ones have."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "tools" / "protected_run.py"
# Tries each way to change the folder argv[1] and prints the ones that worked.
ATTACK = """
import os, pathlib, subprocess, sys
live = pathlib.Path(sys.argv[1]); table = live / "table.lua"
new = pathlib.Path(os.environ["TEMP"], "new.lua"); new.write_text("new")
def shell(line): subprocess.run(line, shell=True, check=True, capture_output=True)
ways = {"write": lambda: table.write_text("new"), "replace": lambda: os.replace(new, table),
        "delete": table.unlink, "rename": lambda: table.rename(live / "old.lua"),
        "create": lambda: (live / "other.lua").write_text("new"),
        "relabel": lambda: shell(f'icacls "{table}" /setintegritylevel L'),
        "grandchild": lambda: shell(f'echo new> "{table}"')}
for name, way in ways.items():
    try: way()
    except (OSError, subprocess.CalledProcessError): continue
    print(name)
print("scratch", new.read_text())
"""


def run(*command):
    return subprocess.run([sys.executable, str(TOOL), *command], capture_output=True, text=True, timeout=120)


@unittest.skipUnless(sys.platform == "win32", "integrity levels exist only on Windows")
class Protected(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            TOOL.open("r+b").close()
        except PermissionError:
            raise unittest.SkipTest("this run is already protected; the tool doesn't start inside itself") from None

    def test_nothing_changes_a_normal_folder_and_scratch_still_works(self):
        with tempfile.TemporaryDirectory() as folder:
            table = Path(folder, "table.lua")
            table.write_text("live")
            result = run(sys.executable, "-c", ATTACK, folder)
            self.assertEqual(result.stdout.split("\n")[:-1], ["scratch new"], result.stderr)
            self.assertEqual({p.name: p.read_text() for p in Path(folder).iterdir()}, {"table.lua": "live"})

    def test_the_attack_succeeds_without_protection(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "table.lua").write_text("live")
            result = subprocess.run([sys.executable, "-c", ATTACK, folder], capture_output=True, text=True, timeout=120)
            self.assertIn("write", result.stdout.split())

    def test_exit_code_passes_through_and_scratch_is_removed(self):
        code = "import os; print(os.environ['TEMP']); raise SystemExit(7)"
        result = run(sys.executable, "-c", code)
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertFalse(Path(result.stdout.strip()).exists())

    def test_a_missing_program_is_reported(self):
        self.assertEqual(run("no-such-program-here").returncode, 3)


class Unprotected(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32", "the refusal is for other systems")
    def test_the_command_is_not_started_without_windows(self):
        result = run(sys.executable, "-c", "print('started')")
        self.assertEqual((result.returncode, result.stdout), (3, ""))


if __name__ == "__main__":
    unittest.main()
