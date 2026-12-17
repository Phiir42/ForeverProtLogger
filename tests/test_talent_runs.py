"""Talent builds over whole runs (pipeline/talent_runs.py): build specs, the saved reference of a run logged before
Shieldsworn, starting health with a changed maximum, and the report."""
import unittest
from dataclasses import replace
from types import SimpleNamespace

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import talent_builds as tr
from test_pull_sim import setup
from test_whole_runs import run_pull

NODES = {"Deflection": dict(max=5), "Toughness": dict(max=5), "Pursuit of Justice": dict(max=2),
         "Shieldsworn": dict(max=1), "Two-Handed Weapon Specialization": dict(max=3)}


class Builds(unittest.TestCase):
    def test_a_spec_adds_and_takes_points(self):
        label, added = tr.parse_build("Defl=Deflection+4, Pursuit of Justice-2,Two-Handed Weapon Specialization+1")
        self.assertEqual(label, "Defl")
        self.assertEqual(added, {"Deflection": 4, "Pursuit of Justice": -2, "Two-Handed Weapon Specialization": 1})

    def test_a_spec_without_points_is_refused(self):
        for text in ("Deflection+4", "x=Deflection", "x=Deflection+four"):
            with self.assertRaises(ValueError):
                tr.parse_build(text)

    def test_ranks_stay_within_the_tree(self):
        saved = {"Deflection": 0, "Toughness": 3, "Pursuit of Justice": 2}
        self.assertEqual(tr.ranks_of(saved, NODES, {"Toughness": 2, "Pursuit of Justice": -2}),
                         {"Deflection": 0, "Toughness": 5, "Pursuit of Justice": 0})
        with self.assertRaises(ValueError):
            tr.ranks_of(saved, NODES, {"Toughness": 3})
        with self.assertRaises(ValueError):
            tr.ranks_of(saved, NODES, {"Vengeance": 1})
        self.assertEqual(tr.ranks_of(saved, NODES, {"Stamina": 10}), saved)


class Runs(unittest.TestCase):
    def effects(self, saved, hp_gain=0.0):
        def build_case(s, enc, ranks, stamina_hp=0.0):
            return replace(s, char=dict(s.char, HP=s.char["HP"] + hp_gain)), enc
        return SimpleNamespace(ctx=SimpleNamespace(saved=dict(saved)), build_case=build_case)

    def test_a_run_before_shieldsworn_plays_against_the_build_without_it(self):
        fx = self.effects({"Shieldsworn": 1, "Toughness": 3})
        before = [run_pull(0.0), run_pull(60.0)]
        after = [run_pull(0.0, s=setup(shieldsworn=True))]
        self.assertEqual(tr.run_reference(fx, before), {"Shieldsworn": 0, "Toughness": 3})
        self.assertEqual(tr.run_reference(fx, after), {"Shieldsworn": 1, "Toughness": 3})

    def test_starting_health_keeps_its_share_of_maximum_health(self):
        p = run_pull(0.0)
        hp = p.setup.char["HP"]
        p = replace(p, start=replace(p.start, health=hp / 2))
        out = tr.with_build([p, run_pull(30.0)], self.effects({}, hp_gain=hp / 10), {})
        self.assertAlmostEqual(out[0].start.health / out[0].setup.char["HP"], 0.5)
        self.assertIsNone(out[1].start.health)


class Report(unittest.TestCase):
    def test_builds_read_against_the_saved_build(self):
        def trials(survival, threat):
            return [dict(survival=survival + 0.1 * (k % 2), threat=threat + k, dealt=100.0, taken=50.0,
                         opening=1000.0 + k) for k in range(4)]
        rows = [dict(zone="Test", start="2026-12-16T00:00:00", level=52, pulls=3, bosses=1, shieldsworn_added=False,
                     played={tr.SAVED: trials(10.0, 1000.0), "More": trials(9.0, 1100.0)})]
        text = tr.report(rows, [(tr.SAVED, {}), ("More", {"Deflection": 2})], 52)
        self.assertIn("| More | Deflection +2 | -9.95% ± 0.00 | +9.99% ± 0.00 | +0.00% ± 0.00 | +0.00% ± 0.00 | +0 |",
                      text)


if __name__ == "__main__":
    unittest.main()
