"""The after-run report (pipeline/after_run.py), its start from the watcher (after_run_job.AfterRunJob) and the gear
margins it measures (weight_error_file.measured_errors)."""
import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import checkout_paths  # noqa: F401
from private_home import setUpModule  # noqa: F401
from pipeline import disagreement_report
from pipeline import run_predictions as ar
from pipeline import weight_error_file
from pipeline import after_run_job
from pipeline import holdout_trials as hr


def history(*runs):
    """{session: {rows}} with `pulls` rows of `zone` whose last pull ends at `end`."""
    sessions = {}
    for session, zone, pulls, end in runs:
        rows = sessions.setdefault(session, dict(rows=[]))["rows"]
        rows += [dict(zone=zone, t1=end - 60 * (pulls - 1 - i)) for i in range(pulls)]
    return sessions


def measures(taken=100.0, lowest=0.7, threat=600.0, seconds=30.0, healer=None):
    return dict(seconds=seconds, threat=threat * seconds, dealt=300.0 * seconds, taken=taken * seconds,
                lowest=lowest, spent=500.0, healer=healer, died=0.0)


def shape(band, advice, stats=None):
    out = dict(band=band, mobs=3, advice=advice, hp=4000.0)
    if stats is not None:
        out["stats"] = stats
    return out


def row(first_visit=True):
    band = "2-4 attackers"
    own = [shape(band, measures(taken=100.0, healer=0.2)) for _ in range(6)]
    return dict(zone="Alcaz Prison", session="2026-12-15T11:43:09", log="WoWCombatLog-121526_114309.txt", level=51,
                healer=True, prior_sessions=37, first_visit=first_visit, history_pulls=6,
                pulls=[dict(band=band, seconds=30.0, log_values=measures(taken=110.0), recorded=measures(taken=105.0),
                            advice=measures(taken=95.0, threat=700.0)) for _ in range(6)],
                sources={"own pulls": own,
                         "dungeon": [shape(band, measures(taken=80.0, healer=0.15)) for _ in range(24)],
                         "level": [shape(band, measures(taken=90.0, healer=0.18)) for _ in range(24)],
                         hr.RESEED: [shape(band, measures(taken=100.5, healer=0.2)) for _ in range(6)]})


class Finished(unittest.TestCase):
    def test_run_after_midnight_with_net_mana_gain(self):
        run = row()
        for pull in run["pulls"]:
            pull["start"] = "2026-12-16T00:43:31.259"
            pull["recorded"]["spent"] = -23
            pull["advice"]["spent"] = 569
        text = ar.summary(run)
        self.assertIn("# Alcaz Prison, 16 December 2026", text)
        self.assertIn("net mana spent per pull (+592)", text)


    def test_a_run_counts_once_its_last_pull_is_settle_seconds_old(self):
        sessions = history(("2026-12-15T11:43:09", "Alcaz Prison", 12, 10_000.0),
                           ("2026-12-15T11:43:09", "Maraudon", ar.MIN_RUN_PULLS - 1, 5_000.0))
        self.assertEqual(ar.finished_runs(sessions, 10_000.0 + ar.SETTLE_S - 1), [])
        found = ar.finished_runs(sessions, 10_000.0 + ar.SETTLE_S)
        self.assertEqual([(r["zone"], r["pulls"]) for r in found], [("Alcaz Prison", 12)])

    def test_pending_skips_runs_with_rows_runs_before_the_start_and_runs_that_failed_too_often(self):
        sessions = history(("2026-12-14T21:44:28", "Maraudon", 20, 50_000.0),
                           ("2026-12-15T11:43:09", "Alcaz Prison", 20, 60_000.0),
                           ("2026-12-15T11:43:09", "Sunken Temple", 20, 61_000.0),
                           ("2026-12-01T10:00:00", "Uldaman", 20, 1_000.0))
        now = 61_000.0 + ar.SETTLE_S
        with tempfile.TemporaryDirectory() as d:
            work = Path(d)
            temple = ar.run_id("2026-12-15T11:43:09", "Sunken Temple")
            ar.save_state(dict(since=10_000.0, failures={temple: ar.RETRIES + 1}, ends={temple: 61_000.0}), work)
            rows = ar.folder(work) / "rows"
            rows.mkdir(parents=True)
            (rows / f"{ar.run_id('2026-12-14T21:44:28', 'Maraudon')}.json").write_text("{}", encoding="utf-8")
            self.assertEqual([r["zone"] for r in ar.pending(work, now, sessions)], ["Alcaz Prison"])

    def test_the_first_start_reports_runs_of_the_last_day_only(self):
        sessions = history(("2026-12-14T21:44:28", "Maraudon", 20, 100_000.0),
                           ("2026-12-01T10:00:00", "Uldaman", 20, 1_000.0))
        with tempfile.TemporaryDirectory() as d:
            found = ar.pending(Path(d), 100_000.0 + ar.SETTLE_S, sessions)
        self.assertEqual([r["zone"] for r in found], ["Maraudon"])

    def test_run_ids_are_file_names(self):
        self.assertEqual(ar.run_id("2026-12-15T11:43:09", "Alcaz Prison"), "2026-12-15T114309_Alcaz_Prison")


class Summary(unittest.TestCase):
    def test_forecast_planner_and_advice_lines(self):
        text = ar.summary(row())
        self.assertIn("# Alcaz Prison, 15 December 2026", text)
        self.assertIn("| Band | Measure | Log | Run | Forecast | Planner |", text)
        self.assertIn("| 2-4 attackers (6) | Damage taken/s | 110 | 100 | 80.0 (-20%) | 90.0 (-10%) |", text)
        self.assertIn("| Healer's pool spent on you per pull | - | 20.0% | 15.0% (-25%) | 18.0% (-10%) |", text)
        self.assertIn("Largest miss: forecast damage taken/s on 2-4 attackers (-20%)", text)
        self.assertIn("- 2-4 attackers (6 pulls): damage taken/s (-10%)", text)

    def test_margins_line_names_changes_and_unused_stats(self):
        errors = dict(runs=9, by="x", stats={"Armor": dict(error=0.65, samples=28),
                                             "Hit (1%)": dict(error=0.9, samples=3)})
        previous = dict(stats={"Armor": dict(error=0.71, samples=26)})
        text = ar.summary(row(), errors, previous)
        self.assertIn("measured on 9 runs (x): Armor 0.65 (was 0.71); Hit (1%) 0.90, not used yet.", text)


class WeightErrors(unittest.TestCase):
    def run_with(self, armor_own, armor_planner, armor_seed):
        def stats(armor):
            return {"Stamina": dict(measures(lowest=0.75), hp=4000.0),
                    "Armor": dict(measures(lowest=0.70 + armor), hp=4000.0)}
        own = [shape("2-4 attackers", measures(lowest=0.7), stats(armor_own)) for _ in range(5)]
        level = [shape("2-4 attackers", measures(lowest=0.7), stats(armor_planner)) for _ in range(5)]
        seed = [shape("2-4 attackers", measures(lowest=0.7), stats(armor_seed)) for _ in range(5)]
        return dict(sources={"own pulls": own, "level": level, hr.RESEED: seed})

    def test_the_error_is_relative_to_the_own_value_with_the_seed_noise_removed(self):
        errors = ar.weight_errors([self.run_with(0.02, 0.04, 0.02)])
        self.assertEqual(set(errors), {"Armor"})
        self.assertEqual(errors["Armor"]["measure"], "lowest health")
        self.assertEqual(errors["Armor"]["samples"], 1)
        self.assertGreater(errors["Armor"]["error"], 0.0)

    def test_an_error_inside_the_seed_noise_falls_back_to_damage_taken_or_is_left_out(self):
        self.assertEqual(ar.weight_errors([self.run_with(0.02, 0.02, 0.02)]), {})

    def test_measured_errors_need_enough_samples(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "weight-errors.json"
            path.write_text(json.dumps(dict(stats={"Armor": dict(error=0.5,
                samples=weight_error_file.MEASURED_MIN_SAMPLES),
                                                   "Defense": dict(error=0.2, samples=3)})), encoding="utf-8")
            self.assertEqual(weight_error_file.measured_errors(path), {"Armor": 0.5})
            self.assertEqual(weight_error_file.measured_errors(Path(d) / "missing.json"), {})


class Diagnostics(unittest.TestCase):
    def setUp(self):
        patched = unittest.mock.patch.object(disagreement_report, "run_file", return_value=dict(patterns=[]))
        self.run_file = patched.start()
        self.addCleanup(patched.stop)

    def test_a_job_stopped_during_the_analysis_reports_the_run_at_its_next_start(self):
        with tempfile.TemporaryDirectory() as folder:
            self.run_file.side_effect = KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                self.reported(Path(folder))
            self.run_file.side_effect = None
            self.assertEqual(self.reported(Path(folder)), (1, 1, 0))

    def test_the_reviews_tips_come_from_the_patterns_with_mana_carried(self):
        found = [dict(band="5+ attackers", yours=None, advice="Holy Shield", verdict="likely improvement", pulls=9,
                      run=dict(effect=dict(lowest=0.03, taken=0, threat=0), base=dict(lowest=0.5, taken=10, threat=10)))]
        for result, tips in ((dict(return_value=dict(patterns=found)), 1), (dict(side_effect=OSError("no log")), 0)):
            with tempfile.TemporaryDirectory() as folder, unittest.mock.patch.object(ar.traceback, "print_exc"), \
                    unittest.mock.patch.object(ar.run_review, "review", wraps=ar.run_review.review) as review:
                self.run_file.configure_mock(**{"side_effect": None, **result})
                self.assertEqual(self.reported(Path(folder)), (1, 1, 0))
                self.assertEqual(len(ar.run_review.moves(review.call_args.args[1] or [])), tips)

    def reported(self, work):
        """auto() on one pending run with a stand-in replay and installation: (runs reported, installations)."""
        session = "2026-12-15T11:43:09"
        (work / "dungeon-history.json").write_text(json.dumps(dict(sessions=history(
            (session, "Alcaz Prison", ar.MIN_RUN_PULLS, ar.time.time() - 2 * ar.SETTLE_S)))), encoding="utf-8")
        with unittest.mock.patch.object(ar, "analyse", return_value=row()), \
                unittest.mock.patch.object(ar.fpl_common, "load_constants", return_value=dict(paths={})), \
                unittest.mock.patch.object(ar, "weight_errors", return_value={"Armor": dict(error=.5, samples=9)}), \
                unittest.mock.patch.object(ar, "summary", return_value="report\n"), \
                unittest.mock.patch.object(ar, "install_review", return_value="installed") as install:
            return ar.auto(work, disagreement_report.run_patterns), install.call_count, len(ar.pending(work))

    def test_the_rest_of_a_run_that_arrives_later_is_reported(self):
        # 24 December 2026: 29 of 65 Temple pulls had arrived when the job took the run for finished, and three
        # failures on that part kept the whole run without a report.
        session, now = "2026-12-24T21:52:02", ar.time.time()
        for failing in (True, False):
            with self.subTest(failing=failing), tempfile.TemporaryDirectory() as folder:
                work, part, whole = Path(folder), now - 3 * ar.SETTLE_S, now - ar.SETTLE_S - 1

                def attempt(pulls, end, result):
                    (work / "dungeon-history.json").write_text(json.dumps(dict(sessions=history(
                        (session, "Sunken Temple", pulls, end)))), encoding="utf-8")
                    with unittest.mock.patch.object(ar, "analyse", return_value=result), \
                            unittest.mock.patch.object(ar.fpl_common, "load_constants", return_value=dict(paths={})), \
                            unittest.mock.patch.object(ar, "weight_errors", return_value={}), \
                            unittest.mock.patch.object(ar, "summary", return_value="report\n"), \
                            unittest.mock.patch.object(ar.traceback, "print_exc"), \
                            unittest.mock.patch.object(ar, "install_review", return_value="installed"):
                        return ar.auto(work)

                for _ in range(ar.RETRIES + 1):
                    attempt(29, part, None if failing else row())
                self.assertEqual(attempt(29, part, row()), 0)        # given up on, or reported already
                with self.assertRaises(KeyboardInterrupt), \
                        unittest.mock.patch.object(ar, "report_run", side_effect=KeyboardInterrupt):
                    attempt(65, whole, row())                        # the watcher stops the job for a new save
                self.assertEqual(attempt(65, whole, row()), 1)
                self.assertEqual(attempt(65, whole, row()), 0)

    def test_a_run_given_up_on_before_its_end_was_recorded_gets_another_try(self):
        sessions = history(("2026-12-24T21:52:02", "Sunken Temple", 65, 61_000.0))
        with tempfile.TemporaryDirectory() as folder:
            name = ar.run_id("2026-12-24T21:52:02", "Sunken Temple")
            ar.save_state(dict(since=10_000.0, failures={name: ar.RETRIES + 1}), Path(folder))
            self.assertEqual(len(ar.pending(Path(folder), 61_000.0 + ar.SETTLE_S, sessions)), 1)

    def test_ranges_that_cannot_be_written_do_not_cost_the_run_its_review(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            (work / "weight-error-ranges.json").mkdir()
            self.assertEqual(self.reported(work), (1, 1, 0))
            self.assertTrue((work / "weight-errors.json").is_file())
            self.assertTrue((work / "after-run.md").is_file())
            self.assertEqual(self.reported(work), (0, 0, 0))

    def test_ranges_that_cannot_be_calculated_do_not_cost_the_run_its_review(self):
        with tempfile.TemporaryDirectory() as folder, \
                unittest.mock.patch.object(ar, "weight_error_ranges", side_effect=ZeroDivisionError("no")):
            self.assertEqual(self.reported(Path(folder)), (1, 1, 0))


class Watcher(unittest.TestCase):
    def test_starts_only_with_a_pending_run_and_not_twice(self):
        with tempfile.TemporaryDirectory() as d:
            job = after_run_job.AfterRunJob(Path(d))
            proc = unittest.mock.Mock()
            proc.poll.return_value = None
            with unittest.mock.patch.object(ar, "pending", return_value=[]), \
                    unittest.mock.patch.object(after_run_job.subprocess, "Popen", return_value=proc) as popen:
                self.assertFalse(job.start_if_due(now=1000.0))
                popen.assert_not_called()
            with unittest.mock.patch.object(ar, "pending", return_value=[dict(zone="Alcaz Prison")]), \
                    unittest.mock.patch.object(after_run_job.subprocess, "Popen", return_value=proc) as popen:
                self.assertFalse(job.start_if_due(now=1000.0 + job.LOOK_S - 1))
                self.assertTrue(job.start_if_due(now=1000.0 + job.LOOK_S))
                self.assertFalse(job.start_if_due(now=1000.0 + 3 * job.LOOK_S))
                self.assertEqual(popen.call_count, 1)
                self.assertIn("--auto", popen.call_args[0][0])
            with unittest.mock.patch.object(after_run_job.subprocess, "run"):
                job.stop()
            proc.terminate.assert_called_once()
            self.assertFalse(job.running())

    def test_starts_for_a_pending_disagreement_analysis_alone(self):
        # A save can stop the job after the after-run report and before the disagreement analysis; the watcher must
        # start it again although no after-run report is pending.
        from pipeline import disagreement_report
        with tempfile.TemporaryDirectory() as d:
            job = after_run_job.AfterRunJob(Path(d))
            with unittest.mock.patch.object(ar, "pending", return_value=[]), \
                    unittest.mock.patch.object(disagreement_report, "due_key", return_value=("k",)), \
                    unittest.mock.patch.object(after_run_job.subprocess, "Popen") as popen:
                self.assertTrue(job.start_if_due(now=1000.0))
                self.assertIn("--auto", popen.call_args[0][0])

    def test_a_job_that_ended_on_the_same_work_is_not_started_again(self):
        # Work that keeps failing (an unwritable file) must not relaunch the job every look; new work or a job the
        # watcher stopped for a save starts it again.
        from pipeline import disagreement_report
        with tempfile.TemporaryDirectory() as d:
            job = after_run_job.AfterRunJob(Path(d))
            proc = unittest.mock.Mock()
            key = unittest.mock.Mock(return_value=("same",))
            with unittest.mock.patch.object(ar, "pending", return_value=[]), \
                    unittest.mock.patch.object(disagreement_report, "due_key", key), \
                    unittest.mock.patch.object(after_run_job.subprocess, "Popen", return_value=proc) as popen:
                proc.poll.return_value = None
                self.assertTrue(job.start_if_due(now=1000.0))
                proc.poll.return_value = 1                      # ended by itself, work unchanged
                self.assertFalse(job.start_if_due(now=1000.0 + job.LOOK_S))
                self.assertFalse(job.start_if_due(now=1000.0 + 2 * job.LOOK_S))
                key.return_value = ("changed",)
                proc.poll.return_value = None
                self.assertTrue(job.start_if_due(now=1000.0 + 3 * job.LOOK_S))
                with unittest.mock.patch.object(after_run_job.subprocess, "run"):
                    job.stop()                                  # stopped for a save
                self.assertTrue(job.start_if_due(now=1000.0 + 4 * job.LOOK_S))
                self.assertEqual(popen.call_count, 3)

    def test_work_that_returns_after_it_was_done_starts_again(self):
        # A job finishes, nothing is due, then the same work is due again (its run file was removed): it must run.
        from pipeline import disagreement_report
        with tempfile.TemporaryDirectory() as d:
            job = after_run_job.AfterRunJob(Path(d))
            proc = unittest.mock.Mock()
            key = unittest.mock.Mock(return_value=("same",))
            with unittest.mock.patch.object(ar, "pending", return_value=[]), \
                    unittest.mock.patch.object(disagreement_report, "due_key", key), \
                    unittest.mock.patch.object(after_run_job.subprocess, "Popen", return_value=proc) as popen:
                proc.poll.return_value = None
                self.assertTrue(job.start_if_due(now=1000.0))
                proc.poll.return_value = 0
                key.return_value = None
                self.assertFalse(job.start_if_due(now=1000.0 + job.LOOK_S))
                key.return_value = ("same",)
                self.assertTrue(job.start_if_due(now=1000.0 + 2 * job.LOOK_S))
                self.assertEqual(popen.call_count, 2)


if __name__ == "__main__":
    unittest.main()
