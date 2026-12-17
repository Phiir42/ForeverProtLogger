"""Held-out run predictions (pipeline/holdout_runs.py) and the installed order as the incumbent
(live_encounters.incumbent)."""
import tempfile
import unittest.mock
import unittest
from pathlib import Path

import checkout_paths  # noqa: F401
from pipeline import holdout_trials as hr
from pipeline import live_encounters as le
from model import pull_sim as ps


def measures(seconds=30.0, threat=9000.0, dealt=3000.0, taken=1500.0, lowest=0.7, spent=500.0):
    return dict(seconds=seconds, threat=threat, dealt=dealt, taken=taken, lowest=lowest, spent=spent, died=0.0)


class Evidence(unittest.TestCase):
    def test_play_scores_advice_and_candidate_order_for_each_pack_size(self):
        from test_pull_sim import setup
        unit = dict(level=50, armor=None, name="Guard", first=0, focus=0, raw=100, hp=500,
                    swing_times=[1], other=[], health_events=[(2, False, 500, 0)])
        fight = dict(MOB_LVL=50, MOB_SPEED=2, MOB_RAW_HIT=100)
        order = ([ps.SHIELD], False)
        for n, band in [(1, "1 attacker"), (2, "2-4 attackers"), (5, "5+ attackers")]:
            roster = [dict(unit, unit=i) for i in range(n)]
            shape = dict(mobs=n, seconds=2, start=1, roster=roster)
            orders = {band: dict(threat=order, sustain=order, survival=order)}
            with self.subTest(n=n), unittest.mock.patch.dict(hr._JOB):
                row, = hr.play(setup(), orders, None, 1, {band: (fight, [shape])}, {})
                self.assertGreater(row["advice"]["seconds"], 0)
                self.assertIn("Threat", row["orders"])


    def test_only_sessions_before_the_run_are_kept_and_they_are_copies(self):
        sessions = {"2026-12-01T10:00:00": dict(rows=[dict(enemies=[dict(id=1)])]),
                    "2026-12-05T10:00:00": dict(rows=[dict(enemies=[dict(id=2)])])}
        prior = hr.earlier(sessions, "2026-12-05T10:00:00", None)
        self.assertEqual(list(prior), ["2026-12-01T10:00:00"])
        prior["2026-12-01T10:00:00"]["rows"][0]["enemies"][0]["id"] = 9
        self.assertEqual(sessions["2026-12-01T10:00:00"]["rows"][0]["enemies"][0]["id"], 1)

    def test_kind_profiles_use_only_earlier_logs(self):
        scan = dict(logs={"2026-12-01T10:00:00": dict(scan="a"), "2026-12-05T10:00:00": dict(scan="b")})
        with unittest.mock.patch.object(hr.ep, "unit_rows", side_effect=lambda s: sorted(s)) as rows, \
                unittest.mock.patch.object(hr.ep, "kind_profiles", side_effect=lambda r: r):
            self.assertEqual(hr.kinds_before(scan, "2026-12-05T10:00:00"), ["2026-12-01T10:00:00"])
        rows.assert_called_once()


class Totals(unittest.TestCase):
    def test_rates_are_per_second_of_combat_and_the_rest_per_pull(self):
        t = hr.totals([measures(seconds=10, threat=1000, lowest=0.5, spent=100),
                       measures(seconds=30, threat=5000, lowest=0.9, spent=300)])
        self.assertEqual(t["threat"], 150)
        self.assertEqual(t["seconds"], 20)
        self.assertAlmostEqual(t["lowest"], 0.7)
        self.assertEqual(t["spent"], 200)

    def test_the_pick_follows_health_then_damage_taken_then_threat(self):
        base = measures()
        self.assertEqual(hr.pick({"A": base, "B": dict(base, lowest=0.73, threat=1)}), "B")
        self.assertEqual(hr.pick({"A": base, "B": dict(base, lowest=0.71, threat=99999)}), "B")
        self.assertEqual(hr.pick({"A": base, "B": dict(base, lowest=0.71, taken=1600, threat=99999)}), "A")

    def test_rank_agreement(self):
        a = dict(x=1, y=2, z=3)
        self.assertEqual(hr.rank_agreement(a, dict(x=10, y=20, z=30)), 1.0)
        self.assertEqual(hr.rank_agreement(a, dict(x=30, y=20, z=10)), -1.0)
        self.assertIsNone(hr.rank_agreement(a, dict(x=1, y=2)))


class Incumbent(unittest.TestCase):
    spells = {name: None for name in (ps.JUDGE, ps.SWIFT, ps.SHIELD, ps.FURY, ps.GROUND, ps.STRIKE)}
    choice = dict(priority=[ps.JUDGE, ps.SWIFT, ps.FURY, ps.SHIELD], reserve=False, crusader=False)

    def test_the_installed_order_starts_the_comparison_without_the_added_abilities(self):
        installed = ((ps.JUDGE, ps.SWIFT, ps.SHIELD, ps.GROUND, ps.FURY, ps.HAMMER), True)
        start = le.incumbent(self.choice, installed, self.spells)
        self.assertEqual(start["priority"], [ps.JUDGE, ps.SWIFT, ps.SHIELD, ps.GROUND, ps.FURY])
        self.assertTrue(start["reserve"] and start["installed"])

    def test_the_search_choice_starts_when_the_installed_order_cannot(self):
        self.assertIs(le.incumbent(self.choice, None, self.spells), self.choice)
        unknown = ((ps.JUDGE, "Exorcism"), False)
        self.assertIs(le.incumbent(self.choice, unknown, self.spells), self.choice)
        no_shield = ((ps.JUDGE, ps.SWIFT, ps.FURY), False)
        self.assertIs(le.incumbent(self.choice, no_shield, self.spells), self.choice)
        crusader = dict(self.choice, crusader=True)
        self.assertIs(le.incumbent(crusader, ((ps.JUDGE, ps.SHIELD), False), self.spells), crusader)

    def test_installed_orders_reads_the_pack_profiles(self):
        text = ('FPLRotationData = {profiles={{label="2-4 attackers",priority={"Judgement","Holy Shield"},'
                'reserve_shield=true},{label="Single boss",priority={"Judgement"},reserve=false}}}')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "RotationData.lua"
            self.assertEqual(le.installed_orders(path), {})
            path.write_text(text, encoding="utf-8")
            self.assertEqual(le.installed_orders(path), {"2-4 attackers": (("Judgement", "Holy Shield"), True),
                                                          "Single boss": (("Judgement",), False)})


if __name__ == "__main__":
    unittest.main()
