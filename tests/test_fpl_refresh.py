"""pipeline/fpl_refresh.py: choosing the dungeon run and the rotation's reference export (no game data read)."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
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


if __name__ == "__main__":
    unittest.main()
