"""The flip maps from real files: an inputs folder made of the anonymised fixtures, read and swept by the command itself
(tools/flip_maps.py). A child process runs it with TZ set, because the fixtures give local clock times recorded at
UTC-5 (tests/replay_fixture.py)."""
import contextlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import checkout_paths  # noqa: F401

PULLS = 2           # of each size


def write_inputs(folder):
    """An inputs folder as the refresh lays it out, and the constants with the fixture's character."""
    import accuracy_benchmark as ab
    import replay_fixture as rf
    from pipeline import fpl_build, fpl_common
    consts = fpl_common.load_constants()
    consts["character"] = {**consts["character"], **rf.CHARACTER}
    with tempfile.TemporaryDirectory() as unpacked:
        log, sv = rf.unpack(unpacked)
        args = fpl_build.options(sv=sv, logs=[log], no_write=True, no_diff=True, **rf.SELECTION)
        export, _ = fpl_build.build(args, consts)
        (folder / "save-copy").mkdir(parents=True)
        shutil.copy(sv, folder / "save-copy" / "ForeverProtLogger.lua")
    (folder / "Maraudon_20261214_2358_snap216.json").write_text(
        json.dumps(fpl_build.json_safe(export), default=str), encoding="utf-8")
    (folder / "dungeon-history.json").write_text(json.dumps(ab._load("dungeon-history.json")), encoding="utf-8")
    shutil.copy(Path(ab.BENCH) / "RotationData.lua", folder)
    (folder / "rotation-comparison.md").write_text("Unspent mana is valued at 1.91 threat per mana.\n", encoding="utf-8")
    return consts


def child(folder):
    """Run the command on the fixtures. Fewer runs a pull than the build plays keep this to a few seconds."""
    from unittest import mock

    from pipeline import aura_comparison, fpl_common, live_encounters
    from tools import flip_maps
    inputs = folder / "inputs"
    consts = write_inputs(inputs)
    before = {p: p.stat().st_mtime_ns for p in inputs.rglob("*")}
    with (mock.patch.object(fpl_common, "load_constants", lambda *a, **k: consts),
          mock.patch.object(aura_comparison, "MAX_RUNS", aura_comparison.BLOCK_RUNS),
          mock.patch.object(live_encounters, "HAMMER_BLOCKS", 2)):
        flip_maps.main(["--inputs", str(inputs), "--sample", str(PULLS), "--assumptions", "damage", "--workers", "1",
                        "--json", str(folder / "maps.json"), "--html", str(folder / "maps.html")])
    assert before == {p: p.stat().st_mtime_ns for p in inputs.rglob("*")}, "the inputs folder changed"


class RealFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run([sys.executable, __file__, "--child", folder], capture_output=True, text=True,
                                  timeout=300, env={**os.environ, "TZ": "EST5EDT", "PYTHONHASHSEED": "0",
                                                    "FPL_SIM_WORKERS": "1"})
            if done.returncode:
                raise AssertionError(done.stdout[-2000:] + done.stderr[-4000:])
            cls.report = json.loads((Path(folder) / "maps.json").read_text(encoding="utf-8"))
            cls.page = (Path(folder) / "maps.html").read_text(encoding="utf-8")

    def test_every_band_and_choice_is_read(self):
        self.assertEqual((self.report["level"], self.report["mana_value"], self.report["sample"]), (51, 1.91, PULLS))
        self.assertEqual([c["title"] for c in self.report["choices"]], [
            "Aura, 1 attacker", "Aura, 2-4 attackers", "Aura, 5+ attackers", "Aura, Single boss",
            "Seal before a trash pull", "Seal before a boss pull", "Ability order, 1 attacker",
            "Ability order, 2-4 attackers", "Ability order, 5+ attackers", "Ability order, Single boss"])

    def test_each_choice_knows_what_is_installed_and_what_was_recorded(self):
        for c in self.report["choices"]:
            self.assertIsNotNone(c["installed"], c["title"])
            self.assertEqual(c["pulls"], PULLS * len(c["bands"]))
            made, = c["maps"]
            self.assertLess(made["settings"][0]["value"], made["today"])
            self.assertLess(made["today"], made["settings"][-1]["value"])

    def test_a_band_of_projected_pulls_alone_is_said_to_be_one(self):
        """Near level 51 the fixture's own history holds large pulls only."""
        own = {c["bands"][0]: c["recorded"] for c in self.report["choices"] if c["kind"] == "aura"}
        self.assertEqual(own, {"1 attacker": 0, "2-4 attackers": 0, "5+ attackers": 3, "Single boss": 0})
        self.assertEqual([g.split(":")[0] for g in self.report["gaps"]], [name for name, n in own.items() if not n])
        self.assertIn("only projected pulls near your level", self.page)

    def test_nobody_is_named(self):
        for private in ("Player-", "Creature-", "Tank", "WoWCombatLog"):
            self.assertNotIn(private, json.dumps(self.report) + self.page)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        with contextlib.redirect_stdout(sys.stderr):
            child(Path(sys.argv[2]))
    else:
        unittest.main()
