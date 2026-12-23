"""pipeline/step_trace.py's Trace, in this process: which opens count as reads and writes, moved files, folder
listings, stat-only checks, compiled modules and the standard library, and the modules of a whole run.
test_step_cache.py runs it end to end."""
import json
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import step_cache
from pipeline import step_trace


class TraceRecords(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.trace = step_trace.Trace(self.tmp / "manifest.json")

    def key(self, path):
        return os.path.normcase(os.path.abspath(path))

    def file(self, name, text="x"):
        path = self.tmp / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_a_read_records_the_hash_when_first_opened(self):
        path = self.file("in.txt", "before")
        before = step_cache.file_hash(str(path))
        self.trace.opened(str(path), "r", 0)
        path.write_text("after", encoding="utf-8")
        self.trace.opened(str(path), "r", 0)
        self.assertEqual(self.trace.reads[self.key(path)][:2], [before, 6])

    def test_a_missing_input_is_recorded_as_missing(self):
        self.trace.opened(str(self.tmp / "absent.txt"), "r", 0)
        self.assertEqual(self.trace.reads[self.key(self.tmp / "absent.txt")], [None, None, None])

    def test_an_input_that_can_not_be_read_leaves_the_run_untraced(self):
        """It is there, so the script could get other contents the next time, and the entry would still match."""
        path = str(self.file("in.txt"))
        refused = mock.Mock(side_effect=PermissionError("in use"))
        for name, target, ask in (("content", (step_trace, "file_hash"), lambda trace: trace.opened(path, "r", 0)),
                                  ("listing", (step_trace, "listing_hash"), lambda trace: trace.hook("os.listdir", (path,))),
                                  ("check", None, lambda trace: trace.test(path, lambda info: True))):
            trace = step_trace.Trace(self.tmp / "manifest.json")
            with self.subTest(name):
                if target is None:
                    trace.real_stat = refused
                    ask(trace)
                else:
                    with mock.patch.object(*target, refused):
                        ask(trace)
                self.assertIn("could not read", trace.untraced)
                self.assertEqual((trace.listed, trace.checked), ({}, {}))

    def test_truncating_writes_are_outputs_and_appends_are_also_inputs(self):
        out, log = self.file("out.txt"), self.file("log.txt")
        self.trace.opened(str(out), "w", 0)
        self.trace.opened(str(log), "a", 0)
        self.assertEqual(self.trace.writes, {self.key(out), self.key(log)})
        self.assertNotIn(self.key(out), self.trace.reads)
        self.assertIn(self.key(log), self.trace.reads)

    def test_os_open_flags_decide_like_modes(self):
        new, update = self.file("new.bin"), self.file("update.bin")
        self.trace.opened(str(new), None, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
        self.trace.opened(str(update), None, os.O_RDWR)
        self.assertNotIn(self.key(new), self.trace.reads)
        self.assertIn(self.key(update), self.trace.reads)
        self.assertEqual(self.trace.writes, {self.key(new), self.key(update)})

    def test_a_file_written_then_moved_is_recorded_under_its_final_name(self):
        part, final = self.tmp / "plan.tmp", self.tmp / "plan.md"
        self.trace.opened(str(part), "w", 0)
        self.trace.hook("os.rename", (str(part), str(final), -1, -1))
        self.assertEqual(self.trace.writes, {self.key(final)})

    def test_a_listing_and_a_stat_only_check(self):
        folder = self.tmp / "logs"
        folder.mkdir()
        self.file("logs/a.txt")
        self.trace.hook("os.listdir", (str(folder),))
        self.assertEqual(self.trace.listed[self.key(folder)], step_cache.listing_hash(self.key(folder)))
        self.assertFalse(self.trace.test(str(self.tmp / "flag"), lambda info: True))
        self.assertEqual(self.trace.checked[self.key(self.tmp / "flag")], "missing")
        self.assertTrue(self.trace.test(str(folder), lambda info: True))
        self.assertEqual(self.trace.checked[self.key(folder)], "dir")

    def test_a_compiled_module_counts_as_its_source(self):
        cache = self.tmp / "__pycache__"
        cache.mkdir()
        tag = sys.implementation.cache_tag
        self.assertEqual(self.trace.path(str(cache / f"helper.{tag}.pyc")), self.key(self.tmp / "helper.py"))
        self.assertIsNone(self.trace.path(str(self.tmp / "stray.pyc")))

    def test_the_standard_library_and_the_manifest_are_left_out(self):
        self.assertIsNone(self.trace.path(os.path.join(sysconfig.get_paths()["stdlib"], "json", "__init__.py")))
        self.assertIsNone(self.trace.path(str(self.tmp / "manifest.json")))
        self.assertIsNone(self.trace.path(3))       # a file descriptor

    def test_starting_a_process_marks_the_run_untraced(self):
        self.trace.hook("subprocess.Popen", ("python", [], None, None))
        self.trace.hook("socket.connect", (None, None))
        self.assertEqual(self.trace.untraced, "started a process")

    def test_save_leaves_out_checks_of_files_also_read_or_written(self):
        path = self.file("both.txt")
        self.trace.test(str(path), lambda info: True)
        self.trace.opened(str(path), "r", 0)
        self.trace.save()
        saved = json.loads((self.tmp / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["checked"], {})
        self.assertEqual(list(saved["reads"]), [self.key(path)])

    def test_every_module_of_the_code_that_a_run_uses_is_an_input(self):
        """step_trace.py loads some of them for itself before its hook, and the traced script then opens no file for them."""
        script = self.file("script.py", "import json, sys\nfrom pipeline import fpl_common, generated, step_cache\n"
                           "print(json.dumps([m.__file__ for m in sys.modules.values() if getattr(m, '__file__', None)]))\n")
        root = Path(step_trace.__file__).resolve().parents[1]
        run = subprocess.run([sys.executable, step_trace.__file__, str(self.tmp / "manifest.json"), str(script)], cwd=root,
                             check=True, capture_output=True, text=True)
        used = {self.key(name) for name in json.loads(run.stdout) if Path(name).resolve().is_relative_to(root)}
        early = {"generated.py", "locations.py", "ownership.py", "step_cache.py", "_paths.py"}
        self.assertLessEqual(early | {"fpl_common.py"}, {os.path.basename(name) for name in used})
        used.add(self.key(step_trace.__file__))
        reads = json.loads((self.tmp / "manifest.json").read_text(encoding="utf-8"))["reads"]
        self.assertLessEqual(used, reads.keys())
        self.assertTrue(all(reads[name][0] for name in used))


if __name__ == "__main__":
    unittest.main()
