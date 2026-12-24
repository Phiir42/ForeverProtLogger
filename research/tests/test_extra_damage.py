import unittest

import checkout_paths  # noqa: F401

from research import extra_damage


def enemy(hits, hp=1000, switches=(0.0,)):
    return {'hp': hp, 'first': 0.0, 'damage': 100, 'health_events': [(t, True, x, -1) for t, x in hits],
            'heals': [], 'switches': list(switches)}


class ExtraDamage(unittest.TestCase):
    def test_a_hammer_ends_a_low_target_when_it_lands(self):
        row = {'enemies': [enemy([(1.0, 850), (9.0, 150)])]}
        new, casts, late, windows = extra_damage.with_hammer(row, 400)
        self.assertEqual((casts, late, windows), (1, 0, [8.0]))
        self.assertAlmostEqual(new[0], 1.0 + extra_damage.LATENCY + extra_damage.HAMMER_CAST)

    def test_a_target_that_dies_first_wastes_it(self):
        row = {'enemies': [enemy([(1.0, 850), (2.0, 150)])]}
        new, casts, late, _ = extra_damage.with_hammer(row, 400)
        self.assertEqual((new, casts, late), ([2.0], 1, 1))

    def test_only_his_own_target_gets_one(self):
        row = {'enemies': [enemy([(1.0, 850), (9.0, 150)], switches=()), enemy([(9.5, 1000)])]}
        self.assertEqual(extra_damage.with_hammer(row, 400)[1], 0)

    def test_consecration_reaches_four_enemies(self):
        row = {'enemies': [enemy([(1.0, 900), (20.0, 100)]) for _ in range(5)]}
        new, casts = extra_damage.with_consecration(row, 50)
        self.assertEqual((new, casts), ([5.0] * 4 + [20.0], 1))


if __name__ == '__main__':
    unittest.main()
