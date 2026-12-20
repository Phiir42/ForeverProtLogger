"""tools/changed_parts.py: which CI jobs a change needs."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import changed_parts


class Parts(unittest.TestCase):
    def test_an_addon_change_with_its_changelog_is_lua_only(self):
        self.assertEqual(changed_parts.parts(["addon/ForeverProtLogger/Rotation.lua",
                                              "addon/ForeverProtLogger/ForeverProtLogger.toc", "CHANGELOG.md"]),
                         {"python": False, "lua": True, "score_build": False, "windows": False})

    def test_docs_alone_need_neither(self):
        self.assertEqual(changed_parts.parts(["docs/user-guide.md", "README.md"]),
                         {"python": False, "lua": False, "score_build": False, "windows": False})

    def test_code_tests_config_and_the_workflow_are_python(self):
        for name in ("pipeline/fpl_service.py", "tests/test_addon.py", "config/constants.yaml",
                     ".github/workflows/tests.yml", "requirements.lock", "tools/deploy.ps1"):
            found = changed_parts.parts([name])
            self.assertEqual((found["python"], found["lua"], found["score_build"]),
                             (True, False, not name.startswith("tests/")), name)
        self.assertEqual(changed_parts.parts([".luacheckrc"]),
                         {"python": False, "lua": True, "score_build": True, "windows": False})

    def test_windows_tests_run_on_a_pull_request_for_service_and_pipeline_code(self):
        # The PC service runs pipeline/ on Windows with Python 3.11; PR 447's timeout hang happened only there.
        for name in ("pipeline/fpl_service.py", "pipeline/child_process.py", "pipeline/build_item_scores.py",
                     "tools/deploy.ps1", "tools/install-refresh-task.ps1", "requirements.lock",
                     ".github/workflows/tests.yml"):
            self.assertTrue(changed_parts.parts([name])["windows"], name)
        for name in ("model/pull_sim.py", "tests/test_fpl_service.py", "config/constants.yaml",
                     "addon/ForeverProtLogger/Rotation.lua", "docs/user-guide.md", "pipeline/README.md",
                     "tools/score_compare.py", "requirements-dev.lock"):
            self.assertFalse(changed_parts.parts([name])["windows"], name)

    def test_the_workflow_reads_every_part(self):
        import yaml
        workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8"))
        jobs = workflow["jobs"]
        self.assertEqual(set(jobs["changes"]["outputs"]), set(changed_parts.parts([])))
        windows = jobs["windows"]
        self.assertEqual({entry["os"] for entry in windows["strategy"]["matrix"]["include"]}, {"windows-latest"})
        self.assertIn("github.event_name == 'pull_request' && needs.changes.outputs.windows == 'true'",
                      windows["if"])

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
