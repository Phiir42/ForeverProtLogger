"""The flip maps from real files: an inputs folder made of the anonymised fixtures, read and swept by the command itself
(research/flip_maps.py). A child process runs it with TZ set, because the fixtures give local clock times recorded at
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
# Made-up scores of items on the plan's candidate list, by Wowhead id, with the slot each would replace.
SCORES = {11302: (20., 13), 22270: (9., 8), 11784: (8., 16), 250583: (7., 9)}


def score_table():
    from pipeline import gear_payload
    from pipeline import rotation_cumulative as history
    from pipeline.generated import table_file
    catalog = {item: dict(name="", scores=[dict(delta=score, slot=slot, margin=3.) for _ in history.PACKS])
               for item, (score, slot) in SCORES.items()}
    return table_file("FPLGearScores", "a test", dict(
        gear_payload.pack_catalog(catalog), items={}, equipped={8: dict(name="Dusty Mail Boots")},
        profiles=[dict(label=label, samples=1) for label in history.PACKS]))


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
    (folder / "rotation-comparison.md").write_text("Unspent mana is valued at 1.91 threat per mana.\n",
                                                   encoding="utf-8")
    (folder / "ItemScoreData.lua").write_text(score_table(), encoding="utf-8")
    return consts


def value_of_the_boots(inputs):
    """What pipeline/item_events.py gives the new boots on the pulls of a sample."""
    from unittest import mock

    from pipeline import item_events, live_encounters
    from research import flip_gear, flip_trials
    files = flip_trials.find(inputs)
    every = live_encounters.qualifying_cases
    # Entrenching Boots less Dusty Mail Boots, without the worn enchant.
    stats = {"Armor": 397 - 270, "Strength": 11, "Stamina": 10 - 14, "Intellect": 10, "Defense": 3, "Spell power": 7}
    with mock.patch.object(live_encounters, "qualifying_cases", lambda *a: flip_trials.sampled(every(*a), PULLS)):
        _, _, bands, _ = item_events.value(files.export, files.saved, files.history, files.rotation, stats, (),
                                           runs=flip_gear.RUNS)
    return sum(b["weight"] * b["value"] for b in bands.values()) / sum(b["weight"] for b in bands.values())


def child(folder):
    """Run the command on the fixtures. Fewer runs a pull than the build plays keep this to a few seconds."""
    from unittest import mock

    from pipeline import aura_comparison, fpl_common, live_encounters
    from research import flip_gear, flip_maps
    inputs = folder / "inputs"
    consts = write_inputs(inputs)
    before = {p: p.stat().st_mtime_ns for p in inputs.rglob("*")}
    with (mock.patch.object(fpl_common, "load_constants", lambda *a, **k: consts),
          mock.patch.object(aura_comparison, "MAX_RUNS", aura_comparison.BLOCK_RUNS),
          mock.patch.object(live_encounters, "HAMMER_BLOCKS", 2),
          mock.patch.object(flip_gear, "UNIT_RUNS", flip_gear.RUNS)):
        flip_maps.main(["--inputs", str(inputs), "--sample", str(PULLS), "--assumptions", "damage", "--workers", "1",
                        "--json", str(folder / "maps.json"), "--html", str(folder / "maps.html")])
        (folder / "boots.json").write_text(json.dumps(value_of_the_boots(inputs)), encoding="utf-8")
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
            cls.boots = json.loads((Path(folder) / "boots.json").read_text(encoding="utf-8"))

    def test_every_band_and_choice_is_read(self):
        self.assertEqual((self.report["level"], self.report["mana_value"], self.report["sample"]), (51, 1.91, PULLS))
        self.assertEqual([c["title"] for c in self.report["choices"]], [
            "Aura, 1 attacker", "Aura, 2-4 attackers", "Aura, 5+ attackers", "Aura, Single boss",
            "Seal before a trash pull", "Seal before a boss pull", "Ability order, 1 attacker",
            "Ability order, 2-4 attackers", "Ability order, 5+ attackers", "Ability order, Single boss", "Gear, Feet",
            "Gear, Weapon", "Gear, Wrists"])

    def test_the_best_items_of_the_score_table_are_put_on(self):
        """An item whose effect the trials can't play is named and the next one takes its place."""
        gear = [c for c in self.report["choices"] if c["kind"] == "gear"]
        self.assertEqual([(c["options"], c["swap"]["score"], c["swap"]["left_out"]) for c in gear], [
            (["Dusty Mail Boots", "Entrenching Boots"], 9., ""),
            (["Inventor's Focal Sword", "Arbiter's Blade"], 8., ""),
            (["Noxxion's Shackles", "Warder's Wristguards"], 7., "10 less Nature resistance")])
        left, = (g for g in self.report["gaps"] if "Uther's Strength" in g)
        self.assertIn("no event rule for struck absorb", left)

    def test_an_item_is_worth_what_the_item_trials_give(self):
        boots = next(c for c in self.report["choices"] if c["title"] == "Gear, Feet")
        self.assertAlmostEqual(boots["rows"][1]["worth"] / self.boots, 1, places=5)

    def test_each_choice_knows_what_is_installed_and_what_was_recorded(self):
        for c in self.report["choices"]:
            self.assertIsNotNone(c["installed"], c["title"])
            self.assertEqual(c["pulls"], PULLS * len(c["bands"]))
            made, = c["maps"]
            self.assertLess(made["settings"][0]["value"], made["today"])
            self.assertLess(made["today"], made["settings"][-1]["value"])

    def test_recorded_pulls_are_counted_apart_from_projected_ones(self):
        """The fixture's recorded runs near level 51 include those exactly five levels below, so every band has some.
        test_flip_trials covers a band that has none."""
        own = {c["bands"][0]: c["recorded"] for c in self.report["choices"] if c["kind"] == "aura"}
        self.assertEqual(own, {"1 attacker": 1, "2-4 attackers": 43, "5+ attackers": 50, "Single boss": 14})
        self.assertEqual([g for g in self.report["gaps"] if "projected" in g], [])
        self.assertNotIn("only projected pulls near your level", self.page)

    def test_nobody_is_named(self):
        for private in ("Player-", "Creature-", "Tank", "WoWCombatLog"):
            self.assertNotIn(private, json.dumps(self.report) + self.page)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        with contextlib.redirect_stdout(sys.stderr):
            child(Path(sys.argv[2]))
    else:
        unittest.main()
