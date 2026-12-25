"""What each party buff and debuff changes in a pull (research/party_effects.py)."""
from dataclasses import replace
import os
from types import SimpleNamespace
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import fpl_build
from research import blessings as bl
from research import party_effects as pe
from test_aura_comparison import cases
from test_flip_trials import PACK, recorded, world

CH = SimpleNamespace(model=fpl_build.load_model())
LOST = dict(Stamina=-30., Strength=-20.)
OWN = {bl.KINGS: {}, bl.OFF: LOST, "Blessing of Might": LOST | {"Attack power": 100.}}
KNOWN = pe.effects(60)


def setUpModule():
    unittest.enterModuleContext(mock.patch.dict(os.environ, FPL_SIM_WORKERS="1"))


def one(effect, full=None, rest=0.):
    """(sheet, encounter, start) of the last case before and after an effect."""
    full = cases(3) if full is None else full
    return full[-1][1], pe.applied(CH, full, effect, rest)[-1][1]


class Sheets(unittest.TestCase):
    def test_a_buffs_armor_is_not_multiplied_like_an_items(self):
        (old, _, _), (new, _, _) = one(pe.Effect({"Buff armor": 385}))
        self.assertAlmostEqual(new.char["ARMOR"], old.char["ARMOR"] + 385)

    def test_mana_per_five_seconds_also_ran_between_the_pulls(self):
        full = [(w, (sheet, enc, replace(start, mana=start.mana / 2))) for w, (sheet, enc, start) in cases(1)]
        (_, _, before), (_, _, after) = one(pe.Effect(dict(MP5=40)), full, rest=16.)
        self.assertAlmostEqual(after.item_mana - before.item_mana, 40 / 5 * 16)


class Enemies(unittest.TestCase):
    def test_lost_attack_power_costs_more_on_a_slow_swing(self):
        (_, before, _), (_, after, _) = one(pe.Effect(ap_cut=140, hit_cut=5))
        for old, new in zip(before.mobs, after.mobs, strict=True):
            self.assertAlmostEqual(old.swing - new.swing, 10 * old.speed + 5)
        slow = replace(before.mobs[0], swing_school=4)
        self.assertIs(pe._hurt(slow, pe.Effect(hit_cut=5)), slow)

    def test_slower_swings_are_fewer_and_no_larger(self):
        (_, before, _), (_, after, _) = one(pe.Effect(slower=.2, most=2), recorded(3))
        old, new = before.mobs[0], after.mobs[0]
        self.assertEqual(len(new.swing_times), round(len(old.swing_times) / 1.2))
        self.assertEqual(new.swing, old.swing)
        self.assertAlmostEqual(new.speed, old.speed * 1.2)
        self.assertIs(after.mobs[2], before.mobs[2])

    def test_recorded_sizes_of_slowed_swings_stay(self):
        full = recorded(1)
        w, (sheet, enc, start) = full[0]
        enc = replace(enc, mobs=tuple(replace(m, swing_bases=(100.,) * len(m.swing_times)) for m in enc.mobs))
        _, (_, after, _) = one(pe.Effect(slower=.2), [(w, (sheet, enc, start))])
        for base in after.mobs[0].swing_bases:
            self.assertAlmostEqual(base, 100.)


class Together(unittest.TestCase):
    def test_a_set_is_its_effects_one_after_the_other(self):
        full = cases(2)
        joined = pe.arm(CH, full, "Battle Shout+Thorns", KNOWN)[0][1]
        self.assertEqual(joined[1].thorns, 18)
        self.assertGreater(joined[0].char["AP"], full[0][1][0].char["AP"])
        self.assertIs(pe.arm(CH, full, pe.NOTHING, KNOWN), full)

    def test_a_camps_stats_leave_a_fifth_of_kings_to_lose(self):
        with mock.patch.object(bl, "own_changes", return_value=OWN):
            known = pe.catalog(CH, 60)
        self.assertEqual(known["Kings to Might"].points, OWN["Blessing of Might"])
        camp = known["Camp 8% and Might"].points
        self.assertAlmostEqual(camp["Stamina"], -6.)
        self.assertAlmostEqual(camp["Attack power"], 100.)

    def test_trials_give_each_arm_against_nothing(self):
        w = world(cases(4))
        found = pe.study(CH, w, ["Curse of Weakness", "Windfury Totem", "Sunder Armor"], KNOWN, seeds=1)[PACK]["arms"]
        self.assertEqual(found[pe.NOTHING][0]["cost_change"], 0)
        self.assertLess(found["Curse of Weakness"][0]["cost_change"], 0)
        self.assertGreater(found["Windfury Totem"][0]["threat_change"], 0)
        self.assertGreater(found["Sunder Armor"][0]["dps"], found[pe.NOTHING][0]["dps"])


if __name__ == "__main__":
    unittest.main()
