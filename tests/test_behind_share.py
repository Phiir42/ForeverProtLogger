"""Share of enemy swings from behind you: each pull's own placed swings shrunk toward its band's share."""
import unittest
from unittest import mock

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import enemy_lifetimes
from model import pull_rules
from model import pull_sim as ps
from pipeline import rotation_cumulative as rc
from test_pull_sim import mobs


class Shrinkage(unittest.TestCase):
    def test_no_placed_swings_give_the_bands_share(self):
        self.assertEqual(ps.pull_behind([], 0.1), 0.1)
        self.assertEqual(ps.pull_behind([None, None], 0.1), 0.1)

    def test_placed_swings_count_against_the_prior(self):
        k = pull_rules.BEHIND_PRIOR_SWINGS
        sides = [True] * 50 + [False] * 50 + [None] * 7
        self.assertAlmostEqual(ps.pull_behind(sides, 0.1), (50 + k * 0.1) / (100 + k))

    def test_band_shares_by_enemy_count(self):
        self.assertEqual(ps.band_behind(1), 0.049)
        self.assertEqual(ps.band_behind(3), 0.101)
        self.assertEqual(ps.band_behind(9), 0.136)


def row(profile, sides):
    return dict(zone="Wailing Caverns", profile=profile, level=20, seconds=30, swings=len(sides), mana=500, cap=1000,
                enemies=[dict(level=20, sides=sides)])


class History(unittest.TestCase):
    def sessions(self):
        many = [True] * 30 + [False] * 270          # 10% of 300 placed swings
        return {"a": dict(rows=[row("2–4", many), row("2–4", [True, True, None])]),
                "b": dict(rows=[row("Solo", [False] * 10)])}

    def test_pools_by_band_need_enough_swings(self):
        pools = rc.behind_pools(self.sessions())
        self.assertAlmostEqual(pools["2-4 attackers"], 32 / 302)
        self.assertNotIn("1 attacker", pools)

    def test_a_boss_pull_marks_its_boss(self):
        # The profile label of a boss pull names its boss; Seal of the Crusader opens only on that enemy.
        shape = dict(rc.pull_shape(dict(profile="Lord Pythas", seconds=30.0, mana=None, enemies=[]), 1.0),
                     roster=[dict(unit=u, level=20, armor=None, name=n, first=0.0, focus=u, raw=100.0)
                             for u, n in ((1, "Deviate Shambler"), (2, "Lord Pythas"))])
        with mock.patch.object(enemy_lifetimes, "finite", lambda mob, *_: mob), \
                mock.patch.object(enemy_lifetimes, "limit_for", lambda _: 60.0):
            enc = enemy_lifetimes.encounter(ps.Encounter(mobs=mobs(1)), shape,
                                         dict(MOB_LVL=20, MOB_RAW_HIT=100.0, MOB_SPEED=2.0))
        self.assertEqual([m.boss for m in enc.mobs], [False, True])

    def test_encounter_carries_each_enemys_creature_id(self):
        # The Undead and Demon checks type enemies by it (live_encounters.typed_cases).
        shape = dict(rc.pull_shape(dict(profile="2–4", seconds=30.0, mana=None, enemies=[]), 1.0),
                     roster=[dict(unit=1, id=5271, level=50, armor=None, name="a", first=0.0, focus=1, raw=100.0),
                             dict(unit=2, level=50, armor=None, name="b", first=0.0, focus=2, raw=100.0)])
        with mock.patch.object(enemy_lifetimes, "finite", lambda mob, *_: mob), \
                mock.patch.object(enemy_lifetimes, "limit_for", lambda _: 60.0):
            enc = enemy_lifetimes.encounter(ps.Encounter(mobs=mobs(1)), shape,
                                         dict(MOB_LVL=50, MOB_RAW_HIT=100.0, MOB_SPEED=2.0))
        self.assertEqual([m.creature_id for m in enc.mobs], [5271, None])
        self.assertEqual([m.creature_type for m in enc.mobs], [None, None])

    def test_shape_and_encounter_carry_the_pulls_share(self):
        weighted = rc.weigh(self.sessions(), 22)
        short = next(r for _, r in weighted if r["swings"] == 3)
        self.assertAlmostEqual(short["behind_prior"], 32 / 302)
        shape = rc.pull_shape(dict(short, roster=short["enemies"]), 1.0)
        self.assertAlmostEqual(shape["behind"], ps.pull_behind([True, True, None], 32 / 302))
        solo = next(r for _, r in weighted if r["profile"] == "Solo")
        self.assertIsNone(solo["behind_prior"])
        self.assertAlmostEqual(rc.pull_shape(solo, 1.0)["behind"], ps.pull_behind([False] * 10, ps.band_behind(1)))
        unit = dict(unit=1, level=20, armor=None, name="x", first=0.0, focus=0, raw=100.0)
        with mock.patch.object(enemy_lifetimes, "finite", lambda mob, *_: mob), \
                mock.patch.object(enemy_lifetimes, "limit_for", lambda _: 60.0):
            enc = enemy_lifetimes.encounter(ps.Encounter(mobs=mobs(1), behind_share=0.4), dict(shape, roster=[unit]),
                                         dict(MOB_LVL=20, MOB_RAW_HIT=100.0, MOB_SPEED=2.0))
        self.assertAlmostEqual(enc.behind_share, shape["behind"])


if __name__ == "__main__":
    unittest.main()
