"""research/mana_replay.py: the mana of a simulated fight as mana_use reads it."""
import unittest

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from research import mana_replay as mr
from test_whole_kills import mortal

SPELLS = {"Judgement": 8, "Holy Shield": 10, "Seal of Fury": 0}


def played(kind, mana, casts=((1., ps.FURY), (2., ps.JUDGE), (9., ps.SHIELD))):
    pull = mortal(mana=mana)
    known = [(t, n, 0) for t, n in casts if n in pull.setup.spells]
    made = kind(pull.setup, pull.encounter, pull.start, None, known, 3)
    return pull, made, made.run()


class Traces(unittest.TestCase):
    def test_tracing_changes_nothing(self):
        _, plain, one = played(ps.Pull, 900.)
        _, traced, two = played(mr.Traced, 900.)
        self.assertEqual((one.mana_end, one.mana_min, one.casts, one.damage_by_source, plain.now),
                         (two.mana_end, two.mana_min, two.casts, two.damage_by_source, traced.now))

    def test_the_line_follows_the_mana(self):
        pull, made, result = played(mr.Traced, 900.)
        trace = mr.trace_of(made, result, pull.start, SPELLS)
        self.assertAlmostEqual(trace.readings[0][1], 900.)
        self.assertAlmostEqual(trace.readings[-1][1], result.mana_end)
        self.assertAlmostEqual(min(r[1] for r in trace.readings), result.mana_min)
        self.assertEqual([r[0] for r in trace.readings], sorted(r[0] for r in trace.readings))

    def test_no_mana_withholds_everything_and_a_running_cooldown_does_not_count(self):
        pull, made, result = played(mr.Traced, 0., ())
        pull.start.cooldowns.clear()
        cost = {ps.SHIELD: 1e6}
        full = mr.held(mr.trace_of(made, result, pull.start, SPELLS), cost, SPELLS, 0., 12.)
        self.assertAlmostEqual(full["any"], 12.)
        pull.start.cooldowns[ps.SHIELD] = 5.
        later = mr.held(mr.trace_of(made, result, pull.start, SPELLS), cost, SPELLS, 0., 12.)
        self.assertAlmostEqual(later["any"], 7.)


if __name__ == "__main__":
    unittest.main()
