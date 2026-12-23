"""pipeline/step_cache.py and step_trace.py through fpl_refresh.step: a step whose recorded inputs are unchanged is
reused with identical outputs; a changed input file, imported module, listed folder or checked path runs it
again; a script that starts a process is not stored. The scripts are small stand-ins run as real processes."""
import json
import os
import shutil
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import fpl_refresh as fr
from pipeline import step_cache

SCRIPT = textwrap.dedent('''
    import argparse, os, sys
    from pathlib import Path
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import helper
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs")
    ap.add_argument("--out")
    args = ap.parse_args()
    here = Path(args.inputs).parent
    names = sorted(os.listdir(here / "logs"))
    extra = "flag" if os.path.exists(here / "flag") else "no flag"
    text = Path(args.inputs).read_text() + helper.WORD + ",".join(names) + extra
    part = Path(args.out).with_suffix(".tmp")            # written beside the output and moved into place
    part.write_text(text)
    os.replace(part, args.out)
    (here / "side.json").write_text(text.upper())
    print("wrote", args.out)
''')


class StepCache(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.code = self.tmp / "code"
        self.code.mkdir()
        self.script = self.code / "gear_plan.py"
        self.script.write_text(SCRIPT)
        (self.code / "helper.py").write_text("WORD = 'one'\n")
        self.data = self.tmp / "data"
        (self.data / "logs").mkdir(parents=True)
        (self.data / "logs" / "a.txt").write_text("log")
        self.inputs = self.data / "export.json"
        self.inputs.write_text("export ")
        self.cache_dir = self.tmp / "cache"
        self.builds = 0
        self.enterContext(mock.patch.object(fr, "ROOT", self.tmp))

    def run_step(self, script=None):
        """One step in a new build folder, as each refresh has; returns (ok, log line, output text)."""
        self.builds += 1
        build = self.tmp / f".build-{self.builds}"
        build.mkdir()
        cache = step_cache.StepCache(self.cache_dir, build)
        log = []
        out = build / "plan.md"
        ok = fr.step(log, script or self.script, "--inputs", self.inputs, "--out", out, cache=cache)
        cache.close()
        self.last_log = log
        text = out.read_text() if out.is_file() else None
        shutil.rmtree(build)
        return ok, log[-1], text

    def test_unchanged_inputs_reuse_identical_outputs(self):
        ok, line, first = self.run_step()
        self.assertTrue(ok, line)
        self.assertEqual(first, "export onea.txtno flag")
        (self.data / "side.json").unlink()
        ok, line, second = self.run_step()
        self.assertTrue(ok)
        self.assertIn("reused", line)
        self.assertIn("wrote", line)
        self.assertEqual(second, first)
        self.assertEqual((self.data / "side.json").read_text(), first.upper())   # other written files come back

    def test_changed_inputs_run_the_step_again(self):
        changes = [lambda: self.inputs.write_text("export two "),
                   lambda: (self.code / "helper.py").write_text("WORD = 'three'\n"),
                   lambda: (self.data / "logs" / "b.txt").write_text("new log"),
                   lambda: (self.data / "flag").write_text("")]
        self.run_step()
        for count, change in enumerate(changes):
            with self.subTest(change=count):
                change()
                ok, line, text = self.run_step()
                self.assertTrue(ok)
                self.assertNotIn("reused", line)
        self.assertEqual(text, "export two threea.txt,b.txtflag")
        self.assertIn("reused", self.run_step()[1])

    def test_a_failed_run_is_not_stored(self):
        self.script.write_text(SCRIPT + "sys.exit(1)\n")
        self.assertFalse(self.run_step()[0])
        ok, line, _ = self.run_step()
        self.assertFalse(ok)
        self.assertNotIn("reused", line)

    def test_a_script_that_starts_a_process_is_not_stored(self):
        self.script.write_text(SCRIPT + "import subprocess\nsubprocess.run([sys.executable, '-c', 'pass'])\n")
        self.run_step()
        ok, line, _ = self.run_step()
        self.assertTrue(ok)
        self.assertNotIn("reused", line)
        self.assertIn("not kept for reuse: the script started a process", "\n".join(self.last_log))

    def test_scripts_outside_the_list_are_not_traced(self):
        other = self.code / "advice_data.py"
        shutil.copy(self.script, other)
        self.run_step(other)
        self.assertNotIn("reused", self.run_step(other)[1])
        self.assertFalse((self.cache_dir / "entries").exists())

    def test_unchanged_timestamp_and_length_do_not_hide_changed_source(self):
        cache = step_cache.StepCache(self.tmp / "home" / "inputs" / "auto" / "step-cache", self.tmp, self.code)
        path = self.code / "helper.py"
        stamp = path.stat().st_mtime_ns
        before = cache.content(str(path))
        path.write_text("WORD = 'two'\n")
        os.utime(path, ns=(stamp, stamp))
        self.assertNotEqual(before, cache.content(str(path)))

    def test_cache_rejects_an_entry_from_before_the_trace_captured_preloaded_modules(self):
        cache = step_cache.StepCache(self.cache_dir, self.tmp)
        entry = cache.entry_path("before")
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text(json.dumps(dict(version=1, reads={}, checked={}, listed={}, writes={}, stdout="")))
        self.assertIsNone(cache.lookup("before"))

    def test_a_damaged_entry_is_not_used(self):
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        (self.cache_dir / "hashes.json").write_text('{"a": null, "b": [1, 2, "c"]}', encoding="utf-8")
        cache = step_cache.StepCache(self.cache_dir, self.tmp, self.tmp)
        self.assertEqual(list(cache.hashes), ["b"])
        path = cache.entry_path("x")
        path.parent.mkdir(parents=True, exist_ok=True)
        for text in ("[]", "null", "{", json.dumps({"version": step_cache.VERSION}),
                     json.dumps({"version": step_cache.VERSION, "reads": None}),
                     json.dumps({"version": step_cache.VERSION, "writes": {}, "reads": {}, "listed": {}, "checked": {}}),
                     json.dumps({"version": step_cache.VERSION, "writes": None})):
            path.write_text(text, encoding="utf-8")
            self.assertIsNone(cache.lookup("x"), text)
            cache.prune("y")

    def test_an_input_that_can_not_be_read_now_is_not_taken_for_a_missing_one(self):
        cache = step_cache.StepCache(self.cache_dir, self.tmp, self.tmp)
        path, absent = cache.entry_path("x"), str(self.data / "absent")
        path.parent.mkdir(parents=True)
        entry = dict(version=step_cache.VERSION, stdout="", writes={}, reads={}, listed={}, checked={})
        for part, state, call in (("reads", None, "stat"), ("listed", None, "listdir"), ("checked", "missing", "stat")):
            path.write_text(json.dumps({**entry, part: {absent: state}}), encoding="utf-8")
            with self.subTest(part):
                self.assertIsNotNone(cache.lookup("x"))
                with mock.patch.object(step_cache.os, call, side_effect=PermissionError("in use")):
                    self.assertIsNone(cache.lookup("x"))

    def test_an_output_that_can_not_be_read_is_not_left_out(self):
        """The entry would bring back the other outputs without it."""
        cache = step_cache.StepCache(self.cache_dir, self.tmp, self.tmp)
        manifest, side = self.tmp / "manifest.json", self.data / "side.json"
        manifest.write_text(json.dumps(dict(reads={}, listed={}, checked={}, untraced=None, writes=[str(side)])), encoding="utf-8")
        self.assertIsNone(cache.store("x", manifest, [], ""))                   # it wrote the file and removed it
        self.assertEqual(cache.lookup("x")["writes"], {})
        side.write_text("in use")
        with mock.patch.object(Path, "read_bytes", side_effect=PermissionError("in use")):
            self.assertIn("could not store it", cache.store("x", manifest, [], ""))

    def test_an_output_written_through_a_temporary_file_is_kept(self):
        # As the table scripts write theirs. Python reports the folder of a NamedTemporaryFile as opened for writing.
        self.script.write_text(SCRIPT + "from pipeline import generated\ngenerated.write_atomic(Path(args.out), text)\n")
        ok, line, first = self.run_step()
        self.assertTrue(ok, self.last_log)
        self.assertEqual(len(self.last_log), 1, self.last_log)
        ok, line, second = self.run_step()
        self.assertIn("reused", line)
        self.assertEqual(second, first)

    def test_old_entries_and_their_files_are_pruned(self):
        for word in range(step_cache.KEEP + 2):
            self.inputs = self.data / f"export{word}.json"        # another argument: another entry
            self.inputs.write_text(f"export {word} ")
            self.run_step()
        self.assertEqual(len(list((self.cache_dir / "entries").glob("gear_plan.py-*.json"))), step_cache.KEEP)
        self.assertEqual(len(list((self.cache_dir / "blobs").iterdir())), 2 * step_cache.KEEP)

    def test_a_version_never_reuses_the_output_of_another_versions_code(self):
        """Each installed version of the code has its own folder and the old ones stay on disk, unchanged."""
        def version(name, word):
            folder = self.tmp / "versions" / name / "code"
            shutil.copytree(self.code, folder / "pipeline")
            (folder / "pipeline" / "helper.py").write_text(f"WORD = '{word}'\n")
            return folder

        def run(folder):
            build = self.tmp / ".build"
            build.mkdir()
            cache = step_cache.StepCache(self.tmp / "home" / "inputs" / "auto" / "step-cache", build, folder)
            log = []
            out = build / "plan.md"
            self.assertTrue(fr.step(log, folder / "pipeline" / "gear_plan.py", "--inputs", self.inputs, "--out", out,
                                    cache=cache), log)
            cache.close()
            text = out.read_text()
            shutil.rmtree(build)
            return "reused" in log[-1], text
        old, new, same = version("1", "one"), version("2", "two"), version("3", "two")
        self.assertEqual(run(old), (False, "export onea.txtno flag"))
        self.assertEqual(run(new), (False, "export twoa.txtno flag"))
        self.assertEqual(run(same), (True, "export twoa.txtno flag"))       # only the folder and the times differ
        self.assertEqual(run(old), (False, "export onea.txtno flag"))       # going back
        shutil.rmtree(old)
        self.assertEqual(run(new)[1], "export twoa.txtno flag")

    def test_a_checked_code_file_is_compared_by_its_contents(self):
        folders = [self.tmp / name for name in "ab"]
        for folder in folders:
            folder.mkdir()
            (folder / "rates.yaml").write_text("x: 1")
        os.utime(folders[1] / "rates.yaml", (1, 1))
        a, b = (step_cache.StepCache(self.tmp / "home" / "inputs" / "auto" / "cache", self.tmp / "build", f)
                for f in folders)
        path = str(folders[0] / "rates.yaml")
        info = os.stat(path)
        state = a.recorded(path, [info.st_size, info.st_mtime_ns])
        self.assertEqual(b.checked(b.real(a.norm(path))), state)
        (folders[1] / "rates.yaml").write_text("x: 2")
        self.assertNotEqual(b.checked(b.real(a.norm(path))), state)
        self.assertEqual(a.recorded(path, [info.st_size, 5]), [info.st_size, 5])      # changed since it was checked


if __name__ == "__main__":
    unittest.main()
