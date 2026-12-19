"""tests/change_guard.py: model and script changes come with a test change or a stated reason."""
import subprocess
import tempfile
import unittest
from pathlib import Path

import checkout_paths  # noqa: F401
import change_guard as cg


class ChangeGuard(unittest.TestCase):
    def test_code_without_a_test_change_is_refused(self):
        self.assertEqual(cg.missing_tests(["model/pull_sim.py", "CHANGELOG.md"], ["Fix it"]), ["model/pull_sim.py"])

    def test_a_test_change_or_a_stated_reason_passes(self):
        self.assertEqual(cg.missing_tests(["pipeline/a.py", "tests/test_a.py"], [""]), [])
        self.assertEqual(cg.missing_tests(["pipeline/a.py"], ["Docstring\n\nNo-test-change: wording only"]), [])

    def test_an_empty_reason_does_not_count(self):
        self.assertEqual(cg.missing_tests(["pipeline/a.py"], ["No-test-change:   "]), ["pipeline/a.py"])

    def test_other_files_need_nothing(self):
        self.assertEqual(cg.missing_tests(["docs/x.md", "addon/ForeverProtLogger/ForeverProtLogger.toc",
                                           "model/x.yaml"], []), [])

    def test_addon_lua_needs_a_test_change_too(self):
        # Lua that changes advice, score display or combat cues ships with a regression test of the changed behaviour
        # (Chris, 19 December 2026); the mock client tests are the only check that runs it.
        lua = "addon/ForeverProtLogger/ItemScores.lua"
        self.assertEqual(cg.missing_tests([lua, "CHANGELOG.md"], ["Fix it"]), [lua])
        self.assertEqual(cg.missing_tests([lua, "tests/test_item_scores.py"], [""]), [])
        self.assertEqual(cg.missing_tests([lua], ["Comment\n\nNo-test-change: comment only"]), [])


class ChangedPaths(unittest.TestCase):
    def repo(self):
        root = Path(tempfile.mkdtemp())
        run = lambda *a: subprocess.run(["git", *a], cwd=root, check=True, capture_output=True)
        run("init", "-q")
        run("config", "user.email", "t@example.invalid")
        run("config", "user.name", "t")
        (root / "a.txt").write_text("a")
        run("add", ".")
        run("commit", "-qm", "base")
        base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()
        (root / "pipeline").mkdir()
        (root / "pipeline" / "a b.py").write_text("x = 1\n")
        (root / "pipeline" / "caf\u00e9.py").write_text("x = 1\n")
        run("add", ".")
        run("commit", "-qm", "change")
        return root, base

    def test_names_with_spaces_and_other_letters_are_read_whole(self):
        root, base = self.repo()
        paths, _ = cg.changes(base, root)
        self.assertEqual(sorted(paths), ["pipeline/a b.py", "pipeline/caf\u00e9.py"])
        self.assertEqual(cg.missing_tests(paths, ["change"]), sorted(paths))

    def test_a_failed_git_command_stops_the_check(self):
        root, _ = self.repo()
        with self.assertRaises(RuntimeError):
            cg.changes("0123456789abcdef0123456789abcdef01234567", root)


if __name__ == "__main__":
    unittest.main()
