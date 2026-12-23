"""Version selection uses only disposable directories and never starts a process."""
import itertools
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import version_marks as marks


class Selection(unittest.TestCase):
    now = 1700000000

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)

    def test_only_one_watcher_per_work_folder(self):
        from pipeline import child_process

        lock = self.base / child_process.WATCHER_LOCK
        watch = mock.Mock()
        with mock.patch.object(child_process, "LEAVE_S", 0), \
                mock.patch.object(child_process, "end_children_with_this_process", return_value=True) as job:
            with marks.only_one(lock), self.assertRaises(BlockingIOError):
                self.assertEqual(marks.holder(lock), os.getpid())
                child_process.only_watcher(self.base, watch)
            watch.assert_not_called()
            job.assert_not_called()
            child_process.only_watcher(self.base, watch)
            job.assert_called_once_with()
            watch.assert_called_once_with()

    def version(self, number, *names):
        path = self.base / "versions" / f"{number:04d}-abcdef123456"
        (path / "marks").mkdir(parents=True)
        for name in names:
            self.mark(path, name)
        return path

    def mark(self, version, name, age=0):
        path = version / "marks" / name
        path.write_text("env", encoding="utf-8")
        stamp = self.now - age
        os.utime(path, (stamp, stamp))

    def test_no_usable_version(self):
        self.assertIsNone(marks.pick(self.base, self.now))
        self.version(1, "confirmed")
        self.version(2, "ready", "rejected", "confirmed")
        self.version(3, "ready", "removed", "confirmed")
        self.assertIsNone(marks.pick(self.base, self.now))

    def test_every_combination_of_permanent_marks(self):
        older = self.version(1, "ready", "confirmed", "resting")
        names = ("ready", "confirmed", "removed", "rejected", "resting")
        for number, flags in enumerate(itertools.product((False, True), repeat=len(names)), 2):
            selected = set(itertools.compress(names, flags))
            candidate = self.version(number, *selected)
            with self.subTest(selected=selected):
                allowed = "ready" in selected and not selected.intersection({"removed", "rejected"})
                resting = {"confirmed", "resting"} <= selected
                self.assertEqual(marks.may_run(candidate, self.now), allowed and not resting)
                choice = marks.pick(self.base, self.now)
                if allowed and not resting:
                    self.assertEqual(choice, candidate)
                elif allowed:
                    self.assertIn(choice, (older, candidate))
                else:
                    self.assertEqual(choice, older)
            self.mark(candidate, "removed")

    def test_trial_gives_way_and_can_retry_after_the_delay(self):
        older = self.version(9999, "ready", "confirmed")
        trial = self.version(10000, "ready")
        for n in range(1, marks.MAX_STARTS + 1):
            self.assertEqual(marks.pick(self.base, self.now), trial)
            self.mark(trial, f"start-{n}")
        self.assertEqual(marks.pick(self.base, self.now + marks.REST_S - 1), older)
        self.assertEqual(marks.pick(self.base, self.now + marks.REST_S), trial)
        self.mark(trial, "confirmed")
        self.assertEqual(marks.pick(self.base, self.now), trial)
        self.assertEqual(marks.pick(self.base, self.now, (trial,)), older)

    def test_confirmed_fallback_uses_oldest_rest_and_honours_skips(self):
        first = self.version(1, "ready", "confirmed")
        self.mark(first, "resting", 200)
        second = self.version(2, "ready", "confirmed", "resting")
        self.assertEqual(marks.pick(self.base, self.now), first)
        self.assertEqual(marks.pick(self.base, self.now, (first,)), second)
        self.assertEqual(marks.pick(self.base, self.now + marks.REST_S), second)
        self.assertIsNone(marks.pick(self.base, self.now, (first, second)))

    def test_invalid_version_names_cannot_outrank_an_installation(self):
        first = self.version(1, "ready")
        self.version(2, "ready").rename(first.parent / "9999-backup")
        self.assertEqual(marks.pick(self.base, self.now), first)

    def test_clock_adjustment_cannot_disable_retries_forever(self):
        first = self.version(1, "ready", "confirmed")
        second = self.version(2, "ready", "confirmed")
        self.mark(second, "resting", -marks.AHEAD_S)
        self.assertEqual(marks.pick(self.base, self.now), first)
        self.assertEqual(marks.pick(self.base, self.now - 1), second)

    def test_directory_cannot_substitute_for_a_ready_mark(self):
        version = self.version(1)
        (version / "marks" / "ready").mkdir()
        with self.assertRaises(OSError):
            marks.pick(self.base, self.now)

    def test_cannot_observe_rejection(self):
        self.version(1, "ready")
        original = marks.written

        def read(path):
            if path.name == "rejected":
                raise PermissionError
            return original(path)

        with mock.patch.object(marks, "written", side_effect=read), self.assertRaises(PermissionError):
            marks.pick(self.base, self.now)
