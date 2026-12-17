"""pipeline/step_cache.py and step_trace.py through fpl_refresh.step: a step whose recorded inputs are unchanged is
reused with identical outputs; a changed input file, imported module, listed folder or checked path runs it
again; a script that starts a process is not stored. The scripts are small stand-ins run as real processes."""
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

    def test_old_entries_and_their_files_are_pruned(self):
        for word in range(step_cache.KEEP + 2):
            self.inputs = self.data / f"export{word}.json"        # another argument: another entry
            self.inputs.write_text(f"export {word} ")
            self.run_step()
        self.assertEqual(len(list((self.cache_dir / "entries").glob("gear_plan.py-*.json"))), step_cache.KEEP)
        self.assertEqual(len(list((self.cache_dir / "blobs").iterdir())), 2 * step_cache.KEEP)


if __name__ == "__main__":
    unittest.main()
