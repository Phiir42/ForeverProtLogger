"""scripts/fpl_refresh.py: choosing the dungeon run and the rotation's reference export (no game data read)."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fpl_refresh as fr  # noqa: E402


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

    def check(self, seen, failures=0, refresh=None):
        with mock.patch.object(fr, "refresh", refresh or mock.Mock(return_value=(True, ["done"]))) as r:
            out = fr.check(str(self.sv), seen, failures, 0, True, False, sleep=lambda s: None)
        return out, r

    def test_a_new_save_is_refreshed_once(self):
        m = fr.mtime_of(self.sv)
        (seen, failures), r = self.check(None)
        self.assertEqual((seen, failures), (m, 0))
        self.assertEqual(r.call_count, 1)
        (seen, _), r = self.check(seen)
        self.assertEqual(r.call_count, 0)
        self.assertIn("done", (self.dir / "auto" / "last-refresh.md").read_text(encoding="utf-8"))

    def test_a_failed_refresh_is_retried_then_given_up_until_the_next_save(self):
        boom = mock.Mock(side_effect=ValueError("half-written file"))
        seen, failures = None, 0
        for attempt in range(fr.RETRIES):
            (seen, failures), _ = self.check(seen, failures, boom)
            self.assertIsNone(seen)
            self.assertEqual(failures, attempt + 1)
        (seen, failures), _ = self.check(seen, failures, boom)
        self.assertEqual((seen, failures), (fr.mtime_of(self.sv), 0))
        self.assertIn("half-written file", (self.dir / "auto" / "last-refresh.md").read_text(encoding="utf-8"))

    def test_a_refresh_that_failed_a_step_is_retried_and_nothing_to_do_is_not(self):
        failed = mock.Mock(return_value=(False, ["export failed"]))
        (seen, failures), _ = self.check(None, 0, failed)
        self.assertEqual((seen, failures), (None, 1))
        nothing = mock.Mock(return_value=(None, ["No usable dungeon run"]))
        (seen, failures), _ = self.check(None, 0, nothing)
        self.assertEqual((seen, failures), (fr.mtime_of(self.sv), 0))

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


class RefreshOutcome(unittest.TestCase):
    """refresh() with its steps stubbed: what counts as failed, and what is compared before installing."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        game = Path(tmp.name) / "game"
        self.sv = game / "WTF" / "Account" / "A" / "SavedVariables" / "ForeverProtLogger.lua"
        self.addon = game / "Interface" / "AddOns" / "ForeverProtLogger"
        self.sv.parent.mkdir(parents=True)
        self.addon.mkdir(parents=True)
        self.sv.write_text("x")
        (self.addon / "ForeverProtLogger.toc").write_text("ItemScoreData.lua RotationData.lua")
        self.work = Path(tmp.name) / "repo" / "inputs" / "auto"
        run = dict(instance="Zul'Farrak", since=1765000000, until=1765003000, level=48, pulls=8)
        snap = {"id": 22, "level": 48}
        for target, attr, value in ((fr, "WORK", self.work), (fr, "ROOT", Path(tmp.name) / "repo"),
                                    (fr, "runs", lambda db: [run]), (fr, "reference_snapshot", lambda snaps, r: snap),
                                    (fr.fe, "load_constants", lambda: {}), (fr.fe, "load_sv", lambda sv: {}),
                                    (fr.fe, "snapshots", lambda db: [snap]), (fr.fe, "pick_snapshot", lambda s: snap),
                                    (fr.fe, "level_of", lambda s: 48)):
            patcher = mock.patch.object(target, attr, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        (Path(tmp.name) / "repo" / "inputs").mkdir(parents=True)

    def fake_step(self, fail=()):
        def step(log, script, *args):
            if Path(script).name in fail:
                return False
            args = list(args)
            for flag in ("--out", "--addon-data", "--report"):
                if flag in args:
                    Path(args[args.index(flag) + 1]).write_text("built " + Path(script).name)
            return True
        return step

    def test_a_failed_rotation_installs_nothing(self):
        with mock.patch.object(fr, "step", self.fake_step(fail={"rotation_report.py"})):
            ok, log = fr.refresh(str(self.sv))
        self.assertIs(ok, False)
        self.assertFalse((self.addon / "ItemScoreData.lua").exists())

    def test_tables_are_compared_with_the_installed_addon(self):
        with mock.patch.object(fr, "step", self.fake_step()):
            self.assertIs(fr.refresh(str(self.sv))[0], True)
            self.assertTrue((self.addon / "RotationData.lua").exists())
            (self.addon / "RotationData.lua").unlink()      # say the install was lost
            ok, log = fr.refresh(str(self.sv))
        self.assertIs(ok, True)
        self.assertTrue((self.addon / "RotationData.lua").exists(), log)

    def test_a_step_failing_in_every_run_is_a_failure(self):
        with mock.patch.object(fr, "step", self.fake_step(fail={"fpl_export.py"})):
            self.assertIs(fr.refresh(str(self.sv))[0], False)
        with mock.patch.object(fr, "runs", lambda db: []):
            self.assertIsNone(fr.refresh(str(self.sv))[0])


class Step(unittest.TestCase):
    def test_a_hung_step_is_stopped_and_fails(self):
        log = []
        with mock.patch.object(fr.subprocess, "run", side_effect=fr.subprocess.TimeoutExpired("x", 1)):
            self.assertFalse(fr.step(log, Path("scripts/fpl_export.py")))
        self.assertIn("stopped after", log[0])


if __name__ == "__main__":
    unittest.main()
