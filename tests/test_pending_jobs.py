"""tools/pending_jobs.py: optional local job notes."""
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import pending_jobs

NOW = datetime(2026, 12, 18, 5, 0, tzinfo=timezone.utc)


class Settings(unittest.TestCase):
    def test_no_pending_job_stop_hook(self):
        settings = json.loads((Path(__file__).resolve().parents[1] / ".claude" / "settings.json").read_text())
        self.assertNotIn("pending_jobs.py", json.dumps(settings.get("hooks", {}).get("Stop", [])))


class Commands(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "pending-jobs.json"

    def tearDown(self):
        self.dir.cleanup()

    def run_cli(self, *args, stdin=""):
        out = io.StringIO()
        code = pending_jobs.main(list(args), path=self.path, now=NOW, stdin=io.StringIO(stdin), stdout=out)
        return code, out.getvalue()

    def test_job_without_another_task_or_idle_reason(self):
        self.run_cli("add", "score build")
        self.assertEqual(json.loads(self.run_cli("list")[1])[0]["job"], "score build")

    def test_add_meanwhile_done_and_finish(self):
        self.run_cli("add", "score build", "--meanwhile", "hook tests")
        self.run_cli("add", "review of PR 401", "--idle", "final report")
        jobs = json.loads(self.path.read_text())["jobs"]
        self.assertEqual([j["id"] for j in jobs], [1, 2])
        self.assertEqual(jobs[0]["meanwhile"], "hook tests")
        self.run_cli("meanwhile-done", "1")
        self.assertTrue(json.loads(self.path.read_text())["jobs"][0]["meanwhile_done"])
        self.run_cli("meanwhile", "1", "docs")
        first = json.loads(self.path.read_text())["jobs"][0]
        self.assertEqual((first["meanwhile"], first["meanwhile_done"]), ("docs", False))
        self.run_cli("done", "1")
        self.assertEqual([j["id"] for j in json.loads(self.path.read_text())["jobs"]], [2])

    def test_an_unknown_id_fails(self):
        self.run_cli("add", "score build", "--meanwhile", "x")
        with self.assertRaises(SystemExit):
            self.run_cli("done", "7")

    def test_hook_with_no_file_prints_nothing(self):
        code, out = self.run_cli("hook", stdin=json.dumps({"stop_hook_active": False}))
        self.assertEqual((code, out), (0, ""))
        self.assertFalse(self.path.exists())

    def test_cached_hook_allows_stopping_and_leaves_other_sessions_alone(self):
        self.run_cli("add", "another session", "--meanwhile", "tests")
        before = self.path.read_bytes()
        self.assertEqual(self.run_cli("hook", stdin="{}"), (0, ""))
        self.assertEqual(self.path.read_bytes(), before)

    def test_hook_survives_bad_input_and_a_damaged_file(self):
        self.path.write_text("{not json")
        code, out = self.run_cli("hook", stdin="not json either")
        self.assertEqual((code, out), (0, ""))


if __name__ == "__main__":
    unittest.main()
