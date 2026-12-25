"""Worn and candidate item effects on the event simulator."""
from dataclasses import replace
import unittest

import checkout_paths  # noqa: F401
from pipeline import item_events
from model import pull_sim as ps
from pipeline import recorded_sheet
from test_pull_sim import setup, mobs

FORCE = "When struck in combat has a chance to reduce all damage taken by 51 for 10 sec. (30s cooldown)"


class Reductions(unittest.TestCase):
    def test_worn_fiery_weapon_uses_unhasted_speed_and_ignores_unmodeled_compound_enchants(self):
        lines = ["Enchanted: Fiery Weapon", "Enchanted: +5 Strength", "Enchanted: Crusader"]
        snap = dict(equipped=[dict(tooltip=[dict(l=text) for text in lines])])
        proc, = recorded_sheet.worn_item_procs(snap, 2.2)
        self.assertAlmostEqual(proc.chance, .22)
        self.assertEqual((proc.triggers, proc.damage), (("hit",), 40))
        self.assertEqual((proc,), item_events.procs_of(lines[:1], 2.2))

    def test_log_replay_keeps_only_items_and_enchants_the_log_shows_worn(self):
        belt = dict(slot=6, item_id=276742, enchant_id=0,
                    tooltip=[dict(l="Equip: Deals 20 to 30 Physical damage every time you block.")])
        sword = dict(slot=16, item_id=17719, enchant_id=803, tooltip=[dict(l="Enchanted: Fiery Weapon")])
        snap = dict(equipped=[belt, sword])
        items, enchants = [0] * 19, [0] * 19
        self.assertEqual(recorded_sheet.worn_item_procs(snap, 2.2, worn=(items, enchants)), ())
        items[5], items[15], enchants[15] = 276742, 10823, 803     # the belt, and Fiery Weapon on another sword
        procs = recorded_sheet.worn_item_procs(snap, 2.2, worn=(items, enchants))
        self.assertEqual(sorted(p.triggers for p in procs), [("block",), ("hit",)])
        self.assertEqual(len(recorded_sheet.worn_item_procs(snap, 2.2)), 2)

    def test_same_force_of_will_proc_for_worn_and_candidate(self):
        candidate, = item_events.procs_of([FORCE], 2.2, 11810)
        snap = dict(equipped=[dict(item_id=11810, tooltip=[dict(l="Equip: " + FORCE)])])
        worn, = recorded_sheet.worn_item_procs(snap, 2.2)
        self.assertEqual(candidate, worn)
        self.assertEqual((candidate.chance, candidate.cooldown), (0.06, 30))
        self.assertEqual((candidate.reduction, candidate.reduction_seconds), (51, 10))

    def test_force_of_will_short_tooltip_uses_spell_cooldown(self):
        short = FORCE.split(" (")[0]
        proc, = item_events.procs_of(["Equip: " + short], 2.2, 11810)
        self.assertEqual((proc.chance, proc.cooldown), (.06, 30))
        explicit, = item_events.procs_of([short + " (45s cooldown)"], 2.2, 11810)
        self.assertEqual(explicit.cooldown, 45)
        unknown, = item_events.procs_of([short], 2.2, 0)
        self.assertEqual(unknown.cooldown, 0)

    def test_trigger_hit_expiry_cooldown_and_continuous_damage(self):
        proc, = item_events.procs_of([FORCE], 2.2, 11810)
        sheet = setup(item_procs=(replace(proc, chance=1),))
        sim = ps.Pull(sheet, ps.Encounter(mobs=mobs()), ps.Start(mana=0))
        sim.state[0] = 1  # Enemy in contact.
        self.assertEqual(sim._less_items(200, 0), 200)
        sim._items(0, "hurt")
        self.assertEqual(sim._less_items(200, 1), 149)
        self.assertEqual(sim._less_items(40, 2), 20)        # never more than half of a hit
        self.assertEqual(sim._absorb(200, 3, discrete=False), 200)
        self.assertEqual(sim._less_items(200, 10), 200)
        sim.now = 29.99
        sim._items(0, "hurt")
        self.assertEqual(sim._less_items(200, 29.99), 200)
        sim.now = 30
        sim._items(0, "hurt")
        sim._other_damage((0, 200), 31)
        self.assertEqual(sim.taken["other"], 149)
        self.assertEqual(sim.taken["item"], 51 + 20 + 51)
        self.assertEqual(sim.counts["item_procs"], 2)

    def test_force_of_will_comes_off_a_swing_before_armor(self):
        proc, = item_events.procs_of([FORCE], 2.2, 11810)
        sheet = setup(item_procs=(replace(proc, chance=1),))
        enemy, = mobs()
        sim = ps.Pull(sheet, ps.Encounter(mobs=(enemy,)), ps.Start(mana=0))
        sim.state[0] = 1
        full = sim._swing_size(0, replace(enemy, swing_bases=(400.0,)), 0, 1.0, 0.4, 0.0)
        sim._items(0, "hurt")
        less = sim._swing_size(0, replace(enemy, swing_bases=(400.0,)), 0, 1.0, 0.4, 1.0)
        small = sim._swing_size(0, replace(enemy, swing_bases=(60.0,)), 0, 1.0, 0.4, 1.0)
        self.assertEqual(full, 160)
        self.assertAlmostEqual(less, 0.4 * 349)
        self.assertAlmostEqual(small, 0.4 * 30)
        self.assertAlmostEqual(sim.taken["item"], 0.4 * (51 + 30))

    def test_unsupported_effect_does_not_silently_score_as_zero(self):
        with self.assertRaisesRegex(ValueError, "unidentified effect"):
            item_events.procs_of(["unidentified effect"], 2)
