"""Touch of the Grave's heal: its dungeon level rule in the simulator and its health in the rate model."""
import unittest
from dataclasses import replace
from unittest import mock

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import enemy_lifetimes
from model import forever_prot_weights_model as m
from model import pull_sim as ps
from pipeline import rotation_cumulative as rc
from test_pull_sim import mobs, one, setup

QUIET = dict(RET=0, SPIKE_DMG=0.0)


class SimulatorHeal(unittest.TestCase):
    def heal(self, level, base):
        s = setup(char=dict(HP=5000, SPEED=2.0), values=QUIET, grave_chance=1.0)
        enc = ps.Encounter(mobs=tuple(replace(x, level=level) for x in mobs(1, swing=0.0, leave=61.0)),
                           max_seconds=61, grave_base_level=base)
        r = one(s, enc, ps.Start(mana=0, seal=None))
        return r.healing["grave"] / r.counts["grave"]

    def test_whole_outdoors_and_at_the_dungeons_lowest_level(self):
        self.assertAlmostEqual(self.heal(21, None), 250.0)
        self.assertAlmostEqual(self.heal(17, 17), 250.0)
        self.assertAlmostEqual(self.heal(15, 17), 250.0)     # never more than 5%

    def test_less_on_higher_enemies_in_a_dungeon(self):
        # Wailing Caverns, base 17: logged 0.697 of 5% at level 21 (23 heals)
        self.assertAlmostEqual(self.heal(21, 17) / 250.0, (17 / 21) ** ps.GRAVE_HEAL_EXPONENT)
        self.assertAlmostEqual(self.heal(21, 17) / 250.0, 0.696, places=2)


class HistoryBase(unittest.TestCase):
    def sessions(self):
        row = dict(zone="Wailing Caverns", profile="2–4", level=20, seconds=30, swings=10, mana=500, cap=1000,
                   roster=[dict(level=17), dict(level=21), dict(level=0)], enemies=[])
        other = dict(zone="Wailing Caverns", profile="2–4", level=22, seconds=30, swings=10,
                     roster=[dict(level=19)], enemies=[])
        return {"a": dict(rows=[row]), "b": dict(rows=[other])}

    def test_lowest_recorded_level_of_each_dungeon(self):
        self.assertEqual(rc.zone_bases(self.sessions()), {"Wailing Caverns": 17})

    def test_raw_history_rows_hold_their_enemies_as_enemies(self):
        sessions = {"a": dict(rows=[dict(zone="Wailing Caverns", level=20, enemies=[dict(level=17), dict(level=21)])])}
        self.assertEqual(rc.zone_bases(sessions), {"Wailing Caverns": 17})

    def test_a_history_shape_carries_it_into_the_encounter(self):
        weighted = rc.weigh(self.sessions(), 22)
        self.assertTrue(weighted)
        self.assertTrue(all(r["grave_base"] == 17 for _, r in weighted))
        shape = rc.pull_shape(weighted[0][1], 1.0)
        self.assertEqual(shape["grave_base"], 17)
        template = ps.Encounter(mobs=mobs(1))
        unit = dict(unit=1, level=21, armor=None, name="x", first=0.0, focus=0, raw=100.0)
        with mock.patch.object(enemy_lifetimes, "finite", lambda mob, *_: mob), \
                mock.patch.object(enemy_lifetimes, "limit_for", lambda _: 60.0):
            enc = enemy_lifetimes.encounter(template, dict(shape, roster=[unit]),
                                         dict(MOB_LVL=21, MOB_RAW_HIT=100.0, MOB_SPEED=2.0))
        self.assertEqual(enc.grave_base_level, 17)


class RateModelHeal(unittest.TestCase):
    def test_counted_in_net_damage(self):
        on, off = m.model(), m.model(GRAVE=False)
        heal = on["info"]["grave_heal"]
        self.assertGreater(heal, 0)
        self.assertEqual(off["info"]["grave_heal"], 0)
        self.assertAlmostEqual(off["info"]["net_dtps"] - on["info"]["net_dtps"], heal, places=6)

    def test_scales_with_maximum_health(self):
        base = m.model()["info"]["grave_heal"]
        more = m.model(c=dict(m.CHAR, HP=m.CHAR["HP"] * 2))["info"]["grave_heal"]
        self.assertAlmostEqual(more, 2 * base, places=6)


if __name__ == "__main__":
    unittest.main()
