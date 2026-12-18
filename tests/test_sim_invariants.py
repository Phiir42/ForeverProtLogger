"""Properties every simulator change must keep, checked on generated pulls (AGENTS.md, "Fixing bugs").

1. An event that changes nothing (a wake with no policy) leaves every field of the result as it was, so no steady
   quantity depends on how events split the time: damage, threat, group exposure, healing, health and the time of
   death.
2. Paired trials differ only by the change: Ogre Dominance with no health per stack plays the same pull as no set.

The generated pulls use what the live gear trials use: recorded swings and hits, party damage curves with tails,
group threat with a rival, enemies arriving at different times, a steady healer rate and Ogre contacts. Steady enemy
damage (Mob.other_dps) is left out: no live trial sets it, and it does not keep property 1 yet (HANDOFF).
"""
from dataclasses import fields, is_dataclass, replace
import random
import unittest

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from test_pull_sim import mobs, setup

SEEDS = range(40)
# Counts that record the set's own stacks rather than the pull; they exist only when the set is worn.
SET_RECORDS = {".counts.ogre_gains", ".counts.ogre_seconds"}
# Item effect channels that change with time between events (pull_init): steady healing, a banked absorb and a
# use effect's pool, with Cursed Murloc Eye's extra hits.
ITEM_CHANNELS = dict(ITEM_HEAL=25.0, ITEM_ABSORB=8.0, ITEM_POOL=200.0, CURSED_EYE=2.0)
HEALTHS = (3000, 500)  # 500 makes about half the generated pulls end in your death, so died_at is compared too


def generated(seed, ogre=None, heal_per_second=0.0, health=3000):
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
    return setup(char=dict(HP=health), ogre=ogre), enc


def flat(value, name=""):
    """Every number, string and None in a result, keyed by its path."""
    if is_dataclass(value):
        value = {f.name: getattr(value, f.name) for f in fields(value)}
    if isinstance(value, dict):
        return {k: v for key in value for k, v in flat(value[key], f"{name}.{key}").items()}
    if isinstance(value, (list, tuple)):
        return {k: v for i, item in enumerate(value) for k, v in flat(item, f"{name}[{i}]").items()}
    return {name: value}


def outcome(sheet, enc, seed, extra=(), health=3000):
    sim = ps.Pull(sheet, enc, ps.Start(mana=0, seal=None, health=health), seed=seed)
    for when in extra:
        sim.schedule(when, ps.EV_WAKE, "invariant")
    return flat(sim.run())


class Invariants(unittest.TestCase):
    def assertSameOutcome(self, a, b, msg):
        for name in a.keys() ^ b.keys():
            if name not in SET_RECORDS:
                self.assertFalse(a.get(name, b.get(name)), (msg, name))
        for name, value in a.items():
            if name not in b:
                continue
            if isinstance(value, float) and isinstance(b[name], float):
                self.assertAlmostEqual(value, b[name], delta=1e-6 * max(1.0, abs(value)), msg=(msg, name))
            else:
                self.assertEqual(value, b[name], (msg, name))

    def test_an_event_that_changes_nothing_changes_no_result(self):
        deaths = 0
        for seed in SEEDS:
            rng = random.Random(seed + 1000)
            wakes = tuple(round(rng.uniform(0, 30), 3) for _ in range(15))
            for ogre, heal, items in ((None, 0.0, {}), (ps.Ogre(3, health=15), 0.0, {}), (None, 40.0, {}),
                                      (None, 0.0, ITEM_CHANNELS)):
                for health in HEALTHS:
                    sheet, enc = generated(seed, ogre, heal, health)
                    sheet = replace(sheet, values=dict(sheet.values, **items))
                    plain = outcome(sheet, enc, seed, health=health)
                    self.assertSameOutcome(plain, outcome(sheet, enc, seed, wakes, health),
                                           (seed, ogre is not None, heal, health))
                    deaths += plain[".died_at"] is not None
        self.assertGreater(deaths, 20)

    def test_a_set_bonus_with_no_effect_plays_the_same_pull(self):
        for seed in SEEDS:
            for health in HEALTHS:
                plain, enc = generated(seed, health=health)
                self.assertSameOutcome(outcome(plain, enc, seed, health=health),
                                       outcome(replace(plain, ogre=ps.Ogre(3)), enc, seed, health=health),
                                       (seed, health))


if __name__ == "__main__":
    unittest.main()
