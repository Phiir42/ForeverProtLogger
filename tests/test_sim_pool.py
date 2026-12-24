"""Simulations run on worker processes return what ps.simulate returns in this process."""
import os
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from pipeline import sim_pool
from test_pull_sim import ALL, mobs, setup


def calls():
    one = ps.Encounter(mobs=mobs(2, leave=None, hp=4000), max_seconds=40)
    two = ps.Encounter(mobs=mobs(1, leave=None, hp=2500), max_seconds=40)
    policy = ps.Priority(ALL)
    start = ps.Start(mana=2000)
    return [(setup(), one, start, policy, (), 7, 3), (setup(), two, start, policy, (), 5, 100)]


class SimPool(unittest.TestCase):
    def setUp(self):
        # Windows drops empty Git config values when a mock clears the native environment.
        clear = self.enterContext(patch.object(os.environ, "clear", wraps=os.environ.clear))
        self.addCleanup(clear.assert_not_called)

    def test_workers_return_the_in_process_results_in_order(self):
        serial = [ps.simulate(s, e, st, p, c, runs=runs, seed=seed) for s, e, st, p, c, runs, seed in calls()]
        with patch.object(os, "environ", dict(os.environ, FPL_SIM_WORKERS="2")), \
                patch.object(sim_pool, "MIN_PARALLEL_RUNS", 1):
            pooled = sim_pool.simulate_many(calls())
        self.assertEqual([len(r) for r in pooled], [7, 5])
        self.assertEqual(pooled, serial)

    def test_the_longest_pieces_start_first(self):
        sent = []

        class Pool:
            def map(self, work, jobs):
                sent.extend(jobs)
                return map(work, jobs)
        serial = [ps.simulate(s, e, st, p, c, runs=runs, seed=seed) for s, e, st, p, c, runs, seed in calls()]
        with patch.object(os, "environ", dict(os.environ, FPL_SIM_WORKERS="2")), \
                patch.object(sim_pool, "MIN_PARALLEL_RUNS", 1), patch.object(sim_pool, "_get_pool", return_value=Pool()):
            pooled = sim_pool.simulate_many(calls()[::-1])
        self.assertEqual(pooled, serial[::-1])
        enemies = [job[6] * (1 + len(job[1].mobs)) for job in sent]
        self.assertGreater(len(set(enemies)), 1)
        self.assertEqual(enemies, sorted(enemies, reverse=True))

    def test_one_worker_runs_in_this_process(self):
        with patch.object(os, "environ", dict(os.environ, FPL_SIM_WORKERS="1")), \
                patch.object(sim_pool, "_get_pool", side_effect=AssertionError("pool used")):
            self.assertEqual(len(sim_pool.simulate_many(calls())[0]), 7)


if __name__ == "__main__":
    unittest.main()
