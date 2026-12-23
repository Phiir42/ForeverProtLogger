"""Publication by the current PC service and its children under one lock."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import generated, locations, ownership, table_install

ADDON = Path("Interface", "AddOns", "ForeverProtLogger")


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.tmp = Path(os.path.realpath(folder.name))
        self.home = self.tmp / "checkout"
        self.work = self.home / "inputs" / "auto"
        self.work.mkdir(parents=True)
        self.game = self.tmp / "game"
        self.addon = self.game / ADDON
        self.addon.mkdir(parents=True)
        (self.addon / "ForeverProtLogger.toc").write_text("ItemScoreData.lua\nRunReviewData.lua\n", encoding="utf-8")
        self.sv = self.game / "WTF" / "Account" / "A" / "SavedVariables" / "ForeverProtLogger.lua"
        (self.work / "installation.json").write_text(json.dumps(
            {"addon": str(self.addon), "service": str(self.tmp / "service"), "within": [str(self.tmp)]}), encoding="utf-8")
        self.env = {**os.environ, "USERPROFILE": str(self.tmp / "profile")}

    def owner(self, name):
        (self.work / locations.STOPPED).unlink(missing_ok=True)
        (self.work / locations.PUBLISHER).write_text(name, encoding="utf-8")

    def local(self, code=None):
        return mock.patch.multiple(locations, HOME=self.home, INPUTS=self.home / "inputs", WORK=self.work,
                                   CODE=code or self.home)


class Lock(Folder):
    def test_loaded_publication_modules_trigger_restart(self):
        from pipeline import pc_service as fpl_service

        loaded = {"pipeline/" + name + ".py" for name in ("ownership", "locations", "version_marks", "destinations")}
        self.assertFalse(loaded - fpl_service.SERVICE_CODE)

    def test_publication_metadata_never_enters_a_build_manifest(self):
        from pipeline.step_trace import Trace

        with self.local(code=locations.CODE):
            trace = Trace(str(self.tmp / "manifest"))
            for name in (locations.PUBLISHER, locations.STOPPED, ownership.LOCK):
                path = self.work / name
                trace.opened(path, None, os.O_RDWR | os.O_CREAT)
                trace.check(path, "missing")
                self.assertIsNone(trace.path(path))
                self.assertIsNotNone(trace.path(self.tmp / name))
            trace.loaded()
            for module in (locations, ownership):
                self.assertIn(trace.path(module.__file__), trace.reads)
            self.assertFalse(trace.writes)
            self.assertFalse(trace.checked)
            self.assertIsNotNone(trace.path(self.work / "installation.json"))

    def test_ownership_is_held_until_the_batch_is_restored(self):
        script = """
from pathlib import Path
import sys
from pipeline import locations, ownership
locations.WORK = Path(sys.argv[1])
ownership.WAIT_S = 0
try:
    with ownership.changing():
        print("free")
except ownership.Busy:
    print("busy")
"""
        def check(expected):
            result = subprocess.run([sys.executable, "-c", script, str(self.work)], check=True,
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.stdout.strip(), expected)

        files = [self.tmp / name for name in ("ItemScoreData.lua", "RunReviewData.lua")]
        for file in files:
            file.write_text("new")
            (self.addon / file.name).write_text("old")
        with self.local(), mock.patch.dict(os.environ, self.env):
            with self.assertRaisesRegex(ValueError, "abort"):
                with table_install.publish(files, self.addon, lambda: None):
                    check("busy")
                    raise ValueError("abort")
            check("free")
            self.assertEqual([(self.addon / file.name).read_text() for file in files], ["old", "old"])

    def test_a_stale_writer_cannot_move_or_delete_shared_results(self):
        target = self.work / "advice.json"
        target.write_text("kept")
        self.owner("other")
        with self.local():
            with self.assertRaises(ownership.NotPublisher):
                generated.write_atomic(target, "new")
            with self.assertRaises(ownership.NotPublisher):
                generated.remove(target)
            with self.assertRaises(ownership.NotPublisher):
                generated.replace(target, self.tmp / "moved")
        self.assertEqual(target.read_text(), "kept")

    def test_threads_and_nested_changes(self):
        with self.local():
            with ownership.permit(self.work / "a"), ownership.permit(self.addon / "b"):
                generated.write_atomic(self.work / "a", "1")
            with self.assertRaises(ZeroDivisionError), ownership.changing():
                raise ZeroDivisionError
            self.owner("0002-b")
            with self.assertRaises(ownership.NotPublisher):         # changing() left nothing behind
                generated.write_atomic(self.work / "a", "2")
            (self.work / locations.PUBLISHER).unlink()
            errors = []

            def write(n):
                try:
                    for i in range(20):
                        generated.write_atomic(self.work / f"t{n}", str(i))
                except OSError as exc:
                    errors.append(exc)
            threads = [threading.Thread(target=write, args=(n,)) for n in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(errors, [])
        self.assertEqual([(self.work / f"t{n}").read_text() for n in range(4)], ["19"] * 4)

    def test_which_files_have_an_owner(self):
        with self.local():
            for path, wanted in ((self.work / "wisdom.json", True), (self.work / "save-copy" / "a.xz", True),
                                 (self.home / "inputs" / "RotationData.lua", True), (self.addon / "RotationData.lua", True),
                                 (self.work / "health-update.json", False), (self.work / "version-state.json", False),
                                 (self.home / "inputs" / "local-comparisons" / "x.json", False),
                                 (self.home / "docs" / "facts.md", False), (self.tmp / "report.md", False)):
                self.assertEqual(ownership.shared(path), wanted, path)
