"""Refresh failures in a temporary checkout and game directory. No pipeline scripts run."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from private_home import setUpModule  # noqa: F401
from pipeline import fpl_refresh as fr, generated, locations


TABLES = ("ItemScoreData.lua", "RotationData.lua")
REPORTS = ("encounter-gear-scores.md", "rotation-comparison.md")


class RefreshFiles(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # The refresh resolves the save path, which on Windows expands a short (8.3) temporary folder name.
        self.root = Path(folder.name).resolve()
        self.inputs = self.root / "inputs"
        self.work = self.inputs / "auto"
        self.sv = self.root / "WTF" / "Account" / "A" / "SavedVariables" / "ForeverProtLogger.lua"
        self.sv.parent.mkdir(parents=True)
        self.sv.write_text("first save")
        self.addon = self.root / "Interface" / "AddOns" / "ForeverProtLogger"
        self.addon.mkdir(parents=True)
        self.toc = self.addon / "ForeverProtLogger.toc"
        self.toc.write_text("\n".join(TABLES))
        self.work.mkdir(parents=True)
        for directory in (self.work, self.inputs, self.addon):
            for name in TABLES + (() if directory == self.addon else REPORTS):
                (directory / name).write_text("previous")

        self.run_info = dict(instance="ZF", since=1765000000, until=1765003000, level=48, pulls=9)
        snap = dict(id=21, complete=True, time=1764999999, level=48)
        self.enterContext(mock.patch.multiple(fr, ROOT=self.root, WORK=self.work, STEP_CACHE=False))
        # A refused rename is tried again (generated.replace); these tests refuse for good, so skip the waits.
        self.enterContext(mock.patch.object(generated, "REPLACE_WAITS_S", (0, 0)))
        self.enterContext(mock.patch.object(fr, "runs", return_value=[self.run_info]))
        self.enterContext(mock.patch.object(fr.fpl_common, "load_constants", return_value={}))
        self.enterContext(mock.patch.multiple(fr.fpl_sv, load_sv=mock.Mock(return_value={}),
                                              snapshots=mock.Mock(return_value=[snap]),
                                              pick_snapshot=mock.Mock(return_value=snap),
                                              level_of=lambda s: s["level"]))
        self.process = self.enterContext(mock.patch.object(fr.child_process, "run", side_effect=self.build))

    @staticmethod
    def build(argv, **kw):
        for flag in ("--out", "--report", "--addon-data"):
            if flag in argv:
                Path(argv[argv.index(flag) + 1]).write_text("complete")
        return mock.Mock(returncode=0, stdout="", stderr="")

    def check(self, failures=fr.NO_FAILURES):
        return fr.check(self.sv, None, failures, 0, True, True, sleep=lambda s: None)

    def assert_previous(self, *directories):
        for directory in directories:
            for name in TABLES + (() if directory == self.addon else REPORTS):
                self.assertEqual((directory / name).read_text(), "previous", directory / name)

    def test_replacement_during_quiet_interval_waits_before_building(self):
        def replace_save(_):
            stamp = self.sv.stat().st_mtime_ns
            replacement = self.sv.with_suffix(".new")
            replacement.write_text("other save")
            os.utime(replacement, ns=(stamp, stamp))
            os.replace(replacement, self.sv)

        result = fr.check(self.sv, None, fr.NO_FAILURES, 0, True, True, sleep=replace_save)
        self.assertEqual(result, (None, fr.NO_FAILURES))
        self.process.assert_not_called()

    def test_a_pause_waits_for_the_archive_of_a_copied_save_and_for_the_tables_but_not_for_the_steps(self):
        """The service takes unbroken() before it ends the watcher. Its lock is held while the save is copied and archived and
        while the tables go into the game, and free in the long steps between."""
        held = {}
        one_look = threading.Lock()         # steps run in several threads, and two looks at once would find each other

        def look(part):
            try:
                with one_look, fr.child_process.only_one(locations.WORK / "unbroken.lock"):
                    held.setdefault(part, False)
            except BlockingIOError:
                held[part] = True

        def step(argv, **kw):
            look("steps")
            return self.build(argv)

        def archive(_sv):
            look("archive")
            return {}

        publish = fr.table_install.publish

        def install(files, dest, *args):
            if Path(dest) == self.addon:
                look("game")
            return publish(files, dest, *args)

        self.process.side_effect = step
        with mock.patch.object(fr.snapshot_archive, "load", archive), \
                mock.patch.object(fr.table_install, "publish", install):
            self.check()
        self.assertEqual((self.addon / TABLES[1]).read_text(), "complete")
        self.assertEqual(held, {"archive": True, "steps": False, "game": True})

    def test_save_replaced_during_search_installs_the_copy_and_builds_the_new_save_next(self):
        def replace_save(argv, **kw):
            result = self.build(argv)
            if "--addon-data" in argv:
                stamp = self.sv.stat().st_mtime_ns
                replacement = self.sv.with_suffix(".new")
                replacement.write_text("other save")
                os.utime(replacement, ns=(stamp, stamp))
                os.replace(replacement, self.sv)
            return result

        self.process.side_effect = replace_save
        self.assertEqual(self.check(), (None, fr.NO_FAILURES))      # not seen: the newer save builds next
        for name in TABLES:
            self.assertEqual((self.addon / name).read_text(), "complete")
        self.assertEqual((self.work / "save-copy" / self.sv.name).read_text(), "first save")
        self.process.side_effect = self.build
        self.assertEqual(self.check(), (fr.mtime_of(self.sv), fr.NO_FAILURES))
        for name in TABLES:
            self.assertEqual((self.addon / name).read_text(), "complete")

    def test_incomplete_rotation_does_not_mix_old_and_new_outputs(self):
        def partial(argv, **kw):
            if "--addon-data" in argv:
                Path(argv[argv.index("--report") + 1]).write_text("partial")
                return mock.Mock(returncode=0, stdout="", stderr="")
            return self.build(argv)

        self.process.side_effect = partial
        ok, log = fr.refresh(self.sv)
        self.assertFalse(ok, log)
        self.assert_previous(self.work, self.inputs, self.addon)

    def copy(self):
        """The copy of the save the build reads. Writing it stands for anything that makes the build's inputs
        inconsistent, which rolls the installation back."""
        return self.work / "save-copy" / self.sv.name

    def test_save_during_install_keeps_the_install(self):
        replace = os.replace

        def save_after_first_table(src, dest):
            replace(src, dest)
            if Path(dest) == self.addon / TABLES[0]:
                self.sv.write_text("second character save")

        with mock.patch.object(fr.os, "replace", side_effect=save_after_first_table):
            self.assertEqual(self.check(), (None, fr.NO_FAILURES))
        for name in TABLES:
            self.assertEqual((self.addon / name).read_text(), "complete")

    def test_changed_copy_during_install_restores_local_and_installed_tables(self):
        replace = os.replace

        def save_after_first_table(src, dest):
            replace(src, dest)
            if Path(dest) == self.addon / TABLES[0]:
                self.copy().write_text("second character save")

        with mock.patch.object(fr.os, "replace", side_effect=save_after_first_table):
            self.assertEqual(self.check(), (None, fr.NO_FAILURES))
        self.assert_previous(self.work, self.inputs, self.addon)

    def test_rotation_can_read_current_history_and_forecasts_beside_its_output(self):
        caches = ("dungeon-history.json", "forecast-validation.json")
        for name in caches:
            (self.work / name).write_text(name)

        def read_caches(argv, **kw):
            if "--addon-data" in argv:
                output = Path(argv[argv.index("--addon-data") + 1])
                for name in caches:
                    self.assertEqual(output.with_name(name).read_text(), name)
            return self.build(argv)

        self.process.side_effect = read_caches
        self.assertTrue(fr.refresh(self.sv, deploy=False)[0])
        self.assertEqual((self.work / TABLES[1]).read_text(), "complete")
        self.assert_previous(self.inputs, self.addon)

    def test_dry_run_state_cannot_suppress_an_install_or_another_save_path(self):
        state = self.work / "state.json"
        settings = dict(sv=str(self.sv), deploy=False, refine=True)
        stamp = fr.mtime_of(self.sv)
        fr.save_seen(state, stamp, settings)
        self.assertEqual(fr.load_seen(state, settings), stamp)
        self.assertIsNone(fr.load_seen(state, dict(settings, deploy=True)))
        self.assertIsNone(fr.load_seen(state, dict(settings, sv="different")))

    def test_no_usable_run_does_not_consume_retries(self):
        fr.runs.return_value = []
        self.assertEqual(self.check(), (fr.mtime_of(self.sv), fr.NO_FAILURES))
        self.process.assert_not_called()
        self.assert_previous(self.work, self.inputs, self.addon)

    def test_export_and_score_failures_leave_the_save_pending(self):
        for script in ("fpl_export.py", "build_item_scores.py"):
            for code, message in ((0, ""), (1, "worker stopped"), (2, "[WinError 5] Access denied")):
                with self.subTest(script=script, code=code):
                    def failed(argv, **kw):
                        if Path(argv[1]).name == script:
                            return mock.Mock(returncode=code, stdout="", stderr=message)
                        return self.build(argv)

                    self.process.side_effect = failed
                    self.assertEqual(self.check(), (None, (fr.mtime_of(self.sv), 1)))
                    self.assert_previous(self.work, self.inputs, self.addon)

    def test_rejected_dungeons_are_skipped_without_retrying(self):
        fr.runs.return_value.append(dict(self.run_info, instance="WC"))

        def reject(argv, **kw):
            rejected = fr.run_rejected.EXIT_STATUS
            if "ZF" in argv:
                return mock.Mock(returncode=rejected, stdout="", stderr="fpl_export: no pulls match: ZF.")
            if Path(argv[1]).name == "build_item_scores.py":
                return mock.Mock(returncode=rejected, stdout="",
                                 stderr="Cannot build item scores: attack table overflow")
            return self.build(argv)

        self.process.side_effect = reject
        self.assertEqual(self.check(), (fr.mtime_of(self.sv), fr.NO_FAILURES))
        # The fifth exports the other run at this level for pooling; the sixth is the whole-run order comparison.
        self.assertEqual(self.process.call_count, 6)
        self.assert_previous(self.work, self.inputs, self.addon)

    def test_missing_reference_builds_both_tables_with_the_current_sheet(self):
        self.run_info["level"] = 47
        self.assertEqual(self.check(), (fr.mtime_of(self.sv), fr.NO_FAILURES))
        for name in TABLES:
            self.assertEqual((self.addon / name).read_text(), "complete")
        self.assertTrue((self.work / (fr.slug(self.run_info) + "_performance.md")).is_file())
        text = (self.work / "last-refresh.md").read_text(encoding="utf-8")
        self.assertIn("No matching level 47 reference. The rotation replays these pulls with the current sheet.", text)

    def test_missing_reference_keeps_the_newest_run_for_both_tables(self):
        self.run_info["level"] = 47
        older = dict(self.run_info, instance="WC", level=48, since=1764900000, until=1764903000)
        fr.runs.return_value.append(older)
        self.assertEqual(self.check(), (fr.mtime_of(self.sv), fr.NO_FAILURES))
        used = [(Path(argv[1]).name, Path(argv[argv.index("--inputs") + 1]).name)
                for (argv,), _ in self.process.call_args_list if "--inputs" in argv]
        export = fr.slug(self.run_info) + "_snap21.json"
        # The performance report runs beside the table steps, so its place in the order varies.
        self.assertEqual(sorted(used), sorted([("performance_report.py", export), ("build_item_scores.py", export),
                                               ("rotation_report.py", export), ("advice_data.py", export)]))
        reference = [argv[argv.index("--reference-inputs") + 1] for (argv,), _ in self.process.call_args_list
                     if Path(argv[1]).name == "rotation_report.py"]
        self.assertEqual([Path(r).name for r in reference], [export])
        for name in TABLES:
            self.assertEqual((self.addon / name).read_text(), "complete")

    def test_failed_reference_export_does_not_publish_scores_alone(self):
        self.run_info["level"] = 47
        fr.fpl_sv.snapshots.return_value.insert(0, dict(id=20, complete=True, level=47, time=1764999998))

        def fail_reference(argv, **kw):
            if "--snapshot" in argv:
                return mock.Mock(returncode=2, stdout="", stderr="fpl_export: can't read the saved data: busy")
            return self.build(argv)

        self.process.side_effect = fail_reference
        self.assertEqual(self.check(), (None, (fr.mtime_of(self.sv), 1)))
        self.assert_previous(self.work, self.inputs, self.addon)

    def test_locked_performance_report_does_not_block_tables(self):
        replace = os.replace
        performance = self.work / (fr.slug(self.run_info) + "_performance.md")
        performance.write_text("previous")

        def locked(src, dest):
            if Path(dest) == performance:
                raise PermissionError("busy")
            replace(src, dest)

        with mock.patch.object(fr.os, "replace", side_effect=locked):
            ok, log = fr.refresh(self.sv)
        self.assertTrue(ok, log)
        self.assertIn("busy", "\n".join(log))
        self.assertEqual(performance.read_text(), "previous")
        self.assertEqual((self.addon / TABLES[1]).read_text(), "complete")

    def test_interrupted_manifest_update_rolls_back_installed_tables(self):
        replace = os.replace

        def truncate(src, dest):
            replace(src, dest)
            if Path(dest) == self.addon / TABLES[1]:
                self.toc.write_text("")

        with mock.patch.object(fr.os, "replace", side_effect=truncate):
            seen, failures = self.check()
        self.assertIsNone(seen)
        self.assertEqual(failures, (fr.mtime_of(self.sv), 1))
        self.assert_previous(self.addon)
        self.assertEqual((self.inputs / TABLES[1]).read_text(), "complete")

    def test_timeout_keeps_both_rotation_outputs(self):
        def hang(argv, **kw):
            self.build(argv)
            raise fr.subprocess.TimeoutExpired("rotation", 1)

        self.process.side_effect = hang
        before = set(self.work.iterdir())
        with self.assertRaises(fr.StepTimeout):
            fr.step([], "rotation_report.py", "--report", self.work / REPORTS[1],
                    "--addon-data", self.work / TABLES[1])
        self.assert_previous(self.work)
        self.assertEqual(set(self.work.iterdir()), before)

    def test_concurrent_check_waits_without_using_a_retry(self):
        nested = []

        def overlap(argv, **kw):
            if not nested:
                with mock.patch.object(fr, "runs", return_value=[]):
                    nested.append(self.check())
            return self.build(argv)

        self.process.side_effect = overlap
        self.assertTrue(fr.refresh(self.sv)[0])
        self.assertEqual(nested, [(None, fr.NO_FAILURES)])
        fr.fpl_sv.load_sv.assert_called_once()

    def test_partial_manifest_is_retried_even_when_it_mentions_the_table_in_a_comment(self):
        self.toc.write_text("## Notes: RotationData.lua\nItemScoreData.lua\n")
        seen, failures = self.check()
        self.assertIsNone(seen)
        self.assertEqual(failures, (fr.mtime_of(self.sv), 1))
        self.assert_previous(self.addon)
        self.assertEqual((self.inputs / TABLES[1]).read_text(), "complete")
        self.toc.write_text("\n".join(TABLES))
        self.assertEqual(self.check(failures), (fr.mtime_of(self.sv), fr.NO_FAILURES))
        self.assertEqual((self.addon / TABLES[1]).read_text(), "complete")

    def test_interrupted_copy_preserves_both_installed_tables(self):
        copyfile = fr.shutil.copyfile

        def interrupt(src, dest):
            if Path(src).name == TABLES[1]:
                Path(dest).write_text("partial")
                raise OSError("disk full")
            return copyfile(src, dest)

        for name in TABLES:
            (self.inputs / name).write_text("complete")
        with mock.patch.object(fr.shutil, "copyfile", side_effect=interrupt), self.assertRaises(OSError):
            fr.table_install.install_tables(self.sv, [self.inputs / name for name in TABLES])
        self.assert_previous(self.addon)
        self.assertEqual(set(p.name for p in self.addon.iterdir()), {*TABLES, self.toc.name})

    def test_second_table_locked_restores_first_before_retrying(self):
        replace = os.replace

        def locked(src, dest):
            if Path(dest) == self.addon / TABLES[1]:
                raise PermissionError("busy")
            return replace(src, dest)

        with mock.patch.object(fr.os, "replace", side_effect=locked):
            seen, failures = self.check()
        self.assertIsNone(seen)
        self.assertEqual(failures, (fr.mtime_of(self.sv), 1))
        self.assert_previous(self.addon)
        self.assertEqual(self.check(failures), (fr.mtime_of(self.sv), fr.NO_FAILURES))
        for name in TABLES:
            self.assertEqual((self.addon / name).read_text(), "complete")

    def test_a_briefly_refused_rollback_restores_the_previous_table(self):
        # Windows error 5 on the rollback's rename, seen once in a reproduction on 17 December 2026: the file was
        # free again a moment later. The retried rename puts the previous table back and keeps no backup.
        replace = os.replace
        refused = {"second": True, "restore": 1}

        def locked(src, dest):
            if Path(dest) == self.addon / TABLES[1]:
                raise PermissionError("second table in use")
            if Path(dest) == self.addon / TABLES[0] and Path(src).suffix == ".old" and refused["restore"]:
                refused["restore"] -= 1
                raise PermissionError(13, "Access is denied")
            return replace(src, dest)

        with mock.patch.object(fr.os, "replace", side_effect=locked):
            seen, failures = self.check()
        self.assertEqual(failures, (fr.mtime_of(self.sv), 1))
        self.assert_previous(self.addon)
        self.assertEqual(list(self.addon.rglob("*.old")), [])

    def test_a_rollback_removes_a_new_table_whose_identity_can_not_be_read(self):
        """There was no such table before the failed installation. Left there, it would stand beside tables of another
        build."""
        first, second = (self.addon / name for name in TABLES)
        first.unlink()
        replace, identity, failed = os.replace, fr.table_install.file_version, []

        def locked(src, dest):
            if Path(dest) == second:
                failed.append(dest)
                raise PermissionError("second table in use")
            return replace(src, dest)

        with mock.patch.object(fr.os, "replace", side_effect=locked), mock.patch.object(
                fr.table_install, "file_version", lambda path: None if failed and Path(path) == first else identity(path)):
            seen, failures = self.check()
        self.assertEqual((seen, failures), (None, (fr.mtime_of(self.sv), 1)))
        self.assertFalse(first.exists())
        self.assertEqual(second.read_text(), "previous")

    def test_a_build_reports_its_outcome_to_the_game(self):
        self.assertEqual(self.check(), (fr.mtime_of(self.sv), fr.NO_FAILURES))
        health = json.loads((self.work / "health-build.json").read_text(encoding="utf-8"))
        self.assertIs(health["ok"], True)
        self.sv.write_text("second save")
        failing = mock.Mock(returncode=1, stdout="", stderr="boom")
        with mock.patch.object(fr.child_process, "run", return_value=failing):
            failures = fr.NO_FAILURES
            for _ in range(fr.RETRIES + 1):
                seen, failures = self.check(failures)
        health = json.loads((self.work / "health-build.json").read_text(encoding="utf-8"))
        self.assertIs(health["ok"], False)
        self.assertIn("last-refresh.md", health["note"])

    def test_locked_rollback_keeps_and_reports_the_previous_table(self):
        replace = os.replace
        first, second = (self.addon / name for name in TABLES)

        def locked(src, dest):
            if Path(dest) == second:
                # On Windows neither open file can be replaced. Simulate that constraint on POSIX.
                handles.enter_context(first.open("rb"))
                handles.enter_context(second.open("rb"))
                if os.name != "nt":
                    raise PermissionError("second table in use")
            if os.name != "nt" and Path(dest) == first and Path(src).suffix == ".old":
                raise PermissionError("first table in use")
            return replace(src, dest)

        with ExitStack() as handles, mock.patch.object(fr.os, "replace", side_effect=locked):
            seen, failures = self.check()
        self.assertIsNone(seen)
        self.assertEqual(failures, (fr.mtime_of(self.sv), 1))
        self.assertEqual((first.read_text(), second.read_text()), ("complete", "previous"))
        backups = list(self.addon.rglob("*.old"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), "previous")
        self.assertIn(str(backups[0].resolve()), (self.work / "last-refresh.md").read_text(encoding="utf-8"))
        self.assertEqual(self.check(failures), (fr.mtime_of(self.sv), fr.NO_FAILURES))
        self.assertEqual(second.read_text(), "complete")
        self.assertEqual(backups[0].read_text(), "previous")

    def test_changed_copy_during_failed_rollback_still_reports_the_backup(self):
        replace = os.replace

        def save_then_lock(src, dest):
            if Path(dest) == self.addon / TABLES[0]:
                if Path(src).suffix == ".old":
                    raise PermissionError("busy")
                self.copy().write_text("next save")
            replace(src, dest)

        with mock.patch.object(fr.os, "replace", side_effect=save_then_lock):
            self.assertEqual(self.check(), (None, fr.NO_FAILURES))
        backup, = self.addon.glob("*.old")
        self.assertIn(str(backup.resolve()), (self.work / "last-refresh.md").read_text(encoding="utf-8"))
        self.assert_previous(self.inputs, self.work)

    def test_rollback_reports_every_failed_restore_across_destinations(self):
        replace = os.replace
        destinations = (self.addon, self.inputs, self.work)

        def fail_restores(src, dest):
            if Path(src).suffix == ".old" and Path(dest).name in TABLES:
                raise PermissionError(f"busy in {Path(dest).parent.name}")
            replace(src, dest)
            if Path(dest) == self.addon / TABLES[1]:
                self.copy().write_text("new save during installation")

        with mock.patch.object(fr.os, "replace", side_effect=fail_restores):
            self.assertEqual(self.check(), (None, fr.NO_FAILURES))
        status = (self.work / "last-refresh.md").read_text(encoding="utf-8")
        for directory in destinations:
            backups = list(directory.glob("*.old"))
            self.assertEqual(len(backups), len(TABLES))
            for backup in backups:
                self.assertEqual(backup.read_text(), "previous")
                self.assertIn(os.path.normcase(backup), os.path.normcase(status))
            self.assertIn(f"busy in {directory.name}", status)
        for directory in (self.inputs, self.work):
            for name in REPORTS:
                self.assertEqual((directory / name).read_text(), "previous")

    def test_interrupt_just_after_replacement_restores_old_files(self):
        replace = os.replace

        def interrupt(src, dest):
            replace(src, dest)
            if Path(dest) == self.addon / TABLES[0] and Path(src).suffix == ".lua":
                raise KeyboardInterrupt

        with mock.patch.object(fr.os, "replace", side_effect=interrupt), self.assertRaises(KeyboardInterrupt):
            fr.refresh(self.sv)
        self.assert_previous(self.work, self.inputs, self.addon)

    def test_rollback_does_not_overwrite_a_different_install(self):
        replace = os.replace

        def another_install(src, dest):
            if Path(dest) == self.addon / TABLES[1]:
                (self.addon / TABLES[0]).write_text("another installation")
                raise PermissionError("busy")
            replace(src, dest)

        with mock.patch.object(fr.os, "replace", side_effect=another_install):
            self.assertEqual(self.check(), (None, (fr.mtime_of(self.sv), 1)))
        self.assertEqual((self.addon / TABLES[0]).read_text(), "another installation")
        self.assertEqual((self.addon / TABLES[1]).read_text(), "previous")

    def test_table_replaced_during_staging_is_not_overwritten(self):
        copyfile = fr.shutil.copyfile

        def another_install(src, dest):
            copyfile(src, dest)
            if Path(src) == self.addon / TABLES[1]:
                (self.addon / TABLES[0]).write_text("another installation")

        with mock.patch.object(fr.shutil, "copyfile", side_effect=another_install):
            self.assertEqual(self.check(), (None, (fr.mtime_of(self.sv), 1)))
        self.assertEqual((self.addon / TABLES[0]).read_text(), "another installation")
        self.assertEqual((self.addon / TABLES[1]).read_text(), "previous")

    def test_different_pull_start_invalidates_existing_reference(self):
        self.run_info["level"] = 47
        reference = self.work / (fr.slug(self.run_info) + "_reference.json")
        data = dict(snapshot=dict(level=47), selection=dict(instance="ZF"),
                    per_pull=[dict(log="a", index=1, start="old")])
        reference.write_text(json.dumps(data))
        fr.fpl_sv.snapshots.return_value.insert(0, dict(id=20, complete=True, level=47, time=1764999998))

        def export(argv, **kw):
            result = self.build(argv)
            if Path(argv[1]).name == "fpl_export.py":
                data["per_pull"][0]["start"] = "current"
                Path(argv[argv.index("--out") + 1]).write_text(json.dumps(data))
            return result

        self.process.side_effect = export
        self.assertTrue(fr.refresh(self.sv, deploy=False)[0])
        self.assertEqual(json.loads(reference.read_text())["per_pull"][0]["start"], "current")
        self.assert_previous(self.inputs, self.addon)

    def test_slimmed_snapshot_reuses_a_matching_automatic_export(self):
        self.run_info["level"] = 47
        fr.fpl_sv.snapshots.return_value.insert(0, dict(id=20, complete=True, slim=True, level=47, time=1764999998))
        previous = self.work / (fr.slug(self.run_info) + "_snap20.json")
        data = dict(snapshot=dict(level=47), selection=dict(instance="ZF"),
                    per_pull=[dict(log="a", index=1, start="current")])
        previous.write_text(json.dumps(data))
        (self.work / (fr.slug(self.run_info) + "_snap10.123.part.json")).write_text(json.dumps(data))
        data["snapshot"]["level"] = 48

        def export(argv, **kw):
            result = self.build(argv)
            if Path(argv[1]).name == "fpl_export.py":
                Path(argv[argv.index("--out") + 1]).write_text(json.dumps(data))
            return result

        self.process.side_effect = export
        self.assertTrue(fr.refresh(self.sv, deploy=False)[0])
        references = [argv[argv.index("--reference-inputs") + 1] for (argv,), _ in self.process.call_args_list
                      if "--reference-inputs" in argv]
        self.assertEqual(references, [str(previous), str(previous)])
        self.assert_previous(self.inputs, self.addon)
