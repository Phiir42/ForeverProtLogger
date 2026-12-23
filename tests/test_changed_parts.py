"""tools/changed_parts.py: which CI jobs a change needs."""
import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import changed_parts


class Parts(unittest.TestCase):
    def test_an_addon_change_with_its_changelog_is_lua_only(self):
        self.assertEqual(changed_parts.parts(["addon/ForeverProtLogger/Rotation.lua",
                                              "addon/ForeverProtLogger/ForeverProtLogger.toc", "CHANGELOG.md"]),
                         {"python": False, "lua": True, "score_build": False, "windows": False, "research": False})

    def test_docs_alone_need_neither(self):
        self.assertEqual(changed_parts.parts(["docs/user-guide.md", "README.md"]),
                         {"python": False, "lua": False, "score_build": False, "windows": False, "research": False})

    def test_code_tests_config_and_the_workflow_are_python(self):
        for name in ("pipeline/fpl_service.py", "tests/test_addon.py", "config/constants.yaml",
                     ".github/workflows/tests.yml", "requirements.lock", "tools/deploy.ps1"):
            found = changed_parts.parts([name])
            self.assertEqual((found["python"], found["lua"], found["score_build"]),
                             (True, False, not name.startswith("tests/")), name)
        self.assertEqual(changed_parts.parts([".luacheckrc"]),
                         {"python": False, "lua": True, "score_build": True, "windows": False, "research": False})

    def test_windows_runs_for_the_service_processes_and_powershell_only(self):
        for name in ("pipeline/fpl_service.py", "pipeline/child_process.py", "pipeline/paired_build.py",
                     "pipeline/holdout_trials.py", "tools/deploy.ps1", "tools/protected_run.py", "requirements.lock",
                     ".github/workflows/tests.yml", "tests/test_fpl_service.py", "tests/test_deploy.py",
                     "pipeline/service_removed_in_this_change.py"):
            self.assertTrue(changed_parts.parts(["model/pull_sim.py", name])["windows"], name)
        for name in ("model/pull_sim.py", "pipeline/build_item_scores.py", "pipeline/run_mana.py",
                     "tools/changed_parts.py", "tests/test_run_mana.py", "config/constants.yaml", "pipeline/README.md",
                     "addon/ForeverProtLogger/Rotation.lua", "docs/user-guide.md", "research/party_sim.py"):
            self.assertFalse(changed_parts.parts([name])["windows"], name)

    def test_a_script_that_starts_a_process_needs_no_list_entry(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(changed_parts, "ROOT", Path(folder)):
            (Path(folder) / "pipeline").mkdir()
            for text, expected in (("import subprocess\n", True), ("from pipeline import child_process\n", True),
                                   ("import json\n", False)):
                (Path(folder) / "pipeline" / "new.py").write_text(text, encoding="utf-8")
                self.assertEqual(changed_parts.windows("pipeline/new.py"), expected, text)

    def test_research_runs_its_own_tests_and_no_others(self):
        study = ["research/party_sim.py", "research/tests/test_party_sim.py"]
        self.assertEqual(changed_parts.suite(study), "docs")
        self.assertTrue(changed_parts.parts(study)["research"])
        self.assertFalse(changed_parts.parts(study)["score_build"])
        self.assertEqual(changed_parts.suite([*study, "model/pull_sim.py"]), "full")
        self.assertFalse(changed_parts.parts(["model/pull_sim.py"])["research"])

    def test_one_failing_group_fails_the_run(self):
        def result(command, **_):
            return subprocess.CompletedProcess(command, int("tests.test_7" in command), stdout="output")
        names = [f"tests.test_{i}" for i in range(20)]
        with mock.patch.object(subprocess, "run", side_effect=result) as run, \
                contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertFalse(changed_parts.run_tests(names))
            self.assertTrue(changed_parts.run_tests(names[8:]))
        self.assertIn("A test group failed", shown.getvalue())
        started = [name for call in run.call_args_list for name in call.args[0] if name.startswith("tests.")]
        self.assertEqual(sorted(started), sorted(names + names[8:]))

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
        self.assertEqual(set(jobs), {"changes", "quick", "windows", "gate"})
        self.assertIn("needs.changes.outputs.windows", jobs["windows"]["if"])
        self.assertNotIn("3.13", str(jobs))
        for name in ("quick", "windows"):
            self.assertIn("needs.changes.outputs.reuse", jobs[name]["if"])
        self.assertEqual(jobs["quick"]["name"], "Ubuntu 3.11 ${{ needs.changes.outputs.proof }}")
        self.assertEqual(jobs["windows"]["name"], "Windows 3.11")
        self.assertIn("python .github/windows_tests.py", [step.get("run") for step in jobs["windows"]["steps"]])
        self.assertIn("tools/ci_gate.py check", jobs["gate"]["steps"][-1]["run"])
        commands = " ".join(step.get("run", "") for step in jobs["quick"]["steps"])
        for check in ("ruff check .", "mypy", "luacheck addon", "changed_parts.py --test", "research/tests"):
            self.assertIn(check, commands)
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
