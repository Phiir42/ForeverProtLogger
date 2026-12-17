"""Tests of pipeline/switch_thresholds.py and the recorded party threat it reads (pull_sim Mob.rival)."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import pull_sim as ps
from pipeline import pull_replay as report
from pipeline import replay_experiment
from pipeline import switch_trials as st
from test_pull_sim import ALL, mobs, one, setup


class RivalCurve(unittest.TestCase):
    def test_curve_follows_the_highest_player_at_each_moment(self):
        hits = [(1.0, "Player-a", 100), (2.0, "Player-b", 150), (3.0, "Player-a", 100), (4.0, "Pet-c", 50)]
        curve = report.rival_curve(hits)
        self.assertEqual(curve.delivered(0.5), 0)
        self.assertEqual(curve.delivered(1.5), 100)
        self.assertEqual(curve.delivered(2.5), 150)
        self.assertEqual(curve.delivered(3.5), 200)     # a overtakes b
        self.assertEqual(curve.delivered(10), 200)      # no growth after the recording
        self.assertIsNone(report.rival_curve([]))

    def test_recorded_rival_threat_counts_toward_time_at_risk(self):
        rival = ps.PartyDamage((1.0,), (1e6,), 1.0, 0.0)
        enc = ps.Encounter(mobs=mobs(leave=10.0, rival=rival), max_seconds=10.0)
        risky = one(setup(), enc, policy=ps.Priority(ALL))
        self.assertGreater(risky.at_risk, 8.0)
        calm = one(setup(), ps.Encounter(mobs=mobs(leave=10.0), max_seconds=10.0), policy=ps.Priority(ALL))
        self.assertEqual(calm.at_risk, 0.0)
        self.assertAlmostEqual(risky.threat, calm.threat)   # the rival never damages the enemy


def fake(own, rival, now, has_rival=True):
    mob = SimpleNamespace(rival=object() if has_rival else None)
    return SimpleNamespace(focus=0, mobs=[mob], threat=[own], rival_threat=lambda i: rival, now=now)


class Pressure(unittest.TestCase):
    def test_modes_follow_the_projected_share_of_your_threat(self):
        p = st.Pressure(0.8)
        sim = fake(1000, 100, 0.0)
        self.assertIsNone(p(sim))                            # no earlier reading yet
        sim.now, sim.threat, sim.rival_threat = 1.0, [1100], lambda i: 150
        self.assertEqual(p(sim), "save")                     # 150 + 3 x 0 closing < 880
        sim.now, sim.rival_threat = 2.0, (lambda i: 900)
        self.assertEqual(p(sim), "build")                    # catching up fast
        sim.now, sim.rival_threat = 2.5, (lambda i: 1300)
        self.assertEqual(p(sim), "recover")                  # past 110% of yours

    def test_no_mode_when_solo(self):
        p = st.Pressure(0.8)
        self.assertIsNone(p(fake(1000, 0, 0.0, has_rival=False)))


class Policies(unittest.TestCase):
    def test_switch_is_woken_like_a_priority_and_follows_health(self):
        base, other = ps.Priority((ps.STRIKE,)), ps.Priority((ps.SHIELD,))
        switch = st.Switch(base, other, st.low_health(0.5))
        self.assertIsInstance(switch, ps.Priority)
        enc = ps.Encounter(mobs=mobs(leave=20.0), max_seconds=20.0, heal_per_second=0.0)
        same = one(setup(), enc, policy=switch)
        plain = one(setup(), enc, policy=base)
        self.assertEqual(same.casts, plain.casts)            # health never fell under half

    def test_unique_keeps_the_addon_row(self):
        rows = [dict(log="a", index=1, regen="log", tag=1), dict(log="a", index=1, regen="before", tag=2),
                dict(log="a", index=2, regen="log", tag=3)]
        self.assertEqual(sorted(r["tag"] for r in st.unique(rows)), [2, 3])

    def test_orders_come_from_the_profiles_and_plans(self):
        text = ('FPLRotationData = {["profiles"]={{["label"]="1 attacker",["priority"]={"Judgement","Holy Strike"}}},'
                '["plans"]={["1 attacker"]={["survival"]={["priority"]={"Holy Shield"}},'
                '["speed"]={["priority"]={"Consecration"}},["sustain"]={["priority"]={"Holy Strike"}}}}}')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "RotationData.lua"
            path.write_text(text, encoding="utf-8")
            orders = replay_experiment.load_orders(path)
        self.assertEqual(orders["1 attacker"]["threat"], (("Judgement", "Holy Strike"), False))
        self.assertEqual(orders["1 attacker"]["survival"], (("Holy Shield",), True))


if __name__ == "__main__":
    unittest.main()
