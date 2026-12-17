"""A run the inputs can't make tables for exits with run_rejected.EXIT_STATUS; other failures keep status 2."""
import io
import sys
import unittest
from contextlib import redirect_stderr
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import build_item_scores
from pipeline import fpl_build
from pipeline import fpl_common
from model import run_rejected


class ExportStatus(unittest.TestCase):
    def status(self, error):
        args = fpl_build.options()
        with mock.patch.object(fpl_build, "build", side_effect=error), redirect_stderr(io.StringIO()) as err:
            return fpl_build.run(args), err.getvalue()

    def test_no_matching_pulls_is_a_rejected_run(self):
        self.assertEqual(self.status(fpl_common.NoPulls("no pulls match: ZF.")),
                         (run_rejected.EXIT_STATUS, "fpl_export: no pulls match: ZF.\n"))

    def test_an_unreadable_save_is_an_ordinary_stop(self):
        self.assertEqual(self.status(fpl_common.Stop("can't read the saved data: busy"))[0], 2)


class ScoreStatus(unittest.TestCase):
    def status(self, error):
        argv = ["build_item_scores.py", "--inputs", "inputs.json"]
        with mock.patch.object(sys, "argv", argv), mock.patch.object(build_item_scores.model_modes, "load_inputs",
                                                                       side_effect=error), \
                redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stop:
            build_item_scores.main()
        return stop.exception.code

    def test_a_full_attack_table_is_a_rejected_run(self):
        self.assertEqual(self.status(run_rejected.RunRejected("attack table overflow")), run_rejected.EXIT_STATUS)

    def test_a_rejected_export_is_a_rejected_run(self):
        self.assertEqual(self.status(fpl_common.RejectedRun("no snapshot #4")), run_rejected.EXIT_STATUS)

    def test_other_errors_keep_status_2(self):
        for error in (ValueError("bad number"), OSError("busy"), fpl_common.Stop("busy")):
            with self.subTest(error=error):
                self.assertEqual(self.status(error), 2)


if __name__ == "__main__":
    unittest.main()
