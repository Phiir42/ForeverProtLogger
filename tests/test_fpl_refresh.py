"""pipeline/fpl_refresh.py: choosing the dungeon run and the rotation's reference export (no game data read)."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401  (pipeline/ and model/ on the import path)
import fpl_refresh as fr


def pull(start, instance=None, logging=True, level=48):
    return dict(start=start, instance={"name": instance} if instance else None, logging=logging, level=level)


class Runs(unittest.TestCase):
    def runs(self, pulls):
        with mock.patch.object(fr.fe, "recorded_pulls", return_value=pulls):
            return fr.runs({})

    def test_runs_are_dungeon_pulls_close_together_newest_first(self):
        zf = [pull(1000, "Zul'Farrak", logging=False, level=47)] + [pull(1000 + 60 * i, "Zul'Farrak", level=47)
                                                                    for i in range(1, 6)]
        outdoors = [pull(5000 + i) for i in range(10)]
        wc = [pull(20000 + 60 * i, "Wailing Caverns") for i in range(5)]
        late = [pull(20000 + 60 * 4 + fr.RUN_GAP_S + 1, "Wailing Caverns")]
        got = self.runs(zf + outdoors + wc + late)
        self.assertEqual([(r["instance"], r["since"], r["pulls"], r["level"]) for r in got],
                         [("Wailing Caverns", 20000, 5, 48), ("Zul'Farrak", 1000, 5, 47)])  # the late pull is too few

    def test_a_level_up_starts_a_new_run(self):
        got = self.runs([pull(60 * i, "Zul'Farrak", level=47) for i in range(5)]
                        + [pull(300 + 60 * i, "Zul'Farrak", level=48) for i in range(5)])
        self.assertEqual([r["level"] for r in got], [48, 47])


class Reference(unittest.TestCase):
    def test_an_earlier_export_of_the_same_pulls_at_the_runs_level(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "inputs").mkdir()
            per_pull = [dict(log="a", index=1), dict(log="a", index=2), dict(log=None, index=None, skip="short")]
            export = root / "new.json"
            export.write_text(json.dumps(dict(snapshot=dict(level=48), selection=dict(instance="ZF"), per_pull=per_pull)))
            (root / "inputs" / "other.json").write_text(json.dumps(dict(
                snapshot=dict(level=47), selection=dict(instance="ZF"), per_pull=per_pull[:1])))
            (root / "inputs" / "ref.json").write_text(json.dumps(dict(
                snapshot=dict(level=47), selection=dict(instance="ZF"), per_pull=per_pull)))
            (root / "inputs" / "notes.json").write_text("[]")
            with mock.patch.object(fr, "ROOT", root), mock.patch.object(fr, "WORK", root / "auto"):
                got = fr.saved_reference(dict(instance="ZF", level=47), export)
                self.assertEqual(got.name, "ref.json")
                self.assertIsNone(fr.saved_reference(dict(instance="ZF", level=46), export))


class Install(unittest.TestCase):
    def test_only_the_tables_go_in_and_only_when_the_toc_lists_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            sv = game / "WTF" / "Account" / "A" / "SavedVariables" / "ForeverProtLogger.lua"
            sv.parent.mkdir(parents=True)
            sv.write_text("x")
            dest = game / "Interface" / "AddOns" / "ForeverProtLogger"
            dest.mkdir(parents=True)
            table = game / "RotationData.lua"
            table.write_text("FPLRotationData = {}")
            (dest / "ForeverProtLogger.toc").write_text("## Title: x\nRotation.lua\n")
            ok, note = fr.install_tables(sv, [table])
            self.assertFalse(ok)
            self.assertIn("restart", note)
            self.assertFalse((dest / "RotationData.lua").exists())
            (dest / "ForeverProtLogger.toc").write_text("## Title: x\nRotation.lua\nRotationData.lua\n")
            ok, note = fr.install_tables(sv, [table])
            self.assertTrue(ok)
            self.assertEqual((dest / "RotationData.lua").read_text(), "FPLRotationData = {}")
            self.assertEqual(sorted(p.name for p in dest.iterdir()), ["ForeverProtLogger.toc", "RotationData.lua"])


class Watch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.sv = self.dir / "ForeverProtLogger.lua"
        self.sv.write_text("x")
        patch = mock.patch.object(fr, "WORK", self.dir / "auto")
        patch.start()
        self.addCleanup(patch.stop)

    def check(self, seen, failures=fr.NO_FAILURES, refresh=None):
        with mock.patch.object(fr, "refresh", refresh or mock.Mock(return_value=(True, ["done"]))) as r:
            out = fr.check(str(self.sv), seen, failures, 0, True, False, sleep=lambda s: None)
        return out, r

    def test_a_new_save_is_refreshed_once(self):
        m = fr.mtime_of(self.sv)
        (seen, failures), r = self.check(None)
        self.assertEqual((seen, failures), (m, fr.NO_FAILURES))
        self.assertEqual(r.call_count, 1)
        (seen, _), r = self.check(seen)
        self.assertEqual(r.call_count, 0)
        self.assertIn("done", (self.dir / "auto" / "last-refresh.md").read_text(encoding="utf-8"))

    def test_a_failed_refresh_is_retried_then_given_up_until_the_next_save(self):
        boom = mock.Mock(side_effect=ValueError("half-written file"))
        seen, failures = None, fr.NO_FAILURES
        for attempt in range(fr.RETRIES):
            (seen, failures), _ = self.check(seen, failures, boom)
            self.assertIsNone(seen)
            self.assertEqual(failures, (fr.mtime_of(self.sv), attempt + 1))
        (seen, failures), _ = self.check(seen, failures, boom)
        self.assertEqual((seen, failures), (fr.mtime_of(self.sv), fr.NO_FAILURES))
        self.assertIn("half-written file", (self.dir / "auto" / "last-refresh.md").read_text(encoding="utf-8"))

    def test_a_newer_save_gets_its_own_retries(self):
        boom = mock.Mock(side_effect=ValueError("half-written file"))
        (seen, failures), _ = self.check(None, (fr.mtime_of(self.sv) - 60, fr.RETRIES), boom)
        self.assertIsNone(seen)
        self.assertEqual(failures, (fr.mtime_of(self.sv), 1))

    def test_a_timed_out_step_is_retried_with_its_log(self):
        hung = mock.Mock(side_effect=fr.StepTimeout("fpl_export.py", ["- `fpl_export.py` failed: stopped"]))
        (seen, failures), _ = self.check(None, refresh=hung)
        self.assertIsNone(seen)
        self.assertEqual(failures[1], 1)
        status = (self.dir / "auto" / "last-refresh.md").read_text(encoding="utf-8")
        self.assertIn("failed: stopped", status)
        self.assertIn("Trying again", status)

    def test_a_missing_or_moving_save_waits(self):
        self.sv.unlink()
        (seen, _), r = self.check(None)
        self.assertIsNone(seen)
        self.assertEqual(r.call_count, 0)

    def test_a_damaged_state_file_means_no_save_seen(self):
        state = self.dir / "state.json"
        state.write_text("{not json")
        self.assertIsNone(fr.load_seen(state))
        state.write_text("[]")
        self.assertIsNone(fr.load_seen(state))
        fr.save_seen(state, 12.5)
        self.assertEqual(fr.load_seen(state), 12.5)


class Step(unittest.TestCase):
    def test_a_hung_step_is_stopped_and_its_output_removed(self):
        log = []
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "ref.json"
            out.write_text("{\"cut off")
            with mock.patch.object(fr.subprocess, "run", side_effect=fr.subprocess.TimeoutExpired("x", 1)):
                with self.assertRaises(fr.StepTimeout):
                    fr.step(log, Path("pipeline/fpl_export.py"), "--out", out)
            self.assertFalse(out.exists())
        self.assertIn("stopped after", log[0])

    def test_a_failed_step_removes_its_output(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "ref.json"
            out.write_text("{\"cut off")
            failed = mock.Mock(returncode=1, stdout="", stderr="Traceback")
            with mock.patch.object(fr.subprocess, "run", return_value=failed):
                self.assertFalse(fr.step([], Path("pipeline/fpl_export.py"), "--out", out))
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
