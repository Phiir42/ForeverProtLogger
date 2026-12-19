"""tools/pending_jobs.py: the record of PC jobs a thread waits on, and the Stop hook that reads it."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import pending_jobs

NOW = datetime(2026, 12, 18, 5, 0, tzinfo=timezone.utc)


def job(**fields):
    base = {"id": 1, "job": "score build on the PC", "started": NOW.isoformat(), "meanwhile": None,
            "meanwhile_done": False, "idle": None}
    base.update(fields)
    return base


class Decide(unittest.TestCase):
    def test_no_jobs_allows_stopping(self):
        self.assertIsNone(pending_jobs.decide({"jobs": [], "blocks": 0}, NOW, False))

    def test_a_job_with_no_task_alongside_blocks(self):
        state = {"jobs": [job()], "blocks": 0}
        reason = pending_jobs.decide(state, NOW, False)
        self.assertIn("score build on the PC", reason)
        self.assertIn("meanwhile 1", reason)
        self.assertEqual(state["blocks"], 1)

    def test_a_task_alongside_that_is_not_done_blocks_and_names_it(self):
        reason = pending_jobs.decide({"jobs": [job(meanwhile="write the hook tests")], "blocks": 0}, NOW, False)
        self.assertIn("write the hook tests", reason)

    def test_a_finished_task_alongside_asks_for_the_next_one(self):
        reason = pending_jobs.decide({"jobs": [job(meanwhile="x", meanwhile_done=True)], "blocks": 0}, NOW, False)
        self.assertIn("meanwhile 1", reason)

    def test_an_idle_reason_allows_one_stop_and_is_used_up(self):
        state = {"jobs": [job(idle="waiting for Chris on a card")], "blocks": 0}
        self.assertIsNone(pending_jobs.decide(state, NOW, False))
        self.assertIsNone(state["jobs"][0]["idle"])
        self.assertIsNotNone(pending_jobs.decide(state, NOW, False))

    def test_an_idle_job_beside_a_working_one_keeps_its_reason(self):
        state = {"jobs": [job(idle="final report"), job(id=2, job="review of PR 401")], "blocks": 0}
        reason = pending_jobs.decide(state, NOW, False)
        self.assertIn("review of PR 401", reason)
        self.assertNotIn("score build", reason)
        self.assertEqual(state["jobs"][0]["idle"], "final report")

    def test_a_job_older_than_the_limit_is_not_enforced(self):
        old = (NOW - timedelta(hours=pending_jobs.MAX_AGE_HOURS + 1)).isoformat()
        self.assertIsNone(pending_jobs.decide({"jobs": [job(started=old)], "blocks": 0}, NOW, False))

    def test_repeated_blocks_in_one_stop_give_way_so_the_hook_cannot_loop(self):
        state = {"jobs": [job()], "blocks": 0}
        self.assertIsNotNone(pending_jobs.decide(state, NOW, False))
        for _ in range(pending_jobs.MAX_BLOCKS - 1):
            self.assertIsNotNone(pending_jobs.decide(state, NOW, True))
        self.assertIsNone(pending_jobs.decide(state, NOW, True))
        self.assertEqual(state["blocks"], 0)

    def test_a_stop_the_refusal_limit_allows_uses_up_idle_reasons(self):
        state = {"jobs": [job(idle="final report"), job(id=2)], "blocks": pending_jobs.MAX_BLOCKS}
        self.assertIsNone(pending_jobs.decide(state, NOW, True))
        self.assertIsNone(state["jobs"][0]["idle"])

    def test_a_start_time_with_no_utc_offset_is_ignored(self):
        self.assertIsNone(pending_jobs.decide({"jobs": [job(started="2026-12-18T05:00:00")], "blocks": 0}, NOW, False))

    def test_a_stop_that_was_not_a_hook_continuation_resets_the_count(self):
        state = {"jobs": [job()], "blocks": pending_jobs.MAX_BLOCKS}
        self.assertIsNotNone(pending_jobs.decide(state, NOW, False))
        self.assertEqual(state["blocks"], 1)


class Settings(unittest.TestCase):
    def test_the_stop_hook_runs_this_script(self):
        settings = json.loads((Path(__file__).resolve().parents[1] / ".claude" / "settings.json").read_text())
        commands = [h["command"] for group in settings["hooks"]["Stop"] for h in group["hooks"]]
        self.assertTrue(any("tools/pending_jobs.py" in c and '"$f" hook' in c for c in commands), commands)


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

    def test_add_needs_a_task_alongside_or_an_idle_reason(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.run_cli("add", "score build")
        self.assertFalse(self.path.exists())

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
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.run_cli("done", "7")

    def test_hook_with_no_file_prints_nothing(self):
        code, out = self.run_cli("hook", stdin=json.dumps({"stop_hook_active": False}))
        self.assertEqual((code, out), (0, ""))
        self.assertFalse(self.path.exists())

    def test_hook_blocks_with_the_claude_code_decision_format(self):
        self.run_cli("add", "score build", "--meanwhile", "hook tests")
        code, out = self.run_cli("hook", stdin=json.dumps({"stop_hook_active": False}))
        self.assertEqual(code, 0)
        decision = json.loads(out)
        self.assertEqual(decision["decision"], "block")
        self.assertIn("hook tests", decision["reason"])

    def test_hook_survives_bad_input_and_a_damaged_file(self):
        self.path.write_text("{not json")
        code, out = self.run_cli("hook", stdin="not json either")
        self.assertEqual((code, out), (0, ""))


if __name__ == "__main__":
    unittest.main()
