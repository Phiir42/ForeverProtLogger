"""research/healer_waits.py: the rates, the waits it counts, and that the installed way is the simulator's healer."""
from dataclasses import replace
import random
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import healer_observations as ho
from research import healer_waits as hw
from test_incoming_healing import heal, row


def pull(**changes):
    hits = [(1.0 + k, 90, None) for k in range(20)]
    heals = [heal(6.0, 300, None, src=ho.MAIN_HEALER), heal(14.0, 300, None, src=ho.MAIN_HEALER)]
    starts = [(3.5, ho.MAIN_HEALER, "Heal"), (11.5, ho.MAIN_HEALER, "Heal")]
    return {**row(hits, heals, starts=starts, window=25.0), "party_hits": [], **changes}


class Waits(unittest.TestCase):
    def test_the_installed_way_is_the_simulators_healer(self):
        p = pull()
        healer = ho.healer_on(p["start"], p["heals"])
        got = hw.played(p, hw.Way("installed"), 5, 3)
        self.assertEqual([{k: v for k, v in r.items() if k != "waits"} for r in got], ho.replay(p, healer, 5, 3))

    def test_a_wait_ends_with_a_heal_or_above_the_line(self):
        trace = [(0, .9, False), (2, .5, False), (4, .3, False), (5, .55, True), (9, .7, True), (10, .4, False)]
        self.assertEqual(hw.waits(trace, 12.0), [3, 4, 2.0])

    def test_exposure_counts_starts_and_leaves_out_the_casts(self):
        seconds, starts, _, _ = hw.exposure([pull()])
        self.assertEqual(sum(starts), 2)
        self.assertAlmostEqual(sum(seconds), 19.0 - 5.0, delta=0.5)

    def test_a_constant_rate_starts_heals_at_that_rate(self):
        p = dict(row([(k / 2, 1, None) for k in range(1, 4000)], [heal(1.0, 1, None, src=ho.MAIN_HEALER)],
                     window=2000.0, hp_max=100000), party_hits=[])
        way = hw.Way("rate", (0.2,) * len(hw.EDGES))
        fixed = replace(ho.GROUP_HEALER, size=(0.0001,), hot=0.0, mend=0.0)
        with mock.patch.object(ho, "healer_on", return_value=fixed):
            r = hw.played(p, way, 3, 0)
        # One heal every 5 s of waiting and 2.5 s of casting.
        self.assertAlmostEqual(sum(x["heals"] for x in r) / 3, 2000 / 7.5, delta=25)

    def test_a_heal_begun_as_the_last_one_lands_counts_as_following_it(self):
        p = pull(heals=[heal(6.0, 300, None, src=ho.MAIN_HEALER), heal(8.6, 300, None, src=ho.MAIN_HEALER)],
                 starts=[(3.5, ho.MAIN_HEALER, "Heal"), (6.1, ho.MAIN_HEALER, "Heal")])
        _, starts, landed, followed = hw.exposure([p], chain=hw.CHAIN)
        self.assertEqual((sum(starts), sum(landed), sum(followed)), (1, 2, 1))
        always = hw.Way("chain", (0.2,) * len(hw.EDGES), (1.0,) * len(hw.EDGES))
        never = hw.Way("chain", (0.2,) * len(hw.EDGES), (0.0,) * len(hw.EDGES))
        got = [sum(r["heals"] for r in hw.played(p, way, 40, 0)) for way in (always, never)]
        self.assertGreater(got[0], got[1])

    def test_crps_rewards_the_right_spread(self):
        rng = random.Random(1)
        values = [rng.gauss(0, 1) for _ in range(300)]

        def score(sd):
            return sum(hw.crps(v, [rng.gauss(0, sd) for _ in range(200)]) for v in values)
        self.assertLess(score(1), min(score(.3), score(3)))


if __name__ == "__main__":
    unittest.main()
