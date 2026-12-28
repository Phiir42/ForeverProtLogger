"""Paired PC tests use local temporary folders and synthetic saves."""
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

from private_home import CHARACTER, HEALERS, setUpModule  # noqa: F401
from pipeline import history_files, paired_build as pair

HISTORY = b'{"version": 3, "guid": "me", "sessions": {"built": {}}}'


class ExchangeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.box = pair.Exchange(self.root / "shared", b"a" * 32)
        self.save = self.root / "save"
        self.save.write_bytes(b"first")

    def test_changed_or_missing_data_never_replaces_the_previous_copy(self):
        item = self.box.send(self.save)
        dest = self.root / "dest"
        self.box.receive(item, dest)
        self.assertEqual(dest.read_bytes(), b"first")
        self.save.write_bytes(b"second")
        second = self.box.send(self.save)
        obj = self.box.path(second)
        obj.write_bytes(b"incomplete")
        with self.assertRaises((ValueError, OSError)):
            self.box.receive(second, dest)
        obj.unlink()
        with self.assertRaises(OSError):
            self.box.receive(second, dest)
        self.assertEqual(dest.read_bytes(), b"first")

    def test_signed_manifest_cannot_be_swapped_or_edited(self):
        self.box.write("request", {"job": "one"})
        self.assertEqual(self.box.read("request"), {"job": "one"})
        path = self.box.root / "request.json"
        (self.box.root / "reply.json").write_bytes(path.read_bytes())
        with self.assertRaises(ValueError):
            self.box.read("reply")
        path.write_bytes(path.read_bytes().replace(b"one", b"two"))
        with self.assertRaises(ValueError):
            self.box.read("request")

    def test_live_log_transfer_stops_at_original_length(self):
        from unittest.mock import patch
        from pipeline import table_install
        original = table_install.file_version(self.save)
        self.save.write_bytes(b"first and more")
        with patch.object(table_install, "file_version", side_effect=[original, table_install.file_version(self.save)]):
            item = self.box.send(self.save, growing=True)
        dest = self.root / "copy"
        self.box.receive(item, dest)
        self.assertEqual(dest.read_bytes(), b"first")

    def test_replacing_manifest_retires_only_obsolete_objects(self):
        first = self.box.send(self.save)
        self.box.write("request", dict(files={"save": first}))
        self.save.write_bytes(b"next save")
        second = self.box.send(self.save)
        self.box.write("request", dict(files={"save": second}))
        self.assertTrue(self.box.path(second).exists())
        self.assertFalse(self.box.path(first).exists())

    def test_matching_job_and_revision_required(self):
        req = dict(job="fresh", code="new", player="laptop", builder="desktop")
        self.assertTrue(pair.matches(req, dict(req, files={})))
        for k in req:
            self.assertFalse(pair.matches(req, {**req, k: "other"}))

    def test_only_known_inputs(self):
        for name in ("../config/local.yaml", "logs/../../other", "save/other.lua", "logs/abc.txt",
                     "logs/WoWCombatLog-121226_123456.txt:extra", "auto/service.pid"):
            with self.assertRaises(ValueError):
                pair.input_path(self.root, name)

    def test_new_pairing_ignores_old_signed_manifests(self):
        self.box.write("request", {"job": "old"})
        other = pair.Exchange(self.root / "shared", b"b" * 32)
        other.write("request", {"job": "new"})
        self.assertEqual(self.box.read("request")["job"], "old")

    def test_gear_and_rotation_install_when_optional_advice_times_out(self):
        self.transfer(advice=False)

    def test_retained_exports_and_references_round_trip(self):
        self.transfer(case="exports")

    def test_updated_plans_return_to_player(self):
        self.transfer(case="plans")

    def test_after_run_rows_and_weights_round_trip(self):
        self.transfer(case="rows")

    def test_recovery_invalidates_a_reply_in_flight(self):
        self.transfer(case="restored")

    def test_a_reply_without_the_players_own_sessions_replaces_a_file_that_is_kept(self):
        self.transfer(case="history")

    def test_a_reply_replaces_a_damaged_history_that_is_kept(self):
        self.transfer(case="history-damaged")

    def offer(self):
        work = self.root / "player" / "inputs" / "auto"
        work.mkdir(parents=True)
        request = dict(job="job", code="version", player="laptop", builder="desktop")
        reply = dict(request, phase="tables", files={name: self.box.send(self.save) for name in pair.REQUIRED})
        return work, request, reply

    def test_unusable_histories_do_not_block_good_tables(self):
        from unittest.mock import patch
        work, request, reply = self.offer()
        with patch.object(pair.table_install, "install_tables", return_value=(True, "")) as install:
            for name in ("wisdom.json", "defense.json", "dungeon-history.json"):
                path = work / name
                for current, incoming in ((b"{", b"{"), (b'{"version":99}', b'{"version":99}'),
                                          (b'{"version":99}', HISTORY), (HISTORY, b"{"), (HISTORY, b"[]")):
                    with self.subTest(name=name, current=current, incoming=incoming):
                        path.write_bytes(current)
                        self.save.write_bytes(incoming)
                        reply["files"][name] = self.box.send(self.save)
                        install.reset_mock()
                        pair.accept(self.box, request, reply, work, self.root / "sv", lambda: None)
                        self.assertEqual(path.read_bytes(), current)
                        install.assert_called_once()
                        if current != incoming:
                            self.assertIn(name, (work / "last-refresh.md").read_text())
                del reply["files"][name]

    def test_a_locked_history_is_retried(self):
        work, request, reply = self.offer()
        path = work / "wisdom.json"
        path.mkdir()
        self.save.write_bytes(b'{"version": 1, "guid": "me", "sessions": {}}')
        reply["files"][path.name] = self.box.send(self.save)
        with self.assertRaisesRegex(OSError, "wisdom.json"):
            pair.accept(self.box, request, reply, work, self.root / "sv", lambda: None)
        self.assertEqual(list(work.iterdir()), [path])

    def test_notice_survives_a_failed_installation(self):
        from unittest.mock import patch
        work, request, reply = self.offer()
        path = work / "wisdom.json"
        path.write_bytes(b"{")
        history_files.write_json(path, {"version": 1}, '{"version":1}')
        with patch.object(pair.table_install, "install_tables", side_effect=[(False, "failed"), (True, "")]):
            with self.assertRaisesRegex(OSError, "failed"):
                pair.accept(self.box, request, reply, work, self.root / "sv", lambda: None)
            pair.accept(self.box, request, reply, work, self.root / "sv", lambda: None)
        self.assertIn(path.name, (work / "last-refresh.md").read_text())

    def test_builder_reports_its_own_copy(self):
        from pipeline import recovery_archive
        player, builder = self.root / "receive", self.root / "inputs" / "auto"
        for path in (player, builder):
            (path / "save-copy").mkdir(parents=True)
        record = {"id": 7, "start": 1000.0, "stop": 1020.0, "recovery": {"v": 1, "why": "pull", "ended": 30}}
        recovery_archive.update(str(player / "save-copy" / pair.SAVE), {"pulls": [record]})
        (builder / "save-copy" / pair.RECOVERY).write_bytes(b"{")
        pair.absorb_recovery(self.root, player)
        self.assertIn(pair.RECOVERY, (builder / "last-refresh.md").read_text())
        self.assertFalse((player / "last-refresh.md").exists())

    def test_later_report_for_same_save_reaches_player(self):
        self.transfer(case="late")

    def test_incomplete_rows_cannot_replace_larger_calibration(self):
        self.transfer(case="partial")

    def test_second_report_keeps_the_original_larger_calibration(self):
        import os
        from unittest.mock import patch

        identity = dict(player="laptop", builder="desktop", code="version")
        request = dict(identity, job="job", files={})
        sandbox = pair.build_dir(self.root, request)
        work = sandbox / "inputs" / "auto"
        work.mkdir(parents=True)
        marker = sandbox / "job.txt"
        marker.write_text("job")
        os.utime(marker, (1, 1))
        weights = work / "weight-errors.json"
        weights.write_text('{"runs":12}')
        self.box.write("request", request)
        self.box.write("tables", request)
        counts = iter((1, 2))

        def refresh(*args):
            weights.write_text('{"runs":%d}' % next(counts))

        with patch.object(pair, "run_step", side_effect=refresh) as step, patch(
                "pipeline.run_predictions.pending", return_value=True):
            pair.report(self.box, request, sandbox, 1, lambda: None)
            pair.builder_tick(self.box, identity, self.root, 1, lambda: None)
            self.assertEqual(step.call_count, 2)
        self.assertNotIn(weights.name, self.box.read("reports")["files"])
        self.assertEqual(weights.read_text(), '{"runs":12}')

    def test_recovery_reports_and_history_reach_the_player_and_follow_the_character(self):
        self.transfer(case="recovery")

    def test_a_locked_recovery_archive_is_left_out_of_the_request(self):
        from unittest.mock import patch
        real = pair.Exchange.send

        def locked(box, source, *args, **kwargs):
            if Path(source).name == pair.RECOVERY:
                raise PermissionError("locked by another process")
            return real(box, source, *args, **kwargs)

        with patch.object(pair.Exchange, "send", locked):
            self.transfer(case="recovery-locked")

    def test_an_unwritable_recovery_report_never_stops_the_tables(self):
        from unittest.mock import patch
        from pipeline import table_install
        real = table_install.publish

        def deny(files, dest, *args, **kwargs):
            files = list(files)
            if any(p.name == "recovery.md" for p in files):
                raise PermissionError("recovery.md is open in another program")
            return real(files, dest, *args, **kwargs)

        with patch.object(table_install, "publish", deny):
            self.transfer(case="recovery-unwritable")

    def test_a_recovery_archive_lost_in_transfer_never_stops_the_builder(self):
        self.transfer(case="recovery-missing")

    def test_recovery_files_the_builder_cannot_remove_never_stop_it_and_are_not_sent_stale(self):
        from unittest.mock import patch
        real = Path.unlink
        stuck = {"recovery.md", "recovery.json", pair.RECOVERY}

        def unlink(path, *args, **kwargs):
            if path.name in stuck and "desktop" in path.parts:
                raise PermissionError("read-only")
            return real(path, *args, **kwargs)

        with patch.object(Path, "unlink", unlink):
            self.transfer(case="recovery-stuck")

    def test_recovery_files_whose_details_cant_be_read_never_stop_a_build(self):
        from unittest.mock import patch
        real = Path.is_file

        def is_file(path):
            import sys
            # Denied where the paired build asks; the test's own setup and the recovery modules still read it.
            if path.name in pair.OPTIONAL and sys._getframe(1).f_code.co_filename == pair.__file__:
                raise PermissionError("access denied")
            return real(path)

        with patch.object(Path, "is_file", is_file):
            self.transfer(case="recovery-denied")

    def test_a_truncated_recovery_report_never_stops_the_tables(self):
        self.transfer(case="recovery-truncated")

    def test_a_failing_recovery_archive_never_stops_a_paired_build(self):
        from unittest.mock import patch
        with patch("pipeline.recovery_archive.update", side_effect=OSError("locked")), \
                patch("pipeline.recovery_archive.absorb", side_effect=ValueError("damaged")):
            self.transfer(case="recovery-fails")

    def save_during_a_build(self, recovered=False):
        """The player saves again while the builder works on the first save. Returns the player's tick, its work folder, the
        installed table and a run of the builder, after that first build."""
        import contextlib
        from unittest.mock import patch
        from pipeline import table_install

        sv = pair.input_path(self.root / "player", "save/" + pair.SAVE)
        log = pair.input_path(self.root / "player", "logs/WoWCombatLog-121226_123456.txt")
        addon = table_install.addon_dir(sv)
        work = self.root / "player" / "inputs" / "auto"
        for folder in (sv.parent, log.parent, addon, work):
            folder.mkdir(parents=True)
        sv.write_bytes(b"save 1")
        log.write_bytes(b"log")
        (addon / "ForeverProtLogger.toc").write_text("\n".join(pair.TABLES))
        paths = dict(saved_variables=str(sv), combat_logs_dir=str(log.parent), combat_log_archive=str(log.parent / "none"))
        identity = dict(player="laptop", builder="desktop", code="version")
        self.enterContext(patch("pipeline.snapshot_archive.load", return_value={}))
        self.enterContext(patch("pipeline.client_checks.refresh"))
        self.enterContext(patch.object(pair, "checkout", lambda code, sandbox: (sandbox / "config").mkdir(
            parents=True, exist_ok=True) or (sandbox / "config" / "constants.yaml").write_text("paths: {}")))
        previous = None
        steps = []

        def tick():
            nonlocal previous
            previous, message = pair.player_tick(self.box, identity, paths, work, previous, lambda: None)
            return message

        def run_step(sandbox, script, option, workers):
            steps.append(script)
            staged = pair.input_path(sandbox, "save/" + pair.SAVE).read_bytes()
            if script == "fpl_refresh.py":
                for name in pair.TABLES:
                    (sandbox / "inputs" / "auto" / name).write_bytes(b"tables of " + staged)
            if len(steps) == 1:
                sv.write_bytes(b"save 2, later")
                if recovered:
                    (work / history_files.RECOVERED).write_text("restored")
                self.assertEqual([tick(), tick()], ["Waiting for stable inputs", "Waiting for the builder"])

        def build():
            with patch.object(pair, "run_step", run_step), contextlib.suppress(OSError):
                pair.builder_tick(self.box, identity, self.root / "desktop", 4, lambda: None)
            return steps

        tick(), tick()
        build()
        return tick, work, addon / pair.TABLES[0], build

    def test_finished_tables_reach_a_player_who_saved_again(self):
        tick, work, table, build = self.save_during_a_build()
        self.assertEqual(tick(), "Tables from an earlier save received")
        self.assertEqual(table.read_bytes(), b"tables of save 1")
        self.assertFalse((work / "state.json").exists())        # the later save still counts as not built
        self.assertEqual(tick(), "Waiting for tables")
        self.assertEqual(build(), ["fpl_refresh.py", "fpl_refresh.py", "after_run.py"])
        self.assertEqual(tick(), "Tables and reports received")
        self.assertEqual(table.read_bytes(), b"tables of save 2, later")
        self.assertTrue((work / "state.json").exists())

    def test_tables_from_before_a_recovery_are_not_installed(self):
        tick, _, table, _ = self.save_during_a_build(recovered=True)
        self.assertEqual(self.box.read("tables")["phase"], "tables")
        self.assertEqual(tick(), "Waiting for tables")
        self.assertFalse(table.exists())

    def test_two_pcs_preserve_log_time_and_install_only_a_complete_current_build(self):
        self.transfer()

    def test_only_report_changes_reuse_installed_tables_for_the_same_save(self):
        self.transfer(case="reports")

    def test_revision_separates_only_known_reports(self):
        from pipeline.build_revision import revisions
        def key(name, blob):
            return revisions(f"100644 blob {blob}\t{name}\0".encode()).split(":")
        for name in ("pipeline/after_run.py", "pipeline/run_mana.py", "pipeline/pack_replay.py"):
            self.assertEqual(key(name, "a")[0], key(name, "b")[0])
            self.assertNotEqual(key(name, "a")[1], key(name, "b")[1])
        for name in ("pipeline/unknown.py", "requirements.lock", "model/pull_sim.py", "config/constants.yaml"):
            self.assertNotEqual(key(name, "a")[0], key(name, "b")[0])

    def test_report_edits_preserve_the_step_cache_but_table_edits_isolate_it(self):
        def folder(code):
            return pair.build_dir(self.root, dict(code=code))
        self.assertEqual(folder("tables:a"), folder("tables:b"))
        self.assertNotEqual(folder("tables:a"), folder("new:a"))

    def old_builds(self, *codes):
        """Build folders of these table revisions, the first one current, and its request."""
        folders = [pair.build_dir(self.root, dict(code=code)) for code in codes]
        for folder in folders:
            (folder / "game" / "logs").mkdir(parents=True)
            (folder / "game" / "logs" / "log.txt").write_text("copy")
        self.addCleanup(pair.KEPT_FOLDERS.clear)
        return dict(code=codes[0] + ":reports"), folders

    def link(self, path, target):
        """A junction on Windows, which needs no special rights, and a symbolic link elsewhere."""
        if sys.platform == "win32":
            import _winapi
            _winapi.CreateJunction(str(target), str(path))
        else:
            path.symlink_to(target, target_is_directory=True)

    def test_only_build_folders_of_other_revisions_are_removed(self):
        request, (current, *old) = self.old_builds("new", "old", "older")
        others = [self.root / "inputs" / "auto" / "wisdom.json", self.root / "inputs" / "paired" / "settings.json",
                  current.parent / "notes" / "kept.txt", current.parent / ("a" * 21) / "kept.txt",
                  current.parent / ("b" * 20)]
        for path in others:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("kept")
        pair.drop_old_builds(self.root, request)
        self.assertTrue((current / "game" / "logs" / "log.txt").is_file())
        self.assertFalse(any(folder.exists() for folder in old))
        self.assertEqual([path.read_text() for path in others], ["kept"] * len(others))

    def test_removing_old_builds_never_reaches_through_a_link(self):
        request, (current, old) = self.old_builds("new", "old")
        outside = self.root / "history"
        outside.mkdir()
        (outside / "recorded.json").write_text("only copy")
        linked = current.parent / ("c" * 20)
        self.link(linked, outside)
        self.link(old / "game" / "linked", outside)
        pair.drop_old_builds(self.root, request)
        self.assertFalse(old.exists())
        self.assertTrue(linked.exists())
        self.assertEqual((outside / "recorded.json").read_text(), "only copy")

    def test_a_build_folder_that_is_itself_a_link_is_left_alone(self):
        for name in ("build", "paired"):
            with self.subTest(name=name):
                root = self.root / ("linked-" + name)
                paired = root / "inputs" / "paired"
                link = paired / "build" if name == "build" else paired
                link.parent.mkdir(parents=True)
                elsewhere = self.root / ("elsewhere-" + name)
                kept = elsewhere / ("build" if name == "paired" else "") / ("d" * 20) / "kept.txt"
                kept.parent.mkdir(parents=True)
                kept.write_text("kept")
                self.link(link, elsewhere)
                pair.drop_old_builds(root, dict(code="new:reports"))
                self.assertEqual(kept.read_text(), "kept")

    def test_a_build_folder_with_the_last_copy_of_something_stays(self):
        import json
        log = "game/logs/WoWCombatLog-121226_123456.txt"
        scan = "inputs/auto/enemy-scan.json"

        def entries(*keys, guid="me"):
            return json.dumps(dict(version=4, guid=guid, logs=dict.fromkeys(keys, {})))

        def sized(size, time=None):
            entry = dict(fingerprint=[size, time]) if time else dict(size=size)
            return json.dumps(dict(version=4, guid="me", logs=dict(a=entry)))
        boss = "inputs/auto/boss-spell-scan.json"
        cases = {"log": ({log: "events"}, {}, True),
                 "longer log": ({log: "more events"}, {log: "events"}, True),
                 "archived log": ({log: "events"}, {"game/archive/Archive-" + Path(log).name: "events"}, False),
                 "grown log": ({log: "events"}, {log: "more events"}, False),
                 "entry of a deleted log": ({scan: entries("a", "b")}, {scan: entries("b")}, True),
                 "no scan": ({scan: entries("a")}, {}, True),
                 "other character": ({scan: entries("a", guid="you")}, {scan: entries("a")}, True),
                 "damaged scan": ({scan: "{"}, {scan: entries("a")}, True),
                 "entry of more of its log": ({scan: sized(9, 1)}, {scan: sized(5, 2)}, True),
                 "entry of less of its log": ({scan: sized(5, 2)}, {scan: sized(9, 1)}, False),
                 "boss entry of more": ({boss: sized(9)}, {boss: sized(5)}, True),
                 "same entries": ({scan: entries("a")}, {scan: entries("a", "b")}, False),
                 "kept history": ({"inputs/auto/history-kept/wisdom.json/1.json": "{}"}, {}, True)}
        for case, (before, after, stays) in cases.items():
            with self.subTest(case=case):
                request, (current, old) = self.old_builds(case, "old")
                for folder, files in ((old, before), (current, after)):
                    for name, text in files.items():
                        (folder / name).parent.mkdir(parents=True, exist_ok=True)
                        (folder / name).write_text(text)
                pair.drop_old_builds(self.root, request)
                self.assertEqual(old.exists(), stays)
                pair.shutil.rmtree(old, ignore_errors=True)
                pair.shutil.rmtree(current)

    def finished(self):
        """A builder whose current request is answered, with one older build folder."""
        from unittest.mock import patch
        import os
        request, (current, old) = self.old_builds("new", "old")
        (current / "job.txt").write_text("job")
        os.utime(current / "job.txt", (1, 1))
        identity = dict(player="laptop", builder="desktop", code=request["code"])
        request = dict(identity, job="job", files={})
        for name in ("request", "tables", "reports"):
            self.box.write(name, request)

        def tick():
            os.utime(current / "job.txt", (1, 1))       # the builder looks again after five minutes
            return pair.builder_tick(self.box, identity, self.root, 1, lambda: None)
        patched = patch("pipeline.run_predictions.pending", return_value=False)
        patched.start()
        self.addCleanup(patched.stop)
        return old, tick

    def test_old_builds_go_only_after_the_new_revision_has_answered(self):
        from unittest.mock import patch
        import subprocess
        old, tick = self.finished()
        reply = self.box.read("reports")
        self.box.write("reports", dict(reply, job="earlier"))
        with patch.object(pair, "build", side_effect=subprocess.CalledProcessError(1, "step")):
            with self.assertRaises(subprocess.CalledProcessError):
                tick()
        self.assertTrue(old.exists())
        self.box.write("reports", reply)
        self.assertEqual(tick(), "Build complete")
        self.assertFalse(old.exists())

    def test_a_failed_removal_never_stops_the_builder(self):
        from unittest.mock import patch
        old, tick = self.finished()
        with patch.object(pair.shutil, "rmtree", side_effect=PermissionError("denied")):
            self.assertEqual(tick(), "Build complete")
        self.assertTrue(old.exists())

    @unittest.skipUnless(sys.platform == "win32", "only Windows refuses to delete an open file")
    def test_an_old_build_with_an_open_file_goes_once_it_is_closed(self):
        old, tick = self.finished()
        with (old / "game" / "logs" / "log.txt").open():
            self.assertEqual(tick(), "Build complete")
            self.assertTrue(old.exists())
        self.assertEqual(tick(), "Build complete")
        self.assertFalse(old.exists())

    def transfer(self, advice=True, case=None):
        from unittest.mock import patch
        import json
        from pipeline import table_install

        game = self.root / "player"
        sv = pair.input_path(game, "save/" + pair.SAVE)
        sv.parent.mkdir(parents=True)
        sv.write_bytes(b"fake")
        sv.with_name("Auctionator.lua").write_bytes(b"prices")
        source = pair.input_path(game, "logs/WoWCombatLog-121226_123456.txt")
        source.parent.mkdir(parents=True)
        source.write_bytes(b"sample")
        addon = table_install.addon_dir(sv)
        addon.mkdir(parents=True)
        toc = addon / "ForeverProtLogger.toc"
        toc.write_text("\n".join(pair.TABLES))
        work = game / "inputs" / "auto"
        work.mkdir(parents=True)
        if case == "reports":
            (work / "RotationData.lua").write_bytes(b"prior")
        own = {"history": b'{"version": 3, "guid": "me", "sessions": {"mine": {}}}', "history-damaged": b"{"}.get(case)
        if own:
            (work / "dungeon-history.json").write_bytes(own)
        paths = dict(saved_variables=str(sv), combat_logs_dir=str(source.parent),
                     combat_log_archive=str(source.parent / "archive"))
        identity = dict(player="laptop", builder="desktop", code="version")
        builder = self.root / "desktop"
        wanted = pair.TABLES if advice else pair.TABLES[:2]
        if case == "partial":
            (work / "weight-errors.json").write_text('{"runs":12}')
        from pipeline import recovery_archive
        record = {"id": 7, "start": 1000.0, "stop": 1020.0, "recovery": {"v": 1, "why": "pull", "ended": 30}}
        if case in ("recovery", "recovery-locked", "recovery-missing", "recovery-denied"):
            # The player's archive holds a record whose pull the save no longer has.
            (work / "save-copy").mkdir(parents=True)
            recovery_archive.update(str(work / "save-copy" / pair.SAVE), {"pulls": [record]})
        retained = {"exports": ["Dungeon_snap12.json", "Dungeon_reference.json"],
                    "plans": ["talent-plan.json", "consumables-kept.json"],
                    "rows": ["after-run/rows/2026-12-18T193952_Test.json", "weight-errors.json"]}.get(case, [])
        for name in retained:
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            (work / name).write_text('{"runs":1}')

        def fake_checkout(root, sandbox):
            (sandbox / "config").mkdir(parents=True, exist_ok=True)
            (sandbox / "config" / "constants.yaml").write_text("paths: {}")

        def fake_run(sandbox, script, option, workers):
            self.assertEqual(workers, 16)
            private = json.loads((sandbox / "config" / "local.yaml").read_text())
            # The builder's own settings name the players, the character also for the scripts that skip local.yaml.
            self.assertEqual((private["character"], private["healers"]), (CHARACTER, HEALERS))
            self.assertEqual(yaml.safe_load((sandbox / "config" / "constants.yaml").read_text())["character"], CHARACTER)
            cfg = private["paths"]
            self.assertEqual(Path(cfg["saved_variables"]).read_bytes(), b"fake")
            self.assertEqual(Path(cfg["saved_variables"]).with_name("Auctionator.lua").read_bytes(), b"prices")
            log = Path(cfg["combat_logs_dir"]) / source.name
            self.assertEqual(log.stat().st_mtime_ns, source.stat().st_mtime_ns)
            outputs = sandbox / "inputs" / "auto"
            if script == "fpl_refresh.py":
                if case == "reports":
                    self.assertEqual((outputs / "previous-rotation.lua").read_bytes(), b"prior")
                    self.assertFalse((outputs / "RotationData.lua").exists())
                self.assertEqual(option, "--no-deploy")
                (outputs / "dungeon-history.json").write_bytes(HISTORY)
                for name in retained:
                    self.assertEqual((outputs / name).read_text(), '{"runs":1}')
                    if case != "rows":
                        (outputs / name).write_text('{"runs":2}')
                for name in wanted:
                    (outputs / name).write_bytes(b"result")
                if case == "recovery-missing":
                    self.assertFalse((outputs / "save-copy" / pair.RECOVERY).exists())
                if case == "recovery":
                    staged = recovery_archive.pulls(str(outputs / "save-copy" / pair.SAVE), {})
                    self.assertEqual([p["id"] for p in staged], [7])
                if case and case.startswith("recovery") and case != "recovery-stuck":
                    (outputs / "recovery.md").write_text("recovery report")
                    (outputs / "recovery.json").write_text('{"rows": []}')
            else:
                self.assertTrue(self.box.read("tables"))
                if case == "partial":
                    (outputs / "weight-errors.json").write_text('{"runs":1}')
                if case == "rows":
                    for name in retained:
                        (outputs / name).write_text('{"runs":2}')
                (outputs / "after-run.md").write_text("report")

        def tick(previous):
            return pair.player_tick(self.box, identity, paths, work, previous, lambda: None)

        job, _ = tick(None)
        source.write_bytes(b"log keeps growing between checks")
        with patch("pipeline.snapshot_archive.load", return_value={}), patch("pipeline.client_checks.refresh"):
            tick(job)
        if case == "recovery-missing":
            self.box.path(self.box.read("request")["files"]["history/" + pair.RECOVERY]).unlink()
            earlier = pair.build_dir(builder, self.box.read("request")) / "inputs" / "auto" / "save-copy"
            earlier.mkdir(parents=True)
            (earlier / pair.RECOVERY).write_bytes(b"an earlier request's archive")
        if case == "recovery-stuck":
            # An earlier build of this revision left reports and another request's archive the builder can't remove.
            old = pair.build_dir(builder, self.box.read("request")) / "inputs" / "auto"
            (old / "save-copy").mkdir(parents=True)
            (old / "recovery.md").write_text("stale")
            (old / "recovery.json").write_text("stale")
            (old / "save-copy" / pair.RECOVERY).write_bytes(b"stale")
        with patch.object(pair, "checkout", fake_checkout), patch.object(pair, "run_step", fake_run):
            pair.builder_tick(self.box, identity, builder, 16, lambda: None)
            pair.builder_tick(self.box, identity, builder, 16, lambda: None)
        if case == "restored":
            old = self.box.read("request")["job"]
            (work / "history-recovered").write_text("new")
            with patch("pipeline.snapshot_archive.load", return_value={}), patch("pipeline.client_checks.refresh"):
                tick(job)
            self.assertNotEqual(self.box.read("request")["job"], old)
            self.assertFalse(self.box.read("request")["reports_only"])
            self.assertFalse((work / "dungeon-history.json").exists())
            return
        if case == "recovery-truncated":
            sent = self.box.path(self.box.read("tables")["files"]["recovery.md"])
            sent.write_bytes(sent.read_bytes()[:12])
        toc.write_text(pair.TABLES[0])
        with self.assertRaises(OSError):
            tick(job)
        self.assertFalse((work / pair.TABLES[0]).exists())
        self.assertFalse((work.parent / pair.TABLES[0]).exists())
        toc.write_text("\n".join(pair.TABLES))
        old = sv.stat()
        sv.write_bytes(b"new save")
        self.assertNotEqual(tick(job)[0], job)
        self.assertFalse((addon / pair.TABLES[0]).exists())
        import os
        sv.write_bytes(b"fake")
        os.utime(sv, ns=(old.st_atime_ns, old.st_mtime_ns))
        source.write_bytes(b"active log has grown")
        self.assertEqual(tick(job)[1], "Tables and reports received")
        self.assertEqual((work / "after-run.md").read_text(), "report")
        if case == "partial":
            self.assertEqual((work / "weight-errors.json").read_text(), '{"runs":12}')
        if case == "late":
            reply = self.box.read("reports")
            reply["files"]["after-run.md"] = self.box.send(self.save, "reports")
            self.box.write("reports", reply)
            tick(job)
            self.assertEqual((work / "after-run.md").read_bytes(), b"first")
        if own:
            self.assertIn("dungeon-history.json", (work / "last-refresh.md").read_text())
        self.assertEqual((work / "dungeon-history.json").read_bytes(), HISTORY)
        self.assertEqual([p.read_bytes() for p in (work / history_files.KEPT).rglob("*.json") if p.is_file()], [own] * bool(own))
        if case in ("recovery-unwritable", "recovery-stuck", "recovery-truncated", "recovery-denied"):
            self.assertFalse((work / "recovery.md").exists())
        elif case and case.startswith("recovery"):
            self.assertEqual((work / "recovery.md").read_text(), "recovery report")
            self.assertEqual((work / "recovery.json").read_text(), '{"rows": []}')
        if case in ("recovery-locked", "recovery-denied"):
            self.assertNotIn("history/" + pair.RECOVERY, self.box.read("request")["files"])
        if case == "recovery":
            # The builder keeps the player's history, for the day it becomes the PC played on.
            own = recovery_archive.pulls(str(builder / "inputs" / "auto" / "save-copy" / pair.SAVE), {})
            self.assertEqual([p["id"] for p in own], [7])
        for name in retained:
            self.assertEqual((work / name).read_text(), '{"runs":2}')
        for name in wanted:
            self.assertEqual((addon / name).read_bytes(), b"result")
        if case == "reports":
            identity["code"] = "version:reports2"
            with patch("pipeline.snapshot_archive.load", return_value={}), patch("pipeline.client_checks.refresh"):
                tick(job)
            self.assertTrue(self.box.read("request")["reports_only"])
            with patch.object(pair, "checkout", fake_checkout), patch.object(pair, "run_step", wraps=fake_run) as run:
                pair.builder_tick(self.box, identity, builder, 16, lambda: None)
                self.assertEqual([call.args[1] for call in run.call_args_list], ["after_run.py"])
                self.assertEqual((run.call_args.args[0] / "inputs/auto/RotationData.lua").read_bytes(), b"result")
            with patch.object(pair, "accept", wraps=pair.accept) as accept:
                tick(job)
                self.assertEqual([c.args[2]["phase"] for c in accept.call_args_list], ["reports"])
            with patch("pipeline.snapshot_archive.load", return_value={}), patch("pipeline.client_checks.refresh"):
                identity["code"] = "other:reports2"
                tick(job)
                self.assertFalse(self.box.read("request")["reports_only"])
                identity["code"] = "version:reports3"
                sv.write_bytes(b"a different save")
                tick(tick(job)[0])
                self.assertFalse(self.box.read("request")["reports_only"])
