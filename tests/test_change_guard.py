"""tests/change_guard.py: model and script changes come with a test change or a stated reason."""
import unittest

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
        self.assertEqual(cg.missing_tests(["docs/x.md", "addon/ForeverProtLogger/Core.lua", "model/x.yaml"], []), [])


if __name__ == "__main__":
    unittest.main()
