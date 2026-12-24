"""The exporter and the simulator on a real combat log: tests/fixtures/replay holds 10 minutes of the 14 December
2026 Maraudon log and the SavedVariables records of the same time, with every player's name and GUID replaced
(tests/make_replay_fixture.py). The export finds 7 of the window's pulls, and their replay on the simulator stays
within the stated distance of the log."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
# pull start, length in seconds, attackers, start mana as a share of the maximum (parser output on the fixture)
PULLS = [
    ("2026-12-14T23:48:53.094", 101.832, 16, 0.88),
    ("2026-12-14T23:51:07.068", 116.952, 19, 0.8472),
    ("2026-12-14T23:53:57.409", 28.238, 5, 0.9349),
    ("2026-12-14T23:54:40.018", 36.903, 8, 0.9409),
    ("2026-12-14T23:55:29.684", 44.367, 7, 0.522),
    ("2026-12-14T23:57:21.264", 64.247, 10, 0.1243),
    ("2026-12-14T23:58:33.934", 19.887, 6, 0.5586),
]
# Largest accepted bias of the simulated total against the log's, a judgement: twice the per-pull threat error
# measured on the Zul'Farrak and Wailing Caverns replays (3.6% and 8.4% in docs/parser-validation.md) bounds the
# bias of a 7-pull sample. On the fixture at the time of writing: threat -0.8%, damage dealt -1.0%, melee damage
# taken -5.7%, mana at the end -6.8%.
BIAS = {"Modeled threat": 0.05, "Damage dealt": 0.05, "Melee damage taken": 0.10, "Mana at the end": 0.10,
        "Holy Shield": 0.10, "Consecration": 0.10, "Judgement": 0.10}
# Largest accepted typical error per pull for threat, a judgement on the same measurements (8.3% at writing).
THREAT_ERROR = 0.12


class ReplayFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The log's clock times and the addon's epochs agree only in the recording's time zone (UTC-5 in
        # December). TZ is read when the child process starts, on Windows too.
        with tempfile.TemporaryDirectory() as folder:
            out = os.path.join(folder, "result.json")
            run = subprocess.run([sys.executable, os.path.join(HERE, "replay_fixture.py"), out],
                                 env={**os.environ, "TZ": "EST5EDT", "PYTHONHASHSEED": "0"},
                                 capture_output=True, text=True, timeout=600, check=False)
            if run.returncode:
                raise AssertionError(f"replay_fixture.py failed:\n{run.stderr[-3000:]}")
            with open(out, encoding="utf-8") as fh:
                cls.result = json.load(fh)

    def test_export_finds_the_pulls(self):
        got = [(p["start"], round(p["length"], 3), p["n_attackers"], round(p["start_mana"], 4))
               for p in self.result["pulls"]]
        self.assertEqual(got, PULLS)

    def test_damaged_records_neither_stop_nor_change_the_export(self):
        damaged = self.result["damaged"]
        for where in ("before", "between", "after"):
            self.assertEqual(damaged[where], [], where)
        self.assertIn("CHAR", damaged["stats unread"])      # exported, with those stats unread

    def test_replay_stays_near_the_log(self):
        summary = self.result["summary"]
        for measure, limit in BIAS.items():
            with self.subTest(measure=measure):
                self.assertLessEqual(abs(summary[measure]["bias"]), limit)
        self.assertLessEqual(summary["Modeled threat"]["error"], THREAT_ERROR)

    def test_every_pull_is_replayed(self):
        self.assertEqual(self.result["summary"]["Modeled threat"]["pulls"], len(PULLS))

    def test_validation_report_describes_the_replay(self):
        text = "\n".join(self.result["report"])
        for heading in ("| Modeled threat |", "Lowest health compared on", "Spirit regeneration from the snapshot"):
            self.assertIn(heading, text)

    def test_healing_report_reads_the_log(self):
        text = self.result["healer_report"]
        self.assertIn("Pulls with damage or healing:", text)
        self.assertIn("| Source | Spell | Effective | Overheal |", text)
        self.assertIn("| Lowest health in the pull |", text)

    def test_kill_times_replay_with_extra_attacks(self):
        # enemy_lifetimes.validate_casts replays the recorded casts against each enemy's recorded health. Its extra
        # attacks (Windfury) once raised TypeError when one killed the focused enemy.
        lifetimes = self.result["lifetimes"]
        self.assertGreaterEqual(lifetimes["complete"], 1)
        self.assertGreater(lifetimes["enemies"], 0)

    def test_replay_experiments_make_a_row_per_pull(self):
        # Each experiment's row_for gets every replayed pull as a simulation_residuals.ReplayCase.
        got = self.result["experiments"]
        for name in ("replay", "advice", "defensive", "switch", "collector"):
            with self.subTest(experiment=name):
                self.assertEqual(got[name][0], len(PULLS))
        for name in ("replay", "advice", "defensive", "switch"):
            with self.subTest(experiment=name):
                self.assertTrue({"zone", "log", "index", "start", "level"} <= set(got[name][1]))

    def test_recorded_pulls_keep_the_heals_when_a_study_changes_your_health(self):
        # Without a reference a heal grows with maximum health, and a whole-run study then credits Stamina with it.
        held = self.result["experiments"]["heals held"]
        self.assertTrue(held)
        self.assertTrue(all(held))


if __name__ == "__main__":
    unittest.main()
