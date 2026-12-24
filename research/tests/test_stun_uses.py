"""One stun laid over recorded fights (research/stun_uses.py)."""
import unittest

import checkout_paths  # noqa: F401

from research import stun_uses as su


def creature(name="Priest", blows=(), casts=(), places=((0.0, 0.0, 0.0), (60.0, 0.0, 0.0)), last=60.0):
    c = su.Creature(name, 1)
    c.blows, c.casts, c.places, c.first, c.last = list(blows), [list(x) for x in casts], list(places), 0.0, last
    return c


def data(*creatures, target=None):
    found = {str(i): c for i, c in enumerate(creatures)}
    blows = sorted((t, a, him, guid) for guid, c in found.items() for t, a, him in c.blows)
    times = [(float(t), target) for t in range(60)] if target else []
    me = dict(places=[(float(t), 0.0, 0.0) for t in range(0, 61, 5)], health=[], targets=times, blows=blows, casts=[])
    return dict(creatures=found, me=me, immune=set(), length={"Heal": 2.0})


class StunUses(unittest.TestCase):
    def test_a_stun_takes_the_blows_of_its_seconds_and_the_cast_under_way(self):
        c = creature(blows=[(1.0, 100, True), (4.0, 50, False), (9.0, 999, True)],
                     casts=[(0.0, "Heal", 2.0, "landed", 0.0, 700.0), (20.0, "Heal", 22.0, "landed", 0.0, 5.0)])
        self.assertEqual(su.prevented(c, 0.7), (100, 50, 700.0, 1))

    def test_a_cast_that_someone_else_stopped_gives_nothing(self):
        c = creature(casts=[(0.0, "Heal", 1.0, "stopped", 0.0, 0.0)])
        self.assertEqual(su.prevented(c, 0.7), (0, 0, 0.0, 0))

    def test_waiting_for_a_cast_keeps_the_cooldown_and_needs_the_caster_in_reach(self):
        blows = [(float(t), 10, True) for t in range(0, 60, 3)]
        heal = [(30.0, "Heal", 32.0, "landed", 0.0, 700.0)]
        fighter = creature("Fighter", blows)
        here, far = (creature(casts=heal, places=((0.0, x, 0.0), (30.0, x, 0.0))) for x in (5.0, 25.0))
        found = {}
        for label, priest in (("here", here), ("far", far)):
            fight = data(fighter, priest, target="0")
            found[label] = {way: su.lay(fight, way, {"Heal"}, 10) for way in ("his target when ready", "cast")}
        self.assertEqual(found["here"]["cast"], [(30.7, 2, 0, 0, 700.0, 1)])
        self.assertEqual(found["far"]["cast"], [])
        self.assertEqual(su.lay(data(fighter, here), "cast", {"Heal"}, 10, mana=True), [])
        here.mana = True
        self.assertEqual(len(su.lay(data(fighter, here), "cast", {"Heal"}, 10, mana=True)), 1)
        first, = found["here"]["his target when ready"]
        self.assertEqual(first[2:], (10, 0, 0.0, 0))


if __name__ == "__main__":
    unittest.main()
