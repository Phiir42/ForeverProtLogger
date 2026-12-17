"""Synthetic consecutive pulls and later observations."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import checkout_paths  # noqa: F401
from pipeline import forecast_accuracy as accuracy
from pipeline import pull_chain
from model.cast_replay import Action, RotationRules, replay


class Consecutive(unittest.TestCase):
    def test_spirit_timer_follows_payment_across_pulls(self):
        p = self.row(1, 50, 0, 0)["pull"]
        p.rules = RotationRules(100, {"Cast":Action(50, cast_time=1)}, spirit_mana_per_second=10)
        path = pull_chain.transition(pull_chain.Path(100), p, 0, "First", [(0, "Cast")], True, 0)
        self.assertEqual((path.mana, path.spirit_delay), (50, 4))
        p.fight = dict(initial_spirit_delay=5)
        for gap, start, end in [(1, 50, 50), (3, 50, 60), (5, 60, 80)]:
            later = pull_chain.transition(path, p, gap, "Next", [], False, 0)
            self.assertEqual((later.steps[-1][2], later.mana), (start, end))

    def test_cheaper_final_rank_funds_the_next_pull(self):
        row = self.row(1, 60, 0, 0)
        p = row["pull"]
        p.rules = RotationRules(100, {"Consecration":Action(60),
                                      "Cheap":Action(20, family="Consecration", ground_primary_threat_per_tick=4)},
                                consecration_primary_threat_per_tick=10)
        p.actual = row["alt"] = row["reserve"] = replay(p.rules,2,100,[(0,"Consecration")])
        segment, = pull_chain.segments([row,self.row(2,80,1000,0)])
        best = pull_chain.optimize(segment,0)
        self.assertIn("Cheap", best.steps[0][0])
        self.assertEqual(best.steps[1][2],80)

    def row(self, i, cost, reward, reserve):
        rules = RotationRules(100, {"Burst":Action(cost, threat=reward), "Save":Action(20, threat=reserve)})
        actual = replay(rules, 2, 100, [(0, "Save")])
        alt = replay(rules, 2, 100, [(0, "Burst")])
        p = SimpleNamespace(mana=100, actual=actual, rules=rules, duration=2, fight={})
        return dict(saved=dict(index=i, log="x", start=f"2026-12-12T12:00:0{2*i}", length=2),
                    pull=p, alt=alt, reserve=actual)

    def test_sacrifice_first_pull_to_cast_better_second_spell(self):
        rows = [self.row(1,90,50,40), self.row(2,80,150,10)]
        segment, = pull_chain.segments(rows)
        best = pull_chain.optimize(segment)
        self.assertEqual((best.threat, best.wait, best.mana), (190,0,0))
        self.assertEqual(best.steps[1][2], 80)

    def test_drink_only_when_better_after_time_cost(self):
        rows = [self.row(1,90,1000,0), self.row(2,20,1000,0)]
        segment, = pull_chain.segments(rows)
        best = pull_chain.optimize(segment)
        self.assertEqual(best.threat, 2000)
        self.assertAlmostEqual(best.wait, 2, delta=.02)
        self.assertEqual(pull_chain.optimize(segment,0).threat, 1000)
        rows[1]["saved"]["index"] = 3
        self.assertFalse(list(pull_chain.segments(rows)))

    def test_prediction_precedes_outcome(self):
        group = [(dict(start=i,length=i*10), dict(mana=dict(start=90,end=90-i*10,max=100))) for i in (3,1,2)]
        rows = list(accuracy.historical([("Boss",group)]))
        self.assertEqual(accuracy.errors(rows,"duration"), [-10,-15])
        self.assertEqual(accuracy.errors(rows,"mana"), [10,15])

    def test_saved_advisor_scores_only_matching_character(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)/"data.lua"
            path.write_text('FPLRotationDB = { ["accuracy"] = { { ["guid"] = "me", ["lead"] = '
                            '{ ["predicted"] = 10, ["observed"] = 15 } } } }\nForeverProtLoggerDB = {}')
            self.assertEqual(accuracy.errors(accuracy.live(path,"me"),"lead"), [-5])
            self.assertEqual(accuracy.live(path,"someone"), [])

