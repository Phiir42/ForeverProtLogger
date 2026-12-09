"""Tests for the model's command-line modes (model/model_modes.py) and its unchanged default run.

The default run must print exactly what it printed before the modes were added (fixtures/model_default_output.txt,
saved from the unmodified model). The modes are tested on made-up inputs files, and on the real one when the
SavedVariables and combat log are on this machine.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL = os.path.join(ROOT, "model", "forever_prot_weights_model.py")
sys.path.insert(0, os.path.join(ROOT, "model"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import forever_prot_weights_model as m  # noqa: E402
import model_modes as mm  # noqa: E402


def V(v, src="test"):
    return dict(value=v, source=src)


def inputs_file(**over):
    """A minimal fpl_export.py-shaped file built from the model's own numbers."""
    d = {
        "snapshot": dict(id=1, level=m.CHAR["LEVEL"]),
        "CHAR": {"recorded": {k: V(v) for k, v in m.CHAR.items()},
                 "buff_independent": {k: V(v) for k, v in m.CHAR.items()}},
        "FIGHT": {k: V(v) for k, v in m.FIGHT.items()},
        "TALENTS": {k: V(v) for k, v in m.TALENTS.items()},
        "ASSUMPTIONS": {k: V(v) for k, v in m.ASSUMPTIONS.items()},
        "buff_independent_overrides": {"MANA_SPRING": V(0.0)},
        "per_pull": [dict(start_mana=0.3, length=30.0), dict(start_mana=0.9, length=50.0),
                     dict(start_mana=None, length=10.0)],
        "items": {"slots": {"INVTYPE_FINGER": [11, 12], "INVTYPE_SHOULDER": [3], "INVTYPE_CLOAK": [15],
                            "INVTYPE_WEAPONMAINHAND": [16]},
                  "equipped": [], "sets": [], "bags": [], "bank": []},
    }
    for k, v in over.items():
        d[k] = v
    return d


class DefaultRunUnchanged(unittest.TestCase):
    def test_no_arguments_prints_what_the_unmodified_model_printed(self):
        got = subprocess.run([sys.executable, MODEL], capture_output=True, text=True, cwd=ROOT, check=True).stdout
        with open(os.path.join(ROOT, "tests", "fixtures", "model_default_output.txt"), encoding="utf-8") as f:
            self.assertEqual(got, f.read())

    def test_model_returns_ln_ttd(self):
        r = m.model()
        self.assertIn("ln_ttd", r)
        self.assertGreater(r["ln_ttd"], 0)


class Merged(unittest.TestCase):
    def test_file_values_win_and_gaps_keep_the_model(self):
        data = inputs_file()
        data["FIGHT"]["N_MOBS"] = V(4)
        data["ASSUMPTIONS"]["RF"] = V(None)
        del data["ASSUMPTIONS"]["LAM"]
        data["ASSUMPTIONS"]["NEW_THING"] = V(15)
        d, kept, extra = mm.merged(m, data, "recorded")
        self.assertEqual(d["FIGHT"]["N_MOBS"], 4)
        self.assertEqual(d["ASSUMPTIONS"]["RF"], m.ASSUMPTIONS["RF"])
        self.assertIn("ASSUMPTIONS.RF", kept)
        self.assertIn("ASSUMPTIONS.LAM", kept)
        self.assertEqual(extra, ["ASSUMPTIONS.NEW_THING"])
        self.assertEqual(m.FIGHT["N_MOBS"], 5)          # the module's own dicts are untouched

    def test_buff_independent_takes_its_char_and_overrides(self):
        data = inputs_file()
        data["CHAR"]["buff_independent"]["HP"] = V(4000)
        data["ASSUMPTIONS"]["MANA_SPRING"] = V(1.7)
        d, _, _ = mm.merged(m, data, "buff_independent")
        self.assertEqual(d["CHAR"]["HP"], 4000)
        self.assertEqual(d["ASSUMPTIONS"]["MANA_SPRING"], 0.0)
        d, _, _ = mm.merged(m, data, "recorded")
        self.assertEqual(d["ASSUMPTIONS"]["MANA_SPRING"], 1.7)


class Runs(unittest.TestCase):
    def setUp(self):
        self.d, _, _ = mm.merged(m, inputs_file(), "recorded")

    def test_same_numbers_as_the_model(self):
        w, _, _, _ = mm.run(m, self.d)
        self.assertEqual(w, m.model()["weights"])

    def test_per_pull_is_the_mean_of_the_pulls(self):
        pulls = mm.pull_list(inputs_file())
        self.assertEqual(pulls, [(0.3, 30.0), (0.9, 50.0)])         # the pull without a start mana is left out
        w, _, _, runs = mm.run(m, self.d, pulls)
        one = m.model(START_MANA=0.3, T_PULL=30.0)["weights"]
        two = m.model(START_MANA=0.9, T_PULL=50.0)["weights"]
        for k in w:
            self.assertAlmostEqual(w[k], (one[k] + two[k]) / 2)

    def test_general_weights_average_pull_and_single_target(self):
        W, wp, w1 = mm.general_weights(m, self.d, None)
        self.assertEqual(wp, m.model()["weights"])
        self.assertEqual(w1, m.model(N_MOBS=1, CONS_UPTIME=0.0)["weights"])
        self.assertAlmostEqual(W["Intellect"], (wp["Intellect"] + w1["Intellect"]) / 2)


class Gear(unittest.TestCase):
    def setUp(self):
        self.data = inputs_file()
        self.d, _, _ = mm.merged(m, self.data, "buff_independent")
        W, _, _ = mm.general_weights(m, self.d, None)
        self.W = W

    def item(self, name, loc, slot=None, usable=True, **stats):
        return dict(name=name, equip_loc=loc, slot=slot, usable=usable, why_not=None if usable else "no", stats=stats,
                    enchant={}, unscored=[], set_id=None, weapon=None)

    def gear(self):
        buf = io.StringIO()
        rows = mm.gear(m, self.data, self.d, None, buf)
        return rows, buf.getvalue()

    def test_ring_against_the_weaker_ring(self):
        it = self.data["items"]
        it["equipped"] = [self.item("Big Ring", "INVTYPE_FINGER", 11, Stamina=20),
                          self.item("Small Ring", "INVTYPE_FINGER", 12, Stamina=5)]
        it["bags"] = [self.item("New Ring", "INVTYPE_FINGER", Stamina=10), self.item("Cursed Ring", "INVTYPE_FINGER",
                                                                                     usable=False, Stamina=99)]
        rows, text = self.gear()
        (row,) = rows
        self.assertEqual(row["old"]["name"], "Small Ring")
        self.assertAlmostEqual(row["delta"], 5 * self.W["Stamina"])
        self.assertIn("New Ring", text)
        self.assertIn("Can't use: Cursed Ring", text)
        self.assertIn("Bank: not scanned", text)

    def test_empty_slot_is_a_pure_gain(self):
        self.data["items"]["bags"] = [self.item("Cape", "INVTYPE_CLOAK", Armor=50)]
        (row,), _ = self.gear()
        self.assertIsNone(row["old"])
        self.assertAlmostEqual(row["delta"], 50 * self.W["Armor"])

    def test_set_piece_shows_a_worst_case(self):
        it = self.data["items"]
        old = self.item("Set Pauldrons", "INVTYPE_SHOULDER", 3, Stamina=10)
        old.update(set_id=7, enchant={"Stamina": 3})
        it["equipped"] = [old]
        it["sets"] = [dict(set_id=7, name="Test Set", pieces=3, active=["Set: +5 Defense."], stats={"Defense": 5},
                           unscored=[])]
        it["bags"] = [self.item("Plain Pauldrons", "INVTYPE_SHOULDER", Stamina=14)]
        (row,), text = self.gear()
        self.assertAlmostEqual(row["delta"], 4 * self.W["Stamina"])
        self.assertAlmostEqual(row["worst"], 4 * self.W["Stamina"] - 5 * self.W["Defense"])
        self.assertIn("may break Test Set", text)
        self.assertIn("+3 Stamina enchant", text)

    def test_weapon_swap(self):
        cur = dict(min=25, max=47, speed=1.9)
        self.assertAlmostEqual(mm.weapon_swap(m, self.d, None, cur, dict(cur)), 0.0)
        self.assertGreater(mm.weapon_swap(m, self.d, None, cur, dict(min=40, max=60, speed=1.9)), 0)
        it = self.data["items"]
        old = self.item("Old Sword", "INVTYPE_WEAPONMAINHAND", 16, Stamina=5)
        old["weapon"] = cur
        new = self.item("New Sword", "INVTYPE_WEAPONMAINHAND", Stamina=5)
        new["weapon"] = dict(min=40, max=60, speed=1.9)
        it["equipped"], it["bags"] = [old], [new]
        (row,), text = self.gear()
        self.assertGreater(row["delta"], 0)
        self.assertIn("weapon damage and speed", text)


class Cli(unittest.TestCase):
    def test_needs_inputs(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            mm.main(["--per-pull"], m, out=io.StringIO())

    def test_runs_on_a_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "in.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(inputs_file(), f)
            buf = io.StringIO()
            self.assertEqual(mm.main(["--inputs", p, "--per-pull"], m, out=buf), 0)
            text = buf.getvalue()
            self.assertIn("(averaged over 2 pulls)", text)
            self.assertIn("5-mob pull", text)

    def test_script_hands_arguments_to_the_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "in.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(inputs_file(), f)
            r = subprocess.run([sys.executable, MODEL, "--inputs", p], capture_output=True, text=True, cwd=ROOT)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("inputs: ", r.stdout)


class RealInputs(unittest.TestCase):
    """The modes on the real Zul'Farrak export, when the game's files are on this machine."""

    @classmethod
    def setUpClass(cls):
        try:
            import fpl_export as fe
        except ImportError as e:
            raise unittest.SkipTest(f"can't import fpl_export: {e}")
        if not os.path.exists(fe.load_constants()["paths"]["saved_variables"]):
            raise unittest.SkipTest("the game's SavedVariables aren't on this machine")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = os.path.join(cls.tmp.name, "zf.json")
        old = sys.stdout
        sys.stdout = io.StringIO()
        try:
            code = fe.main(["--snapshot", "9", "--since", "2026-12-09T02:04", "--until", "2026-12-09T02:30",
                            "--out", cls.path, "--bootstrap", "2", "--no-diff"])
        finally:
            sys.stdout = old
        if code not in (0, None) or not os.path.exists(cls.path):
            raise unittest.SkipTest("the Zul'Farrak export didn't run here")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_gear(self):
        buf = io.StringIO()
        mm.main(["--inputs", self.path, "--gear"], m, out=buf)
        text = buf.getvalue()
        self.assertIn("General-purpose weights", text)
        self.assertIn("Upgrades (", text)

    def test_per_pull_buff_independent(self):
        buf = io.StringIO()
        mm.main(["--inputs", self.path, "--char", "buff-independent", "--per-pull"], m, out=buf)
        self.assertIn("averaged over 18 pulls", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
