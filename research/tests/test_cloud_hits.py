import unittest

import checkout_paths  # noqa: F401
from pipeline import cooldown_runs as cr
from research import cloud_hits as ch


def visit(pulls):
    """A visit from [(start, end, boss, [(first hit on you, death)])], every enemy 2 yd from you all the time."""
    units, out = {}, []
    for i, (start, end, boss, spans) in enumerate(pulls):
        guids = []
        for j, (first, death) in enumerate(spans):
            guid = f"Creature-{i}-{j}"
            units[guid] = cr.Unit(guid, pos=cr.Track((start + s, 2.0, 0.0) for s in range(int(end - start) + 1)),
                                  to_me=[(first, 10)], died=death)
            guids.append(guid)
        out.append(cr.Pull(start, end, "Zone", guids, boss))
    me = cr.Unit("me", pos=cr.Track((float(s), 0.0, 0.0) for s in range(int(pulls[-1][1]) + 1)))
    return cr.Run("log", "Zone", out, me, units)


class CloudHits(unittest.TestCase):
    def test_the_cue_comes_after_two_seconds_with_five_enemies(self):
        run = visit([(0.0, 40.0, None, [(1.0, 40.0)] * 4 + [(6.0, 16.0)])])
        (pull, t), = ch.cue_uses(run)
        self.assertEqual(t, 8.0)
        # Four enemies take all ten ticks. The fifth takes those at 10, 12, 14 and 16 s, when it dies.
        self.assertEqual(ch.hits(run, pull, t), 44)
        self.assertEqual(ch.capped(run, pull, t), 40)
        self.assertAlmostEqual(ch.attackers(run, pull), (4 * 39 + 10) / 40)

    def test_four_enemies_or_a_short_crowd_give_no_cue(self):
        self.assertEqual(ch.cue_uses(visit([(0.0, 40.0, None, [(1.0, 40.0)] * 4)])), [])
        self.assertEqual(ch.cue_uses(visit([(0.0, 40.0, None, [(1.0, 40.0)] * 4 + [(6.0, 7.5)])])), [])

    def test_a_boss_gets_it_after_five_seconds_and_the_cooldown_holds(self):
        run = visit([(0.0, 40.0, "Boss", [(1.0, 40.0)]), (100.0, 140.0, "Boss", [(101.0, 140.0)]),
                     (590.0, 640.0, "Boss", [(591.0, 640.0)])])
        self.assertEqual([t for _, t in ch.cue_uses(run)], [5.0, 605.0])


if __name__ == "__main__":
    unittest.main()
