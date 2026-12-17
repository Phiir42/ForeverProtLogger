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
                         {"python": False, "lua": True})

    def test_docs_alone_need_neither(self):
        self.assertEqual(changed_parts.parts(["docs/user-guide.md", "README.md"]), {"python": False, "lua": False})

    def test_code_tests_config_and_the_workflow_are_python(self):
        for name in ("pipeline/fpl_service.py", "tests/test_addon.py", "config/constants.yaml",
                     ".github/workflows/tests.yml", "requirements.lock", "tools/deploy.ps1"):
            self.assertEqual(changed_parts.parts([name]), {"python": True, "lua": False}, name)
        self.assertEqual(changed_parts.parts([".luacheckrc"]), {"python": False, "lua": True})

    def test_an_unknown_base_runs_everything(self):
        self.assertIsNone(changed_parts.changed(""))
        self.assertIsNone(changed_parts.changed("0" * 40))


if __name__ == "__main__":
    unittest.main()
