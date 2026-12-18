"""Properties every simulator change must keep, checked on generated pulls (AGENTS.md, "Fixing bugs").

1. An event that changes nothing (a wake with no policy) leaves every result as it was, so no steady quantity depends
   on how events split the time: damage, threat, group exposure, health and the time of death.
2. Paired trials differ only by the change: Ogre Dominance with no health per stack plays the same pull as no set.

The generated pulls use what the live gear trials use: recorded swings and hits, party damage curves with tails,
group threat with a rival, enemies arriving at different times, a steady healer rate and Ogre contacts. Steady enemy
damage (Mob.other_dps) is left out: no live trial sets it, and it does not keep property 1 yet (HANDOFF).
"""
from dataclasses import replace
import random
import unittest

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from test_pull_sim import mobs, setup

SEEDS = range(40)
FIELDS = ("threat", "at_risk", "taken", "dealt", "seconds", "lowest_share", "health_min", "died_at")


def generated(seed, ogre=None, heal_per_second=0.0):
    """A random pull of one to three enemies and its sheet."""
    rng = random.Random(seed)

    def times(n, end=25.0):
        return tuple(sorted(round(rng.uniform(0.5, end), 2) for _ in range(n)))

    def curve():
        steps = times(rng.randint(2, 8))
        totals, total = [], 0.0
        for _ in steps:
            total += rng.uniform(20, 200)
            totals.append(total)
        return ps.PartyDamage(steps, tuple(totals), 25.0, rng.uniform(0, 30))
    enemies = []
    for _ in range(rng.randint(1, 3)):
        swings = times(rng.randint(3, 12))
        mob, = mobs(swing=rng.uniform(50, 200), swing_times=swings, leave=None, hp=rng.uniform(800, 4000),
                    swing_outcomes=tuple(rng.choice(("hit", "block", "parry")) for _ in swings),
                    party=curve(), contacts=times(2))
        enemies.append(replace(mob, arrive=round(rng.uniform(0, 3), 2)))
    hits = tuple(sorted((t, rng.uniform(20, 150)) for t in times(4)))
    enc = ps.Encounter(mobs=tuple(enemies), max_seconds=30, heal_per_second=heal_per_second, top_threat_share=0.6,
                       rival_tps=rng.uniform(0, 10), other_hits=hits)
    return setup(char=dict(HP=3000), ogre=ogre), enc


def outcome(sheet, enc, seed, extra=()):
    sim = ps.Pull(sheet, enc, ps.Start(mana=0, seal=None, health=3000), seed=seed)
    for when in extra:
        sim.schedule(when, ps.EV_WAKE, "invariant")
    r = sim.run()
    return dict(threat=r.threat, at_risk=r.at_risk, taken=sum(r.taken.values()),
                dealt=sum(r.damage_by_source.values()), seconds=r.seconds, lowest_share=r.lowest_share,
                health_min=r.health_min, died_at=r.died_at)


class Invariants(unittest.TestCase):
    def assertSameOutcome(self, a, b, msg):
        for name in FIELDS:
            if a[name] is None or b[name] is None:
                self.assertEqual(a[name], b[name], (msg, name))
            else:
                self.assertAlmostEqual(a[name], b[name], delta=1e-6 * max(1.0, abs(a[name])), msg=(msg, name))

    def test_an_event_that_changes_nothing_changes_no_result(self):
        for seed in SEEDS:
            wakes = tuple(round(random.Random(seed + 1000).uniform(0, 30), 3) for _ in range(15))
            for ogre, heal in ((None, 0.0), (ps.Ogre(3, health=15), 0.0), (None, 40.0)):
                sheet, enc = generated(seed, ogre, heal)
                self.assertSameOutcome(outcome(sheet, enc, seed), outcome(sheet, enc, seed, wakes),
                                       (seed, ogre is not None, heal))

    def test_a_set_bonus_with_no_effect_plays_the_same_pull(self):
        for seed in SEEDS:
            plain, enc = generated(seed)
            self.assertSameOutcome(outcome(plain, enc, seed), outcome(replace(plain, ogre=ps.Ogre(3)), enc, seed),
                                   seed)


if __name__ == "__main__":
    unittest.main()
