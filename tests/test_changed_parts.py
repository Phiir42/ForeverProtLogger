"""tools/changed_parts.py: which CI jobs a change needs."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import changed_parts


class Parts(unittest.TestCase):
    def test_an_addon_change_with_its_changelog_is_lua_only(self):
        self.assertEqual(changed_parts.parts(["addon/ForeverProtLogger/Rotation.lua",
                                              "addon/ForeverProtLogger/ForeverProtLogger.toc", "CHANGELOG.md"]),
                         {"python": False, "lua": True, "score_build": False})

    def test_docs_alone_need_neither(self):
        self.assertEqual(changed_parts.parts(["docs/user-guide.md", "README.md"]),
                         {"python": False, "lua": False, "score_build": False})

    def test_code_tests_config_and_the_workflow_are_python(self):
        for name in ("pipeline/fpl_service.py", "tests/test_addon.py", "config/constants.yaml",
                     ".github/workflows/tests.yml", "requirements.lock", "tools/deploy.ps1"):
            self.assertEqual(changed_parts.parts([name]),
                             {"python": True, "lua": False, "score_build": not name.startswith("tests/")}, name)
        self.assertEqual(changed_parts.parts([".luacheckrc"]), {"python": False, "lua": True, "score_build": True})

    def test_the_score_comparison_is_skipped_only_for_allowlisted_files(self):
        # The comparison builds the score table from Python and config; it never runs the addon. Only addon Lua, the
        # TOC, tests and documentation are known not to reach it (Chris, 19 December 2026). Anything else keeps it.
        skip = ["addon/ForeverProtLogger/ItemScores.lua", "addon/ForeverProtLogger/ForeverProtLogger.toc",
                "tests/test_item_scores.py", "tests/fixtures/x.json", "docs/user-guide.md", "workflow/HANDOFF.md",
                "CHANGELOG.md", "AGENTS.md"]
        self.assertFalse(changed_parts.parts(skip)["score_build"])
        for name in ("model/pull_sim.py", "pipeline/build_item_scores.py", "config/consumables.yaml",
                     "tools/score_compare.py", "requirements.lock", "addon/ForeverProtLogger/Bindings.xml",
                     ".luacheckrc", "config/notes.md", ".github/workflows/tests.yml", "inputs/x.json"):
            self.assertTrue(changed_parts.parts([*skip, name])["score_build"], name)
        self.assertFalse(changed_parts.parts([])["score_build"])

    def test_capture_and_serialization_lua_is_named(self):
        self.assertEqual(changed_parts.capture(["addon/ForeverProtLogger/Snapshots.lua",
                                                 "addon/ForeverProtLogger/ItemScores.lua"]),
                         ["addon/ForeverProtLogger/Snapshots.lua"])

    def test_an_unknown_base_runs_everything(self):
        self.assertIsNone(changed_parts.changed(""))
        self.assertIsNone(changed_parts.changed("0" * 40))


if __name__ == "__main__":
    unittest.main()
