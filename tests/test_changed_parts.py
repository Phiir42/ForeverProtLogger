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
        for name in ("model/pull_sim.py", "tests/test_run_mana.py", "config/constants.yaml",
                     "addon/ForeverProtLogger/Rotation.lua", "docs/user-guide.md", "pipeline/README.md",
                     "pipeline/run_mana.py", "pipeline/disagreement_report.py"):
            self.assertFalse(changed_parts.parts([name])["windows"], name)

    def test_paths_and_processes_still_run_windows(self):
        for name in ("tests/test_fpl_service.py", "tools/score_compare.py", "requirements-dev.lock",
                     "pipeline/unknown.py", "pipeline/paired_build.py", "tests/test_deploy.py"):
            self.assertTrue(changed_parts.parts(["pipeline/run_mana.py", name])["windows"], name)

    def test_short_suites_are_limited_to_known_inputs(self):
        self.assertEqual(changed_parts.suite(["README.md", "docs/tools/help.md"]), "docs")
        lua = ["addon/ForeverProtLogger/Events.lua", "CHANGELOG.md", "tests/test_addon.py"]
        self.assertEqual(changed_parts.suite(lua), "addon")
        for name in ("tests/test_new.py", "tests/fixtures/save.lua", "docs/script.py", "model/score.py"):
            self.assertEqual(changed_parts.suite(lua + [name]), "full")
        self.assertEqual(changed_parts.suite(None), "full")

    def test_the_workflow_reads_every_part(self):
        import yaml
        workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8"))
        jobs = workflow["jobs"]
        self.assertTrue(set(changed_parts.parts([])) <= set(jobs["changes"]["outputs"]))
        self.assertEqual(set(jobs), {"changes", "quick", "windows", "lint", "gate"})
        self.assertIn("needs.changes.outputs.windows", jobs["windows"]["if"])
        self.assertNotIn("3.13", str(jobs))
        for name in ("quick", "windows", "lint"):
            self.assertIn("needs.changes.outputs.reuse", jobs[name]["if"])
        self.assertEqual(jobs["quick"]["name"], "Ubuntu 3.11 ${{ needs.changes.outputs.proof }}")
        self.assertEqual(jobs["windows"]["name"], "Windows 3.11")
        self.assertIn("python .github/windows_tests.py", [step.get("run") for step in jobs["windows"]["steps"]])
        self.assertIn("tools/ci_gate.py check", jobs["gate"]["steps"][-1]["run"])
        self.assertTrue(any("measure_scenarios" in s.get("run", "") for s in jobs["quick"]["steps"]))

    def test_diagnostics_require_manual_dispatch(self):
        import yaml
        workflow = yaml.load((ROOT / ".github/workflows/diagnostics.yml").read_text(encoding="utf-8"),
                             Loader=yaml.BaseLoader)
        self.assertEqual(list(workflow["on"]), ["workflow_dispatch"])
        self.assertEqual(set(workflow["jobs"]), {"compatibility", "coverage"})
        self.assertIn("3.13", str(workflow["jobs"]["compatibility"]))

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
